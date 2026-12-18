"""The index's review state: which symbols are stale or undescribed, and clearing them.

CODE_INDEX.md carries descriptions only. Whether a description may be out of date ("stale") or missing lives in the
cartographer's ledger (owner's call, 2026-12-17), so the markers never churn the committed index or block a release.
Clearing has two settings: when (on a change, daily or manually) and how (deterministic, or an LLM pass that runs the
deterministic pass first).
"""
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from insetu.core.languages import extract_file_symbols, first_sentence
from insetu.core.utils_core import InSetuURI

MARKER_CLEARING_WHEN = ("on_change", "daily", "manual")
MARKER_CLEARING_HOW = ("deterministic", "llm")
DAILY_CLEARING_SECONDS = 24 * 3600
_LAST_RUN_KEY = "marker_clearing_last_run"
_LEGACY_STALE_TAG_RE = re.compile(r'^\[stale\?\]\s*')
# Written into CODE_INDEX.md before 2026-12-17; read once, as a migration, and never written again.
LEGACY_PLACEHOLDERS = ("[comment required]",)
TREE_MARKS = ("├──", "└──", "│")

MARKER_SETTINGS_SCHEMA = [
    {
        "id": "marker_clearing_when",
        "label": "Clear Index Markers",
        "type": "select",
        "scope": "workspace",
        "options": [
            {"value": "on_change", "label": "After each change (a file change or an applied patch)"},
            {"value": "daily", "label": "Once a day"},
            {"value": "manual", "label": "Only when asked"},
        ],
        "default": "on_change",
        "description": "When the cartographer tries to clear stale and missing descriptions. They never block a release.",
    },
    {
        "id": "marker_clearing_how",
        "label": "Clearing Method",
        "type": "select",
        "scope": "workspace",
        "options": [
            {"value": "deterministic", "label": "Deterministic (no model)"},
            {"value": "llm", "label": "LLM (after the deterministic pass)"},
        ],
        "default": "deterministic",
        "description": "Deterministic takes a docstring that changed together with its code. LLM then describes what is still missing and reviews what is still stale, with the fast tier, at most 200 symbols a repository per run.",
    },
    {
        "id": "clear_index_markers_now",
        "label": "Clear Index Markers Now",
        "button_label": "Clear stale and missing descriptions now",
        "type": "action",
        "scope": "workspace",
        "endpoint": "cartographer/clear_markers",
        "description": "Runs the chosen clearing method over every repository now.",
    },
]


def clearing_settings(ctx) -> Tuple[str, str]:
    """The workspace's (when, how), each falling back to its default when unset or unknown."""
    when = str(ctx.settings.get("marker_clearing_when") or "on_change")
    how = str(ctx.settings.get("marker_clearing_how") or "deterministic")
    return (when if when in MARKER_CLEARING_WHEN else "on_change", how if how in MARKER_CLEARING_HOW else "deterministic")


def get_last_clearing_run(ctx) -> float:
    row = ctx.db.execute("SELECT value FROM cartographer_state WHERE key = ?", (_LAST_RUN_KEY,)).fetchone()
    try:
        return float(row["value"]) if row else 0.0
    except (TypeError, ValueError):
        return 0.0


def set_last_clearing_run(ctx, ts: float) -> None:
    ctx.db.execute("INSERT OR REPLACE INTO cartographer_state (key, value) VALUES (?, ?)", (_LAST_RUN_KEY, str(ts)))
    ctx.db.commit()


def daily_clearing_due(ctx, now: Optional[float] = None) -> bool:
    """A day has passed since the last daily run finished (the run stamps itself only after it ran)."""
    now = time.time() if now is None else now
    return now - get_last_clearing_run(ctx) >= DAILY_CLEARING_SECONDS


def rows_for_moved_symbols(ledger_map: Dict[str, Dict[str, Any]], repo_dir: str,
                           symbol_map: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """{new symbol_key: old ledger row} for symbols that moved to another file of the repository unchanged.

    A ledger row whose key is gone (its file was renamed or moved) passes its state to a new symbol with the same
    signature and body hash, when exactly one gone row and one new symbol match. Without this a move verified every
    stale symbol in the file."""
    current = {f"vfs://{repo_dir}/{rel}::{s['signature']}": (s["signature"], s.get("body_hash") or "")
               for rel, syms in symbol_map.items() for s in syms}
    new_by_shape: Dict[Tuple[str, str], List[str]] = {}
    for key, shape in current.items():
        if key not in ledger_map:
            new_by_shape.setdefault(shape, []).append(key)
    gone_by_shape: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for key, row in ledger_map.items():
        if key not in current:
            gone_by_shape.setdefault((row.get("signature") or "", row.get("body_hash") or ""), []).append(row)
    moved = {
        new_keys[0]: gone_by_shape[shape][0]
        for shape, new_keys in new_by_shape.items()
        if len(new_keys) == 1 and len(gone_by_shape.get(shape, [])) == 1
    }
    # Moved and edited in one go: match on the signature alone when it is unique on both sides. The old row's
    # verified hash then differs from the new body, so reconcile_symbol marks it stale rather than verifying it.
    taken = {id(row) for row in moved.values()}
    new_by_sig: Dict[str, List[str]] = {}
    for (sig, _h), keys in new_by_shape.items():
        new_by_sig.setdefault(sig, []).extend(k for k in keys if k not in moved)
    gone_by_sig: Dict[str, List[Dict[str, Any]]] = {}
    for (sig, _h), rows in gone_by_shape.items():
        gone_by_sig.setdefault(sig, []).extend(r for r in rows if id(r) not in taken)
    for sig, keys in new_by_sig.items():
        if len(keys) == 1 and len(gone_by_sig.get(sig, [])) == 1:
            moved[keys[0]] = gone_by_sig[sig][0]
    return moved


def split_legacy_stale_tag(raw_comment: str) -> Tuple[str, bool]:
    """(description without a leading '[stale?] ', whether the tag was there). Only an index from before 12-17 has it."""
    clean = _LEGACY_STALE_TAG_RE.sub('', raw_comment).strip()
    return clean, clean != raw_comment.strip()


def reconcile_symbol(prev: Optional[Dict[str, Any]], description: str, had_legacy_tag: bool, body_hash: str,
                     docstring: str) -> Tuple[str, str, Optional[str]]:
    """(status, verified_hash, verified_doc) for one symbol after a map.

    - No description: missing.
    - First sight: verified, unless an old index tagged it [stale?] (then stale, and its docstring then is unknown).
    - The description changed since the ledger last saw it: verified (a person, a patch or a clearing pass wrote it).
    - The code changed since it was verified, or it was already stale: stale. Nothing in the index text clears this
      any more; only a new description or the verify action does.
    verified_doc is the docstring at verification, so the deterministic pass can tell a docstring that changed with its
    code; None means not known.
    """
    if not description:
        return "missing", "", None
    if prev is None:
        if had_legacy_tag:
            return "stale", "", None
        return "verified", body_hash, docstring
    prev_comment = (prev.get("comment") or "").strip()
    prev_v_hash = (prev.get("verified_hash") or "").strip()
    prev_doc = prev.get("verified_doc")
    if description != prev_comment and not had_legacy_tag:
        return "verified", body_hash, docstring
    if (prev_v_hash and body_hash != prev_v_hash) or (prev.get("status") or "") == "stale" or had_legacy_tag:
        return "stale", prev_v_hash, prev_doc
    # Still verified: the docstring at verification stays what it was, so a docstring edited in an earlier save than
    # the body still counts as "changed with the code" when the body moves.
    if (prev.get("status") or "") == "verified" and prev_doc is not None:
        return "verified", body_hash, prev_doc
    return "verified", body_hash, docstring


def _ledger_rows(ctx, repo_dir: str, status: str) -> List[Dict[str, Any]]:
    rows = ctx.db.execute(
        "SELECT symbol_key, filepath, symbol_name, signature, comment, verified_doc FROM symbol_ledger WHERE repo = ? AND status = ?",
        (repo_dir, status),
    ).fetchall()
    return [dict(r) for r in rows]


def stale_review_keys(ctx, repo_dir: str) -> Dict[str, str]:
    """{'<rel path>/<signature>': symbol_key} for every stale symbol of a repository."""
    out = {}
    for row in _ledger_rows(ctx, repo_dir, "stale"):
        rel = InSetuURI(row["filepath"]).path
        out[f"{rel}/{row['signature']}"] = row["symbol_key"]
    return out


def deterministic_clearing(ctx, repo_dir: str) -> Dict[str, Any]:
    """Descriptions to write for stale symbols whose docstring changed together with their code.

    Returns map_repositories' extra_comments for the repository: {key: {"text", "replaces"}}, so a description a person
    edited meanwhile is never overwritten. Leaves alone a symbol whose docstring is unchanged (only its body moved), and
    one migrated from an old index (its docstring at verification is unknown).
    """
    generated: Dict[str, Any] = {}
    by_file: Dict[str, List[Dict[str, Any]]] = {}
    for row in _ledger_rows(ctx, repo_dir, "stale"):
        if row.get("verified_doc") is not None:
            by_file.setdefault(row["filepath"], []).append(row)
    for f_uri, rows in by_file.items():
        text = ctx.vfs.read(f_uri)
        if not text:
            continue
        rel = InSetuURI(f_uri).path
        current = {s["signature"]: first_sentence(s.get("docstring") or "") for s in (extract_file_symbols(rel, text) or [])}
        for row in rows:
            doc_now = current.get(row["signature"]) or ""
            doc_then = first_sentence(row.get("verified_doc") or "")
            description = (row.get("comment") or "").strip()
            if doc_now and doc_now != doc_then and doc_now != description:
                generated[f"{rel}/{row['signature']}"] = {"text": doc_now, "replaces": description}
    return generated


def run_clearing(ctx, how: str, repo_configs: List[Dict[str, Any]], map_repositories_fn: Callable[..., Any],
                 sig_cache: Any, enrich_fn: Callable[..., Dict[str, Any]]) -> Dict[str, Any]:
    """The deterministic pass over every repository, then (how='llm') the LLM pass on what is left."""
    deterministic = 0
    for r_cfg in repo_configs:
        r_dir = r_cfg.get("repo_dir")
        if not r_dir:
            continue
        generated = deterministic_clearing(ctx, r_dir)
        if generated:
            sig_cache.pop((ctx.workspace_id or "default", r_dir), None)
            map_repositories_fn(ctx.workspace_id, target_repos=[r_dir], extra_comments={r_dir: generated})
            deterministic += _verified_count(ctx, r_dir, generated)
    llm_totals: Dict[str, Any] = {}
    if how == "llm":  # enrich_fn(ctx, repo_configs)
        ctx.sync_vfs_barrier()
        llm_totals = (enrich_fn(ctx, repo_configs) or {}).get("artifact", {}) or {}
    llm_cleared = int(llm_totals.get("described", 0)) + int(llm_totals.get("kept", 0)) + int(llm_totals.get("revised", 0))
    ctx.sync_vfs_barrier()
    return {"cleared": deterministic + llm_cleared, "deterministic": deterministic, **llm_totals}


def _verified_count(ctx, repo_dir: str, generated: Dict[str, Any]) -> int:
    """How many of the generated descriptions landed (a person's concurrent edit makes the replaces guard skip one)."""
    rows = ctx.db.execute(
        "SELECT filepath, signature, comment FROM symbol_ledger WHERE repo = ? AND status = 'verified'", (repo_dir,)
    ).fetchall()
    landed = {f"{InSetuURI(r['filepath']).path}/{r['signature']}": r["comment"] for r in rows}
    return sum(1 for key, gen in generated.items() if landed.get(key) == (gen["text"] if isinstance(gen, dict) else gen))


def llm_tried_keys(ctx, repo_dir: str) -> set:
    """'<rel path>/<signature>' of every symbol the LLM was already sent at its current code."""
    rows = ctx.db.execute(
        "SELECT filepath, signature FROM symbol_ledger WHERE repo = ? AND llm_tried_hash IS NOT NULL AND llm_tried_hash = body_hash",
        (repo_dir,),
    ).fetchall()
    return {f"{InSetuURI(r['filepath']).path}/{r['signature']}" for r in rows}


def mark_llm_tried(ctx, symbol_keys: List[str]) -> None:
    if symbol_keys:
        ctx.db.executemany("UPDATE symbol_ledger SET llm_tried_hash = body_hash WHERE symbol_key = ?", [(k,) for k in symbol_keys])
        ctx.db.commit()


_TAUTOLOGY_PREFIXES = ("Function ", "Class definition for ", "TypedDict contract for ", "Async handler ")


def is_synthetic_tautology(text: str) -> bool:
    """Text the index parser drops on read-back ('Function f.'), so writing it would never settle the symbol."""
    return (text.startswith(_TAUTOLOGY_PREFIXES) and text.endswith(".")) or "~~~~" in text


def undescribed_index_entries(index_text: str) -> List[str]:
    """Tree entries of an index with no description (no '#'), as their bare names."""
    out = []
    for line in (index_text or "").splitlines():
        if any(m in line for m in TREE_MARKS) and "#" not in line:
            name = line.lstrip(" │├└─\t").strip()
            if name:
                out.append(name)
    return out


def marker_status(ctx, resolve_index_uri_fn: Callable[..., str], repo_configs: List[Dict[str, Any]],
                  limit: int = 100) -> Dict[str, Any]:
    """Per repository: how many symbols are stale or undescribed and how many index entries have no description,
    with the stale symbols listed (up to `limit`) for review."""
    repos: Dict[str, Any] = {}
    for cfg in repo_configs:
        r_dir = cfg.get("repo_dir")
        if not r_dir:
            continue
        stale = _ledger_rows(ctx, r_dir, "stale")
        missing = _ledger_rows(ctx, r_dir, "missing")
        index_text = ctx.vfs.read(resolve_index_uri_fn(ctx, r_dir, cfg)) or ""
        repos[r_dir] = {
            "stale": len(stale),
            "missing_symbols": len(missing),
            # Lines with no description, less the symbol lines among them (the ledger knows those).
            "missing_entries": max(0, len(undescribed_index_entries(index_text)) - len(missing)),
            "stale_items": [
                {"symbol_key": r["symbol_key"], "filepath": r["filepath"], "signature": r["signature"], "description": r["comment"]}
                for r in stale[:limit]
            ],
        }
    return {"status": "success", "repos": repos}
