"""The Yomama bridge's transaction, as five stages over one transaction object (bridge_transaction):

    parse (bridge_parse) -> resolve (bridge_resolve) -> check (bridge_check) -> apply (bridge_apply) -> commit (bridge_commit)

`execute_bridge_sync` is the entry point (one VFS transaction around the whole batch); `process_sync_transaction` runs
the stages. The stages are surface-neutral: a caller names its surface and the batch's author.
"""
import json
import traceback
from typing import Any, Dict, Optional, Tuple

from insetu.core.protected_changes import set_patch_reader
from insetu.core.utils_core import get_sister_repos, get_workspace_physics
from . import bridge_apply, bridge_check, bridge_commit, bridge_held, bridge_parse, bridge_resolve
from .bridge_cache import (  # noqa: F401 - the bridge's public names, kept where callers import them
    bridge_cache_stats,
    clear_bridge_eval_cache,
    compute_file_eval_signature,
    compute_patch_eval_signature,
    reset_bridge_cache_stats,
)
from .bridge_check import PROTECTED_CONFIRMATION_FLAG, _is_banned_bridge_target  # noqa: F401
from .bridge_syntax import validate_buffer_syntax  # noqa: F401
from .bridge_transaction import BridgeTransaction, BridgeWorkingTree, FileTimeline  # noqa: F401
from .confirmations import machine_confirmation_refusal
from .parser import parse_blocks


def process_sync_transaction(vfs, workspace_id, data, sister_repos, ws_root, return_buffers=False, ctx=None,
                             surface: str = "bridge", author: Optional[str] = None, scratch: bool = False):
    if ctx is None:
        from insetu.core.bridge.engine_bridge import bridge_bp as _bridge_bp
        ctx = _bridge_bp.get_context(workspace_id)
    tx = BridgeTransaction(vfs, workspace_id, data, sister_repos, ws_root, ctx, surface=surface, author=author, scratch=scratch)
    bridge_parse.parse_transaction(tx)
    refusal = machine_confirmation_refusal(data)  # only a person chooses which file a header means
    if refusal:
        tx.telemetry.update({"status": "failed", "can_commit": False, "message": refusal, "error": refusal})
        return (tx.telemetry, {}, []) if return_buffers else tx.telemetry
    try:
        tx.protected_substrings = ctx.emit_merge_list('register_protected_bridge_paths')
    except Exception:
        pass
    try:
        _run_stages(tx)
    except PermissionError as exc:  # an authority check said no (akasa's read gate on a file a machine may not read)
        bridge_apply.report_unreached(tx)
        tx.refuse(f"Refused: {exc}")
    if tx.author == "machine":  # these quote the file encoded, where no scrub finds a secret; only a person's app reads them
        for patch in tx.telemetry["patches"]:
            patch.update(syntax_error=None, actual_anchor=None)
    if return_buffers:
        return tx.telemetry, tx.tree.to_buffer_dict(), tx.deferred_failures
    return tx.telemetry


def _run_stages(tx: BridgeTransaction) -> None:
    for raw_target_file, blocks in tx.groups:
        group = bridge_resolve.resolve_group(tx, raw_target_file, blocks)
        if group is None:
            bridge_apply.report_left_out(tx, raw_target_file, blocks)
            continue
        refusal = bridge_check.header_refusal(tx, group)
        if refusal:
            bridge_check.refuse_header(tx, group.target_file, refusal)
            continue
        if not bridge_held.hold(tx, group):
            bridge_apply.apply_group(tx, group)
    bridge_apply.close_batch(tx)
    bridge_check.close_checks(tx)
    bridge_commit.recheck_disk(tx)
    bridge_check.session_rule(tx)
    bridge_check.marker_rule(tx)
    bridge_check.ask_protected(tx)
    bridge_commit.settle(tx)
    bridge_held.hand_over(tx)


def read_waiting_patch(record: Dict[str, Any]) -> Tuple[Optional[str], str, str]:
    """What a patch that waits for a person does to its file now, as (new text, why it does nothing, what becomes of the
    stored secret). It runs for the person who opened it, on no real file, and leaves no record of its own."""
    from insetu.core.bridge.engine_bridge import bridge_bp as _bridge_bp
    workspace_id, uri = record["workspace_id"], record["filepath"]
    ctx = bridge_held.Unrecorded(_bridge_bp.get_context(workspace_id))
    # the person sees the whole new text, so the bridge needn't ask whether they mean it
    asks = {block.get("id"): {"approved_gate": "EXPANSION_RISK" if str(block.get("search") or "").strip() else "OVERWRITE_EXISTING"}
            for blocks in parse_blocks(record["patch"]).values() for block in blocks}
    data = {"text": record["patch"], "dry_run": True, "resolutions": asks}
    with ctx.vfs as vfs:
        before = vfs.read(uri) or ""
        telemetry, buffers, _failures = process_sync_transaction(
            vfs, workspace_id, data, get_sister_repos(workspace_id), get_workspace_physics(workspace_id)[1],
            return_buffers=True, ctx=ctx, author="person", scratch=True)
    return bridge_held.reading(ctx, telemetry, before, buffers.get(uri, before))


set_patch_reader(read_waiting_patch)


def execute_bridge_sync(workspace_id, data, ctx=None):
    if ctx is None:
        from insetu.core.bridge.engine_bridge import bridge_bp as _bridge_bp
        ctx = _bridge_bp.get_context(workspace_id)
    sister_repos = get_sister_repos(workspace_id)
    _, ws_root = get_workspace_physics(workspace_id)

    try:
        with ctx.vfs as vfs:
            telemetry = process_sync_transaction(vfs, workspace_id, data, sister_repos, ws_root, ctx=ctx)
            return json.dumps(telemetry)
    except Exception:
        return json.dumps({
            "transaction_id": "tx_aborted",
            "mode": "live",
            "status": "failed",
            "can_commit": False,
            "message": f"System processing fault:\n{traceback.format_exc()}",
            "summary": {"total_patches": 0, "resolved": 0, "auto_skipped": 0, "action_required": 0, "failed": 1},
            "patches": []
        })
