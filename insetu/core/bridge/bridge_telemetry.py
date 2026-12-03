"""
insetu.core.bridge.bridge_telemetry
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Turn-partitioned session & routine telemetry compiler (`00_session_overview.txt` + `turn_<NNN>_dossier.txt`),
`.zip` diagnostic bundle builder, and Bridge AI Auto-Heal audit logger (`bridge_heal_audit`).
Backed directly by the `msg://` Lens Contract (`project_resource_lens`).
"""

import base64
import io
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid
import zipfile

from insetu.core.agent import session_ledger
from insetu.core.gather.context_assemble import (
    collect_workspace_secrets as _collect_secrets,
    project_resource_lens,
    scrub_outbound_secrets as _scrub_secrets,
)
from insetu.core.llm.llm_telemetry import (
    get_active_telemetry_session_id,
    get_active_telemetry_turn_msg_id,
    select_session_llm_calls,
)

BRIDGE_HEAL_ORIGIN_PREFIX = "bridge.patch_heal"
_BRIDGE_SESSION_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')


def validate_bridge_session_id(raw_sid: Any) -> Tuple[bool, str]:
    """Validates an optional bridge/sync session_id by format only (empty/None or 1-128 chars of [A-Za-z0-9_-])."""
    if raw_sid is None or raw_sid == "":
        return True, ""
    if not isinstance(raw_sid, str) or not _BRIDGE_SESSION_ID_RE.match(raw_sid):
        return False, "Invalid session_id: must be 1-128 characters matching [A-Za-z0-9_-]."
    return True, raw_sid


def select_session_bridge_heals(
    ctx,
    session_id: Optional[str] = None,
    *,
    since_ts: Optional[float] = None,
    limit: int = 40,
) -> List[Dict[str, Any]]:
    """Reads bridge_heal_audit rows scoped strictly to `session_id` when given, or workspace-wide when None."""
    safe_limit = max(1, min(int(limit or 40), 200))
    bridge_db = ctx.get_db("bridge")
    clauses: List[str] = []
    params: List[Any] = []
    if session_id:
        clauses.append("session_id=?")
        params.append(str(session_id))
    if since_ts is not None and since_ts > 0:
        clauses.append("timestamp >= ?")
        params.append(float(since_ts))
    where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    params.append(safe_limit)
    rows = bridge_db.execute(
        f"SELECT * FROM bridge_heal_audit {where_sql}ORDER BY timestamp DESC LIMIT ?",
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def find_unsettled_bridge_commit(
    ctx,
    *,
    session_id: str = "",
    since_ts: float,
    tracked_files: set,
    excluded_tx_ids: set,
) -> Tuple[Optional[str], List[str]]:
    """Queries bridge_ledger for the newest committed transaction for `session_id` (or pre-upgrade '' row) touching `tracked_files` since `since_ts`."""
    clean_sid = str(session_id or "").strip()
    if not tracked_files or not clean_sid:
        return None, []
    try:
        bridge_db = ctx.get_db("bridge")
        mig_row = bridge_db.execute(
            "SELECT added_at FROM _schema_migrations WHERE table_name='bridge_ledger' AND col_name='session_id'"
        ).fetchone()
        cutoff_ts = float(mig_row["added_at"]) if (mig_row and mig_row["added_at"] is not None) else None
        if cutoff_ts is not None:
            rows = bridge_db.execute(
                "SELECT transaction_id, filepath FROM bridge_ledger "
                "WHERE timestamp >= ? AND (session_id = ? OR (COALESCE(session_id, '') = '' AND timestamp < ?)) "
                "ORDER BY timestamp DESC LIMIT 40",
                (since_ts, clean_sid, cutoff_ts),
            ).fetchall()
        else:
            rows = bridge_db.execute(
                "SELECT transaction_id, filepath FROM bridge_ledger "
                "WHERE timestamp >= ? AND session_id = ? "
                "ORDER BY timestamp DESC LIMIT 40",
                (since_ts, clean_sid),
            ).fetchall()
    except Exception:
        return None, []

    missed_tx_id: Optional[str] = None
    missed_files: List[str] = []
    for r in rows:
        tx_id = str(r["transaction_id"] or "").strip()
        fp = str(r["filepath"] or "").strip()
        if not tx_id or tx_id.startswith("tx_rev_") or tx_id in excluded_tx_ids:
            continue
        if fp in tracked_files:
            if missed_tx_id is None:
                missed_tx_id = tx_id
            if tx_id == missed_tx_id and fp not in missed_files:
                missed_files.append(fp)
    return missed_tx_id, missed_files


def log_bridge_heal_audit(
    ctx,
    *,
    t_heal_start: float,
    transaction_id: str,
    filepath: str,
    cell_id: str,
    pass_number: int,
    failure_type: str,
    original_error: str,
    original_block: str,
    windowed_context_sent: str,
    instructions_sent: str,
    healer_raw_output: str,
    healed_block: str,
    verification_status: str,
    verification_error: str,
    model: str,
) -> None:
    """Records a structured Yomama Patch Auto-Heal attempt in `bridge_heal_audit`."""
    try:
        elapsed_ms = int(round((time.time() - t_heal_start) * 1000))
        secrets_set = _collect_secrets(ctx)
        bridge_db = ctx.get_db("bridge")
        bridge_db.insert_or_replace("bridge_heal_audit", {
            "heal_id": f"heal_{uuid.uuid4().hex[:12]}",
            "timestamp": time.time(),
            "transaction_id": transaction_id or get_active_telemetry_turn_msg_id(ctx.workspace_id) or "",
            "session_id": get_active_telemetry_session_id(ctx.workspace_id),
            "filepath": filepath,
            "cell_id": str(cell_id or ""),
            "pass_number": pass_number,
            "failure_type": str(failure_type),
            "original_error": _scrub_secrets(str(original_error or ""), secrets_set),
            "original_block": _scrub_secrets(str(original_block or ""), secrets_set),
            "windowed_context_sent": _scrub_secrets(str(windowed_context_sent or ""), secrets_set),
            "instructions_sent": _scrub_secrets(str(instructions_sent or ""), secrets_set),
            "healer_raw_output": _scrub_secrets(str(healer_raw_output or ""), secrets_set),
            "healed_block": _scrub_secrets(str(healed_block or ""), secrets_set),
            "verification_status": verification_status,
            "verification_error": _scrub_secrets(str(verification_error or ""), secrets_set),
            "model": model,
            "latency_ms": elapsed_ms,
        })
        bridge_db.commit()
    except Exception:
        pass


def _resolve_target_session_id(ctx, session_id: Optional[str] = None) -> Optional[str]:
    return session_ledger.resolve_session_id(ctx, session_id)


def build_session_telemetry_files_map(
    ctx,
    session_id: Optional[str] = None,
    limit: int = 40,
    since_ts: Optional[float] = None,
) -> Dict[str, str]:
    """
    Projects a session's telemetry through the `msg://` Lens Contract into a map of
    `{"00_session_overview.txt": ..., "turn_001_<msg_id>_dossier.txt": ..., "99_bridge_heal_case_studies.txt": ...}`.
    """
    files_map: Dict[str, str] = {}
    target_sid = _resolve_target_session_id(ctx, session_id)
    secrets_set = _collect_secrets(ctx)
    if target_sid:
        overview_proj = project_resource_lens(ctx, f"msg://{target_sid}", lens="slice")
        if overview_proj.get("content"):
            files_map["00_session_overview.txt"] = _scrub_secrets(overview_proj["content"], secrets_set)
        try:
            # Rewound turns are exported too (named *_superseded_dossier.txt): they are often the ones worth diagnosing.
            user_turns = session_ledger.list_session_turn_messages(ctx, target_sid, role="user")
            if not user_turns:
                user_turns = session_ledger.list_session_turn_messages(ctx, target_sid)
            for idx_t, ut in enumerate(user_turns, 1):
                mid = ut["message_id"]
                seq_num = int(ut["seq"] or idx_t)
                turn_proj = project_resource_lens(ctx, f"msg://{mid}#telemetry", lens="full", include_telemetry=True)
                if turn_proj.get("content"):
                    sup_tag = "_superseded" if str(ut.get("superseded_by") or "").strip() else ""
                    files_map[f"turn_{seq_num:03d}_{mid}{sup_tag}_dossier.txt"] = _scrub_secrets(turn_proj["content"], secrets_set)
        except Exception:
            pass

    safe_limit = max(1, min(int(limit or 40), 200))
    try:
        heal_rows = select_session_bridge_heals(ctx, target_sid, since_ts=since_ts, limit=safe_limit)
    except Exception:
        heal_rows = []
    if heal_rows:
        heal_blocks: List[str] = ["=== YOMAMA PATCH AUTO-HEAL CASE STUDIES (bridge_heal_audit) ===\n"]
        for idx, hr in enumerate(heal_rows, 1):
            hd = dict(hr)
            case_block = (
                f"============================================================\n"
                f"CASE STUDY #{idx}: [{hd.get('verification_status', '').upper()}] {hd.get('filepath')}\n"
                f"Transaction: {hd.get('transaction_id') or 'uncommitted'} | Pass: {hd.get('pass_number')} | "
                f"Failure Type: {hd.get('failure_type')} | Model: {hd.get('model')} ({hd.get('latency_ms')}ms)\n"
                f"============================================================\n\n"
                f"--- 1. INITIAL FAILURE DIAGNOSTIC ---\n{hd.get('original_error')}\n\n"
                f"--- 2. ORIGINAL BROKEN PATCH BLOCK ---\n{hd.get('original_block')}\n\n"
                f"--- 3. EXACT INSTRUCTIONS SENT TO HEALER LLM ---\n{hd.get('instructions_sent')}\n\n"
                f"--- 4. EXACT WINDOWED BUFFER CONTEXT SENT TO HEALER LLM ---\n{hd.get('windowed_context_sent')}\n\n"
                f"--- 5. HEALER LLM RAW OUTPUT ---\n{hd.get('healer_raw_output')}\n\n"
                f"--- 6. VERIFICATION OUTCOME AGAINST B_(k-1) ---\nStatus: {hd.get('verification_status')}\n"
                + (f"Verification Error: {hd.get('verification_error')}\n" if hd.get("verification_error") else "")
            )
            heal_blocks.append(_scrub_secrets(case_block, secrets_set))
        files_map["99_bridge_heal_case_studies.txt"] = "\n\n".join(heal_blocks)
    return files_map


def build_session_telemetry_zip_bytes(
    ctx,
    session_id: Optional[str] = None,
    limit: int = 40,
) -> bytes:
    """Packages `00_session_overview.txt` and all `turn_<NNN>_dossier.txt` files into an in-memory `.zip` archive."""
    files_map = build_session_telemetry_files_map(ctx, session_id=session_id, limit=limit)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in sorted(files_map.items()):
            zf.writestr(fname, (content or "").encode("utf-8"))
    return buf.getvalue()


def build_session_telemetry_zip_payload(ctx, data: Optional[Dict[str, Any]] = None):
    """Builds the JSON-serializable base64 .zip response payload for bridge/telemetry_zip."""
    payload = data or {}
    ok_sid, sid_or_err = validate_bridge_session_id(payload.get("session_id"))
    if not ok_sid:
        return {"error": sid_or_err}, 400
    sid = sid_or_err or "latest"
    zip_bytes = build_session_telemetry_zip_bytes(ctx, session_id=sid_or_err or None, limit=int(payload.get("limit") or 40))
    return {
        "status": "success",
        "filename": f"session_{sid}_telemetry.zip",
        "size_bytes": len(zip_bytes),
        "zip_base64": base64.b64encode(zip_bytes).decode("ascii"),
    }


def compile_ai_telemetry_context(
    ctx,
    limit: int = 40,
    session_id: Optional[str] = None,
    turn_msg_id: Optional[str] = None,
    latest_turn_only: bool = False,
) -> Dict[str, Any]:
    """
    Compiles `ctx://contexts/ai_telemetry_context.txt` (or `ctx://contexts/ai_latest_turn_telemetry.txt`
    when `latest_turn_only=True`) using the `msg://` Lens Contract:
    Includes `00_session_overview.txt`, the latest (or requested `turn_msg_id`) turn dossier,
    and (when `latest_turn_only=False`) recent tagged `llm_telemetry` calls and `bridge_heal_audit` cases.
    """
    safe_limit = max(1, min(int(limit or 40), 200))
    secrets_set = _collect_secrets(ctx)
    latest_turn_ts = 0.0
    if latest_turn_only:
        try:
            target_sid = _resolve_target_session_id(ctx, session_id)
            if target_sid:
                t_row = session_ledger.get_latest_live_user_message(ctx, target_sid)
                if t_row and t_row.get("timestamp"):
                    latest_turn_ts = float(t_row["timestamp"])
        except Exception:
            latest_turn_ts = 0.0
    files_map = build_session_telemetry_files_map(
        ctx,
        session_id=session_id,
        limit=3 if latest_turn_only else safe_limit,
        since_ts=latest_turn_ts if latest_turn_only else None,
    )
    scoped_sid = _resolve_target_session_id(ctx, session_id)
    try:
        heal_rows = select_session_bridge_heals(
            ctx,
            scoped_sid,
            since_ts=latest_turn_ts if latest_turn_only else None,
            limit=3 if latest_turn_only else safe_limit,
        )
    except Exception:
        heal_rows = []
    llm_rows = []
    if not latest_turn_only:
        try:
            llm_rows = select_session_llm_calls(
                ctx,
                scoped_sid,
                limit=safe_limit,
                newest_first=True,
            )
        except Exception:
            pass

    header_lines = [
        "============================================================",
        "INSETU LATEST TURN TELEMETRY DOSSIER" if latest_turn_only else "INSETU AI TELEMETRY, SESSION FLOW & YOMAMA HEALER AUDIT PAYLOAD",
        "============================================================",
        "Purpose: Inspect the session conversation flow, routine DAG step trace, per-hop LLM",
        "prompts/responses, and Yomama Patch Auto-Healer case studies.",
        "",
    ]
    text_blocks: List[str] = []
    if "00_session_overview.txt" in files_map:
        text_blocks.append(files_map["00_session_overview.txt"] + "\n\n")

    turn_keys = sorted(k for k in files_map.keys() if k.startswith("turn_"))
    if turn_msg_id:
        matched_turn_keys = [k for k in turn_keys if turn_msg_id in k]
        selected_turn_keys = matched_turn_keys or (turn_keys[-1:] if latest_turn_only else turn_keys[-2:])
    elif latest_turn_only:
        selected_turn_keys = turn_keys[-1:]
    else:
        selected_turn_keys = turn_keys[-2:]
    for tk in selected_turn_keys:
        text_blocks.append(files_map[tk] + "\n\n")

    if not latest_turn_only:
        if llm_rows:
            summary_lines = [
                f"=== RECENT TAGGED LLM CALLS (llm_telemetry, session {scoped_sid}) ===" if scoped_sid else "=== RECENT TAGGED LLM CALLS (llm_telemetry) ===",
                "caller_tag | tier | model | status | attempts | latency_ms | prompt_chars -> resp_chars | error",
                "-" * 96,
            ]
            for r in llm_rows:
                rk = dict(r)
                err_short = (rk.get("error_message") or "").replace("\n", " ")[:120]
                summary_lines.append(
                    f"{rk.get('caller_tag')} | {rk.get('tier')} | {rk.get('model')} | {rk.get('status')} | "
                    f"try={rk.get('attempts')} | {rk.get('latency_ms')}ms | "
                    f"{rk.get('prompt_chars')}->{rk.get('response_chars')} chars"
                    + (f" | ERR: {err_short}" if err_short else "")
                )
                if rk.get("prompt_excerpt") or rk.get("response_excerpt"):
                    summary_lines.append(
                        f"  [Call Detail ({rk.get('call_id')} · {rk.get('caller_tag')})]\n"
                        f"  Prompt Excerpt:\n{(rk.get('prompt_excerpt') or '')[:2000]}\n"
                        f"  Response Excerpt:\n{(rk.get('response_excerpt') or '')[:2000]}\n"
                    )
            text_blocks.append(_scrub_secrets("\n".join(summary_lines) + "\n\n", secrets_set))

        if "99_bridge_heal_case_studies.txt" in files_map:
            text_blocks.append(files_map["99_bridge_heal_case_studies.txt"] + "\n")
        else:
            text_blocks.append("=== YOMAMA PATCH AUTO-HEAL CASE STUDIES ===\nNo AI patch heal events recorded yet.\n")
    elif "99_bridge_heal_case_studies.txt" in files_map:
        text_blocks.append(files_map["99_bridge_heal_case_studies.txt"] + "\n")

    base_uri = "ctx://contexts/ai_latest_turn_telemetry.txt" if latest_turn_only else "ctx://contexts/ai_telemetry_context.txt"
    compiled_entry = ctx.compile_context(
        base_uri=base_uri,
        header_block="\n".join(header_lines),
        text_blocks=text_blocks,
        files=[base_uri],
        meta={
            "type": "telemetry",
            "domain": "Diagnostics",
            "category": "Diagnostics",
            "title": "Latest Turn Telemetry Dossier" if latest_turn_only else "AI Telemetry & Session Flow Audit",
            "desc": f"{len(selected_turn_keys)} turn dossier(s)" if latest_turn_only else f"{len(turn_keys)} turn dossier(s), {len(heal_rows)} heal case(s), {len(llm_rows)} LLM call(s).",
            "timestamp": time.time(),
        },
    )
    ctx.save_manifest({base_uri: compiled_entry}, is_full_compile=False)
    return {
        "status": "success",
        "context_uri": base_uri,
        "latest_turn_only": latest_turn_only,
        "turn_dossiers": len(selected_turn_keys) if latest_turn_only else len(turn_keys),
        "heal_cases": len(heal_rows),
        "llm_calls": len(llm_rows),
        "chunks": compiled_entry.get("chunks", [base_uri]),
    }
