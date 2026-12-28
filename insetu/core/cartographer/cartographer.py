import os
import ast
import json
import hashlib
import time
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple, TypedDict
from insetu.core.sdk import InSetuExtension, execution_frame, get_current_origin
from insetu.core.utils_core import (
    BoundedCache,
    VFSTransaction,
    get_repo_path,
    load_config,
    build_tree_dict,
    execute_binary,
    InSetuURI,
    parse_frontmatter,
)
from insetu.core.system.security_io import find_in_document
from insetu.core.topology.engine_topology import (
    get_topology_files_for_repo,
    get_valid_workspace_files,
    resolve_repo_code_index_uri,
)
from insetu.core.languages import (
    SUPPORTED_SYMBOL_EXTENSIONS,
    describe_directory,
    describe_source_file,
    extract_file_symbols,
    extract_symbol_source_slice,
    first_sentence as _first_sentence,
)
from .cartographer_enrich import (
    ENRICH_BATCH_SIZE,
    ENRICH_KEEP,
    ENRICH_SYSTEM_PROMPT,
    build_enrich_symbol_context as _build_enrich_symbol_context,
    execute_cartographer_enrich,
    parse_enrich_reply_map as _enrich_reply_map,
)
from .index_claim import index_rules_fingerprint, may_write_index, warn_index_owned_elsewhere
from insetu.core.upkeep_stale import clear as clear_stale, stale_entries, upkeep_write
from .cartographer_markers import (
    LEGACY_PLACEHOLDERS,
    MARKER_SETTINGS_SCHEMA,
    clearing_settings,
    is_synthetic_tautology,
    marker_status,
    daily_clearing_due,
    reconcile_symbol,
    rows_for_moved_symbols,
    run_clearing,
    set_last_clearing_run,
    split_legacy_stale_tag,
)

CARTOGRAPHER_SETTINGS_SCHEMA = [
    {
        "id": "include_symbols_in_index",
        "label": "Include Public AST Symbols in CODE_INDEX.md",
        "type": "boolean",
        "scope": "workspace",
        "default": True,
        "description": "Extracts top-level classes and public functions into CODE_INDEX.md with a 3-tier docstring waterfall."
    },
    {
        "id": "enrich_undocumented_symbols",
        "label": "LLM Symbol Enrichment (Stage 4)",
        "button_label": "Describe Missing and Review Stale Symbols via Fast LLM",
        "type": "action",
        "scope": "workspace",
        "intent": "highlight",
        "endpoint": "cartographer/enrich",
        "description": "Runs the deterministic pass, then batches up to 25 symbols per fast-tier LLM call: writes a one-sentence description for each undescribed symbol, and reviews each stale description against the changed code, keeping it (and clearing its stale mark) when it is still accurate or revising only what the code made wrong."
    },
    *MARKER_SETTINGS_SCHEMA,
]
CARTOGRAPHER_SCHEMA = {
    "symbol_ledger": {
        "symbol_key": "TEXT PRIMARY KEY",
        "repo": "TEXT",
        "filepath": "TEXT",
        "symbol_name": "TEXT",
        "signature": "TEXT",
        "body_hash": "TEXT",
        "verified_hash": "TEXT",
        "comment": "TEXT",
        "status": "TEXT",
        "verified_doc": "TEXT",
        "llm_tried_hash": "TEXT",
        "updated_at": "REAL"
    },
    "cartographer_state": {
        "key": "TEXT PRIMARY KEY",
        "value": "TEXT"
    },
    "file_descriptions": {
        "file_uri": "TEXT PRIMARY KEY",
        "description": "TEXT",
        "source": "TEXT",
        "updated_at": "REAL"
    }
}

cartographer_bp = InSetuExtension(
    'cartographer',
    __name__,
    title="Cartographer",
    description="AST symbol index mapping and on-demand source span extraction.",
    core=True,
    schema=CARTOGRAPHER_SCHEMA,
    settings_schema=CARTOGRAPHER_SETTINGS_SCHEMA,
)
__depends__ = ['topology']
SCRIPT_DIR = Path(__file__).resolve().parent.as_posix()
_CARTOGRAPHER_SIG_CACHE = BoundedCache("cartographer_sig", max_entries=128, copy_mode="none")
_CARTOGRAPHER_SYMBOL_CACHE = BoundedCache("cartographer_symbols", max_entries=2048)

# file_descriptions sources. CODE_INDEX.md is the source of truth; these rows are its working memory.
DESCRIPTION_SOURCE_GENESIS = "genesis_comment"   # first sentence of the patch COMMENT that created the file
DESCRIPTION_SOURCE_INDEX = "code_index"          # mirror of the index text for a path that is currently in the topology
DESCRIPTION_SOURCE_ORPHAN = "code_index_orphan"  # index text kept for a path that left the topology
# How long the text of a path that left the topology is kept, so it comes back if the path does.
ORPHANED_DESCRIPTION_TTL_SECONDS = 90 * 24 * 3600
# map_repositories never saves a render built from an index that changed while it ran; it maps again, this many times.
INDEX_CHANGED_DURING_MAP = "index_changed_during_map"
MAX_INDEX_RACE_RETRIES = 3




@cartographer_bp.on('bridge_files_created')
def _record_genesis_descriptions(ctx, descriptions: Optional[Dict[str, str]] = None, moved: Optional[Dict[str, str]] = None, workspace_id=None, **kwargs):
    """Stores each new file's pending CODE_INDEX.md description: the first sentence of its genesis patch COMMENT, or for a
    file in `moved` (its new URI -> its old one) the description it had at its old path."""
    rows = []
    now_ts = time.time()
    for raw_uri, raw_comment in (descriptions or {}).items():
        summary = _first_sentence(str(raw_comment or ""))
        if raw_uri and summary:
            rows.append((str(InSetuURI(raw_uri)), summary, DESCRIPTION_SOURCE_GENESIS, now_ts))
    for new_uri, old_uri in (moved or {}).items():
        had = ctx.db.execute("SELECT description FROM file_descriptions WHERE file_uri = ?", (str(InSetuURI(old_uri)),)).fetchone()
        if had and had["description"]:
            rows.append((str(InSetuURI(new_uri)), had["description"], DESCRIPTION_SOURCE_GENESIS, now_ts))
    if not rows:
        return
    ctx.db.executemany(
        "INSERT OR REPLACE INTO file_descriptions (file_uri, description, source, updated_at) VALUES (?, ?, ?, ?)",
        rows,
    )
    ctx.db.commit()


@cartographer_bp.on('ensure_cartography_fresh')
def _handle_ensure_cartography_fresh(target_repos=None, workspace_id=None, **kwargs):
    map_repositories(workspace_id, silent=True, target_repos=target_repos)


@cartographer_bp.on('register_compilation_steps')
def _register_cartographer_compilation_step(workspace_id=None, **kwargs):
    return [{
        "id": "cartographer_map",
        "anchor": "body",
        "order": 15,
        "depends_on": ["topology_scan"],
        "ext_name": "cartographer",
        "worker_name": "map_task"
    }]
@cartographer_bp.worker("map_task")
def _background_map(
    ctx,
    target_repos: Optional[List[str]] = None,
    ledger_events: Optional[List[Dict[str, Any]]] = None,
):
    ctx.jobs.update_progress("Mapping repository topology...")
    pending = map_repositories(ctx.workspace_id, target_repos=target_repos)  # held by a read-only set: never "complete"
    when, how = clearing_settings(ctx)
    if when == "on_change" or (when == "daily" and daily_clearing_due(ctx)):
        scope = target_repos if when == "on_change" else None  # once a day means every repository
        try:
            if how == "llm":  # model calls run as their own job, never inside the map
                ctx.jobs.submit("clear_markers_task", coalesce="args", job_category="system_background",
                                target_repos=scope, automatic=True, stamp_daily=when == "daily")
            else:
                clear_index_markers(ctx, how="deterministic", target_repos=scope, automatic=True)
                if when == "daily":
                    set_last_clearing_run(ctx, time.time())
        except Exception as exc:
            print(f"⚠️ [Cartographer] Clearing index marks after the map failed; the map stands: {exc}")
    return {
        "message": f"Stale, rebuild pending: {', '.join(pending)}." if pending else "Cartography complete.",
        **({"pending_rebuild": pending} if pending else {}),
        "next_kwargs": {"ledger_events": ledger_events or []}
    }
def extract_existing_comments(index_path, repo_path=None, vfs_content=None):
    """Pass 1: Extracts path-scoped and basename comments from VFS content, falling back to Git history only if empty."""
    def parse_text_for_comments(text):
        cmap = {}
        basename_comment = {}
        basename_count = {}
        path_stack = []
        for line in text.splitlines():
            if any(c in line for c in ("├──", "└──", "│")):
                # A line with no '#' has no description, but its name still nests the lines under it.
                parts = line.split("#", 1)
                left_part = parts[0]
                clean_name = left_part.lstrip(' │├└─\t').rstrip(' \t')
                has_hash = len(parts) > 1
                comment = parts[1].strip() if has_hash else ""
                if not clean_name:
                    continue
                prefix_len = len(left_part) - len(left_part.lstrip(' │├└─\t'))
                depth = max(0, (prefix_len // 4) - 1)
                path_stack = path_stack[:depth]
                bare_name = clean_name.rstrip('/')
                path_stack.append(bare_name)
                rel_path = "/".join(path_stack)
                # Placeholders, reST underline artifacts and synthetic tautologies are not descriptions (no lock-in).
                # Every entry counts toward its name's uniqueness, described or not.
                basename_count[bare_name] = basename_count.get(bare_name, 0) + 1
                if has_hash and comment not in (*LEGACY_PLACEHOLDERS, "[managed file]") and not is_synthetic_tautology(comment):
                    cmap[rel_path] = comment
                    cmap[f"{rel_path}/"] = comment
                    basename_comment.setdefault(bare_name, comment)
        # A bare name (a file or symbol without its path) is a fallback for an entry that moved. It is only kept when
        # the name appears once in the index: 'def main(argv)', '__init__.py' or 'class Test(unittest.TestCase)' name
        # many entries, and borrowing one entry's text for another wrote wrong descriptions into the index.
        for bare_name, b_comment in basename_comment.items():
            if basename_count.get(bare_name) == 1:
                for b_key in (bare_name, f"{bare_name}/"):
                    cmap.setdefault(b_key, b_comment)
        return cmap

    raw_index = vfs_content
    if raw_index is None and os.path.exists(index_path):
        with VFSTransaction() as vfs:
            raw_index = vfs.read(str(index_path), is_absolute_artifact=True)
    live_comments = parse_text_for_comments(raw_index) if raw_index else {}
    git_comments = {}
    if repo_path and (not live_comments or _has_undescribed_entry(raw_index)):
        try:
            rel_index = Path(index_path).resolve().relative_to(Path(repo_path).resolve()).as_posix()
            res = execute_binary(['git', '-c', 'core.fsmonitor=false', '-c', 'safe.bareRepository=explicit', 'show', f'HEAD:{rel_index}'], capture_output=True, text=True, cwd=repo_path)
            if res.returncode == 0:
                git_comments = parse_text_for_comments(res.stdout)
        except Exception:
            pass

    # HEAD may still hold an index from before 12-17: its tags are history, not state (the live index migrates once).
    git_comments = {k: split_legacy_stale_tag(v)[0] for k, v in git_comments.items()}
    merged = git_comments.copy()
    merged.update(live_comments)
    return merged


def _has_undescribed_entry(index_text) -> bool:
    """Whether a tree line has no description (no '#', or a placeholder from an index written before 12-17)."""
    return any(
        any(c in line for c in ("├──", "└──")) and ("#" not in line or any(p in line for p in LEGACY_PLACEHOLDERS))
        for line in (index_text or "").splitlines()
    )


def _is_path_managed(current_path: str, managed_dirs: List[str]) -> bool:
    if not current_path or not managed_dirs:
        return False
    norm_cur = current_path.strip("/")
    cur_parts = set(norm_cur.split("/"))
    for d in managed_dirs:
        clean_d = str(d or "").strip("/")
        if not clean_d:
            continue
        if "/" in clean_d:
            if norm_cur == clean_d or norm_cur.startswith(f"{clean_d}/") or f"/{clean_d}/" in f"/{norm_cur}/":
                return True
        elif clean_d in cur_parts:
            return True
    return False
def render_ascii_tree(node, comment_map, managed_dirs, prefix="", current_path="", symbol_map=None):
    """Pass 2: Builds the new tree and injects the 3-tier waterfall comments and shallow AST symbol children."""
    lines = []
    entries = sorted(list(node.keys()))
    symbol_map = symbol_map or {}

    # Declarative management: Check if current path falls under managed folders
    is_managed = _is_path_managed(current_path, managed_dirs)

    for i, key in enumerate(entries):
        is_last = (i == len(entries) - 1)
        connector = "└── " if is_last else "├── "
        # Determine if it's a directory (has children) to match folder keys
        is_dir = isinstance(node[key], dict) and len(node[key]) > 0
        next_path = f"{current_path}/{key}" if current_path else key
        rel_lookup_key = f"{next_path}/" if is_dir else next_path
        lookup_key = f"{key}/" if is_dir else key

        # Attempt to match the relative path key first, then exact basename key, then raw key
        comment = comment_map.get(rel_lookup_key)
        if comment is None:
            comment = comment_map.get(next_path)
        if comment is None:
            comment = comment_map.get(lookup_key)
        if comment is None:
            comment = comment_map.get(key)
        if comment is None:
            # If the folder matches our managed list and the item itself is a file
            # No description, no comment: whether it needs one is the ledger's business, not the index's.
            comment_str = " # [managed file]" if (is_managed and not is_dir) else ""
        elif comment == "":
            comment_str = " #"
        else:
            comment_str = f" # {comment}"

        # Pad the line to align the comments cleanly (e.g., at column 35)
        raw_line = f"{prefix}{connector}{key}{'/' if is_dir else ''}"
        lines.append(f"{raw_line.ljust(35)}{comment_str}" if comment_str else raw_line)
        extension = "    " if is_last else "│   "
        if is_dir:
            lines.extend(render_ascii_tree(node[key], comment_map, managed_dirs, prefix + extension, next_path, symbol_map=symbol_map))
        elif not is_managed and next_path in symbol_map:
            file_symbols = symbol_map[next_path] or []
            for s_idx, sym in enumerate(file_symbols):
                s_last = (s_idx == len(file_symbols) - 1)
                s_conn = "└── " if s_last else "├── "
                sig = sym["signature"]
                sym_rel_key = f"{next_path}/{sig}"
                # 3-Tier Waterfall: Tier 1 (Explicit Map Comment) -> Tier 2 (Docstring) -> Tier 3 (Sentinel)
                sym_comment = (
                    comment_map.get(sym_rel_key)
                    or comment_map.get(f"{next_path}::{sig}")
                    or comment_map.get(sig)
                    or sym.get("docstring")
                )
                clean_sym_comment = split_legacy_stale_tag(str(sym_comment or ""))[0]
                sym_raw_line = f"{prefix + extension}{s_conn}{sig}"
                lines.append(f"{sym_raw_line.ljust(35)} # {clean_sym_comment}" if clean_sym_comment else sym_raw_line)

    return lines


class CartographerExtractPayload(TypedDict):
    filepath: str
    symbol: str


@cartographer_bp.route('extract', methods=['GET', 'POST'], request_schema=CartographerExtractPayload, docstring="[sync] Slices and returns the exact AST source block (including decorators and leading docstrings) for a target class, method, or function without line-number drift.")
def api_cartographer_extract(ctx):
    data = ctx.payload or {}
    raw_fp = str(data.get("filepath") or data.get("file") or "").strip()
    symbol = str(data.get("symbol") or "").strip()
    if not raw_fp or not symbol:
        return {"error": "Both 'filepath' and 'symbol' are required."}, 400
    uri = InSetuURI.from_external_input(raw_fp)
    content = ctx.vfs.read(str(uri))
    if content is None:
        return {"error": f"File not found in VFS: {uri}"}, 404
    try:
        extracted = find_in_document(ctx, extract_symbol_source_slice, str(uri), content, symbol)
    except ValueError as e:
        return {"error": str(e)}, 422
    if not extracted:
        return {"error": f"Symbol '{symbol}' not found in '{uri}'."}, 404
    return {
        "status": "success",
        "filepath": str(uri),
        **extracted,
    }
class CartographerVerifySymbolsPayload(TypedDict, total=False):
    repo: Optional[str]
    symbols: Optional[List[str]]
    verify_all_documented: Optional[bool]


@cartographer_bp.route('verify_symbols', methods=['POST'], request_schema=CartographerVerifySymbolsPayload, docstring="[sync] Marks specified symbol_keys (or all documented symbols in a repo) as verified at their current AST body_hash, clearing their stale marks in the ledger.")
def api_cartographer_verify_symbols(ctx):
    data = ctx.payload or {}
    repo = str(data.get("repo") or "").strip()
    symbols = data.get("symbols") or []
    verify_all = bool(data.get("verify_all_documented", not symbols))
    now_ts = time.time()
    updated = 0
    if symbols and isinstance(symbols, list):
        for s_key in symbols:
            clean_k = str(s_key or "").strip()
            if not clean_k:
                continue
            cur = ctx.db.execute(
                "UPDATE symbol_ledger SET verified_hash = body_hash, status = 'verified', verified_doc = NULL, updated_at = ? "
                "WHERE (symbol_key = ? OR filepath || '/' || signature = ? OR symbol_name = ?) AND comment != ''",
                (now_ts, clean_k, clean_k, clean_k),
            )
            updated += cur.rowcount
    elif verify_all:
        if repo:
            cur = ctx.db.execute(
                "UPDATE symbol_ledger SET verified_hash = body_hash, status = 'verified', verified_doc = NULL, updated_at = ? "
                "WHERE repo = ? AND comment != '' AND status = 'stale'",
                (now_ts, repo),
            )
        else:
            cur = ctx.db.execute(
                "UPDATE symbol_ledger SET verified_hash = body_hash, status = 'verified', verified_doc = NULL, updated_at = ? "
                "WHERE comment != '' AND status = 'stale'",
                (now_ts,),
            )
        updated += cur.rowcount
    ctx.db.commit()
    _CARTOGRAPHER_SIG_CACHE.clear()
    _CARTOGRAPHER_SYMBOL_CACHE.clear()
    target_repos = [repo] if repo else None
    pending = map_repositories(ctx.workspace_id, target_repos=target_repos, as_upkeep=False)  # the caller's own action
    return {"status": "success", "verified_count": updated, **({"index_pending": pending} if pending else {})}


class CartographerClaimIndexPayload(TypedDict):
    repo: str


@cartographer_bp.route('claim_index', methods=['POST'], request_schema=CartographerClaimIndexPayload, risk="ui_only", docstring="[sync] Makes this workspace the writer of a repository's CODE_INDEX.md when other workspaces mount the same clone with different index settings, then maps it.")
def api_cartographer_claim_index(ctx):
    repo = str((ctx.payload or {}).get("repo") or "").strip()
    if not repo:
        return {"error": "'repo' is required."}, 400
    _CARTOGRAPHER_SIG_CACHE.pop((ctx.workspace_id or "default", repo), None)
    pending = map_repositories(ctx.workspace_id, target_repos=[repo], claim_index=True, as_upkeep=False)  # the person's own action
    # The map waited for its own index write; one it couldn't confirm is recorded stale and named here, not waited on again.
    return {"status": "success", "repo": repo, **({"index_pending": pending} if pending else {})}


class CartographerEnrichPayload(TypedDict, total=False):
    repo: Optional[str]


@cartographer_bp.route('enrich', methods=['POST'], risk="ui_only", request_schema=CartographerEnrichPayload, docstring="Runs the deterministic clearing pass, then describes undescribed symbols and reviews stale descriptions against their changed code in batched fast-tier LLM calls (up to 25 symbols per call).")
def api_cartographer_enrich(ctx):
    data = ctx.payload or {}
    target_repo = str(data.get("repo") or "").strip() or None
    job_id = ctx.jobs.submit("enrich_task", job_category="ui_blocking", repo=target_repo)
    return {"status": "accepted", "job_id": job_id}, 202


def _repo_configs(ctx, repos: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    all_cfgs = [c for c in ctx.config.get("target_repos", []) if isinstance(c, dict) and c.get("repo_dir")]
    picked = [c for c in all_cfgs if c.get("repo_dir") in repos] if repos else all_cfgs
    return picked or [{"repo_dir": r} for r in (repos or [])]


def _enrich(ctx, repo_configs, skip_tried=False):
    return execute_cartographer_enrich(
        ctx,
        repo_configs=repo_configs,
        extract_existing_comments_fn=extract_existing_comments,
        map_repositories_fn=map_repositories,
        sig_cache=_CARTOGRAPHER_SIG_CACHE,
        skip_tried=skip_tried,
    )


def clear_index_markers(ctx, how: Optional[str] = None, target_repos: Optional[List[str]] = None,
                        automatic: bool = False) -> Dict[str, Any]:
    """Clears what it can of the stale and missing marks: the deterministic pass, then (how='llm') the LLM pass.

    An automatic run (after a map, or the daily one) never sends the model a symbol it already tried at the same code;
    a run a person starts tries everything again."""
    how = how or clearing_settings(ctx)[1]
    return run_clearing(ctx, how, _repo_configs(ctx, target_repos), map_repositories, _CARTOGRAPHER_SIG_CACHE,
                        lambda c, cfgs: _enrich(c, cfgs, skip_tried=automatic))


@cartographer_bp.worker("enrich_task")
def _background_enrich(ctx, repo: Optional[str] = None, job_id: Optional[str] = None):
    """The deterministic pass, then batched LLM description and review (cartographer_enrich.execute_cartographer_enrich)."""
    repo_configs = _repo_configs(ctx, [repo] if repo else None)
    run_clearing(ctx, "deterministic", repo_configs, map_repositories, _CARTOGRAPHER_SIG_CACHE, _enrich)
    return _enrich(ctx, repo_configs)


@cartographer_bp.worker("clear_markers_task")
def _background_clear_markers(ctx, how: Optional[str] = None, target_repos: Optional[List[str]] = None,
                              automatic: bool = False, stamp_daily: bool = False, job_id: Optional[str] = None):
    result = clear_index_markers(ctx, how=how, target_repos=target_repos, automatic=automatic)
    if stamp_daily:
        set_last_clearing_run(ctx, time.time())
    return {"message": f"Cleared {result['cleared']} index mark(s).", "artifact": result}


@cartographer_bp.route('clear_markers', methods=['POST'], risk="ui_only", docstring="Clears stale and missing index marks now with the workspace's clearing method (deterministic, or LLM after the deterministic pass).")
def api_cartographer_clear_markers(ctx):
    job_id = ctx.jobs.submit("clear_markers_task", job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202


class CartographerMarkersPayload(TypedDict, total=False):
    repo: Optional[str]


@cartographer_bp.route('markers', methods=['GET'], request_schema=CartographerMarkersPayload, docstring="[sync] Lists, per repository, how many symbols are stale or undescribed and how many index entries have no description, with the stale symbols.")
def api_cartographer_markers(ctx):
    repo = str((ctx.payload or {}).get("repo") or "").strip() or None
    if repo and repo not in {c.get("repo_dir") for c in _repo_configs(ctx)}:
        return {"error": f"'{repo}' is not a configured repository."}, 400
    status = marker_status(ctx, resolve_repo_code_index_uri, _repo_configs(ctx, [repo] if repo else None))
    status["pending_rebuild"] = sorted(stale_entries(ctx.workspace_id))  # held by a session's read-only set: stale
    return status


def _remember_index_descriptions(ctx, repo_dir, present_files, present_dirs, comments, stored_descriptions):
    """Mirrors the resolved index text of every present path into file_descriptions and keeps the text of paths that left.

    The rows are working memory for CODE_INDEX.md, never a second source of truth:
    - a present path with text is stored as DESCRIPTION_SOURCE_INDEX;
    - a present path without text loses its row, because the index no longer describes it;
    - a stored path that left the topology becomes DESCRIPTION_SOURCE_ORPHAN, so its text can come back with it;
    - orphans older than ORPHANED_DESCRIPTION_TTL_SECONDS are dropped.
    """
    placeholders = ("[comment required]", "[managed file]")
    now_ts = time.time()
    present = {}
    for rel_f in present_files:
        present[f"vfs://{repo_dir}/{rel_f}"] = comments.get(rel_f)
    for rel_d in present_dirs:
        present[f"vfs://{repo_dir}/{rel_d}/"] = comments.get(f"{rel_d}/") or comments.get(rel_d)
    upserts, deletes = [], []
    for uri, desc in present.items():
        stored = stored_descriptions.get(uri)
        if desc and desc not in placeholders:
            if stored != (desc, DESCRIPTION_SOURCE_INDEX):
                upserts.append((uri, desc, DESCRIPTION_SOURCE_INDEX, now_ts))
        elif stored and stored[1] != DESCRIPTION_SOURCE_GENESIS:
            deletes.append((uri,))
    try:
        orphan_rows = ctx.db.execute(
            "SELECT file_uri, description, source, updated_at FROM file_descriptions WHERE file_uri LIKE ?",
            (f"vfs://{repo_dir}/%",),
        ).fetchall()
        for row in orphan_rows:
            uri = row["file_uri"]
            if uri in present:
                continue
            if row["source"] == DESCRIPTION_SOURCE_INDEX:
                upserts.append((uri, row["description"], DESCRIPTION_SOURCE_ORPHAN, now_ts))
            elif row["source"] == DESCRIPTION_SOURCE_ORPHAN and now_ts - float(row["updated_at"] or 0) > ORPHANED_DESCRIPTION_TTL_SECONDS:
                deletes.append((uri,))
        if upserts:
            ctx.db.executemany(
                "INSERT OR REPLACE INTO file_descriptions (file_uri, description, source, updated_at) VALUES (?, ?, ?, ?)",
                upserts,
            )
        if deletes:
            ctx.db.executemany("DELETE FROM file_descriptions WHERE file_uri = ?", deletes)
        if upserts or deletes:
            ctx.db.commit()
    except Exception as exc:
        print(f"⚠️ [Cartographer] Could not remember index descriptions for {repo_dir}: {exc}")


def map_repositories(workspace_id=None, silent=True, target_repos=None, extra_comments=None, claim_index=False, as_upkeep=True):
    if as_upkeep and get_current_origin() != "system":  # index rebuilds are inSetu's upkeep: never the trigger's authority
        with execution_frame(origin="system", workspace_id=workspace_id or "default"):
            return map_repositories(workspace_id, silent, target_repos, extra_comments, claim_index)
    if not silent: print(f"\n{'-'*50}\n🚀 inSetu: Mapping Repository Topologies\n{'-'*50}")
    ctx = cartographer_bp.get_context(workspace_id)
    cfg = ctx.config
    all_configs = cfg.get("target_repos", [])
    def process_repo(config):
        repo_dir = config.get("repo_dir")
        if not repo_dir: return
        if target_repos and repo_dir not in target_repos: return
        repo_path = Path(get_repo_path(repo_dir, workspace_id)).resolve()

        logical_index_path = resolve_repo_code_index_uri(ctx, repo_dir, config)
        index_path = repo_path / InSetuURI(logical_index_path).path
        if not repo_path.exists():
            if not silent: print(f"⚠️  Skipping {repo_dir}: Directory not found.")
            return
        if not silent: print(f"🗺️  Cartographing {repo_dir}...")
        valid_uris = get_topology_files_for_repo(workspace_id, repo_dir)

        if not valid_uris: return
        hidden_managed = {d for d in (set(cfg.get("managed_dirs", [])) | {".insetu-data"}) if d.startswith('.')}
        filtered_files = [
            InSetuURI(u).path for u in valid_uris
            if not any(InSetuURI(u).path.startswith(f"{d}/") or f"/{d}/" in InSetuURI(u).path for d in hidden_managed)
        ]
        if not filtered_files: return
        # The index lists itself from its first render, so the render after it exists is the same text (no self-made diff).
        rel_index_path = InSetuURI(logical_index_path).path
        index_was_missing = bool(rel_index_path) and rel_index_path not in filtered_files
        if index_was_missing:
            filtered_files = sorted([*filtered_files, rel_index_path])
        managed_dirs = config.get("repo_managed_dirs") if config.get("repo_managed_dirs") is not None else cfg.get("managed_dirs", [])
        include_symbols = bool(ctx.settings.get("include_symbols_in_index", True))
        live_vfs_index = ctx.vfs.read(logical_index_path)
        comments = extract_existing_comments(index_path, repo_path, vfs_content=live_vfs_index)
        if isinstance(extra_comments, dict) and isinstance(extra_comments.get(repo_dir), dict):
            # Generated text (the LLM enrich pass) never overrides index text written since it was generated. A plain
            # string fills an entry the index does not describe; {"text", "replaces"} replaces a description only while
            # the index still holds exactly the text that was reviewed.
            for key, generated in extra_comments[repo_dir].items():
                current = comments.get(key)
                if isinstance(generated, dict):
                    if generated.get("text") and (not current or current == generated.get("replaces")):
                        comments[key] = generated["text"]
                elif generated and not current:
                    comments[key] = generated

        # Tier 2 fallbacks for files and directories the index does not describe yet (hand-written index text always wins):
        # 2a. index text remembered for a path that left the topology and has come back (an unmounted and remounted
        #     volume, a file moved away and back), so its description survives the round trip;
        # 2b. the first sentence of the Yomama genesis patch COMMENT that created the file;
        # 2c. polyglot self-description from module docstrings, leading comments, frontmatter, or manifest metadata.
        # A remembered row for a path that never left is not a fallback: if the index lost its text, a person removed it.
        index_loaded = bool((live_vfs_index or "").strip()) or index_path.exists()
        try:
            stored_rows = ctx.db.execute(
                "SELECT file_uri, description, source FROM file_descriptions WHERE file_uri LIKE ?",
                (f"vfs://{repo_dir}/%",),
            ).fetchall()
            stored_descriptions = {r["file_uri"]: (r["description"], r["source"]) for r in stored_rows}
        except Exception as exc:
            print(f"⚠️ [Cartographer] Could not read remembered descriptions for {repo_dir}: {exc}")
            stored_descriptions = {}
        restorable_sources = {DESCRIPTION_SOURCE_GENESIS, DESCRIPTION_SOURCE_ORPHAN}
        if not index_loaded:
            restorable_sources.add(DESCRIPTION_SOURCE_INDEX)
        genesis_descriptions = {
            uri: desc for uri, (desc, source) in stored_descriptions.items() if source in restorable_sources and desc
        }

        if index_was_missing and rel_index_path not in comments:
            comments[rel_index_path] = f"{config.get('title', repo_dir)} Code Index"
        filtered_set = set(filtered_files)
        seen_dirs = set()
        for rel_f in filtered_files:
            parts = rel_f.split("/")
            for idx in range(1, len(parts)):
                seen_dirs.add("/".join(parts[:idx]))
            if rel_f in comments or _is_path_managed(rel_f, managed_dirs):
                continue
            genesis_desc = genesis_descriptions.get(f"vfs://{repo_dir}/{rel_f}")
            if genesis_desc:
                comments[rel_f] = genesis_desc
                continue
            src_desc = describe_source_file(rel_f, ctx.vfs.read(f"vfs://{repo_dir}/{rel_f}") or "")
            if src_desc:
                comments[rel_f] = src_desc

        for rel_d in sorted(seen_dirs):
            d_key = f"{rel_d}/"
            if d_key in comments or rel_d in comments or Path(rel_d).name in comments or f"{Path(rel_d).name}/" in comments:
                continue
            if _is_path_managed(rel_d, managed_dirs):
                continue
            dir_desc = (
                genesis_descriptions.get(f"vfs://{repo_dir}/{d_key}")
                or genesis_descriptions.get(f"vfs://{repo_dir}/{rel_d}")
                or describe_directory(rel_d, filtered_set, lambda rel_p: ctx.vfs.read(f"vfs://{repo_dir}/{rel_p}"))
            )
            if dir_desc:
                comments[d_key] = dir_desc
                comments[rel_d] = dir_desc

        if index_loaded:
            _remember_index_descriptions(ctx, repo_dir, filtered_files, seen_dirs, comments, stored_descriptions)

        symbol_map: Dict[str, List[Dict[str, Any]]] = {}
        symbol_sig_parts = []
        if include_symbols:
            for rel_f in filtered_files:
                if _is_path_managed(rel_f, managed_dirs):
                    continue
                ext = Path(rel_f).suffix.lower()
                if ext not in SUPPORTED_SYMBOL_EXTENSIONS:
                    continue
                f_uri = f"vfs://{repo_dir}/{rel_f}"
                f_rev, f_text = ctx.vfs.read_with_revision(f_uri)
                if f_text is None:
                    continue
                sym_cache_key = (workspace_id or "default", f_uri)
                extracted_syms = _CARTOGRAPHER_SYMBOL_CACHE.get(sym_cache_key, revision=f_rev)
                if extracted_syms is None:
                    extracted_syms = extract_file_symbols(rel_f, f_text)
                    if extracted_syms is None:
                        # Syntax error resilience: retain last known good symbols from cache
                        extracted_syms = _CARTOGRAPHER_SYMBOL_CACHE.get(sym_cache_key) or []
                    else:
                        _CARTOGRAPHER_SYMBOL_CACHE.put(sym_cache_key, extracted_syms, revision=f_rev)
                if extracted_syms:
                    symbol_map[rel_f] = [dict(s) for s in extracted_syms]

        if extra_comments and not may_write_index(repo_path, workspace_id, index_rules_fingerprint(config, cfg, include_symbols))[0]:
            return  # a clearing pass for an index another workspace writes would verify text that never lands
        # Reconcile extracted AST symbols with symbol_ledger: the ledger, not the index text, says what is stale or missing.
        if include_symbols and symbol_map:
            try:
                existing_rows = ctx.db.execute(
                    "SELECT symbol_key, signature, body_hash, verified_hash, comment, status, verified_doc, llm_tried_hash FROM symbol_ledger WHERE repo = ?",
                    (repo_dir,),
                ).fetchall()
                ledger_map = {r["symbol_key"]: dict(r) for r in existing_rows}
            except Exception:
                ledger_map = {}

            now_ts = time.time()
            upserts = []
            seen_keys = set()
            moved_from = rows_for_moved_symbols(ledger_map, repo_dir, symbol_map)
            for rel_f, syms in symbol_map.items():
                f_uri = f"vfs://{repo_dir}/{rel_f}"
                for sym in syms:
                    sig = sym["signature"]
                    sym_rel_key = f"{rel_f}/{sig}"
                    sym_key = f"{f_uri}::{sig}"
                    seen_keys.add(sym_key)
                    b_hash = sym.get("body_hash") or ""
                    prev = ledger_map.get(sym_key) or moved_from.get(sym_key)
                    raw_comment = (
                        comments.get(sym_rel_key)
                        or comments.get(f"{rel_f}::{sig}")
                        or comments.get(sig)
                        or sym.get("docstring")
                        or (moved_from[sym_key].get("comment") if sym_key in moved_from else "")  # moved, name not unique
                        or ""
                    ).strip()
                    clean_comment, had_tag = split_legacy_stale_tag(raw_comment)
                    status, v_hash, v_doc = reconcile_symbol(prev, clean_comment, had_tag, b_hash, str(sym.get("docstring") or ""))
                    sym["is_stale"] = status == "stale"
                    comments[sym_rel_key] = clean_comment
                    tried = (prev or {}).get("llm_tried_hash")
                    upserts.append((sym_key, repo_dir, f_uri, sym["name"], sig, b_hash, v_hash, clean_comment, status, v_doc, tried, now_ts))
                symbol_sig_parts.append((
                    rel_f,
                    tuple((s["signature"], s.get("body_hash", ""), bool(s.get("is_stale"))) for s in syms),
                ))

            try:
                if upserts:
                    ctx.db.executemany(
                        "INSERT OR REPLACE INTO symbol_ledger "
                        "(symbol_key, repo, filepath, symbol_name, signature, body_hash, verified_hash, comment, status, verified_doc, llm_tried_hash, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        upserts,
                    )
                stale_keys = [k for k in ledger_map.keys() if k not in seen_keys]
                if stale_keys:
                    placeholders = ",".join(["?"] * len(stale_keys))
                    ctx.db.execute(f"DELETE FROM symbol_ledger WHERE symbol_key IN ({placeholders})", tuple(stale_keys))
                ctx.db.commit()
            except Exception:
                pass

        cache_key = (workspace_id or "default", repo_dir)
        comments_sig = tuple(sorted((k, v) for k, v in comments.items() if k in filtered_set or k.rstrip("/") in seen_dirs))
        pre_sig = (tuple(filtered_files), hash(live_vfs_index), tuple(managed_dirs), tuple(symbol_sig_parts), comments_sig, bool(extra_comments))
        if live_vfs_index is not None and not extra_comments and _CARTOGRAPHER_SIG_CACHE.get(cache_key) == pre_sig:
            clear_stale(workspace_id or "default", logical_index_path)  # current since its last rebuild
            return

        # Other workspaces or insetu instances may mount this clone with different index rules; one of them writes (#22).
        rules = index_rules_fingerprint(config, cfg, include_symbols)
        allowed, holder = may_write_index(repo_path, workspace_id, rules, take_over=claim_index)
        if not allowed:
            warn_index_owned_elsewhere(repo_dir, workspace_id, holder)
            return
        tree_dict = build_tree_dict(filtered_files)
        os.makedirs(Path(index_path).parent, exist_ok=True)

        header = f"# {config.get('title', repo_dir)} Code Index\n\nThis index serves as the architectural map. It outlines the core directories and their operational purpose to maintain a clear mental model of the ecosystem, preventing cognitive overload and logic drift.\n\n```text\n{repo_dir}/\n"
        tree_lines = render_ascii_tree(tree_dict, comments, managed_dirs, symbol_map=symbol_map)
        footer = "\n```\n"
        rendered_index = header + "\n".join(tree_lines) + footer
        if ctx.vfs.read(logical_index_path) != live_vfs_index:
            # The index changed while this map ran (a person's edit or a bridge commit). This render was built from the
            # older text and would overwrite theirs, so map again from the new text instead.
            return INDEX_CHANGED_DURING_MAP
        if rendered_index != live_vfs_index and not upkeep_write(
                workspace_id or "default", lambda: ctx.vfs.save(logical_index_path, rendered_index, data={"ignore_ledger": True}),
                redo="ensure_cartography_fresh", uri=logical_index_path):
            return  # a session's read-only set holds the index: recorded as stale, rebuild pending, never cached as done
        clear_stale(workspace_id or "default", logical_index_path)  # rebuilt (or already current) by this run
        post_sig = (tuple(filtered_files), hash(rendered_index), tuple(managed_dirs), tuple(symbol_sig_parts), comments_sig, False)
        _CARTOGRAPHER_SIG_CACHE.put(cache_key, post_sig)

        if not silent:
            print("  └─ ✅ Index updated.")
    def process_repo_until_settled(config):
        for _attempt in range(MAX_INDEX_RACE_RETRIES):
            if process_repo(config) != INDEX_CHANGED_DURING_MAP:
                return
        print(f"⚠️ [Cartographer] CODE_INDEX.md for {config.get('repo_dir')} kept changing during mapping; left as it is.")

    ctx.jobs.map_parallel(process_repo_until_settled, all_configs)
    pending = sorted(stale_entries(workspace_id or "default"))
    if not silent: print("\n🎉 Cartography complete!\n" if not pending else f"\n⏳ Stale, rebuild pending: {', '.join(pending)}\n")
    return pending

if __name__ == "__main__":
    map_repositories()