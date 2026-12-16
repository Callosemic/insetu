"""Append-only forward-rewind orchestration composing session_ledger SQL helpers and session_json D1 healing."""

import json
import time
from typing import Any, Dict, List, Optional

from insetu.core.agent import session_ledger
from insetu.core.agent.session_errors import SessionNotFoundError, SessionRewindError
from insetu.core.agent.session_heal import read_or_heal_session_json, record_repair_event_message


def supersede_from_message(
    ctx,
    message_id: Optional[str] = None,
    *,
    session_id: Optional[str] = None,
    restore_composer: bool = False,
) -> Dict[str, Any]:
    """
    Append-only forward rewind (non-committing, called inside session_transaction):
    - Marks the target live message and every later live message in the session with `superseded_by = <event_id>`.
    - Appends a `role='event'` row with the restored `__envelope__` snapshot and monotonic `seq`.
    - Invalidates overlapping cold compaction blocks, heals corrupt `compacted_view_json`/`web_chat_state_json`
      via D1 quarantine + repair event, and restores session state.
    - Raises `SessionRewindError` on missing, superseded, mismatched, or event targets so the transaction rolls back.
    """
    req_mid = str(message_id or "").strip()
    req_sid = str(session_id or "").strip()
    target = None
    if req_mid:
        target = session_ledger.get_message_by_id(ctx, req_mid)
        if target and req_sid and target["session_id"] != req_sid:
            raise SessionRewindError(
                f"Message '{req_mid}' does not belong to session '{req_sid}'.",
                status_code=400,
            )
    elif req_sid:
        latest = session_ledger.get_latest_live_user_message(ctx, req_sid)
        if latest and latest.get("message_id"):
            target = session_ledger.get_message_by_id(ctx, str(latest["message_id"]))
    if not target or (target.get("superseded_by") or ""):
        err_msg = (
            f"Message '{req_mid}' not found."
            if req_mid
            else f"No live user message found in session '{req_sid}'."
        )
        raise SessionRewindError(err_msg, status_code=404)
    if target.get("role") == "event":
        raise SessionRewindError(
            f"Rewind event '{target['message_id']}' cannot itself be rewound.",
            status_code=400,
        )

    message_id = target["message_id"]
    session_id = target["session_id"]
    target_seq = int(target["seq"] or 0)
    target_ts = float(target["timestamp"] or 0.0)
    raw_content_str = str(target["content"] or "")
    target_snap: Dict[str, Any] = {}
    if target.get("role") == "user":
        try:
            parsed_ch = json.loads(target["context_hashes_json"] or "{}")
            if isinstance(parsed_ch, dict) and isinstance(parsed_ch.get("__envelope__"), dict):
                target_snap = parsed_ch["__envelope__"]
        except Exception:
            target_snap = {}

    live_msgs = session_ledger.list_live_session_messages(ctx, session_id, include_events=True)
    is_at_or_after = (
        (lambda r: int(r.get("seq") or 0) >= target_seq)
        if target_seq > 0
        else (lambda r: float(r.get("timestamp") or 0.0) >= target_ts)
    )
    tail_rows = [r for r in live_msgs if is_at_or_after(r)]
    prior_rows = [r for r in reversed(live_msgs) if not is_at_or_after(r)]

    superseded_ids = [r["message_id"] for r in tail_rows if r.get("message_id")]
    if message_id not in superseded_ids:
        superseded_ids.append(message_id)
    superseded_set = set(superseded_ids)

    now = time.time()
    s_row = session_ledger.get_session_row(ctx, session_id)
    if not s_row:
        raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
    repairs: List[Dict[str, Any]] = []
    heal_cache: List[Any] = []
    new_summary = (s_row.get("summary") or "")
    c_view = read_or_heal_session_json(
        ctx, session_id, s_row, "compacted_view_json", {"compacted_up_to_seq": 0, "blocks": []}, repairs, heal_cache, now=now
    )
    if any(r["column_name"] == "compacted_view_json" for r in repairs):
        new_summary = ""
    read_or_heal_session_json(ctx, session_id, s_row, "working_set_json", [], repairs, heal_cache, now=now)
    read_or_heal_session_json(ctx, session_id, s_row, "active_plan_json", {}, repairs, heal_cache, now=now)

    blocks = list(c_view.get("blocks") or [])
    hit_indexes = [
        i for i, b in enumerate(blocks)
        if any(mid in superseded_set for mid in (b.get("message_ids") or []))
        or (target_seq > 0 and len(b.get("seq_range") or []) >= 2 and int(b["seq_range"][1]) >= target_seq)
    ]
    if hit_indexes:
        first_hit = hit_indexes[0]
        kept_blocks = blocks[:first_hit]
        released_ids = [
            mid for b in blocks[first_hit:] for mid in (b.get("message_ids") or [])
        ]
        new_watermark = max((int(b.get("seq_range", [0, 0])[1]) for b in kept_blocks), default=0)
        new_summary = "\n".join(b.get("summary_text", "") for b in kept_blocks if b.get("summary_text")).strip()
        c_view["blocks"] = kept_blocks
        c_view["compacted_up_to_seq"] = new_watermark
        ids_to_clear = list(dict.fromkeys(released_ids + superseded_ids))
        session_ledger.clear_messages_compacted_into(ctx, session_id, ids_to_clear)

    prior_snap: Dict[str, Any] = {}
    for p_row in prior_rows:
        raw_pch = p_row.get("context_hashes_json")
        if not raw_pch:
            continue
        try:
            p_ch = json.loads(raw_pch)
            if isinstance(p_ch, dict) and isinstance(p_ch.get("__envelope__"), dict):
                prior_snap = p_ch["__envelope__"]
                break
        except Exception:
            continue

    restored_ws = (
        target_snap.get("working_set")
        if isinstance(target_snap.get("working_set"), list)
        else (prior_snap.get("working_set") if isinstance(prior_snap.get("working_set"), list) else [])
    )
    restored_plan = (
        target_snap.get("active_plan")
        if "active_plan" in target_snap
        else prior_snap.get("active_plan")
    )
    valid_restored_plan = restored_plan if (isinstance(restored_plan, dict) and restored_plan.get("tasks")) else None
    if "active_plan_path" in target_snap:
        restored_plan_path = str(target_snap.get("active_plan_path") or "").strip()
    elif valid_restored_plan and valid_restored_plan.get("plan_filepath"):
        restored_plan_path = str(valid_restored_plan["plan_filepath"]).strip()
    elif "active_plan" not in target_snap and "active_plan_path" in prior_snap:
        restored_plan_path = str(prior_snap.get("active_plan_path") or "").strip()
    else:
        restored_plan_path = ""
    plan_json_out = json.dumps(valid_restored_plan) if valid_restored_plan else "{}"

    restored_wc_hashes = (
        target_snap.get("sent_hashes")
        if isinstance(target_snap.get("sent_hashes"), dict)
        else (prior_snap.get("sent_hashes") if isinstance(prior_snap.get("sent_hashes"), dict) else {})
    )
    wc_base = read_or_heal_session_json(ctx, session_id, s_row, "web_chat_state_json", {}, repairs, heal_cache, now=now)
    restored_wc_state = session_ledger.merge_web_chat_state(wc_base, sent_hashes=restored_wc_hashes)
    restored_wc_state.setdefault("window_mode", "same_window")
    if "last_handoff_test_ts" in target_snap:
        restored_wc_state["last_handoff_test_ts"] = float(target_snap["last_handoff_test_ts"] or 0.0)
        restored_wc_state["last_handoff_test_run_id"] = str(target_snap.get("last_handoff_test_run_id") or "")
    elif "last_handoff_test_ts" in prior_snap:
        restored_wc_state["last_handoff_test_ts"] = float(prior_snap["last_handoff_test_ts"] or 0.0)
        restored_wc_state["last_handoff_test_run_id"] = str(prior_snap.get("last_handoff_test_run_id") or "")
    else:
        restored_wc_state.pop("last_handoff_test_ts", None)
        restored_wc_state.pop("last_handoff_test_run_id", None)

    last_surviving_tx = next(
        (str(r["transaction_id"]) for r in prior_rows if str(r.get("transaction_id") or "").strip()),
        None,
    )

    restored_mode = str(target_snap.get("mode") or prior_snap.get("mode") or "auto")
    restored_routine_id = str(target_snap.get("routine_id") or prior_snap.get("routine_id") or "workspace_turn")
    restored_scope = str(target_snap.get("scope") or prior_snap.get("scope") or "")
    clean_prompt_text = str(target_snap.get("prompt_clean") or raw_content_str)

    event_snapshot = {
        "mode": restored_mode,
        "routine_id": restored_routine_id,
        "scope": restored_scope,
        "working_set": restored_ws,
        "active_plan": valid_restored_plan,
        "active_plan_path": restored_plan_path,
        "sent_hashes": restored_wc_hashes,
        "rewound_to_message_id": message_id,
        "superseded_count": len(superseded_ids),
    }
    event_row = session_ledger.append_session_message(
        ctx,
        session_id,
        "event",
        f"Rewound to before #{target_seq or 1}",
        envelope_snapshot=event_snapshot,
        now=now,
    )
    event_id = event_row["message_id"]

    session_ledger.mark_messages_superseded(ctx, session_id, event_id, superseded_ids)
    rewind_repair_notices = record_repair_event_message(ctx, session_id, repairs, now=now)

    session_ledger.update_session_fields(
        ctx,
        session_id,
        {
            "active_job_id": None,
            "checkpoint_json": "null",
            "last_transaction_id": last_surviving_tx,
            "summary": new_summary,
            "compacted_view_json": json.dumps(c_view),
            "working_set_json": json.dumps(restored_ws),
            "active_plan_path": restored_plan_path,
            "active_plan_json": plan_json_out,
            "web_chat_state_json": json.dumps(restored_wc_state),
            "updated_at": now,
        },
    )

    result: Dict[str, Any] = {
        "status": "success",
        "session_id": session_id,
        "event_id": event_id,
        "event_seq": event_row["seq"],
        "rewound_to_message_id": message_id,
        "restore_composer": bool(restore_composer),
        "superseded_count": len(superseded_ids),
        "working_set": restored_ws,
        "active_plan": valid_restored_plan,
        "repair_notices": rewind_repair_notices,
    }
    if restore_composer:
        result.update({
            "prompt_text": clean_prompt_text,
            "mode": restored_mode,
            "routine_id": restored_routine_id,
            "scope": restored_scope,
        })
    return result
