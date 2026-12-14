"""The human-only routes for pending protected changes (S8): list, confirm and discard, split out of engine_system.py;
and the protected-change audit log's boot check, run as a background job (standards §5)."""
from typing import TypedDict

import insetu.core.protected_audit as _protected_audit
import insetu.core.protected_changes as _protected_changes
from insetu.core.system.blueprint import system_bp


class ProtectedChangeConfirmPayload(TypedDict):
    change_id: str
    result_hash: str

class ProtectedChangeDiscardPayload(TypedDict):
    change_id: str

@system_bp.route('protected/pending', methods=['GET'], docstring="[sync] Lists changes to protected files that wait for a person's confirmation, each with the file as it is now and whether it changed since the proposal (S8).")
def api_protected_pending(ctx):
    return {"status": "success", "changes": _protected_changes.list_pending()}

@system_bp.route('protected/confirm', methods=['POST'], request_schema=ProtectedChangeConfirmPayload, mcp_expose=False, docstring="[sync] Writes a pending protected change. result_hash must be the hash of the content the person reviewed, and the file must be unchanged since the proposal. Human-only: hidden from MCP and banned in routines (S8).")
def api_protected_confirm(ctx):
    data = ctx.payload or {}
    return _protected_changes.confirm(str(data.get("change_id") or ""), str(data.get("result_hash") or ""))

@system_bp.route('protected/discard', methods=['POST'], request_schema=ProtectedChangeDiscardPayload, mcp_expose=False, docstring="[sync] Drops a pending protected change without writing it. Human-only (S8).")
def api_protected_discard(ctx):
    return _protected_changes.discard(str((ctx.payload or {}).get("change_id") or ""))


@system_bp.on('system_boot')
def check_audit_log_at_boot(**kwargs):
    """Submits the audit log's check as a background job (standards §5: no heavy disk pass on the boot path; segments
    are kept forever, so the check grows with the log)."""
    system_bp.get_context("default").jobs.submit(
        "audit_boot_check", job_category="system_background", generation=_protected_audit.boot_generation()
    )


@system_bp.worker("audit_boot_check")
def audit_boot_check_task(ctx, generation: int = 0):
    _protected_audit.run_boot_check(generation)
