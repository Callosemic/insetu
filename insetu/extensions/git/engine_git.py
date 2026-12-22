from pathlib import Path
import subprocess
import uuid
import json
from typing import TypedDict, Optional, List, Dict, Any, Union, Literal
from insetu.core.sdk import (
    BucketAddress, InSetuExtension, InSetuURI, get_available_contexts, get_repo_path, get_safe_repo_id, get_sister_repos,
)
from insetu.core.topology.engine_topology import resolve_file_bucket, resolve_topology_buffer, topology_bp
from insetu.core.cartographer.cartographer import map_repositories
from insetu.extensions.git.diff_compile import compile_diff_context
from insetu.extensions.git.git_exec import execute_git, explain_git_failure, get_headless_git_env, git_runner
from insetu.extensions.git.remote_sync import preview_incoming, pull_target
from insetu.extensions.git.repo_status import pending_operation, read_repo_status
from insetu.extensions.git.branch_identity import (
    UnmergedWork, delete_stale_branch, publish_to_remote,
    push_current_branch, refresh_if_stale, track_remote_default,
)
GIT_SETTINGS_SCHEMA = [
    {
        "id": "pull_strategy",
        "label": "Pull Strategy",
        "type": "select",
        "scope": "repo",
        "options": [
            {"value": "rebase", "label": "Rebase (--rebase)"},
            {"value": "merge", "label": "Merge (--no-rebase)"},
            {"value": "ff_only", "label": "Fast-Forward Only (--ff-only)"},
            {"value": "runtime", "label": "🤔 Decide at Runtime"}
        ],
        "default": "rebase",
        "description": "Reconciliation strategy for branch divergence inside this repository."
    }
]
git_bp = InSetuExtension(
    'git',
    __name__,
    title="Version Control",
    description="Version control integration, diff generation, and workspace sweeping.",
    settings_schema=GIT_SETTINGS_SCHEMA,
    volumes={
        "diffs": {
            "scheme": "ctx",
            "tier": "cache",
            "path_key": "diffs_dir",
            "legacy_dirs": ["ext/git/data/diffs", "cache/diffs"],
        }
    },
)
__depends__ = ['gather']
@git_bp.on('register_compilation_steps')
def _register_git_compilation_step(workspace_id=None, **kwargs):
    return [{
        "id": "git_diffs",
        "anchor": "body",
        "order": 30,
        "depends_on": ["topology_scan"],
        "ext_name": "git",
        "worker_name": "compile_diffs_task"
    }]
@git_bp.worker("compile_diffs_task")
def _background_compile_diffs(
    ctx,
    force_full: Union[bool, Literal["compile_only"]] = False,
    compile_only: bool = False,
    target_repos: Optional[List[str]] = None,
):
    ctx.jobs.update_progress("Evaluating Git diffs...")
    ctx.sync_vfs_barrier()
    manifest = ctx.manifest.get("ctx", {})
    chain_state = ctx.jobs.chain_state or {}
    touched_buckets = chain_state.get('touched_buckets')
    _, manifest_deltas, truly_modified_diffs = generate_diff_context(ctx.workspace_id, target_repos=target_repos, manifest_ref=manifest, touched_buckets=touched_buckets)

    evaluated_bucket_keys = set(touched_buckets or [])
    for filepath, entry in manifest_deltas.items():
        if entry and isinstance(entry, dict):
            meta = entry.get("meta", {})
            addr = BucketAddress.from_uri(filepath, meta=meta)
            evaluated_bucket_keys.add(addr.key)

    return {
        "message": "Git diffs evaluated successfully.",
        "artifact": {
            "files": list(manifest_deltas.keys()),
            "touched_buckets": list(evaluated_bucket_keys),
            "cleared_buckets": list(evaluated_bucket_keys),
            "touched_diffs": list(truly_modified_diffs),
            "is_full_sweep": force_full is True,
            "state_deltas": {"touched_diffs": list(truly_modified_diffs) if touched_buckets is not None else None}
        }
    }
def generate_diff_context(workspace_id=None, target_repos=None, manifest_ref=None, touched_buckets=None):
    """Compiles the workspace's diff buckets (diff_compile.py) under this extension's context."""
    return compile_diff_context(git_bp.get_context(workspace_id), target_repos=target_repos,
                                manifest_ref=manifest_ref, touched_buckets=touched_buckets)
@git_bp.worker("sweep_status_task")
def _background_sweep_status(ctx):
    cfg = ctx.config
    results = {}
    ctx.jobs.update_progress("Scanning workspaces for untracked files...")
    ctx.sync_vfs_barrier()

    resolve_topology_buffer(ctx.workspace_id)
    top_ctx = topology_bp.get_context(ctx.workspace_id)
    for c in cfg.get("target_repos", []):
        repo = c.get("repo_dir")
        repo_path = get_repo_path(repo, ctx.workspace_id)
        if not Path(repo_path).exists(): continue

        try:
            res = execute_git(repo_path, ['status', '--porcelain', '-uall'], check=False)
            lines = res.stdout.splitlines()
            files = []

            # SSOT Elimination of manual OS walking: Fetch tracked paths from Topology Ledger
            top_rows = top_ctx.db.execute("SELECT filepath, bucket_id FROM topology_ledger WHERE repo = ?", (repo,)).fetchall()
            tracked_info = {r['filepath']: r['bucket_id'] for r in top_rows}

            excluded_buckets = set()
            for b in c.get("sub_buckets", []):
                if b.get("exclude_from_diffs"):
                    # Record dynamic modules inside excluded buckets or root bucket IDs
                    excluded_buckets.add(b.get("id"))
                    if b.get("meta_map"):
                        excluded_buckets.update(b["meta_map"].keys())

            repo_excluded = c.get("exclude_from_diffs", False)

            for line in lines:
                if len(line) < 3: continue
                status = line[:2]
                filepath = line[3:]
                if '->' in filepath: filepath = filepath.split('->')[-1].strip()
                full_vfs_path = f"vfs://{repo}/{filepath}"

                # A file qualifies for the "Sweepable State" tray if it exists in Git but is NOT 
                # in the active topology ledger (i.e. ignored) OR if it is explicitly excluded from diffs
                is_excluded = repo_excluded or (full_vfs_path not in tracked_info) or (tracked_info.get(full_vfs_path) in excluded_buckets)

                if is_excluded:
                    files.append({"path": filepath, "status": status.strip()})

            if files:
                results[repo] = files
        except Exception:
            pass

    return {"message": "Scan complete.", "artifact": {"repos": results}}
@git_bp.on('topology_boot_complete')
def pre_warm_git_sweep(ctx, workspace_id=None, **kwargs):
    """Pre-warms the Git sweepable state silently in the background after the topology settles."""
    ctx.jobs.submit_one_shot("sweep_status_task", 5000, job_category="system_background")
class GitSweepStatusPayload(TypedDict, total=False):
    pass
@git_bp.route('sweep/status', methods=['POST'], request_schema=GitSweepStatusPayload, docstring="Scans workspaces for untracked files or metadata ready to be swept into VCS.")
def api_git_sweep_status(ctx):
    """Scans workspaces for untracked files or metadata ready to be swept into VCS."""
    job_id = ctx.jobs.submit("sweep_status_task", coalesce=True, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("sweep_push_task")
def _background_sweep_push(ctx, selections: Dict[str, List[str]], message: str):
    ctx.sync_vfs_barrier()
    output_log = ""
    has_errors = False

    for repo, files in selections.items():
        if not files: continue
        ctx.jobs.update_progress(f"Pushing {repo}...")

        repo_path = get_repo_path(repo, ctx.workspace_id)
        if not Path(repo_path).exists(): continue
        try:
            # Guarantee topology is perfectly mapped and flushed to disk before staging
            map_repositories(ctx.workspace_id, target_repos=[repo])
            ctx.sync_vfs_barrier()
            execute_git(repo_path, ['add', '-A', '--'] + files)

            # Ensure we only commit if there are actually staged files to prevent empty-commit crashes
            staged_res = execute_git(repo_path, ['diff', '--cached', '--name-only'], check=False)
            if staged_res.stdout.strip():
                execute_git(repo_path, ['commit', '-m', message])
            try:
                push_current_branch(git_runner(repo_path), repo)
            except RuntimeError as e:  # a gone upstream, a detached HEAD or no remote: report it, push the rest
                output_log += f"⚠️ {e}\n"
                has_errors = True
                continue
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:  # refresh or push: log it, push the rest
                err_str = explain_git_failure(e)
                if "non-fast-forward" in err_str or "fetch first" in err_str or "Updates were rejected" in err_str:
                    output_log += f"⚠️ {repo}: Push rejected (remote changes pending). Please pull first.\n"
                else:
                    output_log += f"❌ {repo} Error: {err_str}\n"
                has_errors = True
                continue
            output_log += f"✅ {repo}: Pushed {len(files)} files.\n"
        except subprocess.CalledProcessError as e:
            output_log += f"❌ {repo} Error: {explain_git_failure(e)}\n"
            has_errors = True

    if has_errors:
        return {"message": output_log.strip() + "\n\n⚠️ Some repositories failed to push. Please check their individual Git Control tabs.", "artifact": {"git_state_mutated": True}}

    return {"message": output_log.strip(), "artifact": {"git_state_mutated": True}}
class GitSweepPushPayload(TypedDict):
    selections: dict
    message: str
@git_bp.route('sweep/push', methods=['POST'], risk="exec", request_schema=GitSweepPushPayload, docstring="Commits and pushes selected untracked/swept files to their respective repositories.")
def api_git_sweep_push(ctx):
    """Commits and pushes selected untracked/swept files to their respective repositories."""
    data = ctx.payload or {}
    job_id = ctx.jobs.submit(
        "sweep_push_task", 
        selections=data.get('selections', {}), 
        message=data.get('message', 'chore: workspace sweep'),
        job_category="ui_blocking"
    )
    return {"status": "accepted", "job_id": job_id}, 202
class GitCompileDiffsPayload(TypedDict, total=False):
    force_full: bool
    target_repos: Optional[List[str]]


@git_bp.route('compile_diffs', methods=['POST'], request_schema=GitCompileDiffsPayload, docstring="[sync] Evaluates and compiles fresh ctx://diffs/*_diffs.txt artifacts across dirty or targeted repositories.")
def api_git_compile_diffs(ctx):
    """Evaluates and compiles fresh ctx://diffs/*_diffs.txt artifacts across dirty or targeted repositories."""
    data = ctx.payload or {}
    force_full = bool(data.get("force_full", False))
    target_repos = data.get("target_repos")
    diff_manifest, manifest_deltas, truly_modified_diffs = generate_diff_context(
        ctx.workspace_id,
        target_repos=target_repos,
    )
    return {
        "status": "success",
        "diffs": diff_manifest,
        "files": list(manifest_deltas.keys()),
        "modified_diffs": list(truly_modified_diffs),
    }
@git_bp.route('list_dirty_diff_buckets', methods=['GET'], docstring="[sync] Lists all active ctx://diffs/*_diffs.txt artifacts and their corresponding repositories.")
def api_git_list_dirty_diff_buckets(ctx):
    """Lists all active ctx://diffs/*_diffs.txt artifacts and their corresponding repositories."""
    manifest_ctx = ctx.manifest.get("ctx", {}) or {}
    buckets = []
    for uri_key, entry in sorted(manifest_ctx.items()):
        if not uri_key.startswith("ctx://diffs/"):
            continue
        meta = (entry.get("meta") if isinstance(entry, dict) else {}) or {}
        content = ctx.read_compiled_context(uri_key, manifest=manifest_ctx) or ""
        if content.strip():
            buckets.append({
                "diff_file": uri_key,
                "repo": meta.get("repo") or "",
                "bucket_id": meta.get("bucket_id") or "main",
                "title": meta.get("title") or InSetuURI(uri_key).basename,
                "content": content,
            })
    return {
        "buckets": buckets,
        "diff_files": [b["diff_file"] for b in buckets],
        "repos": sorted({b["repo"] for b in buckets if b.get("repo")}),
    }


class GitRepoPayload(TypedDict):
    repo: str

@git_bp.route('changelogs', methods=['GET'], request_schema=GitRepoPayload, docstring="Queries the tracking index to populate recent commit/changelog suggestions.")
def api_git_changelogs(ctx):
    """Queries the rapid SQLite tracking index to populate recent commit suggestions."""
    if not (repo := configured_repo(ctx, ctx.payload.get('repo'))): return {"error": "A configured repo is required"}, 400
    changelogs = []
    # Abstracted horizontal cross-talk using the Event Bus
    try:
        changelogs = ctx.emit_merge_list('request_changelog_suggestions', repo=repo)
    except Exception as e:
        print(f"Warning: Failed to fetch release log suggestions via Event Bus: {e}")

    return {"repo": repo, "changelogs": changelogs}
@git_bp.worker("push_task")
def _background_git_push(
    ctx,
    repo: Optional[str] = None,
    message: str = "",
    diff_file: Optional[str] = None,
    targets: Optional[List[Dict[str, Any]]] = None,
):
    ctx.sync_vfs_barrier()
    cfg = ctx.config

    # Normalize single vs bulk targets into a mapping of repo -> set(target_diff_basenames)
    repo_diff_map = {}
    if targets and isinstance(targets, list):
        for t in targets:
            if not isinstance(t, dict):
                continue
            r = t.get("repo")
            df = t.get("diff_file")
            if not r:
                continue
            repo_diff_map.setdefault(r, set())
            if df:
                repo_diff_map[r].add(InSetuURI(df).basename)
    elif repo:
        repo_diff_map[repo] = {InSetuURI(diff_file).basename} if diff_file else set()
    if not repo_diff_map:
        raise ValueError("No target repository specified for push.")

    map_repositories(ctx.workspace_id, target_repos=list(repo_diff_map.keys()))
    ctx.sync_vfs_barrier()
    outputs = []
    for curr_repo, target_diff_names in repo_diff_map.items():
        ctx.jobs.update_progress(f"Preparing to push {curr_repo}...")
        repo_path = get_repo_path(curr_repo, ctx.workspace_id)
        if not Path(repo_path).exists():
            raise ValueError(f"Repo not found: {curr_repo}")

        files_to_stage = set()
        repo_cfg = next((c for c in cfg.get("target_repos", []) if c.get("repo_dir") == curr_repo), None)
        sub_buckets = repo_cfg.get("sub_buckets", []) if repo_cfg else []
        safe_r_dir = get_safe_repo_id(curr_repo)

        status_res = execute_git(repo_path, ['status', '--porcelain', '-uall'], check=False)
        git_root_res = execute_git(str(repo_path), ['rev-parse', '--show-toplevel'], check=False)
        git_root = Path(git_root_res.stdout.strip()).resolve() if git_root_res.returncode == 0 else Path(repo_path).resolve()
        resolved_repo_path = Path(repo_path).resolve()

        for line in status_res.stdout.splitlines():
            if len(line) >= 3:
                filepath = line[3:].strip().strip('"')
                if '->' in filepath:
                    filepath = filepath.split('->')[-1].strip().strip('"')
                if filepath.endswith('_diffs.txt'):
                    continue

                abs_filepath = git_root / filepath
                try:
                    rel_to_repo = abs_filepath.relative_to(resolved_repo_path).as_posix()
                except ValueError:
                    rel_to_repo = filepath
                if target_diff_names:
                    if sub_buckets:
                        b, module = resolve_file_bucket(rel_to_repo, sub_buckets, repo_dir=curr_repo)
                        if b and module:
                            b_id = f"ctx://diffs/{safe_r_dir}_{module}_diffs.txt"
                        elif b:
                            b_id = f"ctx://diffs/{safe_r_dir}_{b.get('id', 'bucket')}_diffs.txt"
                        else:
                            b_id = f"ctx://diffs/{safe_r_dir}_diffs.txt"
                    else:
                        b_id = f"ctx://diffs/{safe_r_dir}_diffs.txt"

                    if InSetuURI(b_id).basename in target_diff_names or (module and f"{module}_diffs.txt" in target_diff_names):
                        files_to_stage.add(rel_to_repo)
                else:
                    files_to_stage.add(rel_to_repo)

        if not files_to_stage:
            continue

        remote_check = execute_git(repo_path, ['remote'], check=False)
        if not remote_check.stdout.strip():
            raise ValueError(f"No remote configured for '{curr_repo}'. Please add a remote (e.g., 'git remote add origin <url>') via the terminal first.")

        try:
            ctx.jobs.update_progress(f"Committing and pushing {curr_repo} ({len(files_to_stage)} file(s))...")
            execute_git(repo_path, ['add', '-A', '--'] + list(files_to_stage))

            committed = False
            staged_res = execute_git(repo_path, ['diff', '--cached', '--name-only'], check=False)
            if staged_res.stdout.strip():
                execute_git(repo_path, ['commit', '-m', message])
                committed = True
            try:
                push_res = push_current_branch(git_runner(repo_path), curr_repo)
                out = push_res.stdout + ("\n" + push_res.stderr if push_res.stderr else "")
            except RuntimeError as e:  # a gone upstream, a detached HEAD or a branch tracking a local one
                prefix = f"Local commit succeeded in '{curr_repo}', but the push was refused.\n\n" if committed else ""
                raise RuntimeError(f"{prefix}{e}")
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:  # the refresh or the push failed
                err_str = explain_git_failure(e)
                committed_note = f"Local commit succeeded in '{curr_repo}', but " if committed else ""
                if "non-fast-forward" in err_str or "fetch first" in err_str or "Updates were rejected" in err_str:
                    raise RuntimeError(f"{committed_note}the push was rejected in '{curr_repo}': the remote branch has changes you don't have locally. Please pull first.")
                raise RuntimeError(f"{committed_note}pushing to remote failed.\n\nError: {err_str}" if committed else err_str)
            outputs.append(f"[{curr_repo}] {out.strip()}")
        except subprocess.CalledProcessError as e:  # staging or committing failed; the push reports its own
            raise RuntimeError(explain_git_failure(e))

    if not outputs:
        raise ValueError("No files found to commit across selected diff buckets. Working tree is clean.")

    return {"message": "\n\n".join(outputs), "artifact": {"git_state_mutated": True}}


class GitPushPayload(TypedDict, total=False):
    repo: str
    message: str
    diff_file: Optional[str]
    targets: Optional[list]
@git_bp.route('push', methods=['POST'], risk="exec", request_schema=GitPushPayload, docstring="Commits and pushes staged changes for one or more diff buckets/repositories. Requires commit 'message' and either 'repo' or 'targets'.")
def api_git_push(ctx):
    """Commits and pushes staged changes to the remote repository. Supports single or bulk diff targets."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    targets = data['targets'] if 'targets' in data else None
    message = data.get('message')
    if (not repo and not targets) or not message:
        return {"error": "A configured repo (or targets) and a message are required"}, 400

    job_id = ctx.jobs.submit(
        "push_task", 
        repo=repo, 
        message=message, 
        diff_file=data.get('diff_file'),
        targets=targets,
        job_category="ui_blocking"
    )
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.on('request_available_diffs')
def provide_available_diffs(ctx, workspace_id=None, **kwargs):
    """Soft-dependency provider: Supplies expected diffs to the Gather/Flow UI dropdowns."""
    # 1. Derive the baseline topology directly from the SSOT using exclusion flags array
    base_contexts = get_available_contexts(workspace_id, exclusion_flags=["exclude_from_diffs", "exclude_from_context"], include_types=["gather"])
    expected_diffs = set()
    # 2. Map SOTU contexts to diff payloads seamlessly
    for context_path in base_contexts:
        filename = InSetuURI(context_path).basename
        expected_diffs.add(f"ctx://diffs/{filename.replace('_context.txt', '_diffs.txt')}")
    # 3. Include ad-hoc diffs currently tracked in the manifest
    manifest = ctx.manifest.get("ctx", {})
    for key in manifest.keys():
        if InSetuURI(key).is_diff:
            expected_diffs.add(key)

    return list(expected_diffs)
def repo_git_status(repo_path) -> Dict[str, Any]:
    """One repository's working-tree status and branch identity, read from local state only (no network)."""
    return read_repo_status(git_runner(repo_path))
@git_bp.route('status', methods=['GET'], docstring="Retrieves the Git working tree status, active branches, and conflict state for all tracked repositories.")
def api_git_status(ctx):
    """Retrieves the Git working tree status, active branches, and conflict state for all tracked repositories."""
    repos_status = {}
    for c in ctx.config.get("target_repos", []):
        repo_dir = c.get("repo_dir")
        if not repo_dir: continue

        repo_path = Path(get_repo_path(repo_dir, ctx.workspace_id))
        if not repo_path.exists(): continue
        repos_status[repo_dir] = repo_git_status(repo_path)
    return {"status": "success", "repos": repos_status}
@git_bp.worker("resolve_state_task")
def _background_resolve_state(ctx, repo: str, action: str):
    ctx.jobs.update_progress(f"Executing {action} for {repo}...")
    repo_path = get_repo_path(repo, ctx.workspace_id)
    operation = pending_operation(git_runner(repo_path))  # the real git dir, so worktrees and submodules count
    is_rebase, is_merge = operation == "rebase", operation == "merge"

    try:
        if action == "abort":
            if is_rebase:
                execute_git(repo_path, ['rebase', '--abort'])
            elif is_merge:
                execute_git(repo_path, ['merge', '--abort'])
            else:
                raise RuntimeError("No active rebase or merge detected to abort.")
            return {"message": "Operation aborted successfully.", "artifact": {"git_state_mutated": True}}

        elif action == "continue":
            if is_rebase:
                env = get_headless_git_env()
                # GIT_EDITOR=true bypasses the interactive text editor prompt during a headless rebase
                env['GIT_EDITOR'] = 'true'
                ctx.exec.run(['git', '-c', 'core.fsmonitor=false', '-c', 'safe.bareRepository=explicit', '--no-optional-locks', 'rebase', '--continue'], cwd=repo_path, check=True, env=env)
            elif is_merge:
                execute_git(repo_path, ['commit', '--no-edit'])
            else:
                raise RuntimeError("No active rebase or merge detected to continue.")
            return {"message": "Operation continued successfully.", "artifact": {"git_state_mutated": True}}
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"Git Error: {explain_git_failure(e)}")

class GitResolveStatePayload(TypedDict):
    repo: str
    action: str
@git_bp.route('resolve_state', methods=['POST'], request_schema=GitResolveStatePayload, risk="exec", docstring="Continues or aborts an active rebase/merge state. Rewrites the work tree, so a person's only (write rules §4).")
def api_git_resolve_state(ctx):
    """Continues or aborts an active rebase/merge state."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    action = data.get('action')
    if not repo or action not in ('continue', 'abort'): return {"error": "A configured repo and an action (continue or abort) are required"}, 400

    job_id = ctx.jobs.submit("resolve_state_task", repo=repo, action=action, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("init_task")
def _background_git_init(ctx, repo: str, branch: str = "main"):
    ctx.jobs.update_progress(f"Initializing Git repository for {repo}...")
    repo_path = get_repo_path(repo, ctx.workspace_id)
    try:
        execute_git(repo_path, ['init', '-b', branch])
        return {"message": f"Initialized Git repository on branch '{branch}'.", "artifact": {"git_state_mutated": True}}
    except subprocess.CalledProcessError as e:
        raise RuntimeError(explain_git_failure(e))
class GitInitPayload(TypedDict, total=False):
    repo: str
    branch: Optional[str]
@git_bp.route('init', methods=['POST'], risk="exec", request_schema=GitInitPayload, docstring="Initializes a new Git repository locally on a specified branch.")
def api_git_init(ctx):
    """Initializes a new Git repository locally on a specified branch."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    branch = data.get('branch', 'main')
    if not repo: return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("init_task", repo=repo, branch=branch, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("fetch_preview_task")
def _background_git_fetch_preview(ctx, repo: str):
    ctx.jobs.update_progress(f"Fetching remote for {repo}...")
    repo_path = get_repo_path(repo, ctx.workspace_id)
    try:
        return preview_incoming(git_runner(repo_path), repo)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        err_str = explain_git_failure(e)
        if "non-fast-forward" in err_str or "fetch first" in err_str or "Updates were rejected" in err_str:
            raise RuntimeError("Push rejected (non-fast-forward): The remote branch contains work you do not have locally. Please pull and merge.")
        raise RuntimeError(err_str)
@git_bp.route('fetch_preview', methods=['POST'], request_schema=GitRepoPayload, docstring="Fetches the remote repository and previews incoming commits and changes without pulling.")
def api_git_fetch_preview(ctx):
    """Fetches the remote repository and previews incoming commits and changes without pulling."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    if not repo: return {"error": "A configured repo is required"}, 400
    job_id = ctx.jobs.submit("fetch_preview_task", repo=repo, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("pull_task")
def _background_git_pull(ctx, repo: str, strategy: Optional[str] = None):
    ctx.jobs.update_progress(f"Pulling {repo}...")
    repo_path = get_repo_path(repo, ctx.workspace_id)

    # Query the repository-scoped setting from the strict 3-tier cascade
    configured_strategy = ctx.settings.get("pull_strategy", "rebase", repo=repo)

    if configured_strategy == "runtime":
        # If set to runtime, allow the interactive UI choice parameter to take precedence
        if not strategy or strategy == "runtime":
            strategy = "rebase" # Fall back to safe baseline if modal selection was skipped
    else:
        strategy = configured_strategy
    # Absolute Guardrail: Ensure a valid reconciliation flag is always present,
    # catching any nulls or empty strings leaking from the settings JSON.
    if strategy not in ["rebase", "merge", "ff_only"]:
        strategy = "rebase"

    args = ['pull', '--autostash']
    if strategy == "rebase": args.append('--rebase')
    elif strategy == "merge": args.append('--no-rebase')
    elif strategy == "ff_only": args.append('--ff-only')
    try:
        # The refresh in pull_target reaches the network too, so its failures are explained like the pull's.
        # Explicitly target the remote and branch to prevent ambiguous configuration failures
        args.extend(pull_target(git_runner(repo_path), repo))
        # Enforce a strict 30-second circuit breaker to prevent zombie network deadlocks
        res = execute_git(repo_path, args, timeout=30)
        # Combine stdout and stderr to capture fetch logs and rebase outputs
        output = res.stdout.strip() + "\n" + res.stderr.strip()
        return {"message": output.strip(), "artifact": {"git_state_mutated": True}}
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(explain_git_failure(e))
class GitPullPayload(TypedDict, total=False):
    repo: str
    strategy: Optional[str]
@git_bp.route('pull', methods=['POST'], risk="exec", request_schema=GitPullPayload, docstring="Pulls incoming changes from the remote repository using the specified strategy (rebase, merge, ff_only).")
def api_git_pull(ctx):
    """Pulls incoming changes from the remote repository using the specified strategy (rebase, merge, ff_only)."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    strategy = data.get('strategy')
    if not repo: return {"error": "A configured repo is required"}, 400
    job_id = ctx.jobs.submit("pull_task", repo=repo, strategy=strategy, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("add_remote_task")
def _background_git_add_remote(ctx, repo: str, remote_url: str, resolution: Optional[str] = None, publish_as: Optional[str] = None):
    ctx.jobs.update_progress(f"Connecting {repo} to its remote...")
    repo_path = get_repo_path(repo, ctx.workspace_id)
    try:
        # One branch name on both sides: the one asked for, else the remote's default, else main for master
        push_res = publish_to_remote(git_runner(repo_path), remote_url, resolution=resolution, requested=publish_as)
        return push_res.stdout + push_res.stderr
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(explain_git_failure(e))
class GitRemoteAddPayload(TypedDict, total=False):
    repo: str
    url: str
    resolution: Optional[str]
    publish_as: Optional[str]
@git_bp.route('remote/add', methods=['POST'], risk="exec", request_schema=GitRemoteAddPayload, docstring="Connects a local repository to a remote Git URL and pushes.")
def api_git_remote_add(ctx):
    """Connects a local repository to a remote Git URL and pushes."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    url = data.get('url')
    resolution = data.get('resolution')
    ok, publish_as = _payload_str(data, 'publish_as')
    if not repo or not url: return {"error": "A configured repo and a URL are required"}, 400
    if not ok: return {"error": "publish_as must be a branch name"}, 400
    job_id = ctx.jobs.submit("add_remote_task", repo=repo, remote_url=url, resolution=resolution, publish_as=publish_as, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("checkout_task")
def _background_git_checkout(ctx, repo: str, branch: str, create_new: bool = False):
    ctx.jobs.update_progress(f"Checking out {branch} in {repo}...")
    repo_path = get_repo_path(repo, ctx.workspace_id)
    args = ['checkout', '-b', branch] if create_new else ['checkout', branch]
    try:
        res = execute_git(repo_path, args)
        return {"message": (res.stdout + res.stderr).strip(), "artifact": {"git_state_mutated": True}}
    except subprocess.CalledProcessError as e:
        raise RuntimeError(explain_git_failure(e))
class GitCheckoutPayload(TypedDict, total=False):
    repo: str
    branch: str
    create_new: Optional[bool]
@git_bp.route('checkout', methods=['POST'], risk="exec", request_schema=GitCheckoutPayload, docstring="Checks out an existing branch or creates a new one.")
def api_git_checkout(ctx):
    """Checks out an existing branch or creates a new one."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    branch = data.get('branch')
    create_new = bool(data.get('create_new', False))
    if not repo or not branch: return {"error": "A configured repo and a branch are required"}, 400

    job_id = ctx.jobs.submit("checkout_task", repo=repo, branch=branch, create_new=create_new, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
def configured_repo(ctx, repo) -> Optional[str]:
    """`repo` when it names one of the workspace's configured repositories, else None (#142: no other path is a repo)."""
    return repo if isinstance(repo, str) and repo in get_sister_repos(ctx.workspace_id) else None
def _payload_str(data: Dict[str, Any], key: str):
    """(ok, value): an absent or blank field is (True, None); a non-string one is (False, None)."""
    value = data.get(key)
    if value is None: return True, None
    if not isinstance(value, str): return False, None
    return True, value.strip() or None
@git_bp.worker("track_default_task")
def _background_git_track_default(ctx, repo: str, branch: Optional[str] = None):
    ctx.jobs.update_progress(f"Switching {repo} to the remote's default branch...")
    repo_path = get_repo_path(repo, ctx.workspace_id)
    try:
        identity = track_remote_default(git_runner(repo_path), branch)
        up = identity["upstream"]
        return {"message": f"'{repo}' is now on '{identity['branch']}', tracking {up['remote']}/{up['branch']}.", "artifact": {"git_state_mutated": True}}
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(explain_git_failure(e))
class GitTrackDefaultPayload(TypedDict, total=False):
    repo: str
    branch: Optional[str]
@git_bp.route('branch/track_default', methods=['POST'], risk="exec", request_schema=GitTrackDefaultPayload, docstring="Renames the current branch to the remote's default branch (or a named one) and tracks it, keeping local commits.")
def api_git_track_default(ctx):
    """Renames the current branch to the remote's default branch (or a named one) and tracks it, keeping local commits."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    ok, branch = _payload_str(data, 'branch')
    if not repo: return {"error": "A configured repo is required"}, 400
    if not ok: return {"error": "branch must be a branch name"}, 400
    job_id = ctx.jobs.submit("track_default_task", repo=repo, branch=branch, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("delete_stale_task")
def _background_git_delete_stale(ctx, repo: str, branch: str, confirm_unmerged: Optional[List[str]] = None):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    try:
        return {"message": delete_stale_branch(git_runner(repo_path), branch, confirm_unmerged), "artifact": {"git_state_mutated": True}}
    except UnmergedWork as e:
        return {"message": str(e), "artifact": {"needs_confirmation": True, "branch": e.branch, "unmerged": e.unmerged}}
    except subprocess.CalledProcessError as e:  # e.g. the branch is checked out in another worktree
        raise RuntimeError(f"Could not delete '{branch}': {explain_git_failure(e)}")
class GitDeleteStalePayload(TypedDict, total=False):
    repo: str
    branch: str
    confirm_unmerged: Optional[List[str]]
@git_bp.route('branch/delete_stale', methods=['POST'], risk="exec", request_schema=GitDeleteStalePayload, docstring="Deletes a local branch whose upstream is gone; one with commits of its own needs confirm_unmerged.")
def api_git_delete_stale(ctx):
    """Deletes a local branch whose upstream is gone; one with commits of its own needs confirm_unmerged."""
    data = ctx.payload or {}
    repo, (ok, branch) = configured_repo(ctx, data.get('repo')), _payload_str(data, 'branch')
    confirm = data.get('confirm_unmerged')
    confirm = [] if confirm is None else confirm
    if not repo or not ok or not branch: return {"error": "A configured repo and a branch are required"}, 400
    if not isinstance(confirm, list) or not all(isinstance(c, str) for c in confirm):
        return {"error": "confirm_unmerged must be the list of commits the warning showed"}, 400
    job_id = ctx.jobs.submit("delete_stale_task", repo=repo, branch=branch, confirm_unmerged=confirm, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@git_bp.worker("refresh_remotes_task")
def _background_git_refresh_remotes(ctx, repos: List[str], min_age_seconds: int = 300):
    """Refreshes the named repositories' remote branches that were not fetched within the interval."""
    results = {}
    configured = set(get_sister_repos(ctx.workspace_id))
    for repo in [r for r in dict.fromkeys(repos) if r in configured]:  # configured repositories only, once each
        repo_path = get_repo_path(repo, ctx.workspace_id) if repo else None
        if not repo_path or not Path(repo_path).exists(): continue
        try:
            results[repo] = refresh_if_stale(git_runner(repo_path), min_age_seconds)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            lines = [l for l in explain_git_failure(e).splitlines() if l.strip()]
            results[repo] = "error: " + (lines[-1].strip() if lines else "fetch failed")
    return {"message": "Remote branches refreshed.", "artifact": {"repos": results}}
class GitRefreshRemotesPayload(TypedDict, total=False):
    repos: List[str]
    force: bool
@git_bp.route('remotes/refresh', methods=['POST'], risk="exec", request_schema=GitRefreshRemotesPayload, docstring="Refreshes remote branches (fetch --prune) for the named repositories not fetched in the last few minutes; runs when the Git tab comes on screen.")
def api_git_refresh_remotes(ctx):
    """Refreshes remote branches (fetch --prune) for the named repositories not fetched in the last few minutes; runs when the Git tab comes on screen."""
    named = (ctx.payload or {}).get('repos')
    named = [] if named is None else named
    if not isinstance(named, list) or not all(isinstance(r, str) for r in named):
        return {"error": "repos must be a list of repository names"}, 400
    repos = [r for r in dict.fromkeys(named) if configured_repo(ctx, r)]  # configured repositories only, once each
    force = (ctx.payload or {}).get('force', False)
    if not isinstance(force, bool): return {"error": "force must be true or false"}, 400
    if not repos: return {"status": "success", "message": "No configured repositories named."}
    # force (the tab's Force Refresh) skips the five-minute window
    job_id = ctx.jobs.submit("refresh_remotes_task", repos=repos, min_age_seconds=0 if force else 300, job_category="system_background")
    return {"status": "accepted", "job_id": job_id}, 202
