"""
insetu.core.agent.session_ledger
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Single SQL reader/writer for `chat_sessions`, `chat_messages`, `waiting_prompts`, and `session_json_quarantine`,
and owner of `BEGIN IMMEDIATE` transactions (`session_transaction`) on the agent database:
- Atomic monotonic sequence allocation (`next_session_seq`).
- Named non-committing session, message, and quarantine writers composed by `turn_settlement.py`,
  `session_heal.py`, `session_rewind.py`, and `session_housekeeping.py`.
- Live, superseded, and full-transcript message readers consumed by `session_views.py` and settlement paths.
"""


from contextlib import contextmanager
import json
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
import uuid

from insetu.core.agent.session_errors import SessionNotFoundError, SessionRewindError
from insetu.core.agent.working_set import (
    build_message_receipt,
    capture_turn_context_hashes,
)
from insetu.core.sdk import get_connection

_ALLOWED_SESSION_COLUMNS = frozenset({
    "title",
    "updated_at",
    "last_transaction_id",
    "active_job_id",
    "summary",
    "compacted_view_json",
    "web_chat_state_json",
    "working_set_json",
    "token_ledger_json",
    "active_plan_path",
    "active_plan_json",
    "checkpoint_json",
    "seq_counter",
    "archived",
})


def merge_web_chat_state(existing_raw: Any, **updates: Any) -> Dict[str, Any]:
    """Parses web_chat_state_json strictly (None/''/'null' -> {}, corrupt/non-dict raises ValueError) and merges updates."""
    if existing_raw is None or (isinstance(existing_raw, str) and existing_raw.strip() in ("", "null")):
        base: Dict[str, Any] = {}
    elif isinstance(existing_raw, dict):
        base = dict(existing_raw)
    elif isinstance(existing_raw, str):
        parsed = json.loads(existing_raw)
        if not isinstance(parsed, dict):
            raise ValueError(f"Corrupt web_chat_state_json: expected dict, got {type(parsed).__name__}")
        base = dict(parsed)
    else:
        raise ValueError(f"Corrupt web_chat_state_json: expected dict or JSON string, got {type(existing_raw).__name__}")
    for k, v in updates.items():
        if v is not None:
            base[k] = v
    return base


def insert_quarantine_record(ctx, session_id: str, column_name: str, raw_value: str, error_message: str, restored_from_msg_id: str = "", restored_from_seq: int = 0, now: Optional[float] = None) -> str:
    """Inserts a corrupt JSON quarantine record into agent.db without committing."""
    qid = f"q_{uuid.uuid4().hex[:12]}"
    _agent_db(ctx).execute(
        "INSERT INTO session_json_quarantine (quarantine_id, session_id, column_name, raw_value, error_message, restored_from_msg_id, restored_from_seq, quarantined_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (qid, session_id, column_name, raw_value, error_message, restored_from_msg_id, int(restored_from_seq or 0), float(now if now is not None else time.time())),
    )
    return qid


def _agent_db(ctx):
    """Returns the DatabaseWrapper bound to the workspace's agent database."""
    return ctx.get_db("agent") if hasattr(ctx, "get_db") else ctx.db


def _get_agent_raw_conn(ctx):
    """Returns the underlying thread-local SQLite connection for the agent database."""
    raw = getattr(_agent_db(ctx), "conn", None)
    if raw is not None:
        return raw
    return get_connection("agent", ctx.workspace_id)


def next_session_seq(ctx, session_id: str) -> int:
    """Atomically allocates the next monotonic message sequence number (1..N) for a chat session without committing."""
    agent_db = _agent_db(ctx)
    agent_db.execute(
        "UPDATE chat_sessions "
        "SET seq_counter = MAX("
        "    COALESCE(seq_counter, 0), "
        "    COALESCE((SELECT MAX(seq) FROM chat_messages WHERE session_id=?), 0)"
        ") + 1 "
        "WHERE session_id=?",
        (session_id, session_id),
    )
    row = agent_db.execute(
        "SELECT seq_counter FROM chat_sessions WHERE session_id=?",
        (session_id,),
    ).fetchone()
    if row and row["seq_counter"] is not None:
        return int(row["seq_counter"])
    fallback_row = agent_db.execute(
        "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM chat_messages WHERE session_id=?",
        (session_id,),
    ).fetchone()
    return int(fallback_row["max_seq"] if fallback_row and fallback_row["max_seq"] is not None else 0) + 1


def append_session_message(
    ctx,
    session_id: str,
    role: str,
    content: str,
    *,
    raw_content: Optional[str] = None,
    transaction_id: Optional[str] = None,
    committed_files: Optional[List[str]] = None,
    context_uris: Optional[List[str]] = None,
    envelope_snapshot: Optional[Dict[str, Any]] = None,
    now: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    Single Source of Truth append-only writer for `chat_messages`.
    - Never overwrites an existing message (uses plain INSERT, never INSERT OR REPLACE).
    - Refuses blank messages unless committed_files is non-empty (synthesizing a concise receipt).
    - Allocates a monotonic `seq` via `next_session_seq` and captures `context_hashes_json`.
    """
    clean_sid = str(session_id or "").strip()
    if not clean_sid:
        return None
    clean_content = (content or "").strip()
    if not clean_content and committed_files:
        clean_content = f"✅ Applied changes across {len(committed_files)} file(s)."
    if not clean_content:
        return None
    raw_val = raw_content if raw_content is not None else clean_content
    ts = float(now if now is not None else time.time())
    msg_id = f"msg_{uuid.uuid4().hex[:12]}"
    seq_no = next_session_seq(ctx, clean_sid)
    rcpt = build_message_receipt(role, clean_content, transaction_id, committed_files)
    ctx_hashes: Dict[str, Any] = (
        capture_turn_context_hashes(ctx, list(context_uris or committed_files or []))
        if (context_uris or committed_files)
        else {}
    )
    if isinstance(envelope_snapshot, dict) and envelope_snapshot:
        ctx_hashes["__envelope__"] = envelope_snapshot
    _agent_db(ctx).execute(
        "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, receipt, transaction_id, timestamp, turn_index, context_hashes_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (msg_id, clean_sid, seq_no, role, clean_content, raw_val, rcpt, transaction_id or "", ts, seq_no, json.dumps(ctx_hashes)),
    )
    return {
        "message_id": msg_id, "session_id": clean_sid, "seq": seq_no, "role": role,
        "content": clean_content, "receipt": rcpt, "transaction_id": transaction_id or "", "timestamp": ts,
        "envelope_snapshot": envelope_snapshot or {},
    }


def clear_messages_compacted_into(ctx, session_id: str, message_ids: List[str]) -> None:
    """Clears compacted_into_id on the specified messages without committing."""
    if not message_ids:
        return
    ph = ",".join(["?"] * len(message_ids))
    _agent_db(ctx).execute(
        f"UPDATE chat_messages SET compacted_into_id='' WHERE session_id=? AND message_id IN ({ph})",
        (session_id, *message_ids),
    )


def mark_messages_superseded(ctx, session_id: str, event_id: str, message_ids: List[str]) -> None:
    """Marks the specified messages as superseded by event_id without committing."""
    if not message_ids:
        return
    ph = ",".join(["?"] * len(message_ids))
    _agent_db(ctx).execute(
        f"UPDATE chat_messages SET superseded_by=? WHERE session_id=? AND message_id IN ({ph})",
        (event_id, session_id, *message_ids),
    )


def get_session_row(ctx, session_id: str) -> Optional[Dict[str, Any]]:
    """Reads a single chat_sessions row as a dict (or None if absent) without committing."""
    if not session_id:
        return None
    agent_db = ctx.get_db("agent")
    row = agent_db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (session_id,)).fetchone()
    return dict(row) if row is not None else None


def list_sessions(ctx) -> List[Dict[str, Any]]:
    """Lists lightweight metadata for all chat sessions ordered by updated_at DESC."""
    agent_db = _agent_db(ctx)
    return [
        dict(r) for r in agent_db.execute(
            "SELECT session_id, title, updated_at, COALESCE(archived, 0) AS archived "
            "FROM chat_sessions ORDER BY updated_at DESC"
        ).fetchall()
    ]


def resolve_session_id(ctx, session_id: Optional[str] = None) -> Optional[str]:
    """Resolves `session_id` if present in chat_sessions, otherwise returns the most recently updated session_id."""
    clean_sid = str(session_id or "").strip()
    try:
        agent_db = ctx.get_db("agent")
        if clean_sid:
            row = agent_db.execute("SELECT session_id FROM chat_sessions WHERE session_id=?", (clean_sid,)).fetchone()
            if row:
                return row["session_id"]
        row = agent_db.execute("SELECT session_id FROM chat_sessions ORDER BY updated_at DESC LIMIT 1").fetchone()
        return row["session_id"] if row else None
    except Exception:
        return None


def list_recent_session_checkpoints(ctx, limit: int = 10) -> List[str]:
    """Returns up to `limit` non-null checkpoint_json strings ordered by updated_at DESC."""
    agent_db = ctx.get_db("agent")
    rows = agent_db.execute(
        "SELECT checkpoint_json FROM chat_sessions "
        "WHERE checkpoint_json IS NOT NULL AND checkpoint_json != 'null' ORDER BY updated_at DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [str(r["checkpoint_json"] or "") for r in rows if r and r.get("checkpoint_json")]


def list_live_session_messages(
    ctx,
    session_id: str,
    *,
    role: Optional[str] = None,
    include_events: bool = False,
) -> List[Dict[str, Any]]:
    """Returns live (non-superseded) chat_messages rows for session_id ordered by seq ASC."""
    return _select_session_messages(ctx, session_id, role=role, include_events=include_events, live_only=True)


def list_session_turn_messages(ctx, session_id: str, *, role: Optional[str] = None) -> List[Dict[str, Any]]:
    """Returns every non-event message for session_id, live and superseded (each with its superseded_by), ordered by seq ASC.

    For telemetry exports, which keep rewound turns so they can be diagnosed. Anything that feeds a model or the
    procession reads list_live_session_messages instead.
    """
    return _select_session_messages(ctx, session_id, role=role, include_events=False, live_only=False)


def _select_session_messages(ctx, session_id: str, *, role: Optional[str], include_events: bool, live_only: bool) -> List[Dict[str, Any]]:
    agent_db = ctx.get_db("agent")
    clauses = ["session_id=?"] + (["COALESCE(superseded_by, '') = ''"] if live_only else [])
    params: List[Any] = [session_id]
    if role:
        clauses.append("role=?")
        params.append(role)
    elif not include_events:
        clauses.append("role != 'event'")
    where_sql = " AND ".join(clauses)
    rows = agent_db.execute(
        f"SELECT message_id, session_id, seq, role, content, raw_content, receipt, transaction_id, "
        f"compacted_into_id, timestamp, turn_index, context_hashes_json, superseded_by "
        f"FROM chat_messages WHERE {where_sql} ORDER BY seq ASC, timestamp ASC",
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def get_message_by_id(ctx, message_id: str) -> Optional[Dict[str, Any]]:
    """Fetches a single chat_messages row by message_id (including superseded rows for msg:// resolution)."""
    if not message_id:
        return None
    agent_db = ctx.get_db("agent")
    row = agent_db.execute(
        "SELECT message_id, session_id, seq, role, content, raw_content, receipt, transaction_id, "
        "compacted_into_id, timestamp, turn_index, context_hashes_json, superseded_by "
        "FROM chat_messages WHERE message_id=?",
        (message_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def is_message_superseded(ctx, message_id: str) -> bool:
    """True when message_id exists and a rewind has superseded it. A turn whose prompt is superseded must not settle."""
    row = get_message_by_id(ctx, message_id) if message_id else None
    return bool(row and str(row.get("superseded_by") or "").strip())


def get_next_live_message(
    ctx,
    session_id: str,
    after_seq: int,
    *,
    superseded_by: str = "",
) -> Optional[Dict[str, Any]]:
    """Returns the immediately following non-event message after `after_seq` without crossing a rewind event boundary."""
    agent_db = _agent_db(ctx)
    row = agent_db.execute(
        "SELECT message_id, session_id, seq, role, content, raw_content, receipt, transaction_id, timestamp, context_hashes_json "
        "FROM chat_messages WHERE session_id=? AND COALESCE(superseded_by, '') = ? AND seq > ? "
        "ORDER BY seq ASC LIMIT 1",
        (session_id, str(superseded_by or "").strip(), int(after_seq)),
    ).fetchone()
    if row is None or row["role"] == "event":
        return None
    return dict(row)


def get_latest_live_user_message(ctx, session_id: str) -> Optional[Dict[str, Any]]:
    """Returns the most recent live user message in `session_id`."""
    agent_db = ctx.get_db("agent")
    row = agent_db.execute(
        "SELECT message_id, seq, timestamp FROM chat_messages "
        "WHERE session_id=? AND COALESCE(superseded_by, '') = '' AND role='user' "
        "ORDER BY seq DESC, timestamp DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def get_session_first_message_ts(ctx, session_id: str) -> float:
    """Returns the earliest message timestamp in `session_id` (including superseded turns so billed spend stays attributed), or 0.0 when empty."""
    agent_db = _agent_db(ctx)
    row = agent_db.execute(
        "SELECT MIN(timestamp) AS min_ts FROM chat_messages WHERE session_id=?",
        (session_id,),
    ).fetchone()
    return float(row["min_ts"]) if (row and row.get("min_ts")) else 0.0


def list_all_recorded_session_transactions(ctx) -> set:
    """Returns all transaction_ids currently recorded on chat_sessions.last_transaction_id across the workspace."""
    recorded = set()
    rows = _agent_db(ctx).execute(
        "SELECT last_transaction_id FROM chat_sessions WHERE COALESCE(last_transaction_id, '') != ''"
    ).fetchall()
    for r in rows:
        for tid in str(r["last_transaction_id"] or "").split(","):
            if tid.strip():
                recorded.add(tid.strip())
    return recorded


def find_unsettled_bridge_commit(
    ctx,
    *,
    session_id: str = "",
    since_ts: float,
    tracked_files: set,
    excluded_tx_ids: set,
) -> Tuple[Optional[str], List[str]]:
    """Delegates missed bridge commit lookup to the bridge-domain reader with session_id and upgrade-cutoff scoping."""
    from insetu.core.bridge.bridge_telemetry import find_unsettled_bridge_commit as _find_bridge_commit
    return _find_bridge_commit(
        ctx,
        session_id=session_id,
        since_ts=since_ts,
        tracked_files=tracked_files,
        excluded_tx_ids=excluded_tx_ids,
    )


def list_all_session_messages(ctx, session_id: str) -> List[Dict[str, Any]]:
    """Returns all chat_messages rows for session_id (including events and superseded rows) ordered by seq ASC."""
    cursor = _agent_db(ctx).execute(
        "SELECT message_id, session_id, seq, role, content, receipt, transaction_id, compacted_into_id, timestamp, turn_index, context_hashes_json, superseded_by "
        "FROM chat_messages WHERE session_id=? ORDER BY seq ASC, timestamp ASC",
        (session_id,),
    )
    return [dict(r) for r in cursor.fetchall()]


@contextmanager
def session_transaction(ctx):
    """Owns a single BEGIN IMMEDIATE transaction on the agent database, committing on exit and refusing nested transactions."""
    raw_conn = _get_agent_raw_conn(ctx)
    if raw_conn.in_transaction:
        raise RuntimeError(
            "Cannot begin session_transaction: agent database connection already has an open transaction."
        )
    raw_conn.execute("BEGIN IMMEDIATE")
    try:
        yield ctx
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise


def create_session_record(ctx, session_id: str, title: str, updated_at: Optional[float] = None) -> Dict[str, Any]:
    """Inserts a new chat_sessions row without committing."""
    ts = float(updated_at if updated_at is not None else time.time())
    _agent_db(ctx).execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, seq_counter, archived) VALUES (?, ?, ?, 0, 0)",
        (session_id, title, ts),
    )
    return {"session_id": session_id, "title": title, "updated_at": ts}


def rename_session_record(ctx, session_id: str, title: str, updated_at: Optional[float] = None) -> Dict[str, Any]:
    """Updates chat_sessions.title for session_id without committing; raises SessionNotFoundError if missing."""
    row = get_session_row(ctx, session_id)
    if not row:
        raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
    ts = float(updated_at if updated_at is not None else time.time())
    _agent_db(ctx).execute("UPDATE chat_sessions SET title=?, updated_at=? WHERE session_id=?", (title, ts, session_id))
    return {"session_id": session_id, "title": title, "updated_at": ts}


def archive_session_record(ctx, session_id: str, archived: Optional[bool] = None) -> Dict[str, Any]:
    """Toggles or sets chat_sessions.archived for session_id without committing; raises SessionNotFoundError if missing."""
    row = get_session_row(ctx, session_id)
    if not row:
        raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
    target_archived = 1 if (not bool(row.get("archived")) if archived is None else bool(archived)) else 0
    _agent_db(ctx).execute("UPDATE chat_sessions SET archived=? WHERE session_id=?", (target_archived, session_id))
    return {"session_id": session_id, "archived": target_archived}


def delete_session_record(ctx, session_id: str) -> Dict[str, Any]:
    """Deletes a chat session, its messages, and its quarantine rows without committing."""
    # Plain execute, never ctx.db.delete(): the wrapper commits after each call, so the messages would be gone
    # (committed) even if deleting the session row then failed.
    agent_db = _agent_db(ctx)
    agent_db.execute("DELETE FROM session_json_quarantine WHERE session_id=?", (session_id,))
    agent_db.execute("DELETE FROM waiting_prompts WHERE session_id=?", (session_id,))
    agent_db.execute("DELETE FROM chat_messages WHERE session_id=?", (session_id,))
    agent_db.execute("DELETE FROM chat_sessions WHERE session_id=?", (session_id,))
    return {"status": "success", "deleted": session_id}


def list_waiting_prompts(ctx, session_id: str) -> List[Dict[str, Any]]:
    """The prompts waiting for the session's live turn to end, oldest first."""
    rows = _agent_db(ctx).execute("SELECT * FROM waiting_prompts WHERE session_id=? ORDER BY rowid", (session_id,)).fetchall()
    return [dict(r) for r in rows]


def add_waiting_prompt(ctx, session_id: str, waiting_id: str, words: str, command_json: str, payload_json: str, origin: str, sent_at: float) -> None:
    """Records a waiting prompt without committing; raises SessionNotFoundError if the session is missing."""
    if not get_session_row(ctx, session_id):
        raise SessionNotFoundError(f"Session '{session_id}' not found.", status_code=404)
    _agent_db(ctx).execute(
        "INSERT INTO waiting_prompts (waiting_id, session_id, words, command_json, payload_json, origin, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (waiting_id, session_id, words, command_json, payload_json, origin, sent_at),
    )


def delete_waiting_prompts(ctx, session_id: str, waiting_ids: Iterable[str]) -> None:
    """Deletes the named waiting prompts of a session without committing."""
    for waiting_id in waiting_ids:
        _agent_db(ctx).execute("DELETE FROM waiting_prompts WHERE session_id=? AND waiting_id=?", (session_id, waiting_id))


def update_session_title(ctx, session_id: str, title: str) -> None:
    """Updates only chat_sessions.title without committing."""
    update_session_fields(ctx, session_id, {"title": title})


def set_session_active_job(
    ctx,
    session_id: str,
    job_id: str,
    *,
    updated_at: Optional[float] = None,
    clear_checkpoint: bool = False,
) -> None:
    """Records active_job_id without committing."""
    ts = float(updated_at if updated_at is not None else time.time())
    fields: Dict[str, Any] = {"updated_at": ts, "active_job_id": job_id}
    if clear_checkpoint:
        fields["checkpoint_json"] = "null"
    update_session_fields(ctx, session_id, fields)


def clear_session_active_job(ctx, session_id: str, *, clear_checkpoint: bool = False, only: Optional[str] = None) -> None:
    """Clears active_job_id (and optionally checkpoint_json) on chat_sessions without committing. `only`: the turn whose
    end this is; a session another turn has taken since is left alone."""
    if only is not None and (get_session_row(ctx, session_id) or {}).get("active_job_id") != only:
        return
    fields: Dict[str, Any] = {"active_job_id": None}
    if clear_checkpoint:
        fields["checkpoint_json"] = "null"
    update_session_fields(ctx, session_id, fields)


def set_session_token_ledger(ctx, session_id: str, token_ledger: Dict[str, Any]) -> None:
    """Writes chat_sessions.token_ledger_json without committing."""
    update_session_fields(ctx, session_id, {"token_ledger_json": json.dumps(token_ledger)})


def set_session_last_transaction(ctx, session_id: str, transaction_id: Optional[str], updated_at: Optional[float] = None) -> None:
    """Updates chat_sessions.last_transaction_id without committing."""
    update_session_fields(ctx, session_id, {"last_transaction_id": transaction_id, "updated_at": float(updated_at if updated_at is not None else time.time())})


def set_session_plan_state(
    ctx,
    session_id: str,
    active_plan: Optional[Dict[str, Any]],
    *,
    plan_path: Optional[str] = None,
    working_set: Optional[List[Dict[str, Any]]] = None,
    updated_at: Optional[float] = None,
) -> None:
    """Updates chat_sessions.active_plan_json (and optional active_plan_path/working_set_json) without committing."""
    fields: Dict[str, Any] = {
        "active_plan_json": json.dumps(active_plan) if (isinstance(active_plan, dict) and active_plan.get("tasks")) else "{}",
        "updated_at": float(updated_at if updated_at is not None else time.time()),
    }
    if plan_path is not None:
        fields["active_plan_path"] = plan_path
    if working_set is not None:
        fields["working_set_json"] = json.dumps(working_set)
    update_session_fields(ctx, session_id, fields)


def save_session_checkpoint(ctx, session_id: str, checkpoint: Optional[Dict[str, Any]], updated_at: Optional[float] = None) -> None:
    """Writes chat_sessions.checkpoint_json, clears active_job_id, and advances last_handoff_test_ts on sent handoffs."""
    fields: Dict[str, Any] = {
        "active_job_id": None,
        "checkpoint_json": json.dumps(checkpoint) if checkpoint is not None else "null",
        "updated_at": float(updated_at if updated_at is not None else time.time()),
    }
    ph = checkpoint.get("pending_handoff") if isinstance(checkpoint, dict) else None
    if isinstance(ph, dict):
        branches = ph.get("branches") if isinstance(ph.get("branches"), list) else [ph]
        cursors = [
            (float(b.get("handoff_test_watermark") or 0.0), str(b.get("handoff_test_run_id") or ""))
            for b in branches if isinstance(b, dict) and float(b.get("handoff_test_watermark") or 0.0) > 0.0
        ]
        if cursors:
            wm_ts, wm_rid = max(cursors)
            s_row = get_session_row(ctx, session_id)
            wc_obj = merge_web_chat_state(s_row.get("web_chat_state_json") if s_row else None)
            cur_cursor = (float(wc_obj.get("last_handoff_test_ts") or 0.0), str(wc_obj.get("last_handoff_test_run_id") or ""))
            if (wm_ts, wm_rid) > cur_cursor:
                wc_obj["last_handoff_test_ts"] = wm_ts
                wc_obj["last_handoff_test_run_id"] = wm_rid
            fields["web_chat_state_json"] = json.dumps(wc_obj)
    update_session_fields(ctx, session_id, fields)


def clear_session_checkpoint(ctx, session_id: str, updated_at: Optional[float] = None) -> None:
    """Clears chat_sessions.checkpoint_json without committing."""
    update_session_fields(ctx, session_id, {"checkpoint_json": "null", "updated_at": float(updated_at if updated_at is not None else time.time())})


def mark_messages_compacted(ctx, session_id: str, compacted_view: Optional[Dict[str, Any]]) -> None:
    """Updates chat_messages.compacted_into_id for all blocks in compacted_view without committing."""
    if not isinstance(compacted_view, dict):
        return
    for block in (compacted_view.get("blocks") or []):
        if not isinstance(block, dict):
            continue
        sum_id = str(block.get("summary_id") or "").strip()
        msg_ids = [str(m) for m in (block.get("message_ids") or []) if m]
        if sum_id and msg_ids:
            ph = ",".join(["?"] * len(msg_ids))
            _agent_db(ctx).execute(
                f"UPDATE chat_messages SET compacted_into_id=? WHERE session_id=? AND message_id IN ({ph})",
                (sum_id, session_id, *msg_ids),
            )


def update_session_fields(ctx, session_id: str, fields: Dict[str, Any]) -> None:
    """Updates a validated subset of columns on chat_sessions without committing."""
    if not fields:
        return
    invalid = set(fields.keys()) - _ALLOWED_SESSION_COLUMNS
    if invalid:
        raise ValueError(f"Unknown chat_sessions column(s): {sorted(invalid)}")
    assignments = ", ".join(f"{col}=?" for col in fields.keys())
    values = list(fields.values()) + [session_id]
    _agent_db(ctx).execute(f"UPDATE chat_sessions SET {assignments} WHERE session_id=?", tuple(values))



