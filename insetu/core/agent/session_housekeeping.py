"""
insetu.core.agent.session_housekeeping
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Atomic session CRUD and job-binding settlements extracted from `turn_settlement.py` (Wave 3.6).
Holds zero SQL writes and zero `ctx.db.commit()` calls; every helper runs inside one
`session_ledger.session_transaction(ctx)`.
"""

from typing import Any, Dict, Optional

from insetu.core.agent import session_ledger
from insetu.core.agent.session_heal import read_or_heal_session_json, record_repair_event_message


def settle_create_session(ctx, session_id: str, title: str) -> Dict[str, Any]:
    """Creates a new session in one DB transaction."""
    with session_ledger.session_transaction(ctx):
        rec = session_ledger.create_session_record(ctx, session_id, title)
    return {"status": "success", "session_id": rec["session_id"], "title": rec["title"]}


def settle_rename_session(ctx, session_id: str, title: str) -> Dict[str, Any]:
    """Renames a session in one DB transaction; raises SessionNotFoundError if missing."""
    with session_ledger.session_transaction(ctx):
        rec = session_ledger.rename_session_record(ctx, session_id, title)
    return {"status": "success", **rec}


def settle_archive_session(ctx, session_id: str, archived: Optional[bool] = None) -> Dict[str, Any]:
    """Archives or unarchives a session in one DB transaction; raises SessionNotFoundError if missing."""
    with session_ledger.session_transaction(ctx):
        rec = session_ledger.archive_session_record(ctx, session_id, archived=archived)
    return {"status": "success", **rec}


def settle_delete_session(ctx, session_id: str) -> Dict[str, Any]:
    """Deletes a session and its messages in one DB transaction."""
    with session_ledger.session_transaction(ctx):
        return session_ledger.delete_session_record(ctx, session_id)


def settle_cancel_turn(ctx, session_id: str) -> None:
    """Clears active_job_id and checkpoint_json on cancel in one DB transaction."""
    with session_ledger.session_transaction(ctx):
        session_ledger.clear_session_active_job(ctx, session_id, clear_checkpoint=True)


def settle_bind_active_job(
    ctx,
    *,
    session_id: str,
    job_id: str,
    expected_current: Optional[str] = None,
    now: Optional[float] = None,
) -> None:
    """Binds a dispatched background job_id onto chat_sessions in one DB transaction without overwriting a faster settlement."""
    with session_ledger.session_transaction(ctx):
        session_ledger.set_session_active_job(
            ctx,
            session_id,
            job_id,
            updated_at=now,
            expected_current=expected_current,
        )


def settle_budget_ratchet(ctx, session_id: str, resolved_budget: Dict[str, Any]) -> None:
    """Persists a ratcheted session budget ceiling in one DB transaction, quarantining corrupt stored token_ledger_json first."""
    with session_ledger.session_transaction(ctx):
        s_row = session_ledger.get_session_row(ctx, session_id)
        repairs = []
        if s_row:
            read_or_heal_session_json(ctx, session_id, s_row, "token_ledger_json", {}, repairs, [])
        session_ledger.set_session_token_ledger(ctx, session_id, resolved_budget)
        if repairs:
            record_repair_event_message(ctx, session_id, repairs)


def settle_worker_error(ctx, session_id: Optional[str]) -> None:
    """Clears active_job_id on worker exception in one DB transaction."""
    if not session_id:
        return
    with session_ledger.session_transaction(ctx):
        session_ledger.clear_session_active_job(ctx, session_id)
