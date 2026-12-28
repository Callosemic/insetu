"""Deterministic, read-only exact text search capability (`gather.text_search`)."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple, TypedDict

from insetu.core.sdk import execution_frame
from insetu.core.gather.blueprint import gather_bp
from insetu.core.system import security_io
from insetu.core.topology.engine_topology import get_topology_files_for_repo, matches_gitignore_patterns
from insetu.core.utils_core import InSetuURI, get_repo_path, get_sister_repos, is_subpath

_SKIP_DIR_NAMES = frozenset({".git", "node_modules", "__pycache__", "venv", ".venv", ".mypy_cache", ".pytest_cache"})
_TEXT_SEARCH_BUDGET_SHARE = 0.05
_DEFAULT_MODEL_CONTEXT_LENGTH = 200000
_MAX_LINE_PREVIEW_CHARS = 240
_MAX_VENDOR_FILE_BYTES = 2 * 1024 * 1024
_MAX_TERMS_PER_CALL = 50


class TextSearchPayload(TypedDict, total=False):
    terms: List[str]
    repos: Optional[List[str]]
    token_budget: Optional[int]
    offset: int
    offsets: Optional[Dict[str, int]]


class TextSearchResponse(TypedDict):
    status: str
    token_budget: int
    repos: List[str]
    results: List[Dict[str, Any]]


def compile_term_regex(term: str) -> re.Pattern:
    """Compiles a search term so `.`, `/`, and `_` separators match interchangeably across code, strings, and YAML."""
    parts = re.split(r"([./_])", term)
    pattern = "".join("[./_]" if p in (".", "/", "_") else re.escape(p) for p in parts if p)
    return re.compile(pattern)


def _is_vendored_rel_path(rel_posix: str) -> bool:
    norm = f"/{rel_posix.replace(chr(92), '/').strip('/').lower()}"
    return "/vendor/" in norm


def _read_gitignore_patterns_via_vfs(ctx, repo_dir: str, rel_gitignore: str, as_upkeep: bool = False) -> List[str]:
    """Reads gitignore patterns through the VFS, returning non-comment pattern lines. With as_upkeep the read runs as
    the host's own upkeep ('system'): .git/info/exclude is under .git, which machines may not read (#145), and only
    its patterns are used, never returned to the caller."""
    try:
        if as_upkeep:
            with execution_frame(workspace_id=ctx.workspace_id, origin="system"):
                raw = ctx.vfs.read(f"vfs://{repo_dir}/{rel_gitignore}")
        else:
            raw = ctx.vfs.read(f"vfs://{repo_dir}/{rel_gitignore}")
    except (PermissionError, ValueError):
        return []
    if not raw:
        return []
    return [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def _walk_vendor_files(ctx, repo_dir: str, repo_root: Path) -> List[str]:
    """
    KNOWN VIOLATION (D4 / I-10): Temporary second tree walk over `vendor/` directories because
    `topology_ledger` currently excludes vendored files rather than classifying them. Retires once
    `engine_topology.py` is split and records vendored files as their own class.
    Applies `.git/info/exclude` and `.gitignore` rules only (never `repo_ignore_patterns` / `exts`)
    and caps vendored file size.
    """
    found: List[str] = []
    if not repo_root.is_dir():
        return found
    resolved_root = repo_root.resolve()
    root_patterns = (
        _read_gitignore_patterns_via_vfs(ctx, repo_dir, ".git/info/exclude", as_upkeep=True)
        + _read_gitignore_patterns_via_vfs(ctx, repo_dir, ".gitignore")
    )

    def _is_gitignored(rel_posix: str, scoped_patterns: List[Tuple[str, List[str]]]) -> bool:
        for base_prefix, pats in scoped_patterns:
            if not pats:
                continue
            if not base_prefix:
                if matches_gitignore_patterns(rel_posix, pats):
                    return True
            elif rel_posix.startswith(base_prefix):
                sub_rel = rel_posix[len(base_prefix):]
                if sub_rel and matches_gitignore_patterns(sub_rel, pats):
                    return True
        return False

    def _visit(cur: Path, inside_vendor: bool, scoped_patterns: List[Tuple[str, List[str]]]) -> None:
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        cur_patterns = scoped_patterns
        if cur != resolved_root and (cur / ".gitignore").is_file():
            rel_dir = cur.relative_to(resolved_root).as_posix()
            nested_pats = _read_gitignore_patterns_via_vfs(ctx, repo_dir, f"{rel_dir}/.gitignore")
            if nested_pats:
                cur_patterns = scoped_patterns + [(f"{rel_dir}/", nested_pats)]
        for entry in entries:
            if entry.name in _SKIP_DIR_NAMES or entry.is_symlink():
                continue
            try:
                resolved = entry.resolve()
            except OSError:
                continue
            if not is_subpath(resolved, resolved_root):
                continue
            rel = resolved.relative_to(resolved_root).as_posix()
            if entry.is_dir():
                if inside_vendor and _is_gitignored(f"{rel}/", cur_patterns):
                    continue
                _visit(entry, inside_vendor or entry.name.lower() == "vendor", cur_patterns)
            elif inside_vendor and entry.is_file():
                if entry.name == ".gitignore" or _is_gitignored(rel, cur_patterns):
                    continue
                try:
                    if entry.stat().st_size > _MAX_VENDOR_FILE_BYTES:
                        continue
                except OSError:
                    continue
                found.append(f"vfs://{repo_dir}/{rel}")

    _visit(resolved_root, False, [("", root_patterns)] if root_patterns else [])
    return found


def _collect_repo_search_files(ctx, workspace_id: str, repos: List[str]) -> List[Tuple[str, bool]]:
    """Returns deduplicated `(uri, is_vendored)` tuples across pinned repositories."""
    items_by_uri: Dict[str, Tuple[str, bool]] = {}
    for repo_dir in repos:
        repo_path_str = get_repo_path(repo_dir, workspace_id)
        repo_root = Path(repo_path_str).resolve() if repo_path_str else None
        for uri in get_topology_files_for_repo(workspace_id, repo_dir):
            rel = InSetuURI(uri).path
            items_by_uri[uri] = (uri, _is_vendored_rel_path(rel))
        if repo_root is not None:
            for v_uri in _walk_vendor_files(ctx, repo_dir, repo_root):
                if v_uri not in items_by_uri:
                    items_by_uri[v_uri] = (v_uri, True)
    return sorted(items_by_uri.values(), key=lambda x: (x[1], x[0]))


def _read_text_lines(ctx, uri: str, is_vendored: bool) -> Optional[List[str]]:
    """Reads file lines strictly through the VFS (no raw disk fallback), enforcing the vendored size cap before reading."""
    if is_vendored:
        phys = ctx.resolve_path(uri, must_exist=True)
        if phys:
            try:
                if Path(phys).stat().st_size > _MAX_VENDOR_FILE_BYTES:
                    return None
            except OSError:
                return None
    txt = ctx.vfs.read(uri)
    if txt is None or "\x00" in txt[:4096]:
        return None
    if is_vendored and len(txt.encode("utf-8")) > _MAX_VENDOR_FILE_BYTES:
        return None
    return txt.splitlines()


def _scrubbed_lines(lines: List[str], secret_values: List[str]) -> Tuple[List[str], List[str]]:
    """(the lines scrubbed, the lines a term may match). The file is scrubbed whole, since a secret can take several lines."""
    text = "\n".join(lines)
    scrubbed = security_io.scrub_outbound_secrets(text, secret_values)
    searched = security_io.blank_markers(scrubbed) if scrubbed != text else scrubbed
    return scrubbed.split("\n"), searched.split("\n")


def _window_match_preview(scrubbed_line: str, searched_line: str, regex: re.Pattern) -> str:
    """Returns a <= 240-char preview of `scrubbed_line`, centered on the match in `searched_line` (as long, its markers blank)."""
    stripped = scrubbed_line.strip()
    if len(stripped) <= _MAX_LINE_PREVIEW_CHARS:
        return stripped
    m = regex.search(searched_line)
    if not m:
        return stripped[:_MAX_LINE_PREVIEW_CHARS]
    indent = len(scrubbed_line) - len(scrubbed_line.lstrip())
    start, end = max(0, m.start() - indent), max(0, m.end() - indent)
    match_len = max(1, end - start)
    if match_len >= _MAX_LINE_PREVIEW_CHARS:
        return stripped[start:start + _MAX_LINE_PREVIEW_CHARS]
    half = (_MAX_LINE_PREVIEW_CHARS - match_len) // 2
    win_start = max(0, start - half)
    win_end = win_start + _MAX_LINE_PREVIEW_CHARS
    if win_end > len(stripped):
        win_end = len(stripped)
        win_start = max(0, win_end - _MAX_LINE_PREVIEW_CHARS)
    return stripped[win_start:win_end]


def _resolve_default_token_budget(ctx) -> int:
    ctx_len = _DEFAULT_MODEL_CONTEXT_LENGTH
    try:
        target = ctx.call("llm.resolve_target", tier="thinking")
        if isinstance(target, dict) and int(target.get("context_length") or 0) > 0:
            ctx_len = int(target["context_length"])
    except Exception:
        ctx_len = _DEFAULT_MODEL_CONTEXT_LENGTH
    return max(1000, int(ctx_len * _TEXT_SEARCH_BUDGET_SHARE))


def _estimate_hit_tokens(hit: Dict[str, Any]) -> int:
    return max(1, (len(hit["path"]) + len(hit["text"]) + 24) // 4)


def execute_text_search(
    ctx,
    terms: List[str],
    *,
    repos: Optional[List[str]] = None,
    token_budget: Optional[int] = None,
    offset: int = 0,
    offsets: Optional[Dict[str, int]] = None,
    exclude_basenames: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Deterministic exact text search across pinned repositories with token-budget trimming and offset paging.

    Trimming stops at one hit per matching term so paging always advances; a call can therefore exceed
    `token_budget` by up to one hit per term (at most 50 hits).
    """
    clean_terms = list(dict.fromkeys(str(t).strip() for t in (terms or []) if str(t or "").strip()))
    all_mounted = list(get_sister_repos(ctx.workspace_id) or [])
    if repos:
        req_set = {str(r).strip() for r in repos if str(r or "").strip() and str(r).strip() != "ALL"}
        target_repos = [r for r in all_mounted if r in req_set] if req_set else all_mounted
    else:
        target_repos = all_mounted

    budget = int(token_budget) if (token_budget is not None and int(token_budget) > 0) else _resolve_default_token_budget(ctx)
    if not clean_terms or not target_repos:
        return {"status": "success", "token_budget": budget, "repos": target_repos, "results": []}

    compiled = [(term, compile_term_regex(term)) for term in clean_terms]
    hits_by_term: Dict[str, List[Dict[str, Any]]] = {term: [] for term in clean_terms}
    secrets_list = security_io.collect_workspace_secrets(ctx)

    for uri, is_vendored in _collect_repo_search_files(ctx, ctx.workspace_id, target_repos):
        if exclude_basenames and InSetuURI(uri).basename in exclude_basenames:
            continue
        lines = _read_text_lines(ctx, uri, is_vendored)
        if not lines:
            continue
        shown: Optional[Tuple[List[str], List[str]]] = None
        for lineno, line_text in enumerate(lines, start=1):
            for term, regex in compiled:
                if regex.search(line_text):
                    if shown is None:
                        shown = _scrubbed_lines(lines, secrets_list)
                    scrubbed_line, searched_line = shown[0][lineno - 1], shown[1][lineno - 1]
                    if not regex.search(searched_line):
                        continue
                    safe_preview = _window_match_preview(scrubbed_line, searched_line, regex)
                    hits_by_term[term].append({
                        "path": uri,
                        "line": lineno,
                        "text": safe_preview,
                        "vendored": bool(is_vendored),
                    })

    offsets_map = offsets if isinstance(offsets, dict) else {}
    paged_per_term: List[Tuple[str, int, int, List[Dict[str, Any]], List[int]]] = []
    for term in clean_terms:
        all_hits = hits_by_term[term]
        all_hits.sort(key=lambda h: (h["vendored"], h["path"], h["line"]))
        term_off = max(0, int(offsets_map.get(term, offset) or 0))
        sliced = all_hits[term_off:]
        toks = [_estimate_hit_tokens(h) for h in sliced]
        paged_per_term.append((term, len(all_hits), term_off, sliced, toks))

    kept_counts = [len(entry[3]) for entry in paged_per_term]
    term_tok_totals = [sum(entry[4]) for entry in paged_per_term]
    total_toks = sum(term_tok_totals)

    while total_toks > budget and any(c > 1 for c in kept_counts):
        trimmable = [i for i in range(len(paged_per_term)) if kept_counts[i] > 1]
        max_idx = max(trimmable, key=lambda i: (term_tok_totals[i], kept_counts[i]))
        dropped_tok = paged_per_term[max_idx][4][kept_counts[max_idx] - 1]
        kept_counts[max_idx] -= 1
        term_tok_totals[max_idx] -= dropped_tok
        total_toks -= dropped_tok

    results: List[Dict[str, Any]] = []
    for idx, (term, total_cnt, term_off, sliced, _) in enumerate(paged_per_term):
        returned = sliced[:kept_counts[idx]]
        rem_cnt = max(0, total_cnt - term_off - len(returned))
        results.append({
            "term": term,
            "total_count": total_cnt,
            "returned_count": len(returned),
            "remaining_count": rem_cnt,
            "offset": term_off,
            "truncated": rem_cnt > 0,
            "hits": returned,
        })
    return {"status": "success", "token_budget": budget, "repos": target_repos, "results": results}


def _parse_strict_int(raw: Any, name: str, *, min_val: int = 0) -> Tuple[Optional[int], Optional[str]]:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None, f"'{name}' must be an integer >= {min_val}."
    if raw < min_val:
        return None, f"'{name}' must be an integer >= {min_val}."
    return raw, None


@gather_bp.route(
    'text_search',
    methods=['POST'],
    request_schema=TextSearchPayload,
    response_schema=TextSearchResponse,
    risk='read',
    docstring="[sync] Deterministic exact text search across pinned repositories with separator normalization, vendored hit marking, token-budget trimming (retaining at least one hit per matching term so paging advances, up to 50 terms), and offset paging.",
)
def api_gather_text_search(ctx):
    d = ctx.payload or {}
    raw_terms = d.get("terms")
    if not isinstance(raw_terms, list) or not all(isinstance(t, str) and t.strip() for t in raw_terms):
        return {"error": "'terms' must be a list of non-empty strings."}, 400
    if len(raw_terms) > _MAX_TERMS_PER_CALL:
        return {"error": f"'terms' exceeds maximum of {_MAX_TERMS_PER_CALL} terms per call."}, 400

    raw_repos = d.get("repos")
    if raw_repos is not None:
        if not isinstance(raw_repos, list) or not raw_repos or not all(isinstance(r, str) and r.strip() for r in raw_repos):
            return {"error": "'repos' must be a non-empty list of repository names."}, 400
        mounted = set(get_sister_repos(ctx.workspace_id) or [])
        unknown = [r.strip() for r in raw_repos if r.strip() != "ALL" and r.strip() not in mounted]
        if unknown:
            return {"error": f"Unknown repository name(s) in 'repos': {', '.join(unknown)}."}, 400

    offset_val = 0
    if d.get("offset") is not None:
        offset_val, err = _parse_strict_int(d["offset"], "offset", min_val=0)
        if err:
            return {"error": err}, 400

    budget_val: Optional[int] = None
    if "token_budget" in d and d["token_budget"] is not None:
        budget_val, err = _parse_strict_int(d["token_budget"], "token_budget", min_val=1)
        if err:
            return {"error": err}, 400

    offsets_val: Optional[Dict[str, int]] = None
    if "offsets" in d and d["offsets"] is not None:
        raw_offs = d["offsets"]
        if not isinstance(raw_offs, dict):
            return {"error": "'offsets' must be an object mapping term -> non-negative integer."}, 400
        offsets_val = {}
        for k, v in raw_offs.items():
            iv, err = _parse_strict_int(v, f"offsets[{k!r}]", min_val=0)
            if err:
                return {"error": err}, 400
            offsets_val[str(k)] = iv  # type: ignore[assignment]

    return execute_text_search(
        ctx,
        terms=raw_terms,
        repos=raw_repos,
        token_budget=budget_val,
        offset=offset_val or 0,
        offsets=offsets_val,
    )
