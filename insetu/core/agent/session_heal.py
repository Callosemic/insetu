"""Write-side quarantine recording, repair event emission, and per-settlement heal orchestration for chat_sessions columns (D1)."""

import json
from typing import Any, Dict, List, Optional, Tuple

from insetu.core.agent import session_ledger
from insetu.core.agent.session_json import (
    heal_field_in_memory,
    parse_strict_json_field,
)


def read_or_heal_session_json(
    ctx,
    session_id: Optional[str],
    row: Optional[Dict[str, Any]],
    column_name: str,
    default: Any,
    repairs: List[Dict[str, Any]],
    msg_cache: Optional[List[Any]] = None,
    *,
    now: Optional[float] = None,
) -> Any:
    """Inside a write transaction: strictly parses `column_name`; on corruption quarantines raw bytes in agent.db and restores from snapshot."""
    raw = row.get(column_name) if row else None
    val, err = parse_strict_json_field(raw, default)
    if err is None:
        return val
    if msg_cache is not None and len(msg_cache) == 1:
        msg_rows = msg_cache[0]
    else:
        msg_rows = session_ledger.list_live_session_messages(ctx, session_id or "", role="assistant") if session_id else []
        if msg_cache is not None:
            msg_cache.append(msg_rows)
    restored, repair = heal_field_in_memory(row, column_name, default, msg_rows)
    if repair is not None:
        if session_id:
            session_ledger.insert_quarantine_record(
                ctx,
                session_id,
                column_name=repair["column_name"],
                raw_value=repair["raw_value"],
                error_message=repair["error_message"],
                restored_from_msg_id=repair["restored_from_msg_id"],
                restored_from_seq=repair["restored_from_seq"],
                now=now,
            )
        repairs.append(repair)
    return restored


def record_repair_event_message(
    ctx,
    session_id: Optional[str],
    repairs: List[Dict[str, Any]],
    *,
    now: Optional[float] = None,
) -> List[str]:
    """Appends one `role='event'` notice message (`event_kind='repair'`) inside the open transaction when any JSON field was healed."""
    if not repairs:
        return []
    notices = [r["notice"] for r in repairs if r.get("notice")]
    if session_id and notices:
        session_ledger.append_session_message(
            ctx,
            session_id,
            "event",
            "Session repair: " + " ".join(notices),
            envelope_snapshot={"event_kind": "repair"},
            now=now,
        )
    return notices


def heal_completed_turn_row(
    ctx,
    session_id: Optional[str],
    live_row: Optional[Dict[str, Any]],
    effective_row: Optional[Dict[str, Any]],
    existing_ws_list: List[Dict[str, Any]],
    existing_web_chat_state: Dict[str, Any],
    updated_summary: str,
    updated_compacted_view: Dict[str, Any],
    *,
    now: float,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], str, Dict[str, Any], Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    """Reads and heals all JSON columns for `settle_completed_turn` inside its write transaction."""
    repairs: List[Dict[str, Any]] = []
    cache: List[Any] = []
    base_ws = (
        read_or_heal_session_json(ctx, session_id, live_row, "working_set_json", [], repairs, cache, now=now)
        if (live_row is not None and live_row.get("working_set_json"))
        else existing_ws_list
    )
    live_plan = read_or_heal_session_json(ctx, session_id, effective_row, "active_plan_json", {}, repairs, cache, now=now)
    read_or_heal_session_json(
        ctx, session_id, effective_row, "compacted_view_json", {"compacted_up_to_seq": 0, "blocks": []}, repairs, cache, now=now
    )
    ledger_base = read_or_heal_session_json(ctx, session_id, effective_row, "token_ledger_json", {}, repairs, cache, now=now)
    effective_wc = (
        read_or_heal_session_json(ctx, session_id, live_row, "web_chat_state_json", {}, repairs, cache, now=now)
        if live_row is not None
        else session_ledger.merge_web_chat_state(existing_web_chat_state)
    )
    return base_ws, live_plan, updated_summary, updated_compacted_view, ledger_base, effective_wc, repairs


def heal_paused_turn_row(
    ctx,
    session_id: Optional[str],
    s_row_p: Optional[Dict[str, Any]],
    existing_ws_list: List[Dict[str, Any]],
    updated_summary: str,
    updated_compacted_view: Optional[Dict[str, Any]],
    *,
    now: float,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], str, Optional[Dict[str, Any]], Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    """Reads and heals all JSON columns for `settle_paused_turn` inside its write transaction."""
    repairs: List[Dict[str, Any]] = []
    cache: List[Any] = []
    live_ws = (
        read_or_heal_session_json(ctx, session_id, s_row_p, "working_set_json", [], repairs, cache, now=now)
        if (s_row_p is not None and s_row_p.get("working_set_json"))
        else list(existing_ws_list or [])
    )
    prev_plan = read_or_heal_session_json(ctx, session_id, s_row_p, "active_plan_json", {}, repairs, cache, now=now)
    read_or_heal_session_json(
        ctx, session_id, s_row_p, "compacted_view_json", {"compacted_up_to_seq": 0, "blocks": []}, repairs, cache, now=now
    )
    p_ledger = read_or_heal_session_json(ctx, session_id, s_row_p, "token_ledger_json", {}, repairs, cache, now=now)
    p_wc_base = read_or_heal_session_json(ctx, session_id, s_row_p, "web_chat_state_json", {}, repairs, cache, now=now)
    return live_ws, prev_plan, updated_summary, updated_compacted_view, p_ledger, p_wc_base, repairs


def heal_ingested_reply_row(
    ctx,
    session_id: str,
    s_row: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Any], List[str]]:
    """Reads, heals, and persists repaired JSON columns for `settle_ingested_reply` inside its write transaction."""
    repairs: List[Dict[str, Any]] = []
    cache: List[Any] = []
    cur_ws = read_or_heal_session_json(ctx, session_id, s_row, "working_set_json", [], repairs, cache)
    raw_plan = read_or_heal_session_json(ctx, session_id, s_row, "active_plan_json", {}, repairs, cache)
    wc_obj = read_or_heal_session_json(ctx, session_id, s_row, "web_chat_state_json", {}, repairs, cache)
    notices: List[str] = []
    if repairs:
        session_ledger.update_session_fields(ctx, session_id, {
            "working_set_json": json.dumps(cur_ws),
            "active_plan_json": json.dumps(raw_plan) if raw_plan.get("tasks") else "{}",
            "web_chat_state_json": json.dumps(wc_obj),
        })
        notices = record_repair_event_message(ctx, session_id, repairs)
    return cur_ws, raw_plan, wc_obj, notices


def preview_session_plan_and_ws(
    ctx,
    session_id: Optional[str],
    row: Optional[Dict[str, Any]],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Lazily heals active_plan_json and working_set_json in memory before pre-transaction scope/directive checks."""
    if not row:
        return {}, []
    cache: List[Any] = []

    def _lazy() -> List[Dict[str, Any]]:
        if not cache:
            cache.append(session_ledger.list_live_session_messages(ctx, session_id, role="assistant") if session_id else [])
        return cache[0]

    plan_v, _ = heal_field_in_memory(row, "active_plan_json", {}, _lazy)
    ws_v, _ = heal_field_in_memory(row, "working_set_json", [], _lazy)
    return plan_v, ws_v


def heal_and_persist_budget_pause(
    ctx,
    session_id: str,
    s_row: Dict[str, Any],
    updated_summary: str,
    updated_compacted_view: Optional[Dict[str, Any]],
    checkpoint: Dict[str, Any],
    *,
    now: float,
) -> List[str]:
    """Heals corrupt compacted_view_json and web_chat_state_json before persisting a paused_for_budget checkpoint."""
    repairs: List[Dict[str, Any]] = []
    cache: List[Any] = []
    healed_cv = read_or_heal_session_json(
        ctx, session_id, s_row, "compacted_view_json", {"compacted_up_to_seq": 0, "blocks": []}, repairs, cache, now=now
    )
    healed_wc = read_or_heal_session_json(ctx, session_id, s_row, "web_chat_state_json", {}, repairs, cache, now=now)
    fields: Dict[str, Any] = {}
    if updated_summary or updated_compacted_view:
        fields["summary"] = updated_summary
        fields["compacted_view_json"] = json.dumps(updated_compacted_view or {})
    elif any(r["column_name"] == "compacted_view_json" for r in repairs):
        fields["summary"] = ""
        fields["compacted_view_json"] = json.dumps(healed_cv)
    if any(r["column_name"] == "web_chat_state_json" for r in repairs):
        fields["web_chat_state_json"] = json.dumps(healed_wc)
    if fields:
        session_ledger.update_session_fields(ctx, session_id, fields)
    if updated_summary or updated_compacted_view:
        session_ledger.mark_messages_compacted(ctx, session_id, updated_compacted_view)
    session_ledger.save_session_checkpoint(ctx, session_id, checkpoint, updated_at=now)
    return record_repair_event_message(ctx, session_id, repairs, now=now)


def preview_promote_plan(ctx, session_id: str, s_row_pre: Dict[str, Any]) -> Dict[str, Any]:
    """Heals `active_plan_json` in memory before `promote_to_file` VFS save so corrupt JSON never 500s."""
    val, err = parse_strict_json_field(s_row_pre.get("active_plan_json"), {})
    if err is None:
        return val
    msg_rows = session_ledger.list_live_session_messages(ctx, session_id, role="assistant")
    restored, _ = heal_field_in_memory(s_row_pre, "active_plan_json", {}, msg_rows)
    return restored if isinstance(restored, dict) else {}
