"""
insetu.core.agent.turn_settlement
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Atomic turn settlement coordinator composing `session_ledger` SQL writers and
`plan_ledger` pure plan reductions. Holds zero SQL writes and zero `ctx.db.commit()`
calls; every settlement runs in exactly one `session_ledger.session_transaction(ctx)`.
"""

import json
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from insetu.core.agent import session_ledger, session_rewind
from insetu.core.agent.session_errors import SessionActionError, SessionNotFoundError
from insetu.core.agent.session_json import parse_json_field as _parse_json_field
from insetu.core.agent.session_turns import turn_is_void
from insetu.core.agent.session_views import load_session_messages_state
from insetu.core.agent.session_heal import (
    heal_and_persist_budget_pause as _heal_budget_pause,
    heal_completed_turn_row as _heal_completed_row,
    heal_ingested_reply_row as _heal_ingested_row,
    heal_paused_turn_row as _heal_paused_row,
    preview_promote_plan as _preview_promote_plan,
    preview_session_plan_and_ws as _preview_plan_ws,
    read_or_heal_session_json as _heal_json,
    record_repair_event_message as _record_repair_event,
)
from insetu.core.agent.plan_ledger import (
    apply_task_manage_to_plan,
    build_promoted_plan_state,
    evaluate_ingested_reply_directives,
    partition_turn_task_directives,
    reconcile_plan_file_ticks_on_disk,
    validate_strict_plan_actions,
)
from insetu.core.agent.step_state import first_open_plan_task
from insetu.core.agent.working_set import (
    plan_has_open_tasks,
    reconcile_working_set_ttl,
    resolve_active_run_pins,
)
from insetu.core.gather.context_assemble import record_affinity_interaction
from insetu.core.gather.query_pack import compile_query_quickpack


def _best_effort_tick_plan_files(
    ctx,
    plan_obj: Optional[Dict[str, Any]],
    *,
    fallback_filepath: str = "",
    files_to_tick: Optional[List[Tuple[str, str, Optional[str]]]] = None,
) -> None:
    """Applies post-commit Markdown plan ticks; failures leave active_plan_json authoritative for next settlement."""
    try:
        reconcile_plan_file_ticks_on_disk(
            ctx,
            plan_obj,
            fallback_filepath=fallback_filepath,
            files_to_tick=files_to_tick,
        )
    except Exception:
        pass


def _rotate_ws_for_next_task(
    ws: List[Dict[str, Any]],
    next_task: Optional[Dict[str, Any]],
    ws_fn=None,
    *,
    plan_obj: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Rotates the session working set on step advance, or releases run pins when the plan has no open tasks remaining."""
    fn = ws_fn or reconcile_working_set_ttl
    if not callable(fn):
        return ws
    if next_task is not None:
        return fn(
            ws,
            active_plan_targets=list(next_task.get("targets") or []),
            active_plan_reads=list(next_task.get("reads") or []),
            run_pins=resolve_active_run_pins(ws, plan_obj),
            sync_run_pins=True,
            advance_turn_age=False,
        )
    if not plan_has_open_tasks(plan_obj):
        return fn(ws, run_pins=[], sync_run_pins=True, advance_turn_age=False)
    return ws


def _best_effort_record_affinity(ctx, files_list: List[str], interaction_type: str, weight: float) -> None:
    """Records Hebbian affinity edges post-commit on a best-effort basis."""
    if len(files_list) < 2:
        return
    try:
        record_affinity_interaction(ctx, files_list, interaction_type=interaction_type, weight=weight)
    except Exception:
        pass


def _apply_envelope_budget_floor(ledger: Dict[str, Any], env: Any) -> None:
    """Preserves any mid-turn ratcheted budget ceiling on `ledger` while applying `env` budget defaults."""
    if env is not None and env.budget_limit_usd:
        ledger["budget_limit_usd"] = max(float(ledger.get("budget_limit_usd") or 0.0), float(env.budget_limit_usd))
    if env is not None and env.budget_step_usd and not ledger.get("budget_step_usd"):
        ledger["budget_step_usd"] = float(env.budget_step_usd)


def _superseded_turn_result(session_id: Optional[str], routine_id: str, routine_result: Dict[str, Any]) -> Dict[str, Any]:
    """The result of a turn that was stopped, or whose prompt was rewound, before it ended: nothing is staged, and commits it made are named."""
    tx_ids = routine_result.get("transaction_ids") or ([routine_result["transaction_id"]] if routine_result.get("transaction_id") else [])
    msg = "This turn was stopped, or its prompt rewound, before it finished: its reply and session changes were not recorded; Bridge commits it made stay in Bridge history."
    return {"message": msg, "artifact": {
        "session_id": session_id, "routine_id": routine_result.get("routine_id", routine_id), "status": "superseded", "superseded": True,
        "message_id": "", "response": "", "unapplied_patches": "", "task_actions": [], "task_manage_actions": [],
        "transaction_ids": list(tx_ids), "committed_files": list(routine_result.get("committed_files") or []), "active_plan": None}}


def _apply_commit_to_plan(
    plan_obj: Optional[Dict[str, Any]],
    tx_id: str,
    *,
    auto_complete: bool,
    fallback_filepath: str,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], Optional[Dict[str, Any]], List[Tuple[str, str, Optional[str]]]]:
    """Plan transition on a Bridge commit: auto-complete closes the active step unless it has a test contract (staged instead)."""
    if not (isinstance(plan_obj, dict) and plan_obj.get("tasks") and plan_obj.get("active_task_id")):
        return plan_obj, None, None, []
    act_id = plan_obj["active_task_id"]
    tested = any(isinstance(t, dict) and t.get("id") == act_id and str(t.get("test_contract") or "").strip() for t in plan_obj["tasks"])
    ops = [{"op": "complete" if auto_complete and not tested else "stage_commit", "task_id": act_id, "transaction_id": tx_id}]
    next_plan, completed_t, next_task, ticks = apply_task_manage_to_plan(
        plan_obj, ops, default_tx_id=tx_id, fallback_filepath=fallback_filepath
    )
    return (next_plan if next_plan is not None else plan_obj), completed_t, next_task, ticks


def settle_completed_turn(
    ctx,
    *,
    session_id: Optional[str],
    s_row: Any,
    user_prompt: str,
    mode: str,
    attached_files: Optional[List[str]],
    read_only_files: Optional[List[str]],
    existing_ws_list: List[Dict[str, Any]],
    existing_web_chat_state: Dict[str, Any],
    updated_summary: str,
    updated_compacted_view: Dict[str, Any],
    routine_result: Dict[str, Any],
    turn_message_id: str = "",
) -> Dict[str, Any]:
    """Atomically settles a completed turn (plan updates, session state, compaction markers, assistant message); writes nothing for a void turn (stopped, or its prompt rewound)."""
    full_response = routine_result.get("response") or ""
    raw_full_response = routine_result.get("raw_response") or full_response
    all_tx_ids = routine_result.get("transaction_ids") or ([routine_result["transaction_id"]] if routine_result.get("transaction_id") else [])
    tx_id = ",".join(all_tx_ids) if all_tx_ids else None
    now = time.time()
    env = routine_result.get("envelope")
    pinned_final = list((env.editable_files if env is not None else None) or attached_files or [])
    readonly_final = list((env.readonly_files if env is not None else None) or read_only_files or [])
    committed_list = list(routine_result.get("committed_files") or [])
    turn_context_uris = pinned_final + readonly_final + committed_list
    turn_tok_map = dict((env.file_token_map if env is not None else {}) or {})
    fetch_ctx_state = (env.get_node("fetch_context") if env is not None else None) or {}
    ctx_est_tok = int(fetch_ctx_state.get("total_tokens_estimated") or 0)
    auto_complete = bool(ctx.settings.get("auto_complete_plan_tasks", False) if hasattr(ctx, "settings") else False)
    pre_plan = env.active_plan if (env is not None and isinstance(env.active_plan, dict) and env.active_plan.get("tasks")) else _preview_plan_ws(ctx, session_id, s_row)[0]
    ops_to_apply, staged_tm_for_ui, cleaned_unapplied = partition_turn_task_directives(
        routine_result.get("unapplied_patches") or raw_full_response or "",
        preset_actions=(env.staged_task_actions if env is not None else None),
        auto_complete=auto_complete,
        active_plan=pre_plan if (isinstance(pre_plan, dict) and pre_plan.get("tasks")) else None,
    )

    active_plan_final: Optional[Dict[str, Any]] = None
    fallback_plan_path = ""
    files_to_tick: List[Tuple[str, str, Optional[str]]] = []
    appended = None
    session_deleted_mid_turn = False
    prompt_superseded = False
    repair_notices: List[str] = []

    with session_ledger.session_transaction(ctx):
        live_row = session_ledger.get_session_row(ctx, session_id) if session_id else None
        if session_id and s_row is not None and live_row is None:
            session_deleted_mid_turn = True
        elif session_id and s_row is None and live_row is None:
            raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
        elif turn_is_void(ctx, turn_message_id):
            prompt_superseded = True
        else:
            effective_row = live_row if live_row is not None else s_row
            base_ws, live_plan, updated_summary, updated_compacted_view, ledger_base, effective_wc_state, repairs = _heal_completed_row(
                ctx, session_id, live_row, effective_row, existing_ws_list, existing_web_chat_state,
                updated_summary, updated_compacted_view, now=now,
            )
            raw_env_plan = env.active_plan if env is not None else None
            if isinstance(raw_env_plan, dict) and raw_env_plan.get("tasks"):
                active_plan_final = dict(raw_env_plan)
                if live_plan.get("plan_filepath") and not active_plan_final.get("plan_filepath"):
                    active_plan_final["plan_filepath"] = live_plan["plan_filepath"]
                    active_plan_final["is_ephemeral"] = False
                    active_plan_final["recommend_file_upgrade"] = False
            else:
                active_plan_final = live_plan if live_plan.get("tasks") else None

            fallback_plan_path = str((effective_row.get("active_plan_path") if effective_row else "") or "")
            default_tx = tx_id or str((effective_row.get("last_transaction_id") if effective_row else "") or "").strip() or None
            completed_by_tm = None
            rotate_target_task = None
            should_rotate = False
            prev_active_id = (first_open_plan_task(active_plan_final) or {}).get("id")
            if ops_to_apply and session_id:
                reduced_plan, completed_by_tm, next_task, tm_ticks = apply_task_manage_to_plan(
                    active_plan_final,
                    ops_to_apply,
                    default_tx_id=default_tx,
                    fallback_filepath=fallback_plan_path,
                )
                if reduced_plan is not None:
                    active_plan_final = reduced_plan
                    files_to_tick.extend(tm_ticks)
                    if completed_by_tm is not None or (next_task or {}).get("id") != prev_active_id:
                        rotate_target_task = next_task
                        should_rotate = True

            if tx_id and completed_by_tm is None:
                active_plan_final, completed_by_tx, next_after_tx, tx_ticks = _apply_commit_to_plan(
                    active_plan_final, tx_id, auto_complete=auto_complete, fallback_filepath=fallback_plan_path
                )
                files_to_tick.extend(tx_ticks)
                if completed_by_tx is not None:
                    rotate_target_task = next_after_tx
                    should_rotate = True

            env_run_pins = list(env.run_pinned_files or []) if env is not None else []
            active_run_pins = resolve_active_run_pins(
                base_ws, active_plan_final, prev_plan=live_plan, env_run_pins=env_run_pins
            )
            surviving_ws = reconcile_working_set_ttl(
                base_ws,
                pinned_this_turn=pinned_final,
                user_pinned_uris=list(attached_files or []),
                referenced_this_turn=readonly_final,
                committed_this_turn=committed_list,
                run_pins=active_run_pins,
                sync_run_pins=True,
                advance_turn_age=True,
            )
            if should_rotate:
                surviving_ws = _rotate_ws_for_next_task(surviving_ws, rotate_target_task, plan_obj=active_plan_final)
            for ws_item in surviving_ws:
                fp_ws = ws_item.get("filepath")
                if fp_ws and fp_ws in turn_tok_map:
                    ws_item["tokens"] = int(turn_tok_map[fp_ws])

            token_ledger = {"prompt_tokens": 0, "completion_tokens": 0, "saved_by_slicing": 0}
            token_ledger.update(ledger_base)
            token_ledger["prompt_tokens"] = int(token_ledger.get("prompt_tokens", 0)) + max(1, (len(user_prompt or "") // 4) + ctx_est_tok)
            token_ledger["completion_tokens"] = int(token_ledger.get("completion_tokens", 0)) + max(1, len(raw_full_response or "") // 4)
            token_ledger["saved_by_slicing"] = int(token_ledger.get("saved_by_slicing", 0)) + int(fetch_ctx_state.get("saved_by_slicing_tokens") or 0)
            if turn_tok_map:
                token_ledger["file_token_map"] = {**(token_ledger.get("file_token_map") or {}), **turn_tok_map}
            _apply_envelope_budget_floor(token_ledger, env)

            ratified_hashes = (env.staged_sent_hashes if env is not None else None) or (env.sent_hashes if env is not None else None) or effective_wc_state.get("sent_hashes") or {}
            final_wc_state = json.dumps(session_ledger.merge_web_chat_state(
                effective_wc_state,
                window_mode=(env.web_chat_window_mode if env is not None else None) or effective_wc_state.get("window_mode") or "same_window",
                sent_hashes=ratified_hashes,
            ))

            asst_snapshot = {
                "mode": routine_result.get("mode", mode),
                "routine_id": routine_result.get("routine_id") or (env.routine_id if env is not None else "workspace_turn"),
                "working_set": surviving_ws,
                "active_plan": active_plan_final,
                "active_plan_path": str((active_plan_final or {}).get("plan_filepath") or fallback_plan_path or "").strip(),
                "sent_hashes": ratified_hashes,
                "execution_trace": (env.execution_trace if env is not None else []) or [],
            }
            session_fields: Dict[str, Any] = {
                "active_job_id": None,
                "updated_at": now,
                "working_set_json": json.dumps(surviving_ws),
                "summary": updated_summary,
                "compacted_view_json": json.dumps(updated_compacted_view),
                "web_chat_state_json": final_wc_state,
                "checkpoint_json": "null",
                "token_ledger_json": json.dumps(token_ledger),
                "active_plan_json": json.dumps(active_plan_final) if (isinstance(active_plan_final, dict) and active_plan_final.get("tasks")) else "{}",
            }
            if tx_id:
                session_fields["last_transaction_id"] = tx_id

            if session_id:
                session_ledger.update_session_fields(ctx, session_id, session_fields)
                session_ledger.mark_messages_compacted(ctx, session_id, updated_compacted_view)
                repair_notices = _record_repair_event(ctx, session_id, repairs, now=now)
            appended = session_ledger.append_session_message(
                ctx,
                session_id or "default",
                "assistant",
                full_response,
                raw_content=raw_full_response,
                transaction_id=tx_id,
                committed_files=committed_list,
                context_uris=turn_context_uris,
                envelope_snapshot=asst_snapshot,
                now=now,
            )

    if prompt_superseded:
        return _superseded_turn_result(session_id, (env.routine_id if env is not None else "") or "workspace_turn", routine_result)
    artifact = {
        "message_id": "" if session_deleted_mid_turn else (appended["message_id"] if appended else f"msg_{int(now)}"),
        "response": full_response,
        "unapplied_patches": cleaned_unapplied if routine_result.get("unapplied_patches") else "",
        "task_manage_actions": staged_tm_for_ui,
        "task_actions": staged_tm_for_ui,
        "mode": routine_result.get("mode", mode),
        "effective_intent": routine_result.get("effective_intent"),
        "transaction_id": routine_result.get("transaction_id"),
        "transaction_ids": all_tx_ids,
        "committed_files": committed_list,
        "execution_trace": (env.execution_trace if env is not None else []) or [],
        "file_token_map": turn_tok_map,
        "out_of_target_warnings": list(routine_result.get("out_of_target_warnings") or []),
        "active_plan": None if session_deleted_mid_turn else active_plan_final,
        "repair_notices": repair_notices,
    }
    if session_deleted_mid_turn:
        return {"message": "Session deleted during turn execution; settlement skipped.", "artifact": artifact}

    _best_effort_tick_plan_files(ctx, active_plan_final, fallback_filepath=fallback_plan_path, files_to_tick=files_to_tick)
    _best_effort_record_affinity(ctx, committed_list, interaction_type="commit", weight=3.0)
    if attached_files:
        _best_effort_record_affinity(ctx, list(attached_files), interaction_type="pin", weight=2.0)
    return {"message": "Turn complete.", "artifact": artifact}


def settle_paused_turn(
    ctx,
    *,
    session_id: Optional[str],
    routine_id: str,
    routine_result: Dict[str, Any],
    existing_ws_list: Optional[List[Dict[str, Any]]] = None,
    existing_web_chat_state: Optional[Dict[str, Any]] = None,
    attached_files: Optional[List[str]] = None,
    read_only_files: Optional[List[str]] = None,
    updated_summary: str = "",
    updated_compacted_view: Optional[Dict[str, Any]] = None,
    turn_message_id: str = "",
) -> Dict[str, Any]:
    """Atomically persists a paused turn (Web-Chat handoff or execution budget checkpoint) in one DB transaction; writes nothing for a void turn (stopped, or its prompt rewound)."""
    now = time.time()
    if routine_result.get("status") == "paused_for_budget":
        checkpoint = routine_result.get("checkpoint") or {}
        budget_repair_notices: List[str] = []
        with session_ledger.session_transaction(ctx):
            prompt_superseded = turn_is_void(ctx, turn_message_id)
            if session_id and not prompt_superseded:
                s_row_b = session_ledger.get_session_row(ctx, session_id)
                if not s_row_b:
                    raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
                budget_repair_notices = _heal_budget_pause(ctx, session_id, s_row_b, updated_summary, updated_compacted_view, checkpoint, now=now)
        if prompt_superseded:
            return _superseded_turn_result(session_id, routine_id, routine_result)
        return {
            "message": routine_result.get("message", "Paused for execution budget checkpoint."),
            "artifact": {
                "session_id": session_id, "routine_id": routine_result.get("routine_id", routine_id),
                "status": "paused_for_budget", "checkpoint": checkpoint,
                "wavefront_index": routine_result.get("wavefront_index", 0), "repair_notices": budget_repair_notices,
            },
        }

    env = routine_result.get("envelope")
    pinned_turn = list((env.editable_files if env is not None else None) or attached_files or [])
    readonly_turn = list((env.readonly_files if env is not None else None) or read_only_files or [])
    const_turn = list(env.constitution_files if env is not None else [])
    env_run_pins = list(env.run_pinned_files or []) if env is not None else []
    active_plan_obj = env.active_plan if env is not None else None
    wc_state = existing_web_chat_state or {}
    pause_wc_mode = (env.web_chat_window_mode if env is not None else None) or wc_state.get("window_mode") or "same_window"
    pause_wc_hashes = (env.sent_hashes if env is not None else None) or wc_state.get("sent_hashes") or {}
    paused_cp_dict = routine_result.get("checkpoint") or {
        "status": "paused_for_user",
        "routine_id": routine_result.get("routine_id", routine_id),
        "routine_title": routine_result.get("routine_title"),
        "pending_handoff": routine_result.get("pending_handoff"),
        "wavefronts": routine_result.get("wavefronts", []),
    }
    pause_repair_notices: List[str] = []
    with session_ledger.session_transaction(ctx):
        prompt_superseded = turn_is_void(ctx, turn_message_id)
        if session_id and not prompt_superseded:
            s_row_p = session_ledger.get_session_row(ctx, session_id)
            if not s_row_p:
                raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
            live_p_ws, prev_paused_plan, updated_summary, updated_compacted_view, p_ledger, p_wc_base, p_repairs = _heal_paused_row(
                ctx, session_id, s_row_p, existing_ws_list or [], updated_summary, updated_compacted_view, now=now,
            )
            paused_run_pins = resolve_active_run_pins(
                live_p_ws, active_plan_obj, prev_plan=prev_paused_plan, env_run_pins=env_run_pins
            )
            paused_ws = reconcile_working_set_ttl(
                live_p_ws,
                pinned_this_turn=pinned_turn,
                user_pinned_uris=list(attached_files or []),
                referenced_this_turn=readonly_turn,
                run_pins=paused_run_pins,
                sync_run_pins=True,
                advance_turn_age=False,
            )
            _apply_envelope_budget_floor(p_ledger, env)
            wc_repaired = any(r["column_name"] == "web_chat_state_json" for r in p_repairs)
            eff_pause_hashes = (p_wc_base.get("sent_hashes") or {}) if (wc_repaired and not pause_wc_hashes) else pause_wc_hashes
            merged_pause_wc = session_ledger.merge_web_chat_state(p_wc_base, window_mode=pause_wc_mode, sent_hashes=eff_pause_hashes)
            pause_fields: Dict[str, Any] = {
                "updated_at": now,
                "working_set_json": json.dumps(paused_ws),
                "summary": updated_summary,
                "compacted_view_json": json.dumps(updated_compacted_view or {}),
                "web_chat_state_json": json.dumps(merged_pause_wc),
                "token_ledger_json": json.dumps(p_ledger),
            }
            if isinstance(active_plan_obj, dict) and active_plan_obj.get("tasks"):
                pause_fields["active_plan_json"] = json.dumps(active_plan_obj)
            elif any(r["column_name"] == "active_plan_json" for r in p_repairs):
                pause_fields["active_plan_json"] = json.dumps(prev_paused_plan) if prev_paused_plan.get("tasks") else "{}"
            session_ledger.update_session_fields(ctx, session_id, pause_fields)
            session_ledger.mark_messages_compacted(ctx, session_id, updated_compacted_view)
            session_ledger.save_session_checkpoint(ctx, session_id, paused_cp_dict, updated_at=now)
            pause_repair_notices = _record_repair_event(ctx, session_id, p_repairs, now=now)
    if prompt_superseded:
        return _superseded_turn_result(session_id, routine_id, routine_result)
    return {
        "message": "Routine paused for Web-Chat handoff.",
        "artifact": {
            "session_id": session_id,
            "routine_id": routine_result.get("routine_id", routine_id),
            "status": "paused_for_user",
            "user_prompt": (env.user_prompt if env is not None else "") or "",
            "pending_handoff": routine_result.get("pending_handoff"),
            "wavefronts": routine_result.get("wavefronts", []),
            "attached_files": pinned_turn,
            "read_only_files": readonly_turn,
            "constitution_files": const_turn,
            "execution_trace": (env.execution_trace if env is not None else []) or [],
            "file_token_map": (env.file_token_map if env is not None else {}) or {},
            "active_plan": active_plan_obj,
            "repair_notices": pause_repair_notices,
        },
    }


def settle_ingested_reply(
    ctx,
    *,
    session_id: str,
    role: str,
    raw_text: str,
    pinned_repos: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Atomically settles an ingested external reply (Quickpack, TASK_MANAGE plan updates, prose message, and checkpoint clear) in one DB transaction."""
    quickpack_info = compile_query_quickpack(ctx, raw_text, pinned_repos=pinned_repos)
    auto_comp = bool(ctx.settings.get("auto_complete_plan_tasks", False) if hasattr(ctx, "settings") else False)
    pre_row = session_ledger.get_session_row(ctx, session_id) if session_id else None
    pre_plan, pre_ws = _preview_plan_ws(ctx, session_id, pre_row)
    ops_to_apply, staged_for_ui, cleaned_patch_text, clean_prose, out_of_target_warnings, ro_err, uri_err = evaluate_ingested_reply_directives(
        raw_text, active_plan=pre_plan, working_set=pre_ws, auto_complete=auto_comp
    )

    fallback_path = ""
    auto_applied_plan = None
    files_to_tick: List[Tuple[str, str, Optional[str]]] = []
    appended = None
    ingest_repair_notices: List[str] = []

    if session_id and (ops_to_apply or clean_prose):
        with session_ledger.session_transaction(ctx):
            s_row = session_ledger.get_session_row(ctx, session_id)
            if not s_row:
                raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
            fallback_path = str(s_row.get("active_plan_path") or "").strip()
            cur_ws, raw_plan, wc_obj, ingest_repair_notices = _heal_ingested_row(ctx, session_id, s_row)
            cur_plan = raw_plan if raw_plan.get("tasks") else None
            cur_hashes = wc_obj.get("sent_hashes") or {}
            mk_snap = lambda ws_v, pl_v: {
                "working_set": list(ws_v),
                "active_plan": pl_v,
                "active_plan_path": str((pl_v or {}).get("plan_filepath") or fallback_path or "").strip(),
                "sent_hashes": dict(cur_hashes),
            }
            pre_snap = mk_snap(cur_ws, cur_plan)
            if ops_to_apply:
                prev_ingest_act = (first_open_plan_task(raw_plan) or {}).get("id")
                next_plan, comp_ingest, next_task, files_to_tick = apply_task_manage_to_plan(
                    raw_plan,
                    ops_to_apply,
                    default_tx_id=str(s_row.get("last_transaction_id") or "").strip() or None,
                    fallback_filepath=fallback_path,
                )
                if next_plan is not None:
                    auto_applied_plan = next_plan
                    cur_plan = next_plan if next_plan.get("tasks") else None
                    if comp_ingest is not None or (next_task or {}).get("id") != prev_ingest_act:
                        cur_ws = _rotate_ws_for_next_task(cur_ws, next_task, plan_obj=auto_applied_plan)
                    session_ledger.set_session_plan_state(ctx, session_id, auto_applied_plan, working_set=cur_ws)
            if clean_prose:
                ingest_snap = pre_snap if role == "user" else mk_snap(cur_ws, cur_plan)
                appended = session_ledger.append_session_message(
                    ctx, session_id, role, clean_prose, raw_content=raw_text, envelope_snapshot=ingest_snap
                )
                if appended:
                    session_ledger.clear_session_checkpoint(ctx, session_id, updated_at=appended["timestamp"])

    common_egress = {
        "quickpack": quickpack_info,
        "task_actions": staged_for_ui,
        "task_manage_actions": staged_for_ui,
        "cleaned_patch_text": cleaned_patch_text,
        "unapplied_patches": cleaned_patch_text,
        "readonly_refusal": ro_err,
        "inexact_uri_refusal": uri_err,
        "out_of_target_warnings": out_of_target_warnings,
        "active_plan": auto_applied_plan,
        "repair_notices": ingest_repair_notices,
    }

    if auto_applied_plan is not None:
        _best_effort_tick_plan_files(ctx, auto_applied_plan, fallback_filepath=fallback_path, files_to_tick=files_to_tick)

    if not clean_prose or not session_id:
        return {
            "status": "success" if (quickpack_info or staged_for_ui or auto_applied_plan) else "skipped",
            "content": "",
            **common_egress,
            "reason": "No conversational prose outside patch/query blocks.",
        }
    if not appended:
        return {"status": "skipped", "content": "", **common_egress}
    return {
        "status": "success",
        "message_id": appended["message_id"],
        "seq": appended["seq"],
        "content": appended["content"],
        "receipt": appended["receipt"],
        **common_egress,
        "timestamp": appended["timestamp"],
    }


def settle_undo(
    ctx,
    *,
    session_id: Optional[str],
    transaction_id: str,
    revert_result: Dict[str, Any],
) -> Dict[str, Any]:
    """Atomically appends the undo receipt message and clears last_transaction_id in one DB transaction."""
    if session_id:
        now = time.time()
        rev_content = f"⏪ Reverted transaction `{transaction_id}`: {revert_result.get('message', 'Files restored.')}"
        with session_ledger.session_transaction(ctx):
            session_ledger.append_session_message(ctx, session_id, "assistant", rev_content, now=now)
            session_ledger.set_session_last_transaction(ctx, session_id, None, updated_at=now)
    return {"status": "success", "transaction_id": transaction_id, "revert": revert_result}


def settle_committed_transaction(
    ctx,
    session_id: Optional[str],
    transaction_id: Optional[str],
    committed_files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Atomically records a committed Bridge transaction (last_transaction_id, working-set TTL, and plan stage/advance) in one DB transaction."""
    clean_sid, clean_tx = str(session_id or "").strip(), str(transaction_id or "").strip()
    if not clean_sid or not clean_tx:
        return {"status": "noop"}

    files_list = list(committed_files or [])
    auto_complete = bool(ctx.settings.get("auto_complete_plan_tasks", False) if hasattr(ctx, "settings") else False)
    plan_obj: Optional[Dict[str, Any]] = None
    fallback_path = ""
    files_to_tick: List[Tuple[str, str, Optional[str]]] = []
    next_task = None
    auto_advanced = False
    commit_repair_notices: List[str] = []

    with session_ledger.session_transaction(ctx):
        s_row = session_ledger.get_session_row(ctx, clean_sid)
        if not s_row:
            raise SessionNotFoundError(f"Session '{clean_sid}' not found.", status_code=404)
        c_repairs: List[Dict[str, Any]] = []
        c_cache: List[Any] = []
        now = time.time()
        existing_ws = _heal_json(ctx, clean_sid, s_row, "working_set_json", [], c_repairs, c_cache, now=now)
        updated_ws = reconcile_working_set_ttl(existing_ws, committed_this_turn=files_list, advance_turn_age=False)
        loaded_plan = _heal_json(ctx, clean_sid, s_row, "active_plan_json", {}, c_repairs, c_cache, now=now)
        plan_obj = loaded_plan if loaded_plan else None

        fallback_path = str(s_row.get("active_plan_path") or "")
        plan_obj, completed_t, next_task, files_to_tick = _apply_commit_to_plan(
            plan_obj, clean_tx, auto_complete=auto_complete, fallback_filepath=fallback_path
        )
        auto_advanced = bool(auto_complete and completed_t is not None)
        if auto_advanced:
            updated_ws = _rotate_ws_for_next_task(updated_ws, next_task, plan_obj=plan_obj)

        session_ledger.set_session_last_transaction(ctx, clean_sid, clean_tx, updated_at=now)
        if isinstance(plan_obj, dict) and plan_obj.get("tasks"):
            session_ledger.set_session_plan_state(ctx, clean_sid, plan_obj, working_set=updated_ws, updated_at=now)
        else:
            no_plan_fields: Dict[str, Any] = {"working_set_json": json.dumps(updated_ws), "updated_at": now}
            if any(r["column_name"] == "active_plan_json" for r in c_repairs):
                no_plan_fields["active_plan_json"] = "{}"
            session_ledger.update_session_fields(ctx, clean_sid, no_plan_fields)
        commit_repair_notices = _record_repair_event(ctx, clean_sid, c_repairs, now=now)

    _best_effort_tick_plan_files(ctx, plan_obj, fallback_filepath=fallback_path, files_to_tick=files_to_tick)
    _best_effort_record_affinity(ctx, files_list, interaction_type="commit", weight=3.0)

    return {
        "status": "success",
        "session_id": clean_sid,
        "transaction_id": clean_tx,
        "active_plan": plan_obj,
        "auto_advanced": auto_advanced,
        "next_task": next_task,
        "repair_notices": commit_repair_notices,
    }


def settle_plan_task_action(
    ctx,
    *,
    session_id: str,
    action: str = "complete_and_advance",
    task_id: Optional[str] = None,
    transaction_id: Optional[str] = None,
    repo: Optional[str] = None,
    task_actions: Optional[List[Dict[str, Any]]] = None,
    reconcile_ws_fn=None,
) -> Dict[str, Any]:
    """Atomically settles plan_task actions (`promote_to_file`, `apply_task_actions`, `complete_and_advance`) with post-commit VFS ticks."""
    if action not in ("promote_to_file", "apply_task_actions", "complete_and_advance"):
        raise SessionActionError(f"Unknown plan_task action '{action}'.", status_code=400)
    if action == "promote_to_file":
        s_row_pre = session_ledger.get_session_row(ctx, session_id)
        if not s_row_pre:
            raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
        plan_pre = _preview_promote_plan(ctx, session_id, s_row_pre)
        if not plan_pre.get("tasks"):
            raise SessionActionError("No active session plan to promote.", status_code=404)
        plan_uri, updated_plan, markdown_body = build_promoted_plan_state(ctx, session_id, plan_pre, repo=repo)
        ctx.vfs.save(plan_uri, markdown_body)
        with session_ledger.session_transaction(ctx):
            live_s = session_ledger.get_session_row(ctx, session_id)
            if not live_s:
                raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
            prom_repairs: List[Dict[str, Any]] = []
            _heal_json(ctx, session_id, live_s, "active_plan_json", {}, prom_repairs, [])
            session_ledger.set_session_plan_state(ctx, session_id, updated_plan, plan_path=plan_uri)
            prom_notices = _record_repair_event(ctx, session_id, prom_repairs)
        return {"status": "success", "plan_filepath": plan_uri, "active_plan": updated_plan, "repair_notices": prom_notices}

    actions = (
        list(task_actions or [])
        if action == "apply_task_actions"
        else [{"op": "complete", "task_id": task_id, "transaction_id": transaction_id}]
    )
    fallback_path, next_plan, completed_task, next_task = "", None, None, None
    files_to_tick: List[Tuple[str, str, Optional[str]]] = []
    pt_repair_notices: List[str] = []

    with session_ledger.session_transaction(ctx):
        s_row = session_ledger.get_session_row(ctx, session_id)
        if not s_row:
            raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
        pt_repairs: List[Dict[str, Any]] = []
        pt_cache: List[Any] = []
        plan_obj = _heal_json(ctx, session_id, s_row, "active_plan_json", {}, pt_repairs, pt_cache)
        if action == "apply_task_actions":
            validate_strict_plan_actions(plan_obj, actions)
        fallback_path = str(s_row.get("active_plan_path") or "")
        next_plan, completed_task, next_task, files_to_tick = apply_task_manage_to_plan(
            plan_obj, actions, default_tx_id=str(s_row.get("last_transaction_id") or "").strip() or None, fallback_filepath=fallback_path,
        )
        if next_plan is None:
            raise SessionActionError("No active session plan.", status_code=404)
        if action == "complete_and_advance" and completed_task is None:
            raise SessionActionError(f"Task '{task_id or ''}' not found in active session plan.", status_code=404)
        existing_ws = _heal_json(ctx, session_id, s_row, "working_set_json", [], pt_repairs, pt_cache)
        existing_ws = _rotate_ws_for_next_task(existing_ws, next_task, ws_fn=reconcile_ws_fn, plan_obj=next_plan)
        session_ledger.set_session_plan_state(ctx, session_id, next_plan, working_set=existing_ws)
        pt_repair_notices = _record_repair_event(ctx, session_id, pt_repairs)

    _best_effort_tick_plan_files(ctx, next_plan, fallback_filepath=fallback_path, files_to_tick=files_to_tick)
    return {"status": "success", "completed_task": completed_task, "next_task": next_task, "active_plan": next_plan, "repair_notices": pt_repair_notices}


def settle_forward_rewind(
    ctx,
    *,
    message_id: Optional[str] = None,
    session_id: Optional[str] = None,
    restore_composer: bool = False,
):
    """Atomically supersedes from message_id onward, appends a rewind event, and restores pre-turn session state in one DB transaction."""
    with session_ledger.session_transaction(ctx):
        return session_rewind.supersede_from_message(
            ctx,
            message_id=message_id,
            session_id=session_id,
            restore_composer=restore_composer,
        )


def settle_prompt_submission(
    ctx,
    *,
    session_id: str,
    is_resume: bool,
    prompt_content: str,
    raw_prompt: str,
    envelope_snapshot: Optional[Dict[str, Any]],
    auto_title: str,
    job_id: str,
    now: float,
    waiting_ids: Sequence[str] = (),
) -> Optional[str]:
    """Atomically appends the user message (for new turns) in place of the waiting prompts it takes in, updates auto-title, and binds active_job_id."""
    user_msg_id: Optional[str] = None
    with session_ledger.session_transaction(ctx):
        session_ledger.delete_waiting_prompts(ctx, session_id, waiting_ids)
        if not is_resume:
            u_msg = session_ledger.append_session_message(
                ctx,
                session_id,
                "user",
                prompt_content,
                raw_content=raw_prompt,
                envelope_snapshot=envelope_snapshot,
                now=now,
            )
            if u_msg:
                user_msg_id = u_msg["message_id"]
            if auto_title:
                session_ledger.update_session_title(ctx, session_id, auto_title)
        session_ledger.set_session_active_job(ctx, session_id, job_id, updated_at=now, clear_checkpoint=(not is_resume))
    return user_msg_id


def reconcile_missed_bridge_commit(ctx, session_id: str, s_row: Any) -> None:
    """Checks bridge_ledger for an unclaimed committed transaction touching this session's active plan targets and settles it."""
    if not s_row:
        return
    plan_obj = _parse_json_field(s_row, "active_plan_json", {})
    if not (plan_obj.get("tasks") and plan_obj.get("active_task_id")):
        return
    if plan_obj.get("pending_commit_tx"):
        return

    act_id = plan_obj.get("active_task_id")
    tracked_files = {
        u
        for t in (plan_obj.get("tasks") or [])
        if isinstance(t, dict) and t.get("id") == act_id and not t.get("completed")
        for u in (t.get("targets") or [])
        if isinstance(u, str) and u
    }
    if not tracked_files:
        return

    excluded_txs = session_ledger.list_all_recorded_session_transactions(ctx)
    for t in (plan_obj.get("tasks") or []):
        if isinstance(t, dict) and t.get("transaction_id"):
            excluded_txs.add(str(t["transaction_id"]).strip())

    missed_tx_id, missed_files = session_ledger.find_unsettled_bridge_commit(
        ctx,
        session_id=session_id, since_ts=float(s_row.get("updated_at") or 0.0),
        tracked_files=tracked_files,
        excluded_tx_ids=excluded_txs,
    )
    if missed_tx_id:
        settle_committed_transaction(ctx, session_id, missed_tx_id, missed_files)


def load_session_state(ctx, session_id: str) -> Dict[str, Any]:
    """Reconciles any missed bridge commit for the session, then hydrates full session state via session_views."""
    s_row = session_ledger.get_session_row(ctx, session_id)
    reconcile_missed_bridge_commit(ctx, session_id, s_row)
    return load_session_messages_state(ctx, session_id)
