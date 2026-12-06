"""
insetu.core.agent.session_ledger
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Single SQL reader/writer for `chat_sessions` and `chat_messages` and owner of `BEGIN IMMEDIATE`
transactions (`session_transaction`) on the agent database:
- Atomic monotonic sequence allocation (`next_session_seq`).
- Named non-committing session and message ledger writers composed by `turn_settlement.py`.
- Live/superseded message readers delegating view-model hydration to `session_views.py`.
"""

from contextlib import contextmanager
import json
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from insetu.core.agent.session_views import hydrate_session_payload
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


class SessionRewindError(LookupError):
    """Raised when a forward-rewind target message is missing, superseded, mismatched, or invalid."""

    def __init__(self, message: str, status_code: int = 404):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def merge_web_chat_state(existing_raw: Any, **updates: Any) -> Dict[str, Any]:
    """Safely parses web_chat_state_json (treating None/'null'/corrupt JSON as {}) and merges updates."""
    base: Dict[str, Any] = {}
    if isinstance(existing_raw, dict):
        base = dict(existing_raw)
    elif isinstance(existing_raw, str) and existing_raw.strip():
        try:
            parsed = json.loads(existing_raw)
            if isinstance(parsed, dict):
                base = dict(parsed)
        except Exception:
            base = {}
    for k, v in updates.items():
        if v is not None:
            base[k] = v
    return base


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
    - Invalidates overlapping cold compaction blocks and restores `working_set_json`, `active_plan_path`,
      `active_plan_json`, `web_chat_state_json`, `last_transaction_id`, and clears `active_job_id` / `checkpoint_json`.
    - Raises `SessionRewindError` on missing, superseded, mismatched, or event targets so the transaction rolls back.
    """
    agent_db = _agent_db(ctx)
    req_mid = str(message_id or "").strip()
    req_sid = str(session_id or "").strip()
    target = None
    if req_mid:
        target = agent_db.execute(
            "SELECT message_id, session_id, seq, role, content, context_hashes_json, timestamp, superseded_by "
            "FROM chat_messages WHERE message_id=?",
            (req_mid,),
        ).fetchone()
        if target and req_sid and target["session_id"] != req_sid:
            raise SessionRewindError(
                f"Message '{req_mid}' does not belong to session '{req_sid}'.",
                status_code=400,
            )
    elif req_sid:
        target = agent_db.execute(
            "SELECT message_id, session_id, seq, role, content, context_hashes_json, timestamp, superseded_by "
            "FROM chat_messages WHERE session_id=? AND COALESCE(superseded_by, '') = '' AND role='user' "
            "ORDER BY seq DESC, timestamp DESC LIMIT 1",
            (req_sid,),
        ).fetchone()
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

    ord_col, ord_val = ("seq", target_seq) if target_seq > 0 else ("timestamp", target_ts)
    tail_rows = agent_db.execute(
        f"SELECT message_id, seq FROM chat_messages "
        f"WHERE session_id=? AND COALESCE(superseded_by, '') = '' AND {ord_col} >= ? ORDER BY {ord_col} ASC",
        (session_id, ord_val),
    ).fetchall()

    superseded_ids = [r["message_id"] for r in tail_rows if r.get("message_id")]
    if message_id not in superseded_ids:
        superseded_ids.append(message_id)
    superseded_set = set(superseded_ids)

    s_row = agent_db.execute(
        "SELECT compacted_view_json, summary, working_set_json, active_plan_json, web_chat_state_json "
        "FROM chat_sessions WHERE session_id=?",
        (session_id,),
    ).fetchone()
    new_summary = (s_row.get("summary") if s_row else "") or ""
    c_view: Dict[str, Any] = {"compacted_up_to_seq": 0, "blocks": []}
    if s_row and s_row.get("compacted_view_json"):
        try:
            loaded_cv = json.loads(s_row["compacted_view_json"] or "{}")
            if isinstance(loaded_cv, dict):
                c_view = loaded_cv
        except Exception:
            pass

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
        if ids_to_clear:
            ph_rel = ",".join(["?"] * len(ids_to_clear))
            agent_db.execute(
                f"UPDATE chat_messages SET compacted_into_id='' WHERE session_id=? AND message_id IN ({ph_rel})",
                (session_id, *ids_to_clear),
            )

    prior_rows = agent_db.execute(
        f"SELECT context_hashes_json FROM chat_messages "
        f"WHERE session_id=? AND COALESCE(superseded_by, '') = '' AND {ord_col} < ? ORDER BY {ord_col} DESC",
        (session_id, ord_val),
    ).fetchall()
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
    restored_wc_state = merge_web_chat_state(
        s_row.get("web_chat_state_json") if s_row else None,
        sent_hashes=restored_wc_hashes,
    )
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

    surviving_tx_row = agent_db.execute(
        f"SELECT transaction_id FROM chat_messages "
        f"WHERE session_id=? AND COALESCE(superseded_by, '') = '' AND {ord_col} < ? AND COALESCE(transaction_id, '') != '' "
        f"ORDER BY {ord_col} DESC LIMIT 1",
        (session_id, ord_val),
    ).fetchone()
    last_surviving_tx = surviving_tx_row["transaction_id"] if surviving_tx_row else None

    restored_mode = str(target_snap.get("mode") or prior_snap.get("mode") or "auto")
    restored_routine_id = str(target_snap.get("routine_id") or prior_snap.get("routine_id") or "workspace_turn")
    restored_scope = str(target_snap.get("scope") or prior_snap.get("scope") or "")
    clean_prompt_text = str(target_snap.get("prompt_clean") or raw_content_str)
    now = time.time()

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
    event_row = append_session_message(
        ctx,
        session_id,
        "event",
        f"Rewound to before #{target_seq or 1}",
        envelope_snapshot=event_snapshot,
        now=now,
    )
    event_id = event_row["message_id"]

    ph_sup = ",".join(["?"] * len(superseded_ids))
    agent_db.execute(
        f"UPDATE chat_messages SET superseded_by=? WHERE session_id=? AND message_id IN ({ph_sup})",
        (event_id, session_id, *superseded_ids),
    )

    agent_db.execute(
        "UPDATE chat_sessions SET active_job_id=NULL, checkpoint_json='null', last_transaction_id=?, "
        "summary=?, compacted_view_json=?, working_set_json=?, active_plan_path=?, active_plan_json=?, "
        "web_chat_state_json=?, updated_at=? WHERE session_id=?",
        (
            last_surviving_tx,
            new_summary,
            json.dumps(c_view),
            json.dumps(restored_ws),
            restored_plan_path,
            plan_json_out,
            json.dumps(restored_wc_state),
            now,
            session_id,
        ),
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
    }
    if restore_composer:
        result.update({
            "prompt_text": clean_prompt_text,
            "mode": restored_mode,
            "routine_id": restored_routine_id,
            "scope": restored_scope,
        })
    return result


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


def load_session_messages_state(ctx, session_id: str) -> Dict[str, Any]:
    """Queries chat_sessions and chat_messages for session_id and delegates view-model hydration to session_views.hydrate_session_payload."""
    s_row = get_session_row(ctx, session_id)
    cursor = _agent_db(ctx).execute(
        "SELECT message_id, session_id, seq, role, content, receipt, transaction_id, compacted_into_id, timestamp, turn_index, context_hashes_json, superseded_by "
        "FROM chat_messages WHERE session_id=? ORDER BY seq ASC, timestamp ASC",
        (session_id,),
    )
    raw_rows = [dict(r) for r in cursor.fetchall()]
    return hydrate_session_payload(ctx, session_id, s_row, raw_rows)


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


def rename_session_record(ctx, session_id: str, title: str, updated_at: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Updates chat_sessions.title for session_id without committing."""
    row = get_session_row(ctx, session_id)
    if not row:
        return None
    ts = float(updated_at if updated_at is not None else time.time())
    _agent_db(ctx).execute("UPDATE chat_sessions SET title=?, updated_at=? WHERE session_id=?", (title, ts, session_id))
    return {"session_id": session_id, "title": title, "updated_at": ts}


def archive_session_record(ctx, session_id: str, archived: Optional[bool] = None) -> Optional[Dict[str, Any]]:
    """Toggles or sets chat_sessions.archived for session_id without committing."""
    row = get_session_row(ctx, session_id)
    if not row:
        return None
    target_archived = 1 if (not bool(row.get("archived")) if archived is None else bool(archived)) else 0
    _agent_db(ctx).execute("UPDATE chat_sessions SET archived=? WHERE session_id=?", (target_archived, session_id))
    return {"session_id": session_id, "archived": target_archived}


def delete_session_record(ctx, session_id: str) -> Dict[str, Any]:
    """Deletes a chat session and all its messages without committing."""
    # Plain execute, never ctx.db.delete(): the wrapper commits after each call, so the messages would be gone
    # (committed) even if deleting the session row then failed.
    agent_db = _agent_db(ctx)
    agent_db.execute("DELETE FROM chat_messages WHERE session_id=?", (session_id,))
    agent_db.execute("DELETE FROM chat_sessions WHERE session_id=?", (session_id,))
    return {"status": "success", "deleted": session_id}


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
    expected_current: Optional[str] = None,
) -> None:
    """Records active_job_id (optionally guarded by expected_current to avoid clobbering fast-settling workers) without committing."""
    ts = float(updated_at if updated_at is not None else time.time())
    if expected_current is not None:
        agent_db = _agent_db(ctx)
        if clear_checkpoint:
            agent_db.execute(
                "UPDATE chat_sessions SET active_job_id=?, updated_at=?, checkpoint_json='null' WHERE session_id=? AND active_job_id=?",
                (job_id, ts, session_id, expected_current),
            )
        else:
            agent_db.execute(
                "UPDATE chat_sessions SET active_job_id=?, updated_at=? WHERE session_id=? AND active_job_id=?",
                (job_id, ts, session_id, expected_current),
            )
        return
    fields: Dict[str, Any] = {"updated_at": ts, "active_job_id": job_id}
    if clear_checkpoint:
        fields["checkpoint_json"] = "null"
    update_session_fields(ctx, session_id, fields)


def clear_session_active_job(ctx, session_id: str, *, clear_checkpoint: bool = False) -> None:
    """Clears active_job_id (and optionally checkpoint_json) on chat_sessions without committing."""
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



