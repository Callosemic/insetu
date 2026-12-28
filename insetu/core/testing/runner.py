"""Core test runner logic: declared command templates, selection validation, scratch patch execution, and JUnit XML comparison."""
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from insetu.core.agent.schemas import strip_query_context_directives
from insetu.core.agent.schemas.diagnostics import TestDiagnosticSchema, parse_junit_xml, parse_test_tail_output
from insetu.core.agent.schemas.task_manage import extract_task_manage_directives
from insetu.core.bridge.bridge_vfs import process_sync_transaction
from insetu.core.bridge.parser import parse_blocks
import insetu.core.attestations as _attestations
from insetu.core.sdk import (
    create_scratch_dir,
    is_command_approved,
    is_subpath,
    read_file_range,
    register_protected_vfs_targets,
    write_scratch_files,
)
from insetu.core.system.security_io import scrub_outbound_secrets, scrub_part
from insetu.core.utils_core import InSetuURI, get_repo_path, get_sister_repos, get_workspace_physics, parse_frontmatter

SCRATCH_EXCLUDE_NAMES = (
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".insetu",
    ".venv",
    "venv",
)

# A profile across environments (insetu's release check: every gate Python, unit and fitness) runs far longer than a
# scoped run, so a declared timeout may reach an hour (testing profiles, 2026-12-17; it was 600 s).
MAX_RUN_TIMEOUT_SECONDS = 3600
MAX_XML_READ_BYTES = 20 * 1024 * 1024


def read_bounded_via_gate(path: str, workspace_id: str, max_total_bytes: int = MAX_XML_READ_BYTES) -> Tuple[Optional[str], bool]:
    """Reads a file in chunks via read_file_range up to max_total_bytes. Returns (text_or_None, truncated)."""
    parts: List[str] = []
    offset = 0
    while offset < max_total_bytes:
        try:
            chunk, next_off, total = read_file_range(path, workspace_id=workspace_id, offset=offset, max_bytes=65536)
        except (PermissionError, FileNotFoundError):
            return None, False
        if total == 0:
            return "", False
        if total > max_total_bytes:
            return None, True
        parts.append(chunk)
        if next_off <= offset or next_off >= total:
            break
        offset = next_off
    return "".join(parts), False


_LONGER_THAN_A_SECRET, _LONGER_THAN_A_KEY_FILE = 4096, 65536  # bytes


def read_tail_via_gate(path: str, workspace_id: str, scrub: Callable[[str], str], tail_bytes: int = 8000) -> str:
    """
    Reads the whole lines in the trailing tail_bytes of a log file, through read_file_range, and scrubs them. When one
    line fills them, its beginning is left out after that: more of it than a secret is long, since it may open with the
    end of one.
    """
    try:
        _, _, total = read_file_range(path, workspace_id=workspace_id, offset=0, max_bytes=1)
        if total <= 0:
            return ""
        start = max(0, total - tail_bytes)
        if start == 0:
            return scrub(read_file_range(path, workspace_id=workspace_id, offset=0, max_bytes=tail_bytes + 64)[0])
        txt, _, _ = read_file_range(path, workspace_id=workspace_id, offset=start - 1, max_bytes=tail_bytes + 65)
        whole_lines = txt.partition("\n")[2]
        if whole_lines.strip():
            # scrubbed with the text before them, since they may open with the last lines of a secret; a scrub keeps line breaks
            first = max(0, start - 1 - _LONGER_THAN_A_KEY_FILE)
            with_more, _, _ = read_file_range(path, workspace_id=workspace_id, offset=first, max_bytes=total - first + 64)
            return "\n".join(scrub(with_more).split("\n")[-whole_lines.count("\n") - 1:])
        return scrub(txt).encode("utf-8")[_LONGER_THAN_A_SECRET:].decode("utf-8", errors="ignore")
    except (PermissionError, FileNotFoundError):
        return ""


def read_scrubbed_range(path: str, workspace_id: str, offset: int, max_bytes: int, secret_values: List[str]) -> Tuple[str, int, int]:
    """read_file_range's answer, scrubbed as a part of the whole log: the text around it is read too, so a secret that
    a read's first or last byte cuts through is found."""
    around = max([_LONGER_THAN_A_SECRET, *(len(value.encode("utf-8")) for value in secret_values)])
    before, start, first = "", offset, max(0, offset - around)
    if offset > first:  # `start` is where its last whole character ends
        before, start, _ = read_file_range(path, workspace_id=workspace_id, offset=first, max_bytes=offset - first)
    part, next_off, total = read_file_range(path, workspace_id=workspace_id, offset=start, max_bytes=max_bytes)
    after = read_file_range(path, workspace_id=workspace_id, offset=next_off, max_bytes=around)[0] if next_off < total else ""
    return scrub_part(before, part, after, secret_values), next_off, total


def register_attested_test_scripts(workspace_id: Optional[str] = None) -> None:
    """Re-registers approved test command entry scripts as protected VFS targets on boot."""
    for rec in _attestations.list_attestations("command"):
        detail = rec.get("detail") or {}
        if detail.get("kind") != "test":
            continue
        repo_name = str(detail.get("repo") or "").strip()
        subj = str(rec.get("subject") or "")
        wid = subj.split("|", 1)[0] if "|" in subj else (workspace_id or "default")
        repo_root = None
        if repo_name:
            try:
                repo_root = Path(get_repo_path(repo_name, wid)).resolve()
            except Exception:
                repo_root = None
        script = extract_entry_script_from_template(detail.get("command") or "", repo_root=repo_root)
        if script:
            register_protected_vfs_targets(script)


def extract_patch_repos(patch_text: str, sister_repos: List[str]) -> Tuple[bool, List[str], str]:
    """D2: Extracts target repositories from patch FILE headers, refusing ctx://-only or non-sister repos."""
    sister_set = set(sister_repos or [])
    parsed = parse_blocks(patch_text or "")
    if not parsed:
        return False, [], "Patch contains no FILE headers naming a repository."
    found: List[str] = []
    for raw_fp in parsed.keys():
        try:
            u = InSetuURI(raw_fp)
        except Exception:
            return False, [], f"Invalid FILE header URI '{raw_fp}'."
        if u.scheme == "vfs" and u.repo:
            if u.repo not in sister_set:
                return False, [], f"Unknown repository '{u.repo}' in patch FILE header."
            if u.repo not in found:
                found.append(u.repo)
    if not found:
        return False, [], "Patch FILE headers name no repository (only non-vfs URIs)."
    return True, found, ""


def load_repo_test_commands(ctx, repo: str) -> Dict[str, Dict[str, Any]]:
    """Loads shared (.insetu-data/settings/testing.md) and local (.insetu-data/settings.local/testing.md) command declarations."""
    commands: Dict[str, Dict[str, Any]] = {}
    for tier_rel in (".insetu-data/settings/testing.md", ".insetu-data/settings.local/testing.md"):
        raw = ctx.vfs.read(f"vfs://{repo}/{tier_rel}")
        if not raw:
            continue
        meta, _, _ = parse_frontmatter(raw)
        if not isinstance(meta, dict):
            continue
        raw_cmds = meta.get("commands")
        if isinstance(raw_cmds, dict):
            for name, spec in raw_cmds.items():
                if isinstance(spec, dict) and spec.get("template"):
                    raw_timeout = spec.get("timeout", 300)
                    commands[str(name)] = {
                        "template": str(spec["template"]).strip(),
                        "timeout": raw_timeout,
                        "local": tier_rel.startswith(".insetu-data/settings.local/"),
                    }
    return commands


def describe_repo_test_commands(ctx, repo: str) -> List[Dict[str, Any]]:
    """The repository's declared commands (its testing profiles) as the Tests tab's picker shows them: whether each is
    approved, whether it takes a test selection, and whether it comes from the local tier."""
    rows = []
    for name, spec in load_repo_test_commands(ctx, repo).items():
        ok, timeout, _ = validate_command_timeout(spec.get("timeout", 300))
        rows.append({
            "name": name,
            "template": spec["template"],
            "timeout": timeout if ok else None,
            "approved": is_command_approved(ctx.workspace_id, "test", repo, spec["template"]),
            "accepts_selection": "{tests}" in spec["template"],
            "local": spec["local"],
        })
    return rows


def resolve_requested_repos(data: Dict[str, Any], target: str, patch_text: str, sister: List[str]) -> Tuple[List[str], str]:
    """Which repositories a run or request names: 'repos', else 'repo', else a patch's FILE headers, else the first
    sister repository. Returns (repos, error)."""
    repos = list(dict.fromkeys(str(r).strip() for r in (data.get("repos") or []) if str(r).strip()))
    clean_repo = str(data.get("repo") or "").strip()
    if repos or clean_repo:
        return repos or [clean_repo], ""
    if target == "patch":
        ok, found, err = extract_patch_repos(patch_text, sister)
        return (found, "") if ok else ([], err)
    return list(sister[:1]), ""


def validate_command_timeout(raw_timeout: Any) -> Tuple[bool, int, str]:
    """D2: timeout must be a positive integer, capped at MAX_RUN_TIMEOUT_SECONDS (an hour)."""
    if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, int) or raw_timeout <= 0:
        return False, 0, f"Invalid 'timeout' in testing.md: expected a positive integer, got {raw_timeout!r}."
    return True, min(raw_timeout, MAX_RUN_TIMEOUT_SECONDS), ""


def suggest_test_command(ctx, repo: str) -> Dict[str, Any]:
    """Suggests a default command template for an undeclared repo without approving or running it."""
    if ctx.vfs.read(f"vfs://{repo}/tests/run_unit_tests.py"):
        return {"command_name": "unit", "template": "python3 tests/run_unit_tests.py {tests} --junitxml={junit_xml}"}
    if ctx.vfs.read(f"vfs://{repo}/pyproject.toml") or ctx.resolve_path(f"vfs://{repo}/tests", must_exist=True, allow_heal=False):
        return {"command_name": "unit", "template": "pytest {tests} --junitxml={junit_xml}"}
    if ctx.vfs.read(f"vfs://{repo}/package.json"):
        return {"command_name": "unit", "template": "npm test"}
    if ctx.vfs.read(f"vfs://{repo}/Cargo.toml"):
        return {"command_name": "unit", "template": "cargo test"}
    return {"command_name": "unit", "template": "pytest {tests} --junitxml={junit_xml}"}


def _strip_dot_slash(raw: str) -> str:
    norm = raw.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def extract_entry_script_from_template(template: str, repo_root: Optional[Path] = None) -> Optional[str]:
    """Returns the relative entry script path if a template invokes a local script (tokens[0], script arg, or python -m)."""
    try:
        tokens = shlex.split(template or "")
    except ValueError:
        return None
    if not tokens:
        return None
    # Check python -m <module>
    for idx, tok in enumerate(tokens[:-1]):
        if tok == "-m" and idx >= 1:
            mod_rel = tokens[idx + 1].replace(".", "/")
            if repo_root is not None:
                for cand in (f"{mod_rel}.py", f"{mod_rel}/__init__.py"):
                    if (repo_root / cand).is_file():
                        return cand
            return None
    for idx, tok in enumerate(tokens):
        if tok.startswith("-") or "{" in tok or Path(tok).is_absolute() or ".." in tok:
            continue
        clean = _strip_dot_slash(tok)
        if not clean:
            continue
        if clean.endswith((".py", ".sh", ".mjs", ".js")):
            return clean
        if "/" in clean and repo_root is not None and (repo_root / clean).is_file():
            return clean
    return None


def _is_pytest_test_filename(name: str) -> bool:
    return (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py")


def validate_selection(
    ctx,
    repo: str,
    selection: List[str],
    *,
    known_test_ids: Optional[List[str]] = None,
    last_failed_ids: Optional[List[str]] = None,
    patch_touched_files: Optional[List[str]] = None,
    is_python_runner: bool = True,
) -> Tuple[bool, List[str], str]:
    """Validates {tests} selection items against strict confinement, pytest test-file patterns, and known-id rules."""
    repo_root = Path(get_repo_path(repo, ctx.workspace_id)).resolve()
    known_set = set(known_test_ids or [])
    expanded_raw: List[str] = []
    for raw_item in (selection or []):
        item = str(raw_item or "").strip()
        if not item:
            return False, [], "Empty selection item is refused."
        if item == "last_failed":
            expanded_raw.extend(last_failed_ids or [])
        elif item == "patch_touched":
            expanded_raw.extend(patch_touched_files or [])
        else:
            expanded_raw.append(item)

    resolved: List[str] = []
    for item in expanded_raw:
        item = str(item or "").strip()
        if not item:
            return False, [], "Empty selection item is refused."
        if item.startswith("-"):
            return False, [], f"Selection item '{item}' must not start with '-'."
        if "::" in item:
            if not is_python_runner:
                return False, [], "Test IDs ('::') are only supported for Python/pytest runners; pass file paths instead."
            if item not in known_set:
                return False, [], f"Unknown test id '{item}'."
            file_part = item.split("::", 1)[0]
            fp = Path(file_part)
            if fp.is_absolute() or ".." in fp.parts:
                return False, [], f"Selection test id '{item}' must reference a relative path inside the repository."
            real_fp = (repo_root / fp).resolve()
            if not is_subpath(real_fp, repo_root):
                return False, [], f"Selection test id '{item}' escapes the repository."
            if not real_fp.is_file() or not _is_pytest_test_filename(real_fp.name):
                return False, [], f"Selection test id '{item}' does not reference an existing test file."
            resolved.append(item)
            continue
        p = Path(item)
        if p.is_absolute() or ".." in p.parts:
            return False, [], f"Selection path '{item}' must be relative inside the repository."
        cand = repo_root / p
        real_cand = cand.resolve()
        if not is_subpath(real_cand, repo_root):
            return False, [], f"Selection path '{item}' escapes the repository."
        if not real_cand.is_file():
            return False, [], f"Selection file '{item}' does not exist."
        if is_python_runner and not _is_pytest_test_filename(real_cand.name):
            return False, [], f"Selection file '{item}' is not a test file (expected test_*.py or *_test.py)."
        resolved.append(real_cand.relative_to(repo_root).as_posix())
    return True, resolved, ""


def classify_run_result(
    *,
    exit_code: int,
    xml_text: Optional[str],
    output_tail: str = "",
    timed_out: bool = False,
    cancelled: bool = False,
    partial: bool = False,
    repo_root: Optional[Path] = None,
    log_path: str = "",
    xml_path: str = "",
) -> Dict[str, Any]:
    """Classifies a test run outcome into TestDiagnosticSchema (single XML parse)."""
    if cancelled:
        return TestDiagnosticSchema(status="cancelled", partial=partial, degraded=False, log_path=log_path, xml_path=xml_path, exit_code=exit_code).to_dict()
    if timed_out:
        return TestDiagnosticSchema(status="timed_out", partial=partial, degraded=False, log_path=log_path, xml_path=xml_path, exit_code=exit_code).to_dict()

    if xml_text and xml_text.strip():
        ok, diag, _ = parse_junit_xml(xml_text, exit_code=exit_code, repo_root=repo_root)
        if ok and diag is not None:
            diag.partial = partial
            diag.degraded = False
            diag.log_path = log_path
            diag.xml_path = xml_path
            return diag.to_dict()

    tail_diag = parse_test_tail_output(output_tail or "", exit_code=exit_code)
    if exit_code != 0 and (
        "Traceback (most recent call last):" in (output_tail or "")
        or "INTERNALERROR>" in (output_tail or "")
        or exit_code in (126, 127)
    ):
        return TestDiagnosticSchema(
            status="errored",
            partial=partial,
            degraded=True,
            label="no per-test results",
            error_count=1,
            total_count=1,
            raw_tail=output_tail,
            log_path=log_path,
            xml_path=xml_path,
            runner_type="exit_code",
            exit_code=exit_code,
        ).to_dict()

    tail_diag.status = "passed" if exit_code == 0 else "failed"
    tail_diag.partial = partial
    tail_diag.degraded = True
    tail_diag.label = "no per-test results"
    tail_diag.log_path = log_path
    tail_diag.xml_path = xml_path
    return tail_diag.to_dict()


def compare_runs(baseline_result: Dict[str, Any], current_result: Dict[str, Any], *, partial: bool = False) -> Dict[str, Any]:
    """Compares current run against baseline: newly_failing, fixed, still_failing, added, removed."""
    b_pass = set(baseline_result.get("passed_ids") or [])
    b_fail = set(baseline_result.get("failed_ids") or [])
    c_pass = set(current_result.get("passed_ids") or [])
    c_fail = set(current_result.get("failed_ids") or [])
    b_all = b_pass | b_fail
    c_all = c_pass | c_fail
    return {
        "newly_failing": sorted(c_fail - b_fail),
        "fixed": sorted(c_pass & b_fail),
        "still_failing": sorted(c_fail & b_fail),
        "added": sorted(c_all - b_all),
        "removed": [] if partial else sorted(b_all - c_all),
    }


def mark_expected_failures(current_result: Dict[str, Any], expected_failures: List[str]) -> Dict[str, Any]:
    """Marks expected failures as failed_as_expected, passed_unexpectedly, or failed_unexpectedly."""
    expected = set(expected_failures or [])
    c_pass = set(current_result.get("passed_ids") or [])
    c_fail = set(current_result.get("failed_ids") or [])
    msg_by_id = {
        str(f.get("test_id") or ""): str(f.get("message") or "")
        for f in (current_result.get("failures") or [])
        if isinstance(f, dict)
    }
    return {
        "failed_as_expected": sorted(c_fail & expected),
        "passed_unexpectedly": sorted(c_pass & expected),
        "failed_unexpectedly": sorted(c_fail - expected),
        "messages": {tid: msg_by_id.get(tid, "") for tid in sorted(c_fail | (c_pass & expected))},
    }


def _trim_failure_message(message: str, max_lines: int = 12, max_chars: int = 2000) -> str:
    """Keeps a failure message's first lines and marks the trim; the full text stays in the run's log."""
    lines = message.splitlines()
    if len(lines) > max_lines:
        return "\n".join(lines[:max_lines]) + f"\n    [message trimmed: {len(lines) - max_lines} more lines in the log]"
    if len(message) > max_chars:
        return message[:max_chars] + " [message trimmed: full text in the log]"
    return message


def render_run_text(run_record: Dict[str, Any], comparison: Optional[Dict[str, Any]] = None, secret_values: Optional[List[str]] = None) -> str:
    """Renders a copy-ready text summary for a model: every failure, each message scrubbed and trimmed to its first lines."""
    res = run_record.get("result") or {}
    failures = list(res.get("failures") or [])
    lines = [
        f"Test Run {run_record.get('run_id', '')} ({run_record.get('repo', '')}): {run_record.get('status', res.get('status', 'unknown'))}",
        f"Passed: {res.get('passed_count', 0)} | Failed: {res.get('failed_count', 0)} | Errors: {res.get('error_count', 0)}",
    ]
    if comparison:
        lines.append(
            f"Comparison: +{len(comparison.get('newly_failing', []))} newly failing, "
            f"{len(comparison.get('fixed', []))} fixed, {len(comparison.get('still_failing', []))} still failing"
        )
    for item in failures:
        lines.append(f"- {item.get('test_id', 'test')}: {_trim_failure_message(scrub_outbound_secrets(str(item.get('message') or ''), secret_values))}")
    if run_record.get("log_path"):
        lines.append(f"Log: {run_record['log_path']}")
    return "\n".join(lines)


def _build_scratch_gate_resolutions(parsed: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, str]]:
    """Approves only live-tree overwrite/delete confirmations (DESTRUCTIVE_DELETE, OVERWRITE_EXISTING); never syntax."""
    resolutions: Dict[str, Dict[str, str]] = {}
    for raw_fp, blocks in parsed.items():
        for blk in blocks:
            b_type = blk.get("type", "exact")
            cid = blk.get("id")
            if b_type == "delete_file":
                key = cid or raw_fp
                resolutions[key] = {"approved_gate": "DESTRUCTIVE_DELETE"}
            elif b_type == "exact" and not (blk.get("search") or "").strip():
                key = cid or raw_fp
                resolutions[key] = {"approved_gate": "OVERWRITE_EXISTING"}
    return resolutions


def apply_patch_to_scratch(
    ctx,
    patch_text: str,
    repos: List[str],
    scratch_root: str,
) -> Tuple[bool, str, Dict[str, str]]:
    """Evaluates patch via bridge dry-run (no healing, no force=True, no live writes) and materializes into a job-owned scratch copy."""
    _, cleaned_tm = extract_task_manage_directives(patch_text or "")
    cleaned = strip_query_context_directives(cleaned_tm or "").strip()
    parsed = parse_blocks(cleaned)
    for blocks in parsed.values():
        for blk in blocks:
            if blk.get("type") == "rename":
                return False, "RENAME isn't supported in patch runs yet.", {}

    sister_repos = get_sister_repos(ctx.workspace_id)
    _, ws_root = get_workspace_physics(ctx.workspace_id)
    gate_resolutions = _build_scratch_gate_resolutions(parsed)
    with ctx.vfs as vfs:
        tel, buffers, _ = process_sync_transaction(
            vfs,
            ctx.workspace_id,
            {
                "text": cleaned,
                "dry_run": True,
                "repair_mode": "off",
                "auto_heal": False,
                "unattended": False,
                "resolutions": gate_resolutions,
            },
            sister_repos,
            ws_root,
            return_buffers=True,
            ctx=ctx,
            scratch=True,
        )
    auto_skipped = [
        p for p in (tel.get("patches") or [])
        if p.get("status") == "auto_skipped" and "already_applied" not in (p.get("flags") or [])
    ]
    if auto_skipped:
        reasons = "; ".join(str(p.get("error_message") or p.get("resolution_type") or "auto_skipped") for p in auto_skipped)
        return False, f"Patch block was auto_skipped and not applied: {reasons}", {}
    if not tel.get("can_commit"):
        err_msgs = [p.get("error_message") or p.get("status") for p in (tel.get("patches") or []) if p.get("status") != "resolved"]
        return False, "; ".join(str(m) for m in err_msgs) or tel.get("message") or "Patch did not apply cleanly.", {}

    sources = {r: get_repo_path(r, ctx.workspace_id) for r in repos}
    parent_dir = Path(next(iter(sources.values()))).resolve().parent.as_posix() if sources else ws_root
    create_scratch_dir(
        scratch_root,
        sources,
        exclude_names=SCRATCH_EXCLUDE_NAMES,
        ttl_seconds=MAX_RUN_TIMEOUT_SECONDS + 900,  # outlives the longest run it may hold
        owner="testing_scratch",
        workspace_id=ctx.workspace_id,
        link_siblings_of=parent_dir,
    )
    deleted_uris = {
        p.get("resolved_file")
        for p in (tel.get("patches") or [])
        if p.get("resolution_type") in ("delete_file", "move_file", "archive_file") and p.get("resolved_file")
    }
    rel_buffers: Dict[str, Optional[str]] = {}
    for uri_str, content in (buffers or {}).items():
        try:
            u = InSetuURI(uri_str)
        except Exception:
            continue
        if u.scheme == "vfs" and u.repo in sources and u.path and "*" not in u.path and "?" not in u.path:
            rel_key = f"{u.repo}/{u.path.lstrip('/')}"
            rel_buffers[rel_key] = None if (uri_str in deleted_uris and content == "") else content
    write_scratch_files(scratch_root, rel_buffers, workspace_id=ctx.workspace_id)
    return True, "", {r: (Path(scratch_root) / r).as_posix() for r in repos}
