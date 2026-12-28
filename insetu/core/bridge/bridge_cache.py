"""The apply stage's two content-addressed caches, with counters.

Tier 1 (FileEvalSig) keeps a whole file group's result, keyed by the file's resolved pointer, its disk hash, its blocks
and the person's answers for them, and the batch's flags; a batch that moves content between files skips it, and so
does a file that two groups of a batch change. Tier 2
(PatchEvalSig) keeps one block's result on one buffer. Both are measured (`bridge_cache_stats`): lookups, hits, and
the time spent on hits and on the evaluations a miss had to run, so whether each earns its keep can be judged.
"""
import copy
import hashlib
import json
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from insetu.core.utils_core import BoundedCache, InSetuURI
from .bridge_transaction import CROSS_FILE_TYPES, BridgeTransaction, status_bucket
from .parser import compute_block_signature

MAX_FILE_EVAL_CACHE_SIZE = 256
MAX_PATCH_EVAL_CACHE_SIZE = 1024
_FILE_EVAL_CACHE = BoundedCache("bridge_file_eval", max_entries=MAX_FILE_EVAL_CACHE_SIZE, copy_mode="deepcopy")
_PATCH_EVAL_CACHE = BoundedCache("bridge_patch_eval", max_entries=MAX_PATCH_EVAL_CACHE_SIZE)

_STATS_LOCK = threading.Lock()
_STAT_FIELDS = ("lookups", "hits", "stale", "stores", "hit_seconds", "miss_seconds")
_STATS: Dict[str, Dict[str, float]] = {}


def reset_bridge_cache_stats() -> None:
    with _STATS_LOCK:
        for tier in ("tier1", "tier2"):
            _STATS[tier] = {f: 0 for f in _STAT_FIELDS}


reset_bridge_cache_stats()


def _note(tier: str, **counts: float) -> None:
    with _STATS_LOCK:
        for field, value in counts.items():
            _STATS[tier][field] += value


def bridge_cache_stats() -> Dict[str, Dict[str, float]]:
    """Per tier: lookups, hits, stale (tier 1: a hit whose file changed on disk since), stores, and the seconds spent
    serving hits and evaluating what missed."""
    with _STATS_LOCK:
        return copy.deepcopy(_STATS)


def clear_bridge_eval_cache() -> None:
    """Clears the in-memory content-addressed FileEvalSig and PatchEvalSig caches."""
    _FILE_EVAL_CACHE.clear()
    _PATCH_EVAL_CACHE.clear()


def compute_file_eval_signature(
    workspace_id: str,
    target_file: str,
    disk_hash: Optional[str],
    blocks: List[Dict[str, Any]],
    resolutions_for_file: Dict[str, Any],
    flags_tuple: Tuple[Any, ...],
    resolved_pointer: Optional[str] = None,
) -> str:
    """
    Tier 1 Per-File Bundle Signature (FileEvalSig):
    Pure function of the resolved file pointer, its on-disk SHA-256 hash, the ordered list of active patch blocks,
    and any user resolution decisions for this file.
    """
    block_sigs = [
        {
            "id": b.get("id") or "",
            "sig": compute_block_signature(b, resolutions_for_file.get(b.get("id") or "")),
        }
        for b in (blocks or [])
    ]
    payload = {
        "ws": workspace_id,
        "file": target_file,
        "pointer": resolved_pointer or target_file,
        "disk_hash": disk_hash if disk_hash is not None else "__MISSING__",
        "blocks": block_sigs,
        "file_res": resolutions_for_file.get(target_file) or {},
        "flags": list(flags_tuple),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_patch_eval_signature(
    resolved_path: str,
    input_buffer_hash: str,
    orig_disk_hash: str,
    block: Dict[str, Any],
    cell_res: Dict[str, Any],
    repair_mode: str = "algorithmic",
) -> str:
    """
    Tier 2 Intra-File Sequential Chunk Signature (PatchEvalSig):
    Models a single chunk evaluation as a pure state transition from `input_buffer_hash` -> `output_buffer_hash`.
    """
    blk_sig = compute_block_signature(block, cell_res)
    raw = f"{resolved_path}||{input_buffer_hash}||{orig_disk_hash}||{repair_mode}||{blk_sig}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# --- Tier 1 ---

def file_signature(tx: BridgeTransaction, group) -> Optional[str]:
    """The group's FileEvalSig, or None when it may not be cached (the batch or the group moves content between files,
    or the run leaves no record: a machine can read how much the caches hold)."""
    if tx.unrecorded:
        return None
    has_cross_file_directives = tx.cross_file or any(b.get("type") in CROSS_FILE_TYPES for b in group.blocks)
    target_file = group.target_file
    explicit_file_pointer = group.file_level_res.get("selected_uri") or tx.confirmed.get(target_file)
    pointer_for_sig = str(InSetuURI(explicit_file_pointer)) if explicit_file_pointer else target_file
    initial_disk_hash = tx.tree.disk_hash(pointer_for_sig)
    file_res_subset: Dict[str, Any] = {}
    if target_file in tx.resolutions:
        file_res_subset[target_file] = tx.resolutions[target_file]
    if target_file in tx.confirmed:
        file_res_subset[target_file] = {**(file_res_subset.get(target_file) or {}), "selected_uri": tx.confirmed[target_file]}
    for b in group.blocks:
        cid = b.get("id")
        if cid and cid in tx.resolutions:
            file_res_subset[cid] = tx.resolutions[cid]
    global_flags_tuple = (
        tx.flag("force"),
        tx.ignore_syntax(),
        tx.flag("allow_deep_search"),
        tx.repair_mode,
        tx.unattended,
        tuple(sorted(tx.allowed_repos)),
        # how the header was spelled: a loose spelling must meet the edge's rule, never a cached result
        tuple(tx.header_spellings.get(group.raw_target_file, [])),
        group.inexact,
    )
    if has_cross_file_directives:
        return None
    return compute_file_eval_signature(
        tx.workspace_id, target_file, initial_disk_hash, group.blocks, file_res_subset, global_flags_tuple,
        resolved_pointer=pointer_for_sig,
    )


def _alone_on(tx: BridgeTransaction, uri: Optional[str], patches: List[Dict[str, Any]]) -> bool:
    """Whether every step so far on the file is one of `patches`' (no other group of the batch changed it)."""
    tl = tx.tree.timelines.get(uri or "")
    own = {id(p) for p in patches}
    return tl is None or all(id(step["patch_tel"]) in own for step in tl.transitions)


def replay_file_result(tx: BridgeTransaction, group, file_eval_sig: Optional[str]) -> bool:
    """Replays a tier-1 hit into the transaction (its patches, deferred failures and final buffer); True on a hit.

    The cache hands out its own copy of the whole result, so its steps and deferred failures still point at its patches;
    they go in as they are. What isn't in the signature (each block's place in the batch and its COMMENT) is taken from
    the blocks sent now. A file another group of this batch already changed is evaluated, never replayed over."""
    if file_eval_sig is None:
        return False
    started = time.perf_counter()
    bundle = _FILE_EVAL_CACHE.get(file_eval_sig)
    stale = 0
    if bundle is not None and tx.tree.disk_hash(bundle["resolved_path"]) != bundle["resolved_disk_hash"]:
        bundle, stale = None, 1
    if bundle is None or not _alone_on(tx, bundle["resolved_path"], []):
        _note("tier1", lookups=1, stale=stale)
        return False
    for patch, block in zip(bundle["patches"], group.blocks):  # one patch per block, in order
        patch["patch_index"] = tx.patch_index_of(block)
        tx.telemetry["summary"]["total_patches"] += 1
        tx.report(patch, status_bucket(patch.get("status")))
    for failure in bundle["deferred_failures"]:
        failure["block"].update(_place(group.blocks[failure["block_index"]]))
        tx.deferred_failures.append(failure)
    if bundle["final_buffer"] is not None:
        timeline = tx.tree.timeline(bundle["resolved_path"])
        timeline.current = bundle["final_buffer"]
        for step in bundle["transitions"]:
            block = group.blocks[step["block_index"]]
            step["block"].update(_place(block))
            step["order"] = block.get("order", step["patch_tel"]["patch_index"])
            step["ledger_chunk"]["comment"] = block.get("comment", "")
        timeline.transitions = bundle["transitions"]
    _note("tier1", lookups=1, hits=1, hit_seconds=time.perf_counter() - started)
    return True


def _place(block: Dict[str, Any]) -> Dict[str, Any]:
    """What a block carries beside its content: its place in the batch and its COMMENT."""
    return {"comment": block.get("comment", ""), **({"order": block["order"]} if "order" in block else {})}


def store_file_result(tx: BridgeTransaction, group, file_eval_sig: str, patch_start: int, deferred_start: int,
                      started: float) -> None:
    """Stores a group's evaluated result under its FileEvalSig; `started` is when its evaluation began. Only a result
    about one file, which no other group of the batch changed, is the same whatever else a batch holds: blocks a person
    pointed at different files, two headers for one file (a link), or a block still looking for its file among the others
    are evaluated every time."""
    patches = tx.telemetry["patches"][patch_start:]
    judged = {p.get("resolved_file") for p in patches}
    resolved_path = next(iter(judged), None)
    if len(judged) != 1 or not resolved_path or len(patches) != len(group.blocks) or not _alone_on(tx, resolved_path, patches):
        return
    timeline = tx.tree.timelines.get(resolved_path)
    _FILE_EVAL_CACHE.put(file_eval_sig, {
        "resolved_path": resolved_path,
        "resolved_disk_hash": tx.tree.disk_hash(resolved_path),
        "patches": patches,
        "deferred_failures": tx.deferred_failures[deferred_start:],
        "transitions": timeline.transitions if timeline else [],
        "final_buffer": timeline.current if timeline else None,
    })
    _note("tier1", stores=1, miss_seconds=time.perf_counter() - started)


# --- Tier 2 ---

def cached_chunk(patch_eval_sig: str) -> Optional[Dict[str, Any]]:
    """A tier-2 hit (a block that applied before on this buffer), or None."""
    started = time.perf_counter()
    chunk = _PATCH_EVAL_CACHE.get(patch_eval_sig)
    hit = chunk is not None and bool(chunk.get("ok"))
    _note("tier2", lookups=1, hits=1 if hit else 0, hit_seconds=(time.perf_counter() - started) if hit else 0.0)
    return chunk if hit else None


def store_chunk(patch_eval_sig: str, new_content: str, apply_stat: str, flags: List[str], started: float) -> None:
    _PATCH_EVAL_CACHE.put(patch_eval_sig, {"ok": True, "new_content": new_content, "apply_stat": apply_stat, "flags": flags})
    _note("tier2", stores=1, miss_seconds=time.perf_counter() - started)
