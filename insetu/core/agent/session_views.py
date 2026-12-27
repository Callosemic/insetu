"""Session read-model hydration (`hydrate_session_payload`) and watermarked dual-track history compaction (`compact_session_history`)."""

import json
from typing import Any, Dict, List, Optional, Tuple
import uuid

from insetu.core.agent import session_ledger
from insetu.core.agent.session_json import heal_session_row_in_memory
from insetu.core.agent.working_set import build_message_receipt, scrubbed_message_receipt
from insetu.core.gather.rag_proximity import build_context_file_metrics
from insetu.core.llm.llm_telemetry import resolve_session_budget_state
from insetu.core.system.security_io import collect_workspace_secrets, scrub_outbound_secrets
from insetu.core.topology.engine_topology import discover_constitution_files
from insetu.core.utils_core import InSetuURI

AGENT_COMPACT_HISTORY_ORIGIN = "agent.compact_history"


def hydrate_session_payload(
    ctx,
    session_id: str,
    s_row: Optional[Dict[str, Any]],
    raw_msg_rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Hydrates live messages with grouped superseded rows on rewind events, compaction tiers, working-set metrics, and budget ledger."""
    all_rows_by_id: Dict[str, Dict[str, Any]] = {}
    parsed_rows: List[Dict[str, Any]] = []
    for raw_r in (raw_msg_rows or []):
        m_dict = dict(raw_r)
        raw_ch = m_dict.pop("context_hashes_json", None)
        if raw_ch:
            try:
                parsed_ch = json.loads(raw_ch)
                if isinstance(parsed_ch, dict) and isinstance(parsed_ch.get("__envelope__"), dict):
                    env_snap = parsed_ch["__envelope__"]
                    for k_env in ("mode", "routine_id", "scope", "command_pill", "event_kind"):
                        if env_snap.get(k_env):
                            m_dict[k_env] = env_snap[k_env]
            except Exception:
                pass
        parsed_rows.append(m_dict)
        if m_dict.get("message_id"):
            all_rows_by_id[m_dict["message_id"]] = m_dict

    def _resolve_root_event_id(start_evt_id: str) -> str:
        cur = start_evt_id
        seen = {cur}
        while cur in all_rows_by_id:
            nxt = str(all_rows_by_id[cur].get("superseded_by") or "").strip()
            if not nxt or nxt in seen:
                break
            seen.add(nxt)
            cur = nxt
        return cur

    messages: List[Dict[str, Any]] = []
    superseded_by_event: Dict[str, List[Dict[str, Any]]] = {}
    for m_dict in parsed_rows:
        sup_by = str(m_dict.get("superseded_by") or "").strip()
        if sup_by:
            if m_dict.get("role") != "event":
                root_evt = _resolve_root_event_id(sup_by)
                superseded_by_event.setdefault(root_evt, []).append(m_dict)
        else:
            messages.append(m_dict)

    conv_messages = [m for m in messages if m.get("role") != "event"]
    total_conv = len(conv_messages)
    conv_idx_by_id = {m["message_id"]: idx for idx, m in enumerate(conv_messages)}
    for idx_m, m in enumerate(messages):
        if not m.get("seq"):
            m["seq"] = idx_m + 1
        if not m.get("receipt"):
            m["receipt"] = build_message_receipt(m.get("role") or "user", m.get("content") or "", m.get("transaction_id"))
        if m.get("role") == "event":
            if m.get("event_kind") != "repair":
                grouped = superseded_by_event.get(m["message_id"], [])
                m["superseded_messages"] = grouped
                m["superseded_count"] = len(grouped)
        else:
            c_idx = conv_idx_by_id.get(m["message_id"], idx_m)
            m["compaction_tier"] = "hot" if c_idx >= max(0, total_conv - 4) else ("warm" if c_idx >= max(0, total_conv - 12) else "cold")

    working_set: List[Dict[str, Any]] = []
    token_ledger: Dict[str, Any] = {"prompt_tokens": 0, "completion_tokens": 0, "saved_by_slicing": 0}
    compacted_view: Dict[str, Any] = {"compacted_up_to_seq": 0, "blocks": []}
    checkpoint = None
    active_plan = None
    plan_path, summary = "", ""

    repair_notices: List[str] = []

    def _safe_json(raw_str: Any, default_val: Any) -> Any:
        try:
            return json.loads(raw_str) if raw_str else default_val
        except Exception:
            return default_val

    if s_row:
        healed = heal_session_row_in_memory(s_row, raw_msg_rows or [])
        working_set = healed["working_set"]
        token_ledger.update(healed["token_ledger"])
        compacted_view = healed["compacted_view"]
        raw_plan = healed["active_plan"]
        active_plan = raw_plan if (isinstance(raw_plan, dict) and raw_plan.get("tasks")) else None
        repair_notices = healed["repair_notices"]

        raw_cp = _safe_json(s_row.get("checkpoint_json"), None)
        checkpoint = raw_cp if (isinstance(raw_cp, dict) and (raw_cp.get("status") or raw_cp.get("pending_handoff"))) else None
        if checkpoint and isinstance(checkpoint.get("pending_handoff"), dict):
            ph = checkpoint["pending_handoff"]
            branches = ph.get("branches") if isinstance(ph.get("branches"), list) else [ph]
            for b in [ph, *branches]:
                if not isinstance(b, dict):
                    continue
                for uri_key, chunks_key in (("full_context_uri", "full_context_chunks"), ("workflow_context_uri", "full_context_chunks"), ("delta_context_uri", "delta_context_chunks")):
                    c_uri = b.get(uri_key)
                    if c_uri and isinstance(c_uri, str) and c_uri.startswith("ctx://"):
                        manifest_chunks = ctx.get_manifest_files(c_uri)
                        if manifest_chunks and not ctx.is_context_on_disk(c_uri):
                            ctx.resolve_path(c_uri, must_exist=True, allow_heal=True)
                            manifest_chunks = ctx.get_manifest_files(c_uri)
                        b[chunks_key] = manifest_chunks or [c_uri]
        raw_pp = str(s_row.get("active_plan_path") or "").strip()
        plan_path = raw_pp if (raw_pp and ctx.vfs.read(raw_pp) is not None) else ""
        if active_plan and active_plan.get("plan_filepath") and not plan_path and ctx.vfs.read(str(active_plan["plan_filepath"])) is None:
            active_plan["plan_filepath"] = ""
        summary = "" if "compacted_view_json" in healed["repaired_columns"] else (s_row.get("summary") or "")

    ws_repos = {
        InSetuURI(x.get("filepath", "")).repo
        for x in working_set
        if isinstance(x, dict) and x.get("filepath") and InSetuURI(x["filepath"]).repo
    }
    if plan_path and InSetuURI(plan_path).repo:
        ws_repos.add(InSetuURI(plan_path).repo)
    all_constitution = discover_constitution_files(ctx)
    constitution = ([f for f in all_constitution if InSetuURI(f).repo in ws_repos] if ws_repos else all_constitution) or all_constitution

    pinned_uris = [x.get("filepath") for x in working_set if isinstance(x, dict) and x.get("tier") == "pinned" and x.get("filepath")]
    ref_uris = [x.get("filepath") for x in working_set if isinstance(x, dict) and x.get("tier") == "reference" and x.get("filepath")]
    persisted_tok_map = token_ledger.get("file_token_map") if isinstance(token_ledger.get("file_token_map"), dict) else {}
    existing_tok_map = {
        **{k: int(v) for k, v in persisted_tok_map.items() if int(v or 0) > 0},
        **{x["filepath"]: int(x["tokens"]) for x in working_set if isinstance(x, dict) and x.get("filepath") and int(x.get("tokens") or 0) > 0},
    }
    missing_const = [u for u in constitution if u not in existing_tok_map]
    missing_pinned = [u for u in pinned_uris if u not in existing_tok_map]
    missing_ref = [u for u in ref_uris if u not in existing_tok_map]
    computed_tok_map = (
        build_context_file_metrics(ctx, missing_const, missing_ref, missing_pinned)
        if (missing_const or missing_ref or missing_pinned)
        else {}
    )
    file_token_map = {**computed_tok_map, **existing_tok_map}
    for ws_item in working_set:
        if isinstance(ws_item, dict) and ws_item.get("filepath") in file_token_map:
            ws_item["tokens"] = file_token_map[ws_item["filepath"]]
    all_msg_ts = [float(r.get("timestamp") or 0.0) for r in parsed_rows if float(r.get("timestamp") or 0.0) > 0]
    first_msg_ts = (min(all_msg_ts) - 1.0) if all_msg_ts else -1.0
    token_ledger = resolve_session_budget_state(ctx, session_id, token_ledger, since_ts=first_msg_ts, ratchet=False)
    return {
        "messages": messages, "compacted_view": compacted_view, "working_set": working_set,
        "file_token_map": file_token_map, "token_ledger": token_ledger, "checkpoint": checkpoint,
        "active_plan_path": plan_path, "active_plan": active_plan, "summary": summary,
        "constitution_files": constitution, "repair_notices": repair_notices,
    }


def load_session_messages_state(ctx, session_id: str) -> Dict[str, Any]:
    """Queries chat_sessions and chat_messages via session_ledger and hydrates the read-only session view model."""
    s_row = session_ledger.get_session_row(ctx, session_id)
    raw_rows = session_ledger.list_all_session_messages(ctx, session_id)
    return hydrate_session_payload(ctx, session_id, s_row, raw_rows)


def compact_session_history(
    ctx,
    session_id: str,
    rows: List[Dict[str, Any]],
    existing_summary: str = "",
    compacted_view: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, str]], str, Dict[str, Any]]:
    """Watermarked Dual-Track History Compaction preserving canonical message_id and monotonic seq coordinates."""
    c_view: Dict[str, Any] = dict(compacted_view or {})
    blocks: List[Dict[str, Any]] = list(c_view.get("blocks") or [])
    watermark_seq = int(c_view.get("compacted_up_to_seq") or 0)
    if not rows:
        return [], existing_summary, {"compacted_up_to_seq": watermark_seq, "blocks": blocks}

    secret_values = collect_workspace_secrets(ctx)

    def _scrub(text: str) -> str:
        return scrub_outbound_secrets(text, secret_values)

    norm_msgs: List[Dict[str, Any]] = []
    for idx, r in enumerate(rows):
        if r.get("role") == "event" or (r.get("superseded_by") or ""):
            continue
        content_clean = (r.get("content") or "").strip()
        if not content_clean:
            continue
        seq_val = int(r.get("seq") or (idx + 1))
        mid = str(r.get("message_id") or f"msg_{seq_val}")
        role = str(r.get("role") or "user")
        tx_id = str(r.get("transaction_id") or "")
        rcpt = scrubbed_message_receipt(r, _scrub)
        norm_msgs.append({"message_id": mid, "seq": seq_val, "role": role, "content": content_clean, "receipt": rcpt, "transaction_id": tx_id})

    total_len = len(norm_msgs)
    if total_len <= 4:
        return [{"role": m["role"], "content": m["content"]} for m in norm_msgs], existing_summary, {"compacted_up_to_seq": watermark_seq, "blocks": blocks}

    hot_slice = norm_msgs[-4:]
    warm_slice = norm_msgs[max(0, total_len - 12):-4]
    cold_slice = norm_msgs[:max(0, total_len - 12)]
    uncompacted_cold = [m for m in cold_slice if m["seq"] > watermark_seq]
    if uncompacted_cold:
        helper_mode = str(ctx.settings.get("helper_mode", "ai_assisted") or "ai_assisted").strip().lower()
        compaction_mode = "deterministic" if helper_mode == "deterministic" else "llm_compactor"
        cold_digest = "\n".join(f"[Turn #{m['seq']} · {m['message_id']} · {m['role']}]: {m['receipt']}" for m in uncompacted_cold)
        block_summary_text = cold_digest
        if compaction_mode == "llm_compactor":
            try:
                sum_res = ctx.call(
                    "llm.complete",
                    messages=[{"role": "user", "content": "Condense these conversation turn receipts into a concise architectural summary while preserving key file names, decisions, and [msg_...] reference IDs:\n\n" + cold_digest}],
                    tier="fast",
                    caller_tag=AGENT_COMPACT_HISTORY_ORIGIN,
                    wait=True,
                )
                if isinstance(sum_res, dict) and sum_res.get("text"):
                    block_summary_text = sum_res["text"].strip()
            except Exception:
                block_summary_text = cold_digest
        sum_id = f"sum_{uuid.uuid4().hex[:8]}"
        seq_start, seq_end = uncompacted_cold[0]["seq"], uncompacted_cold[-1]["seq"]
        msg_ids = [m["message_id"] for m in uncompacted_cold]
        blocks.append({"summary_id": sum_id, "seq_range": [seq_start, seq_end], "message_ids": msg_ids, "mode": compaction_mode, "summary_text": block_summary_text})
        watermark_seq = seq_end

    updated_summary = _scrub("\n".join(
        f"[Turns {b.get('seq_range', [0, 0])[0]}..{b.get('seq_range', [0, 0])[1]} · {', '.join((b.get('message_ids') or [])[:4])}]: {b.get('summary_text', '')}"
        for b in blocks if b.get("summary_text")
    ).strip())[-6000:] or existing_summary
    warm_receipts = [f"[Turn #{m['seq']} · {m['message_id']} ({m['role']})]: {m['receipt']}" for m in warm_slice]
    compacted_history: List[Dict[str, str]] = []
    prefix_parts = []
    if updated_summary:
        prefix_parts.append(f"<session_summary>\n{updated_summary}\n</session_summary>\n(Note: Any earlier message can be recalled in full via `<<<<<<< QUERY_CONTEXT` with `msg://<message_id>`.)")
    if warm_receipts:
        prefix_parts.append("Recent Turn Micro-Receipts (Recallable via `msg://<message_id>`):\n" + "\n".join(warm_receipts))
    if prefix_parts:
        compacted_history.append({"role": "user", "content": "\n\n".join(prefix_parts)})
        compacted_history.append({"role": "assistant", "content": "Acknowledged session summary and recallable turn receipts."})
    for hm in hot_slice:
        compacted_history.append({"role": hm["role"], "content": f"[Turn #{hm['seq']} · {hm['message_id']}]\n{hm['content']}"})
    return compacted_history, updated_summary, {"compacted_up_to_seq": watermark_seq, "blocks": blocks}
