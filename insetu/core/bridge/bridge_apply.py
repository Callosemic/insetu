"""The apply stage: a file group's blocks applied in memory, on the transaction's working tree.

Per group: the tier-1 cache; then each block, in order: a directive (bridge_directives), or a SEARCH/REPLACE or
TEXTEDIT block, whose file the resolve stage settles, which passes the expansion-risk gate, uses the tier-2 cache,
and is healed or rebased when it doesn't apply as written; then the group's end-of-file syntax gate and the tier-1
store. A batch that moves content between files is syntax-checked once, at its end (`close_batch`).
"""
import base64
import difflib
import json
import time
from typing import Any, Dict, List

from insetu.core.utils_core import compute_vfs_sha256
from . import bridge_cache
from .bridge_directives import DIRECTIVE_TYPES, apply_directive
from .bridge_fuzzy import (
    apply_block_in_memory,
    locate_closest_window,
    normalize_patch_payload,
    rebase_overlapping_block_in_memory,
)
from .bridge_resolve import BlockResolution, FileGroup, moved_away_match, moved_path_offer, resolve_block
from .bridge_syntax import isolate_syntax_errors
from .bridge_textedit import apply_textedit_in_memory
from .bridge_transaction import BridgeTransaction

_WAITING = ("auto_skipped", "needs_confirmation", "offer_deep_search", "failed")


def _new_patch_tel(tx: BridgeTransaction, group: FileGroup, block: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "cell_id": block.get("id"),
        "patch_index": tx.patch_index_of(block),
        "original_file": group.target_file,
        "resolved_file": None,
        "disk_hash": None,
        "status": "pending",
        "new_text_helps": False,  # only BridgeTransaction.defer says yes
        "resolution_type": None,
        "flags": [],
        "gate": None,
        "candidates": [],
        "syntax_error": None,
        "error_message": None,
        "available_actions": [],
    }


def apply_group(tx: BridgeTransaction, group: FileGroup) -> None:
    """Applies a group's blocks (or replays its tier-1 result) and runs its syntax gate."""
    file_eval_sig = bridge_cache.file_signature(tx, group)
    if bridge_cache.replay_file_result(tx, group, file_eval_sig):
        return
    started = time.perf_counter()
    file_patch_start_idx = len(tx.telemetry["patches"])
    file_def_fail_start_idx = len(tx.deferred_failures)
    touched_in_group: set = set()
    for b_idx, b in enumerate([dict(b) for b in group.blocks]):
        patch_tel = _new_patch_tel(tx, group, b)
        tx.count("total_patches")
        if b.get("malformed"):  # cut off or mistyped: only its author, or a repair, can finish it
            patch_tel.update(status="failed", resolved_file=group.target_file, error_message=b["error"], available_actions=["deselect_patch"])
            tx.defer(patch_tel, group.target_file, group.raw_target_file, b, b_idx, tx.tree.read(group.target_file) or "")
            tx.report(patch_tel, "failed")
        elif any(p.get("target_uri") == group.target_file and p["status"] == "needs_confirmation" for p in tx.telemetry["patches"]):
            patch_tel.update(status="needs_confirmation", resolved_file=group.target_file, available_actions=["deselect_patch"],
                             error_message=f"Waits for the move above, which brings '{group.target_file}' its new text.")
            tx.report(patch_tel, "action_required")
        elif b.get("type", "exact") in DIRECTIVE_TYPES:
            apply_directive(tx, group, b, b_idx, patch_tel, touched_in_group)
        else:
            _apply_text_block(tx, group, b, b_idx, patch_tel, touched_in_group)
    if tx.cross_file:
        return
    isolate_syntax_errors(tx, touched_in_group)
    if file_eval_sig is not None:
        bridge_cache.store_file_result(tx, group, file_eval_sig, file_patch_start_idx, file_def_fail_start_idx, started)


def report_unreached(tx: BridgeTransaction) -> None:
    """The stages stopped at a file this caller may not read: the blocks with no answer yet get theirs."""
    patches = tx.telemetry["patches"]
    answered = {patch["patch_index"] for patch in patches if "cell_id" in patch}
    refused_headers = {patch["original_file"] for patch in patches if "cell_id" not in patch}  # one answer for all their blocks
    for raw_target_file, blocks in tx.groups:
        for block in blocks:
            if raw_target_file not in refused_headers and tx.patch_index_of(block) not in answered:
                tel = _new_patch_tel(tx, FileGroup(raw_target_file, raw_target_file, blocks, {}), block)
                tx.report({**tel, "resolved_file": raw_target_file, "status": "resolved"})
    tx.telemetry["summary"]["total_patches"] = len(patches)


def report_left_out(tx: BridgeTransaction, raw_target_file: str, blocks: List[Dict[str, Any]]) -> None:
    """Blocks for a file the request's `active_files` doesn't name: each one fails, so nothing is written and the answer says why."""
    for block in blocks:
        tel = _new_patch_tel(tx, FileGroup(raw_target_file, raw_target_file, blocks, {}), block)
        tx.count("total_patches")
        tx.report({**tel, "resolved_file": raw_target_file, "status": "failed", "available_actions": ["deselect_patch"], "error_message": block.get("error") or (
            f"Not applied: the request's 'active_files' doesn't name '{raw_target_file}'. Add it, or take this block out of the patch.")}, "failed")


def close_batch(tx: BridgeTransaction) -> None:
    """A batch that moves content between files gets its syntax gate once, over every file it touched."""
    if tx.cross_file and tx.all_touched:
        isolate_syntax_errors(tx, tx.all_touched)


def _apply_text_block(tx: BridgeTransaction, group: FileGroup, b: Dict[str, Any], b_idx: int,
                      patch_tel: Dict[str, Any], touched: set) -> None:
    """A SEARCH/REPLACE or TEXTEDIT block: which file it means, then the change in memory."""
    cell_id = b.get("id")
    cell_res = tx.cell_resolution(cell_id, group.target_file)
    content = tx.tree.read(group.target_file)
    search_str = normalize_patch_payload(b["search"], reference_content=content or "")
    replace_str = normalize_patch_payload(b["replace"], reference_content=content or "")
    r = resolve_block(BlockResolution(tx, group, b, cell_res, patch_tel, search_str, replace_str, content))
    if patch_tel["status"] in _WAITING:
        tx.report(patch_tel)
        return
    resolved_path = r.resolved_path
    if not resolved_path:
        patch_tel["status"] = "failed"
        patch_tel["error_message"] = "Resolution failed."
        tx.report(patch_tel, "failed")
        return
    patch_tel["resolved_file"] = resolved_path
    patch_tel["resolution_type"] = r.resolution_type
    patch_tel["disk_hash"] = tx.tree.disk_hash(resolved_path)
    content = tx.tree.read(resolved_path) or ""
    if _expansion_risk(tx, group, cell_id, patch_tel, search_str, replace_str, content, resolved_path):
        tx.report(patch_tel, "action_required")
        return
    ok, new_content, apply_stat = _apply_in_memory(tx, b, cell_res, patch_tel, resolved_path, content)
    if ok and apply_stat in ("idempotent", "no_op"):
        patch_tel.update({
            "resolved_file": resolved_path,
            "status": "auto_skipped",
            "error_message": (
                "No-Op: The SEARCH and REPLACE blocks are perfectly identical."
                if apply_stat == "no_op"
                else "Already Applied: The target file natively matches the desired state."
            ),
        })
        if apply_stat == "idempotent" and "already_applied" not in patch_tel["flags"]:
            patch_tel["flags"].append("already_applied")
        tx.report(patch_tel, "auto_skipped")
        return
    if not ok:
        _report_apply_failure(tx, group, b, b_idx, patch_tel, resolved_path, content, search_str, replace_str, apply_stat)
        return
    # Record applied chunk in unified FileTimeline for O(1) end-of-file AST validation and ledger commit
    tx.tree.apply_step(resolved_path, new_content, b, patch_tel, group.raw_target_file, b_idx)
    tx.touched(resolved_path, group=touched)
    patch_tel["status"] = "resolved"
    tx.report(patch_tel, "resolved")


def _expansion_risk(tx, group, cell_id, patch_tel, search_str, replace_str, content, resolved_path) -> bool:
    """Patch safety and recursion: a replacement that already holds its search, and is already in the file, waits for
    a person (EXPANSION_RISK); True when it waits. A block that removes code is flagged."""
    is_confirmed_override = tx.gate_approved(cell_id, "EXPANSION_RISK", group.target_file, resolved_path)
    if search_str and search_str != replace_str and search_str in replace_str:
        if replace_str in content and not is_confirmed_override:
            patch_tel["status"] = "needs_confirmation"
            patch_tel["error_message"] = "Expansion Risk: The replacement block already exists in this file and contains the search block. Confirm to apply anyway."
            patch_tel["flags"].append("expansion_risk")
            patch_tel["gate"] = {
                "code": "EXPANSION_RISK",
                "target_uri": resolved_path,
                "reason": "Replacement block already exists in target file.",
            }
            patch_tel["candidates"] = [{"filepath": resolved_path, "score": 1.0, "match_type": "expansion_override"}]
            patch_tel["available_actions"].extend(["approve_gate", "confirm_candidate", "deselect_patch"])
            tx.block_commit()
    elif replace_str and replace_str != search_str and replace_str in search_str:
        patch_tel["flags"].append("code_removal")
    return patch_tel["status"] == "needs_confirmation"


def _apply_in_memory(tx, b, cell_res, patch_tel, resolved_path, content):
    """(ok, new_content, apply_stat): the tier-2 cache, else the block applied, healed or rebased on the original."""
    block_type = b.get("type", "exact")
    input_buf_hash = compute_vfs_sha256(content)
    orig_file_hash = (tx.tree.disk_hash(resolved_path) or "") if tx.tree.rebase_base(resolved_path) is not None else ""
    patch_eval_sig = bridge_cache.compute_patch_eval_signature(
        resolved_path, input_buf_hash, orig_file_hash, b, cell_res, repair_mode=tx.repair_mode
    )
    cached_chunk = None if tx.unrecorded else bridge_cache.cached_chunk(patch_eval_sig)
    if cached_chunk is not None:
        for flg in (cached_chunk.get("flags") or []):
            if flg not in patch_tel["flags"]:
                patch_tel["flags"].append(flg)
        return True, cached_chunk["new_content"], cached_chunk.get("apply_stat", "success")
    started = time.perf_counter()
    if block_type == "textedit":
        ok, new_content, apply_stat = apply_textedit_in_memory(content, dict(b), silent=True)
    else:
        ok, new_content, apply_stat = apply_block_in_memory(
            content, dict(b), silent=True, allow_algorithmic_heal=tx.allow_algo_heal
        )
    orig_base = tx.tree.rebase_base(resolved_path)  # only the file's own disk text, never a moved-away or overwritten one
    if not ok and tx.allow_algo_heal and block_type != "textedit" and orig_base and orig_base != content:
        ok_reb, reb_content, reb_stat = rebase_overlapping_block_in_memory(orig_base, content, dict(b), silent=True)
        if ok_reb:
            ok, new_content, apply_stat = True, reb_content, reb_stat
            if reb_stat == "overlap_rebased":
                patch_tel["resolution_type"] = "overlap_rebased"
                if "rebased_overlap" not in patch_tel["flags"]:
                    patch_tel["flags"].append("rebased_overlap")
    if ok:
        if apply_stat == "sandwich_healed" and "sandwich_healed" not in patch_tel["flags"]:
            patch_tel["flags"].append("sandwich_healed")
        if not tx.unrecorded:
            bridge_cache.store_chunk(patch_eval_sig, new_content, apply_stat, list(patch_tel["flags"]), started)
    return ok, new_content, apply_stat


def _report_apply_failure(tx, group, b, b_idx, patch_tel, resolved_path, content, search_str, replace_str, apply_stat):
    """A block that didn't apply waits for a person: the moved path, when a reused name explains it (guarded), an
    ambiguous anchor, or the closest window of the file (offered as a snap target when it is close enough)."""
    chain = moved_away_match(tx, b, resolved_path)
    if chain:
        patch_tel.update(moved_path_offer(chain, "File", reused=True))
        patch_tel["available_actions"].append("deselect_patch")  # rewritten in place, never a recorded choice
        tx.report(patch_tel, "action_required")
        return
    if isinstance(apply_stat, str) and apply_stat.startswith("ambiguous:"):
        amb_lines = apply_stat.split(":", 1)[1]
        patch_tel.update({
            "resolved_file": resolved_path,
            "status": "needs_confirmation",
            "resolution_type": "ambiguous_anchor",
            "ambiguous_lines": [int(x.strip()) for x in amb_lines.split(",") if x.strip().isdigit()],
            "error_message": f"Ambiguous Search Anchor: SEARCH block matched multiple locations in '{resolved_path}' (lines {amb_lines}). Add 1-2 lines of surrounding context to disambiguate.",
            "flags": ["ambiguous_anchor"],
            "available_actions": ["deselect_patch"],
        })
    else:
        search_lines = search_str.replace('\r\n', '\n').replace('\xa0', ' ').split('\n')
        replace_lines = replace_str.replace('\r\n', '\n').replace('\xa0', ' ').split('\n')
        file_lines = content.replace('\r\n', '\n').replace('\xa0', ' ').split('\n')
        win_info = locate_closest_window(
            file_lines,
            search_lines,
            replace_lines=replace_lines,
            symbol_hint=b.get("symbol") or b.get("target_symbol"),
        )
        actual_lines = win_info["actual_lines"]
        diff = list(difflib.ndiff(search_lines, actual_lines))
        err_b64 = base64.b64encode(("\n".join(diff)).encode('utf-8')).decode('utf-8')
        # Only allow deterministic 'Snap Anchor to Disk' (heal_anchor) when the closest candidate
        # window shares genuine structural similarity (>= 0.65) and at least one non-trivial line match,
        # preventing single-brace coincidences from snapping onto unrelated code blocks.
        sim_ratio = win_info["similarity_ratio"]
        unclear = apply_stat == "unclear_indentation"
        can_snap_anchor = sim_ratio >= 0.65 and bool(actual_lines) and not unclear
        anchor_b64 = (
            base64.b64encode(("\n".join(actual_lines)).encode('utf-8')).decode('utf-8')
            if can_snap_anchor
            else None
        )
        patch_tel.update({
            "resolved_file": resolved_path,
            "status": "needs_confirmation",
            "resolution_type": "anchor_failed",
            "error_message": (
                "The lines of this TEXTEDIT aren't indented as the file's are, so where its new line goes can't be told. "
                "Send it again from the start of its first line, with the file's own indentation."
                if unclear
                else "Search anchor failed to match existing file closely enough to snap automatically."
                if not can_snap_anchor
                else "Search anchor failed to match existing file exactly."
            ),
            "syntax_error": err_b64,
            "actual_anchor": anchor_b64,
        })
        if can_snap_anchor:
            patch_tel["available_actions"].append("heal_anchor")
        patch_tel["available_actions"].extend(["deselect_patch", "offer_deep_search"])
    tx.defer(patch_tel, resolved_path, group.raw_target_file, b, b_idx, content)
    tx.report(patch_tel, "action_required")
    tx.ctx.emit_background('bridge_error', filepath=resolved_path, error_type='patch_failed', details=patch_tel["error_message"], file_content=content, patch_payload=json.dumps(b))
