"""Compiling diffs: the changed files of each tracked repository, read through the topology sieve, written as
ctx://diffs/ buckets and reconciled into the manifest.

Split from engine_git.py (Dec 12): the extension module keeps routes, workers and the compilation step's
registration; this module does the compiling, under whatever extension context it is given.
"""
import os
from pathlib import Path
from typing import Any, Dict, List

from insetu.core.sdk import BoundedCache, InSetuURI, execute_binary, get_repo_path, get_safe_repo_id
from insetu.core.languages import format_interleaved_file_diff
from insetu.core.topology.engine_topology import is_file_tracked_by_sieve, resolve_file_bucket
from insetu.extensions.git.git_exec import execute_git, get_headless_git_env


def _batch_read_git_head_blobs(git_root: Path, lookup_paths: List[str]) -> Dict[str, str]:
    """Reads multiple `HEAD:<path>` file contents in a single `git cat-file --batch` subprocess."""
    unique_paths = list(dict.fromkeys(p for p in lookup_paths if p))
    if not unique_paths:
        return {}
    stdin_payload = "".join(f"HEAD:{p}\n" for p in unique_paths).encode("utf-8")
    try:
        proc = execute_binary(
            ["git", "-c", "core.fsmonitor=false", "-c", "safe.bareRepository=explicit", "--no-optional-locks", "cat-file", "--batch"],
            cwd=str(git_root),
            input=stdin_payload,
            capture_output=True,
            text=False,
            check=False,
            env=get_headless_git_env(),
            timeout=15,
        )
        raw_out = proc.stdout or b""
        raw = raw_out.encode("utf-8", errors="replace") if isinstance(raw_out, str) else raw_out
        out_map: Dict[str, str] = {}
        pos = 0
        raw_len = len(raw)
        for req_path in unique_paths:
            nl_idx = raw.find(b"\n", pos)
            if nl_idx == -1:
                break
            header = raw[pos:nl_idx].decode("utf-8", errors="replace")
            pos = nl_idx + 1
            if header.endswith(" missing"):
                continue
            parts = header.rsplit(" ", 2)
            if len(parts) < 3:
                break
            try:
                blob_size = int(parts[-1])
            except ValueError:
                break
            blob_bytes = raw[pos : pos + blob_size]
            pos += blob_size
            if pos < raw_len and raw[pos : pos + 1] == b"\n":
                pos += 1
            out_map[req_path] = blob_bytes.decode("utf-8", errors="replace")
        return out_map
    except Exception:
        return {}


_DIFF_FILE_CACHE = BoundedCache("git_diff_files", max_entries=256, copy_mode="none")


def diffable_changes(changed_files: List[tuple], config: Dict[str, Any], live_cfg: Dict[str, Any]) -> List[tuple]:
    """
    Keeps the (repo-relative path, status, git path) entries the topology sieve tracks.
    Diffs follow the sieve exactly (ignore rules, exceptions, force-includes, extensions); a changed file the
    sieve rejects belongs to the Sweepable State tray, never to a diff bucket.
    """
    return [
        entry for entry in changed_files
        if is_file_tracked_by_sieve(entry[0], config, live_cfg, repo_dir=config.get("repo_dir"))
    ]


def compile_diff_context(ctx, target_repos=None, manifest_ref=None, touched_buckets=None):
    """Generates git diffs for the tracked repositories and reconciles them into ctx://diffs/ under `ctx`."""
    paths = ctx.paths
    live_cfg = ctx.config
    safe_targets = [get_safe_repo_id(r) for r in target_repos] if target_repos else []
    diffs_dir_path = Path(paths["diffs_dir"])
    is_standalone = manifest_ref is None
    working_manifest = manifest_ref if not is_standalone else ctx.manifest.get("ctx", {})
    diff_manifest = []
    manifest_deltas = {}
    truly_modified_diffs = set()

    def process_repo(config):
        local_diff_manifest = []
        local_manifest_deltas = {}
        local_modified_diffs = set()

        if target_repos and config.get("repo_dir") not in target_repos: return None
        if config.get("exclude_from_diffs"): return None
        if config.get("archive_type", "repo") == "media-vault": return None
        safe_r_dir = get_safe_repo_id(config.get("repo_dir"))
        repo_path = Path(get_repo_path(config.get("repo_dir"), ctx.workspace_id))

        if not repo_path.exists(): return None
        try:
            # OPTIMIZATION 1: --no-optional-locks avoids heavy background index refreshes
            result = execute_git(str(repo_path), ['status', '--porcelain', '-uall'], check=False)
            lines = result.stdout.splitlines()
            if not lines: return None
            git_root_res = execute_git(str(repo_path), ['rev-parse', '--show-toplevel'], check=False)
            git_root = Path(git_root_res.stdout.strip()).resolve() if git_root_res.returncode == 0 else repo_path.resolve()
            changed_files = []
            rename_head_map: Dict[str, str] = {}
            for line in lines:
                if len(line) < 3: continue
                status = line[:2]
                raw_fp = line[3:].strip()
                if '->' in raw_fp:
                    old_fp, new_fp = raw_fp.split('->', 1)
                    filepath = new_fp.strip().strip('"')
                    rename_head_map[filepath] = old_fp.strip().strip('"')
                else:
                    filepath = raw_fp.strip('"')
                if filepath.endswith('_diffs.txt'): continue

                abs_filepath = git_root / filepath
                try:
                    rel_to_repo = abs_filepath.relative_to(repo_path.resolve()).as_posix()
                except ValueError:
                    continue
                if abs_filepath.is_file() or 'D' in status:
                    changed_files.append((rel_to_repo, status, filepath))

            changed_files = diffable_changes(changed_files, config, live_cfg)
            if not changed_files: return None
            sub_buckets = config.get("sub_buckets", [])
            bucketed_files = {}
            bucket_meta = {}
            if sub_buckets:
                for rel_to_repo, status, orig_filepath in changed_files:
                    b, module = resolve_file_bucket(rel_to_repo, sub_buckets, repo_dir=config.get('repo_dir'))
                    if b and b.get("exclude_from_diffs"): continue
                    parent_domain = (config.get("domain") or "").strip() or "Workspaces"
                    if b and module:
                        b_id = f"ctx://diffs/{safe_r_dir}_{module}_diffs.txt"
                        meta_entry = b.get("meta_map", {}).get(module, {})
                        b_title = (meta_entry.get("title") or "").strip() or module.replace('_', ' ').title()
                        b_domain = (meta_entry.get("domain") or "").strip() or (b.get("domain") or "").strip() or parent_domain
                        b_bucket_id = module
                    elif b:
                        b_id = f"ctx://diffs/{safe_r_dir}_{b.get('id', 'bucket')}_diffs.txt"
                        b_title = (b.get("title") or "").strip() or b.get("id", "bucket").replace('_', ' ').title()
                        b_domain = (b.get("domain") or "").strip() or parent_domain
                        b_bucket_id = b.get('id', 'bucket')
                    else:
                        b_id = f"ctx://diffs/{safe_r_dir}_diffs.txt"
                        b_title = (config.get("title") or "").strip() or safe_r_dir.replace('_', ' ').title()
                        b_domain = parent_domain
                        b_bucket_id = "main"

                    if b_id not in bucketed_files: 
                        bucketed_files[b_id] = []
                        bucket_meta[b_id] = {"title": b_title, "domain": b_domain, "bucket_id": b_bucket_id}
                    bucketed_files[b_id].append((rel_to_repo, status, orig_filepath))
            else:
                out_filename = f"ctx://diffs/{safe_r_dir}_diffs.txt"
                bucketed_files[out_filename] = list(changed_files)
                bucket_meta[out_filename] = {
                    "title": config.get("title", safe_r_dir.replace('_', ' ').title()),
                    "domain": config.get("domain", "Workspaces")
                }
            # Pre-fetch all modified files' HEAD blobs in one `git cat-file --batch` call per repo
            head_lookup_candidates = [
                rename_head_map.get(orig_fp, orig_fp)
                for _, f_stat, orig_fp in changed_files
                if f_stat.strip() not in ("??", "A") and "D" not in f_stat
            ]
            head_content_cache: Dict[str, str] = _batch_read_git_head_blobs(git_root, head_lookup_candidates)
            for out_filename, files_in_bucket in bucketed_files.items():
                header_lines = []
                header_lines.append(f"============================================================")
                header_lines.append(f">>> DIFF SUMMARY :: {len(files_in_bucket)} FILE(S) CHANGED")
                header_lines.append(f"============================================================")
                for rel_path, f_status, _ in files_in_bucket:
                    header_lines.append(f"[{f_status.ljust(2)}] vfs://{config['repo_dir']}/{rel_path}")
                header_lines.append(
                    "\n# FORMAT LEGEND: Modified files use AST-Enclosing Interleaved Diffs.\n"
                    "#   '  ' = unchanged line on disk | '+ ' = added line on disk | '- ' = removed line (no longer on disk)\n"
                    "#   When writing Yomama <<<<<<< SEARCH blocks, include ONLY '  ' and '+ ' lines (strip the 2-char prefix).\n\n"
                )
                header_str = "\n".join(header_lines)

                # Shadow Cache: Filter out unchanged files based on mtime and size
                stale_files = []
                cached_blocks = {}
                for rel_path, status, orig_filepath in files_in_bucket:
                    abs_filepath = git_root / orig_filepath
                    try:
                        stat = os.stat(abs_filepath)
                        mtime, size = stat.st_mtime, stat.st_size
                    except FileNotFoundError:
                        mtime, size = 0, 0
                    cache_key = (ctx.workspace_id, str(abs_filepath))
                    cached_block = _DIFF_FILE_CACHE.get(cache_key, revision=(mtime, size, status))
                    if cached_block is not None:
                        cached_blocks[orig_filepath] = cached_block
                    else:
                        stale_files.append((rel_path, status, orig_filepath, mtime, size))

                text_blocks = []
                for rel_path, status, orig_filepath in files_in_bucket:
                    if orig_filepath in cached_blocks:
                        text_blocks.append(cached_blocks[orig_filepath])
                        continue

                    stale_entry = next((item for item in stale_files if item[2] == orig_filepath), None)
                    if not stale_entry:
                        continue
                    _, _, _, mtime, size = stale_entry

                    block_lines = []
                    abs_filepath = git_root / orig_filepath
                    canon_vfs_uri = f"vfs://{config['repo_dir']}/{rel_path}"
                    clean_status = status.strip()

                    if 'D' in status:
                        block_lines.append("============================================================")
                        block_lines.append(f">>>DELETED FILE :: {canon_vfs_uri}")
                        block_lines.append("============================================================\n\n")
                    elif clean_status in ("??", "A"):
                        block_lines.append("============================================================")
                        block_lines.append(f">>>NEW FILE :: {canon_vfs_uri} | ADDED FILE")
                        block_lines.append("============================================================")
                        content = ctx.vfs.read(canon_vfs_uri)
                        block_lines.append(content if content is not None else "[Binary or empty file]")
                        block_lines.append("\n\n")
                    else:
                        content = ctx.vfs.read(canon_vfs_uri)
                        head_lookup_path = rename_head_map.get(orig_filepath, orig_filepath)
                        if head_lookup_path not in head_content_cache:
                            head_res = execute_git(str(git_root), ['show', f'HEAD:{head_lookup_path}'], check=False)
                            head_content_cache[head_lookup_path] = head_res.stdout if head_res.returncode == 0 else ""
                        base_content = head_content_cache[head_lookup_path]

                        if content is not None and base_content:
                            interleaved = format_interleaved_file_diff(canon_vfs_uri, ctx.scrub_secrets(base_content), ctx.scrub_secrets(content))
                            block_lines.append("============================================================")
                            block_lines.append(f">>>MODIFIED FILE (INTERLEAVED AST DIFF) :: {canon_vfs_uri}")
                            block_lines.append("============================================================")
                            block_lines.append(interleaved or content)
                            block_lines.append("\n\n")
                        else:
                            block_lines.append("============================================================")
                            block_lines.append(f">>>NEW FILE :: {canon_vfs_uri} | CURRENT CONTENTS")
                            block_lines.append("============================================================")
                            block_lines.append(content if content is not None else "[Binary or unreadable file]")
                            block_lines.append("\n\n")
                    block_text = "\n".join(block_lines)
                    text_blocks.append(block_text)

                    cache_key = (ctx.workspace_id, str(abs_filepath))
                    _DIFF_FILE_CACHE.put(cache_key, block_text, revision=(mtime, size, status))
                if text_blocks:
                    new_content_full = header_str + "".join(text_blocks)
                    existing_content = ""
                    try:
                        existing_content = ctx.read_compiled_context(out_filename, manifest=working_manifest)
                    except Exception:
                        pass
                    if (
                        existing_content == new_content_full
                        and out_filename in working_manifest
                        and ctx.is_context_on_disk(out_filename, working_manifest[out_filename])
                    ):
                        local_diff_manifest.append({"filename": out_filename, "repo": config['repo_dir']})
                        local_manifest_deltas[out_filename] = working_manifest[out_filename]
                        continue
                    local_modified_diffs.add(out_filename)
                    b_meta = bucket_meta.get(out_filename, {})
                    meta = {
                        "type": "diff",
                        "title": b_meta.get("title", InSetuURI(out_filename).basename.replace('_diffs.txt', '').replace('_', ' ').title()),
                        "domain": b_meta.get("domain", "Git Diffs"),
                        "desc": "Just-In-Time generated diff payload.",
                        "repo": config['repo_dir'],
                        "bucket_id": b_meta.get("bucket_id", "main")
                    }
                    manifest_entry = ctx.compile_context(
                        out_filename, 
                        header_str, 
                        text_blocks, 
                        [f"vfs://{config['repo_dir']}/{f}" for f, s, _ in files_in_bucket if 'D' not in s], 
                        meta
                    )
                    local_manifest_deltas[out_filename] = manifest_entry
                    local_diff_manifest.append({"filename": out_filename, "repo": config['repo_dir']})
        except Exception as e:
            print(f"Skipping diff generation for {config.get('repo_dir', 'Unknown')}: {e}")

        return (local_diff_manifest, local_manifest_deltas, local_modified_diffs)

    # OPTIMIZATION 2: Shared Kernel I/O Pool processes independent repositories in parallel
    for res in ctx.jobs.map_parallel(process_repo, live_cfg.get("target_repos", [])):
        if res:
            lm_diff, lm_delta, l_mod = res
            diff_manifest.extend(lm_diff)
            manifest_deltas.update(lm_delta)
            working_manifest.update(lm_delta)
            truly_modified_diffs.update(l_mod)
    ctx.reconcile_domain(
        domain_uri_prefix="ctx://diffs/",
        manifest_deltas=manifest_deltas,
        domain_dir="ctx://diffs",
        filename_suffix="_diffs.txt",
        target_repos=target_repos
    )
    return diff_manifest, manifest_deltas, truly_modified_diffs
