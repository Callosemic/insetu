"""Tests for session transaction failure raising (#114, I-7, I-26) and D1 corrupt-JSON healing + quarantine (#115, I-6, I-8)."""

import ast
import inspect
import json
from pathlib import Path
import shutil
import threading
import time
from unittest.mock import patch

import pytest
from flask import Flask
from insetu.core.utils_core import execute_binary

from insetu.core.agent import engine_agent as engine_agent_mod
from insetu.core.agent import handoff_contract as handoff_contract_mod
from insetu.core.agent import session_ledger
from insetu.core.agent.engine_agent import _execute_agent_turn, agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.session_errors import SessionActionError, SessionNotFoundError
from insetu.core.agent.session_housekeeping import (
    settle_archive_session,
    settle_budget_ratchet,
    settle_delete_session,
    settle_rename_session,
)
from insetu.core.agent.session_json import heal_session_row_in_memory, parse_json_field
from insetu.core.agent.turn_settlement import (
    _parse_json_field,
    load_session_state,
    settle_committed_transaction,
    settle_completed_turn,
    settle_forward_rewind,
    settle_ingested_reply,
    settle_paused_turn,
    settle_plan_task_action,
    settle_prompt_submission,
)
from insetu.core.llm.llm_telemetry import resolve_session_budget_state
from tests.unit.person_entry import as_person
from tests.unit.workspace_fixtures import seed_chat_session


# --- Row 9 (#114): Failures inside session transactions raise and roll back ---

@pytest.mark.parametrize(
    "case",
    [
        "rename_missing",
        "archive_missing",
        "plan_task_missing_session_complete",
        "plan_task_missing_session_apply",
        "plan_task_missing_session_promote",
        "plan_task_no_active_plan_complete",
        "plan_task_no_active_plan_promote",
    ],
)
def test_session_transaction_failures_raise_and_rollback(agent_workspace, case):
    """Row 9: Failures in settle_rename_session, settle_archive_session, and settle_plan_task_action raise inside the transaction, and agent/plan_task returns 404."""
    agent_ctx = agent_bp.get_context("default")
    sid_empty = "ses_no_plan"
    seed_chat_session(agent_ctx, sid_empty, active_plan_json="{}")

    if case == "rename_missing":
        with pytest.raises(SessionNotFoundError):
            settle_rename_session(agent_ctx, "ses_does_not_exist", "New Title")
    elif case == "archive_missing":
        with pytest.raises(SessionNotFoundError):
            settle_archive_session(agent_ctx, "ses_does_not_exist", archived=True)
    elif case == "plan_task_missing_session_complete":
        with pytest.raises(SessionNotFoundError):
            settle_plan_task_action(agent_ctx, session_id="ses_does_not_exist", action="complete_and_advance", task_id="T1")
    elif case == "plan_task_missing_session_apply":
        with pytest.raises(SessionNotFoundError):
            settle_plan_task_action(agent_ctx, session_id="ses_does_not_exist", action="apply_task_actions", task_actions=[{"op": "complete", "task_id": "T1"}])
    elif case == "plan_task_missing_session_promote":
        with pytest.raises(SessionNotFoundError):
            settle_plan_task_action(agent_ctx, session_id="ses_does_not_exist", action="promote_to_file", repo="alpha")
    elif case == "plan_task_no_active_plan_complete":
        with pytest.raises(SessionActionError):
            settle_plan_task_action(agent_ctx, session_id=sid_empty, action="complete_and_advance", task_id="T1")
    elif case == "plan_task_no_active_plan_promote":
        with pytest.raises(SessionActionError):
            settle_plan_task_action(agent_ctx, session_id=sid_empty, action="promote_to_file", repo="alpha")

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    assert client.post("/api/default/agent/plan_task", json={"session_id": "ses_does_not_exist", "action": "complete_and_advance", "task_id": "T1"}).status_code == 404
    assert client.post("/api/default/agent/plan_task", json={"session_id": sid_empty, "action": "complete_and_advance", "task_id": "T1"}).status_code == 404


def test_rename_and_archive_routes_return_404_guard(agent_workspace):
    """Guard (Row 9): sessions/rename and sessions/archive HTTP routes return 404 on a missing session."""
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    assert client.post("/api/default/agent/sessions/rename", json={"session_id": "ses_does_not_exist", "title": "X"}).status_code == 404
    assert client.post("/api/default/agent/sessions/archive", json={"session_id": "ses_does_not_exist", "archived": True}).status_code == 404


# --- Round 2 (D1: I-6, I-8): Corrupt JSON heals from assistant snapshot, quarantines in agent.db, and notifies ---

def _seed_assistant_snapshot(agent_ctx, sid: str, msg_id: str, seq: int, *, snap: dict) -> None:
    agent_ctx.db.execute(
        "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
        "VALUES (?, ?, ?, 'assistant', 'Saved turn', 'Saved turn', ?, ?)",
        (msg_id, sid, seq, time.time() + seq, json.dumps({"__envelope__": snap})),
    )
    agent_ctx.db.execute("UPDATE chat_sessions SET seq_counter = MAX(seq_counter, ?) WHERE session_id=?", (seq, sid))
    agent_ctx.db.commit()


@pytest.mark.parametrize(
    "settlement,column,corrupt_val",
    [
        ("completed", "active_plan_json", "{corrupt"),
        ("completed", "working_set_json", "{}"),
        ("completed", "web_chat_state_json", "[1, 2]"),
        ("paused", "active_plan_json", "{corrupt"),
        ("paused", "working_set_json", "{corrupt"),
        ("paused", "web_chat_state_json", "{corrupt"),
        ("ingested", "working_set_json", "{corrupt"),
        ("ingested", "active_plan_json", "[1, 2]"),
        ("ingested", "web_chat_state_json", "{corrupt"),
        ("committed", "working_set_json", "{corrupt"),
        ("committed", "active_plan_json", "[1, 2]"),
        ("plan_task", "active_plan_json", "{corrupt"),
        ("plan_task", "working_set_json", "{}"),
    ],
)
def test_corrupt_json_heals_from_assistant_snapshot_quarantines_and_notifies(agent_workspace, settlement, column, corrupt_val):
    """D1 (I-6, I-8): Corrupt or wrong-type JSON in a write transaction restores from the newest parseable assistant snapshot, quarantines raw bytes in agent.db, and reports a repair notice without locking the session."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_heal_{settlement}_{column}"
    snap_plan = {
        "title": "Restored Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/a.py"]}],
    }
    snap_ws = [{"filepath": "vfs://alpha/restored.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": False}]
    snap_hashes = {"vfs://alpha/restored.py": "full:abc123"}

    extra = {
        "active_plan_json": json.dumps(snap_plan),
        "working_set_json": json.dumps(snap_ws),
        "web_chat_state_json": json.dumps({"window_mode": "same_window", "sent_hashes": snap_hashes}),
    }
    extra[column] = corrupt_val
    seed_chat_session(agent_ctx, sid, **extra)
    _seed_assistant_snapshot(
        agent_ctx, sid, "msg_asst_good", 2,
        snap={"working_set": snap_ws, "active_plan": snap_plan, "sent_hashes": snap_hashes},
    )
    s_row = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())

    if settlement == "completed":
        out = settle_completed_turn(
            agent_ctx, session_id=sid, s_row=s_row, user_prompt="Hi", mode="code",
            attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
            updated_summary="", updated_compacted_view={},
            routine_result={"response": "Done.", "raw_response": "Done.", "mode": "code", "routine_id": "code", "envelope": RoutineEnvelope(session_id=sid, routine_id="code")},
        )
        notices = out["artifact"].get("repair_notices") or []
    elif settlement == "paused":
        out = settle_paused_turn(
            agent_ctx, session_id=sid, routine_id="code",
            routine_result={"status": "paused_for_user", "routine_id": "code", "pending_handoff": {"node_id": "n1"}, "envelope": RoutineEnvelope(session_id=sid, routine_id="code")},
            existing_ws_list=[],
        )
        notices = out["artifact"].get("repair_notices") or []
    elif settlement == "ingested":
        out = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text="Hello prose.")
        notices = out.get("repair_notices") or []
    elif settlement == "committed":
        out = settle_committed_transaction(agent_ctx, sid, "tx_123", ["vfs://alpha/a.py"])
        notices = out.get("repair_notices") or []
    else:
        out = settle_plan_task_action(agent_ctx, session_id=sid, action="complete_and_advance", task_id="T1")
        notices = out.get("repair_notices") or []

    # 1. Raw corrupt bytes quarantined in agent.db in the same transaction
    q_rows = agent_ctx.db.execute(
        "SELECT column_name, raw_value, restored_from_msg_id, restored_from_seq FROM session_json_quarantine WHERE session_id=?",
        (sid,),
    ).fetchall()
    q_match = [dict(r) for r in q_rows if r["column_name"] == column]
    assert q_match, f"Expected quarantine row for {column} in session_json_quarantine"
    assert q_match[0]["raw_value"] == corrupt_val
    assert q_match[0]["restored_from_msg_id"] == "msg_asst_good"
    assert q_match[0]["restored_from_seq"] == 2

    # 2. Notice tells the person which field was restored and from which turn (on return value and as a persisted event message)
    assert any(column in n and ("#2" in n or "msg_asst_good" in n) for n in notices), f"Expected repair notice naming {column} and turn #2, got {notices}"
    evt_rows = agent_ctx.db.execute(
        "SELECT content FROM chat_messages WHERE session_id=? AND role='event' ORDER BY seq ASC",
        (sid,),
    ).fetchall()
    assert len(evt_rows) == 1, f"Expected 1 repair event message in chat_messages, got {len(evt_rows)}"
    assert column in evt_rows[0]["content"] and ("#2" in evt_rows[0]["content"] or "msg_asst_good" in evt_rows[0]["content"]), (
        f"Event message must name repaired field {column} and restored turn: {evt_rows[0]['content']}"
    )

    # 3. Persisted session row now holds valid JSON of the right type (never still corrupt)
    repaired_raw = agent_ctx.db.execute(f"SELECT {column} FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()[column]
    repaired_val = json.loads(repaired_raw)
    if column == "working_set_json":
        assert isinstance(repaired_val, list)
        assert any(w.get("filepath") == "vfs://alpha/restored.py" for w in repaired_val)
    elif column == "active_plan_json":
        assert isinstance(repaired_val, dict) and repaired_val.get("title") == "Restored Plan"
    else:
        assert isinstance(repaired_val, dict) and repaired_val.get("sent_hashes") == snap_hashes


def test_corrupt_json_falls_back_to_default_when_no_snapshot_parses(agent_workspace):
    """D1: When no assistant snapshot parses, a corrupt field falls back to its default, quarantines raw bytes, and emits a notice."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_heal_no_snap"
    seed_chat_session(agent_ctx, sid, working_set_json="{corrupt_ws")
    # Seed an assistant row whose own context_hashes_json is corrupt so no snapshot parses
    agent_ctx.db.execute(
        "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
        "VALUES ('msg_bad_snap', ?, 1, 'assistant', 'Bad snap', 'Bad snap', ?, '{not_json')",
        (sid, time.time()),
    )
    agent_ctx.db.commit()

    out = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text="Next note.")
    notices = out.get("repair_notices") or []
    assert any("working_set_json" in n for n in notices)
    q_row = agent_ctx.db.execute(
        "SELECT raw_value, restored_from_msg_id FROM session_json_quarantine WHERE session_id=? AND column_name='working_set_json'",
        (sid,),
    ).fetchone()
    assert q_row is not None and q_row["raw_value"] == "{corrupt_ws"
    assert q_row["restored_from_msg_id"] == ""


def test_corrupt_token_ledger_and_compacted_view_reset_with_quarantine_and_zero_llm_calls(agent_workspace):
    """D1: Corrupt token_ledger_json resets with notice; corrupt compacted_view_json resets to empty with notice and makes zero LLM calls."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_heal_ledger_compact"
    seed_chat_session(agent_ctx, sid, token_ledger_json="[1, 2]", compacted_view_json="{corrupt_cv", summary="Old summary")
    s_row = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())

    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=AssertionError("Must not call LLM while healing")):
        out = settle_completed_turn(
            agent_ctx, session_id=sid, s_row=s_row, user_prompt="Hi", mode="code",
            attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
            updated_summary="Old summary", updated_compacted_view={},
            routine_result={"response": "Done.", "raw_response": "Done.", "mode": "code", "routine_id": "code", "envelope": RoutineEnvelope(session_id=sid, routine_id="code")},
        )

    notices = out["artifact"].get("repair_notices") or []
    assert any("token_ledger_json" in n for n in notices), f"Expected token_ledger_json notice, got {notices}"
    assert any("compacted_view_json" in n for n in notices), f"Expected compacted_view_json notice, got {notices}"
    q_cols = {
        r["column_name"]
        for r in agent_ctx.db.execute("SELECT column_name FROM session_json_quarantine WHERE session_id=?", (sid,)).fetchall()
    }
    assert {"token_ledger_json", "compacted_view_json"}.issubset(q_cols)


def test_read_only_session_load_heals_corrupt_fields_without_500_or_db_write(agent_workspace):
    """D1: Read-only GET agent/messages/<sid> never 500s on corrupt or wrong-type JSON; it returns snapshot-restored values and repair_notices without writing to DB."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_readonly_heal"
    snap_ws = [{"filepath": "vfs://alpha/a.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": False}]
    snap_plan = {"title": "RO Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "S1", "completed": False, "targets": ["vfs://alpha/a.py"]}]}
    seed_chat_session(
        agent_ctx, sid,
        working_set_json="{}",
        active_plan_json="[1, 2]",
        token_ledger_json="{corrupt",
        compacted_view_json="[bad]",
    )
    _seed_assistant_snapshot(agent_ctx, sid, "msg_ro_1", 1, snap={"working_set": snap_ws, "active_plan": snap_plan, "sent_hashes": {}})

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    resp = client.get(f"/api/default/agent/messages/{sid}")
    assert resp.status_code == 200
    body = resp.get_json()
    assert isinstance(body["working_set"], list) and body["working_set"][0]["filepath"] == "vfs://alpha/a.py"
    assert isinstance(body["active_plan"], dict) and body["active_plan"]["title"] == "RO Plan"
    notices = body.get("repair_notices") or []
    assert any("working_set_json" in n for n in notices)
    assert any("active_plan_json" in n for n in notices)
    # Read-only path must not mutate chat_sessions or insert event messages
    raw_ws = agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"]
    assert raw_ws == "{}"
    evt_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=? AND role='event'", (sid,)).fetchone()["cnt"]
    assert evt_cnt == 0


def test_web_chat_state_merge_strict_on_corrupt_json():
    """D1: merge_web_chat_state stops being tolerant of corrupt or wrong-type JSON, while None/''/'null' still default to {}."""
    assert session_ledger.merge_web_chat_state(None, a=1) == {"a": 1}
    assert session_ledger.merge_web_chat_state("", a=1) == {"a": 1}
    assert session_ledger.merge_web_chat_state("null", a=1) == {"a": 1}
    with pytest.raises(ValueError):
        session_ledger.merge_web_chat_state("{corrupt", a=1)
    with pytest.raises(ValueError):
        session_ledger.merge_web_chat_state("[1, 2]", a=1)


# --- Round 2 (I-7 & I-26): Missing sessions raise inside transactions; unknown plan_task action raises 400 ---

def test_missing_session_raises_in_committed_ingested_and_promote_transactions(agent_workspace):
    """I-7: settle_committed_transaction, settle_ingested_reply, and promote_to_file raise SessionNotFoundError when the session row is missing inside the transaction."""
    agent_ctx = agent_bp.get_context("default")

    with pytest.raises(SessionNotFoundError):
        settle_committed_transaction(agent_ctx, "ses_missing_commit", "tx_1", ["vfs://alpha/a.py"])

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    r_tx = client.post("/api/default/agent/record_transaction", json={"session_id": "ses_missing_commit", "transaction_id": "tx_1"})
    assert r_tx.status_code == 404

    with pytest.raises(SessionNotFoundError):
        settle_ingested_reply(agent_ctx, session_id="ses_missing_ingest", role="assistant", raw_text="Orphan prose.")
    orphan_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id='ses_missing_ingest'").fetchone()["cnt"]
    assert orphan_cnt == 0

    # promote_to_file: if session is deleted concurrently between pre-read and transaction, must raise SessionNotFoundError
    sid_race = "ses_promote_race"
    plan_json = json.dumps({"title": "Race Plan", "is_ephemeral": True, "active_task_id": "T1", "tasks": [{"id": "T1", "description": "S1", "completed": False, "targets": ["vfs://alpha/a.py"]}]})
    seed_chat_session(agent_ctx, sid_race, active_plan_json=plan_json)
    orig_save = agent_ctx.vfs.save

    def _delete_during_save(uri, content, *a, **kw):
        res = orig_save(uri, content, *a, **kw)
        agent_ctx.db.execute("DELETE FROM chat_sessions WHERE session_id=?", (sid_race,))
        agent_ctx.db.commit()
        return res

    with patch.object(agent_ctx.vfs, "save", side_effect=_delete_during_save):
        with pytest.raises(SessionNotFoundError):
            settle_plan_task_action(agent_ctx, session_id=sid_race, action="promote_to_file", repo="alpha")


def test_plan_task_unknown_action_raises_400(agent_workspace):
    """I-26: Unknown action in settle_plan_task_action raises SessionActionError(400) instead of running complete_and_advance."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_bad_action"
    plan_json = json.dumps({"title": "Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "S1", "completed": False, "targets": ["vfs://alpha/a.py"]}]})
    seed_chat_session(agent_ctx, sid, active_plan_json=plan_json)

    with pytest.raises(SessionActionError) as exc_info:
        settle_plan_task_action(agent_ctx, session_id=sid, action="bogus_action", task_id="T1")
    assert exc_info.value.status_code == 400

    # T1 must remain incomplete
    saved = json.loads(agent_ctx.db.execute("SELECT active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["active_plan_json"])
    assert saved["tasks"][0]["completed"] is False

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    resp = client.post("/api/default/agent/plan_task", json={"session_id": sid, "action": "bogus_action", "task_id": "T1"})
    assert resp.status_code == 400


def test_repair_event_carries_event_kind_and_renders_as_notice_in_js(agent_workspace):
    """Item 2: Hydrated repair event carries event_kind='repair', and renderAgentMessageItem renders it as a notice showing its text rather than a rewind group."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_repair_event_kind"
    snap_ws = [{"filepath": "vfs://alpha/restored.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": False}]
    seed_chat_session(agent_ctx, sid, working_set_json="{corrupt")
    _seed_assistant_snapshot(agent_ctx, sid, "msg_asst_good", 2, snap={"working_set": snap_ws, "active_plan": None, "sent_hashes": {}})

    settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text="After repair.")
    hydrated = load_session_state(agent_ctx, sid)
    repair_evts = [m for m in hydrated["messages"] if m.get("role") == "event"]
    assert len(repair_evts) == 1
    assert repair_evts[0].get("event_kind") == "repair", f"Expected event_kind='repair' on hydrated event: {repair_evts[0]}"

    if not shutil.which("node"):
        pytest.skip("Node.js binary is not installed in PATH")
    loader_path = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()
    script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { renderAgentMessageItem } = await import('/static/extensions/agent/agent_staged_stacks.js');

const flattenLit = (val) => {
    if (val === null || val === undefined || val === false) return '';
    if (typeof val === 'string' || typeof val === 'number') return String(val);
    if (Array.isArray(val)) return val.map(flattenLit).join('');
    if (typeof val === 'object' && Array.isArray(val.strings) && Array.isArray(val.values)) {
        let out = '';
        for (let i = 0; i < val.strings.length; i++) {
            out += val.strings[i];
            if (i < val.values.length) out += flattenLit(val.values[i]);
        }
        return out;
    }
    return '';
};

const repairMsg = {
    role: 'event',
    event_kind: 'repair',
    message_id: 'msg_rep_1',
    seq: 3,
    content: 'Session repair: Restored corrupt working_set_json from Turn #2 (msg_asst_good).'
};
const repairHtml = flattenLit(renderAgentMessageItem({}, repairMsg, 0));
assert.ok(repairHtml.includes('Restored corrupt working_set_json from Turn #2'), 'Repair event must show its notice text: ' + repairHtml);
assert.ok(!repairHtml.includes('rewound'), 'Repair event must not render as a rewind group: ' + repairHtml);
assert.ok(repairHtml.includes('padding="compact"') && repairHtml.includes('gap="compact"'), 'Repair notice must use universal scale compact: ' + repairHtml);
assert.ok(!repairHtml.includes('padding="xs"') && !repairHtml.includes('gap="xs"'), 'Repair notice must not use non-standard xs scale: ' + repairHtml);

const rewindMsg = {
    role: 'event',
    message_id: 'msg_rw_1',
    seq: 4,
    content: 'Rewound to before #2',
    superseded_count: 2,
    superseded_messages: [
        { role: 'user', seq: 2, message_id: 'm2', content: 'Old prompt' },
        { role: 'assistant', seq: 3, message_id: 'm3', content: 'Old reply' }
    ]
};
const rewindHtml = flattenLit(renderAgentMessageItem({}, rewindMsg, 1));
assert.ok(rewindHtml.includes('2 messages rewound'), 'Rewind event must still render rewind group: ' + rewindHtml);
console.log('REPAIR_EVENT_JS_OK');
"""
    res = execute_binary(
        ["node", "--import", loader_path.as_posix(), "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15.0,
    )
    assert res.returncode == 0, f"Node repair event render test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "REPAIR_EVENT_JS_OK" in res.stdout


def test_promote_to_file_heals_corrupt_active_plan_json_without_500(agent_workspace):
    """Item 3: promote_to_file heals corrupt active_plan_json (restoring from snapshot -> 200, or falling back -> 404), quarantining and recording an event without HTTP 500."""
    agent_ctx = agent_bp.get_context("default")
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()

    # Case A: corrupt active_plan_json with a parseable assistant snapshot -> heals, promotes, returns 200
    sid_snap = "ses_promote_heal_snap"
    snap_plan = {
        "title": "Healed Promote Plan",
        "is_ephemeral": True,
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/a.py"]}],
    }
    seed_chat_session(agent_ctx, sid_snap, active_plan_json="{corrupt_promote")
    _seed_assistant_snapshot(agent_ctx, sid_snap, "msg_prom_snap", 2, snap={"working_set": [], "active_plan": snap_plan, "sent_hashes": {}})

    resp_ok = client.post("/api/default/agent/plan_task", json={"session_id": sid_snap, "action": "promote_to_file", "repo": "alpha"})
    assert resp_ok.status_code == 200, f"Expected 200 after healing corrupt active_plan_json, got {resp_ok.status_code}: {resp_ok.get_json()}"
    body_ok = resp_ok.get_json()
    assert body_ok["status"] == "success"
    assert body_ok["plan_filepath"].startswith("vfs://alpha/docs/plans/")
    assert any("active_plan_json" in n and "#2" in n for n in (body_ok.get("repair_notices") or []))
    q_row = agent_ctx.db.execute(
        "SELECT raw_value, restored_from_msg_id FROM session_json_quarantine WHERE session_id=? AND column_name='active_plan_json'",
        (sid_snap,),
    ).fetchone()
    assert q_row is not None and q_row["raw_value"] == "{corrupt_promote" and q_row["restored_from_msg_id"] == "msg_prom_snap"
    evt_rows = agent_ctx.db.execute("SELECT content FROM chat_messages WHERE session_id=? AND role='event'", (sid_snap,)).fetchall()
    assert len(evt_rows) == 1 and "active_plan_json" in evt_rows[0]["content"]

    # Case B: corrupt active_plan_json with no snapshot -> returns 404 (not 500)
    sid_nosnap = "ses_promote_heal_nosnap"
    seed_chat_session(agent_ctx, sid_nosnap, active_plan_json="{corrupt_nosnap")
    resp_404 = client.post("/api/default/agent/plan_task", json={"session_id": sid_nosnap, "action": "promote_to_file", "repo": "alpha"})
    assert resp_404.status_code == 404, f"Expected 404 (not 500) when corrupt active_plan_json has no snapshot, got {resp_404.status_code}"


def test_turn_start_heals_corrupt_columns_and_skips_snapshot_query_on_happy_path(agent_workspace):
    """Items 2 & 3: submit_prompt and _execute_agent_turn heal corrupt JSON columns from the newest assistant snapshot, and submit_prompt does not list assistant messages on clean rows."""
    agent_ctx = agent_bp.get_context("default")

    # 1. Happy path: clean session triggers 0 assistant-snapshot queries in submit_prompt
    sid_clean = "ses_start_clean"
    seed_chat_session(agent_ctx, sid_clean, working_set_json="[]", active_plan_json="{}", web_chat_state_json="{}")
    with patch.object(engine_agent_mod, "_list_live_session_messages", side_effect=AssertionError("Must not query messages on clean row")), \
            patch.object(type(agent_ctx.jobs), "submit", return_value="job_clean"):
        res_clean = agent_ctx.call("agent.prompt", wait=False, session_id=sid_clean, prompt="Hello", mode="ask")
    assert res_clean.get("status") == "accepted"

    # 2. Corrupt row: submit_prompt restores active_plan and run_pin working set into the user snapshot
    sid_corrupt = "ses_start_corrupt"
    snap_ws = [{"filepath": "vfs://alpha/run_pin.md", "tier": "reference", "idle_turns": 0, "user_pinned": False, "run_pin": True}]
    snap_plan = {
        "title": "Start Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/a.py"]}],
    }
    seed_chat_session(agent_ctx, sid_corrupt, working_set_json="{corrupt", active_plan_json="[1, 2]", web_chat_state_json="{bad")
    _seed_assistant_snapshot(
        agent_ctx, sid_corrupt, "msg_start_snap", 1,
        snap={"working_set": snap_ws, "active_plan": snap_plan, "sent_hashes": {"vfs://alpha/a.py": "full:abc"}},
    )
    with patch.object(type(agent_ctx.jobs), "submit", return_value="job_corrupt"):
        res_c = agent_ctx.call("agent.prompt", wait=False, session_id=sid_corrupt, prompt="Continue", mode="code")
    u_mid = res_c["message_id"]
    u_row = agent_ctx.db.execute("SELECT context_hashes_json FROM chat_messages WHERE message_id=?", (u_mid,)).fetchone()
    u_env = json.loads(u_row["context_hashes_json"])["__envelope__"]
    assert isinstance(u_env.get("active_plan"), dict) and u_env["active_plan"].get("title") == "Start Plan", f"submit_prompt must heal active_plan: {u_env}"
    assert any(w.get("filepath") == "vfs://alpha/run_pin.md" and w.get("run_pin") for w in (u_env.get("working_set") or [])), f"submit_prompt must heal run_pin working_set: {u_env}"
    assert u_env.get("sent_hashes") == {"vfs://alpha/a.py": "full:abc"}

    # 3. _execute_agent_turn heals corrupt active_plan_json and working_set_json before invoking execute_declarative_routine
    captured_inputs = {}

    def _fake_exec(ctx, **kwargs):
        captured_inputs.update(kwargs.get("inputs") or {})
        return {"status": "completed", "response": "Ok.", "raw_response": "Ok.", "mode": "code", "routine_id": "code", "envelope": RoutineEnvelope(session_id=sid_corrupt, routine_id="code")}

    with patch.object(engine_agent_mod, "execute_declarative_routine", side_effect=_fake_exec):
        _execute_agent_turn(agent_ctx, session_id=sid_corrupt, user_prompt="Continue", mode="code", routine_id="code", turn_message_id=u_mid)
    assert isinstance(captured_inputs.get("active_plan"), dict) and captured_inputs["active_plan"].get("title") == "Start Plan"
    assert captured_inputs.get("run_pinned_files") == ["vfs://alpha/run_pin.md"]
    assert captured_inputs.get("web_chat_sent_hashes") == {"vfs://alpha/a.py": "full:abc"}


def test_handoff_heals_corrupt_web_chat_state_skips_query_when_clean_and_uses_resolve_target_context_length(agent_workspace):
    """Items 2 & 3: build_web_chat_handoff_branch heals corrupt web_chat_state_json (never silently skipping test runs), makes 0 snapshot queries on clean rows, and collect_wavefront_handoff_branches uses context_length from llm.resolve_target."""
    agent_ctx = agent_bp.get_context("default")

    def _fake_call(cap, **kwargs):
        if cap == "testing.runs":
            return {"runs": [{"run_id": "r_heal_wc", "repo": "alpha", "status": "failed", "finished_at": 200.0}]}
        if cap == "testing.run.text":
            return {"text": "Test Run r_heal_wc (alpha): failed"}
        if cap == "llm.resolve_target":
            return {"model": "custom-big", "is_web_chat": True, "context_length": 320000}
        return {}

    # 1. Clean row: 0 assistant-snapshot queries in build_web_chat_handoff_branch
    sid_clean = "ses_ho_clean"
    seed_chat_session(agent_ctx, sid_clean, web_chat_state_json="{}")
    with patch.object(session_ledger, "list_live_session_messages", side_effect=AssertionError("Must not query messages on clean row")), \
            patch.object(type(agent_ctx), "call", side_effect=_fake_call):
        b_clean = handoff_contract_mod.build_web_chat_handoff_branch(
            agent_ctx, {"id": "n1", "tier": "thinking"}, {"id": "code"}, "code", 0,
            RoutineEnvelope(session_id=sid_clean, user_prompt="fix"), threading.RLock(),
            user_prompt="fix", routine_includes=[], context_nonce="n1", secret_values=[],
            extra_inputs={}, is_manual_transport=True, session_id=sid_clean,
            session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
        )
    assert "r_heal_wc" in b_clean["prompt_text"]

    # 2. Corrupt web_chat_state_json: heals in memory instead of raising and skipping test runs
    sid_corrupt = "ses_ho_corrupt"
    seed_chat_session(agent_ctx, sid_corrupt, web_chat_state_json="{corrupt_wc")
    with patch.object(type(agent_ctx), "call", side_effect=_fake_call):
        b_corrupt = handoff_contract_mod.build_web_chat_handoff_branch(
            agent_ctx, {"id": "n1", "tier": "thinking"}, {"id": "code"}, "code", 0,
            RoutineEnvelope(session_id=sid_corrupt, user_prompt="fix"), threading.RLock(),
            user_prompt="fix", routine_includes=[], context_nonce="n1", secret_values=[],
            extra_inputs={}, is_manual_transport=True, session_id=sid_corrupt,
            session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
        )
    assert "r_heal_wc" in b_corrupt["prompt_text"], f"Corrupt web_chat_state_json must not skip test-run injection: {b_corrupt['prompt_text']}"

    # 3. collect_wavefront_handoff_branches reads context_length from llm.resolve_target without calling get_model_context_length
    env_ctx = RoutineEnvelope(session_id=sid_clean, user_prompt="fix")
    with patch.object(type(agent_ctx), "call", side_effect=_fake_call), \
            patch.object(handoff_contract_mod, "get_model_context_length", side_effect=AssertionError("Must use context_length from llm.resolve_target")):
        branches, _, _ = handoff_contract_mod.collect_wavefront_handoff_branches(
            agent_ctx, [{"id": "n1", "type": "llm", "tier": "thinking"}], {},
            {"id": "code"}, "code", 0, env_ctx, threading.RLock(),
            user_prompt="fix", routine_includes=[], context_nonce="n1", secret_values=[],
            extra_inputs={}, is_manual_transport=False, active_profile_id="default",
            rag_strategy_val="blast_radius", session_id=sid_clean,
            session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
        )
    assert len(branches) == 1
    assert env_ctx.model_context_length == 320000
    assert env_ctx.context_soft_ceiling == 240000


@pytest.mark.parametrize(
    "case_name,extra_cols,expected_q_cols",
    [
        ("compacted_view_only", {"compacted_view_json": "{corrupt_cv", "summary": "Stale"}, {"compacted_view_json"}),
        ("web_chat_state_only", {"web_chat_state_json": "{corrupt_wc"}, {"web_chat_state_json"}),
        (
            "both_columns",
            {"compacted_view_json": "{corrupt_cv", "web_chat_state_json": "{corrupt_wc", "summary": "Stale"},
            {"compacted_view_json", "web_chat_state_json"},
        ),
    ],
)
def test_rewind_heals_corrupt_compacted_view_and_web_chat_state_inside_transaction(agent_workspace, case_name, extra_cols, expected_q_cols):
    """Item 5: settle_forward_rewind heals corrupt compacted_view_json and/or web_chat_state_json inside the rewind transaction, quarantining each and emitting one repair event."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_rewind_corrupt_{case_name}"
    seed_chat_session(agent_ctx, sid, **extra_cols)
    u_mid = settle_prompt_submission(
        agent_ctx, session_id=sid, is_resume=False, prompt_content="First prompt", raw_prompt="First prompt",
        envelope_snapshot={"working_set": [], "sent_hashes": {}}, auto_title="", job_id="j1", now=10.0,
    )

    out = settle_forward_rewind(agent_ctx, message_id=u_mid, restore_composer=False)
    assert out["status"] == "success"
    rw_notices = out.get("repair_notices") or []
    for col in expected_q_cols:
        assert any(col in n for n in rw_notices), f"{case_name}: settle_forward_rewind must return repair_notices naming {col}, got {rw_notices}"
    q_cols = {
        r["column_name"]
        for r in agent_ctx.db.execute("SELECT column_name FROM session_json_quarantine WHERE session_id=?", (sid,)).fetchall()
    }
    assert expected_q_cols == q_cols, f"{case_name}: expected quarantined columns {expected_q_cols}, got {q_cols}"
    row_after = agent_ctx.db.execute("SELECT compacted_view_json, web_chat_state_json, summary FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
    if "compacted_view_json" in expected_q_cols:
        assert json.loads(row_after["compacted_view_json"]) == {"compacted_up_to_seq": 0, "blocks": []}
        assert row_after["summary"] == ""
    assert isinstance(json.loads(row_after["web_chat_state_json"]), dict)
    hydrated = load_session_state(agent_ctx, sid)
    repair_evts = [m for m in hydrated["messages"] if m.get("role") == "event" and m.get("event_kind") == "repair"]
    assert len(repair_evts) == 1
    for col in expected_q_cols:
        assert col in repair_evts[0]["content"]


def test_session_ledger_does_not_import_session_views():
    """Import DAG guard: session_ledger.py (SQL layer) imports nothing from session_views.py (read model)."""
    tree = ast.parse(Path(session_ledger.__file__).read_text(encoding="utf-8"))
    bad_imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and "session_views" in node.module:
            bad_imports.append(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if "session_views" in alias.name:
                    bad_imports.append(alias.name)
    assert bad_imports == [], f"session_ledger.py must not import session_views: {bad_imports}"


def test_resolve_session_budget_state_with_empty_and_zeroed_token_ledger(agent_workspace):
    """Item 6 (Guard): resolve_session_budget_state produces identical budget/ceiling state for {} and zeroed token_ledger defaults, while {} does not add counter keys."""
    agent_ctx = agent_bp.get_context("default")
    b_empty = resolve_session_budget_state(agent_ctx, "ses_b1", {}, since_ts=-1.0, ratchet=False)
    b_zeroed = resolve_session_budget_state(
        agent_ctx, "ses_b1", {"prompt_tokens": 0, "completion_tokens": 0, "saved_by_slicing": 0}, since_ts=-1.0, ratchet=False
    )
    for key in ("by_tier", "total_cost_usd", "budget_limit_usd", "budget_step_usd", "model_context_length", "context_soft_ceiling"):
        assert b_empty[key] == b_zeroed[key]
    assert "prompt_tokens" not in b_empty
    assert b_zeroed["prompt_tokens"] == 0


def test_scope_checks_heal_corrupt_session_columns_before_evaluating_directives(agent_workspace):
    """Item 2: settle_ingested_reply and settle_completed_turn (when env.active_plan is absent) heal corrupt active_plan_json and working_set_json in memory before running step-read, run-pin, and read-promotion checks."""
    agent_ctx = agent_bp.get_context("default")
    snap_plan = {
        "title": "Guarded Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Edit a.py", "targets": ["vfs://alpha/a.py"], "reads": ["vfs://alpha/ro.py"], "completed": False}],
    }
    snap_ws = [{"filepath": "vfs://alpha/brief.md", "tier": "reference", "idle_turns": 0, "user_pinned": False, "run_pin": True}]
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"

    # 2a. settle_ingested_reply refuses patches touching restored step-read and run-pin files
    for idx, ro_target in enumerate(("vfs://alpha/ro.py", "vfs://alpha/brief.md")):
        sid = f"ses_scope_ingest_{idx}"
        seed_chat_session(agent_ctx, sid, active_plan_json="{corrupt_p", working_set_json="{corrupt_ws")
        _seed_assistant_snapshot(agent_ctx, sid, f"msg_sc_{idx}", 1, snap={"working_set": snap_ws, "active_plan": snap_plan, "sent_hashes": {}})
        patch_reply = f"Trying edit.\n{c_open} FILE: {ro_target}\n{c_open} SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE"
        out = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=patch_reply)
        assert out.get("readonly_refusal"), f"Must refuse patch to restored read-only file {ro_target}: {out}"
        assert out.get("unapplied_patches") == ""

    # 2b. settle_completed_turn (when env.active_plan is None) stages read-to-target promotion against healed plan
    sid_ct = "ses_scope_completed"
    seed_chat_session(agent_ctx, sid_ct, active_plan_json="{corrupt_p")
    _seed_assistant_snapshot(agent_ctx, sid_ct, "msg_sc_ct", 1, snap={"working_set": [], "active_plan": snap_plan, "sent_hashes": {}})
    s_row_ct = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid_ct,)).fetchone())
    tm_promote = f"Need to edit ro.py.\n{c_open} TASK_MANAGE\nUPDATE: T1 | targets: vfs://alpha/a.py, vfs://alpha/ro.py\n{c_exe}"
    out_ct = settle_completed_turn(
        agent_ctx, session_id=sid_ct, s_row=s_row_ct, user_prompt="Go", mode="code",
        attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
        updated_summary="", updated_compacted_view={},
        routine_result={
            "response": "Need to edit ro.py.",
            "raw_response": tm_promote,
            "unapplied_patches": tm_promote,
            "mode": "code",
            "routine_id": "code",
            "envelope": RoutineEnvelope(session_id=sid_ct, routine_id="code", active_plan=None),
        },
    )
    staged_acts = out_ct["artifact"].get("task_actions") or []
    assert staged_acts and staged_acts[0].get("promote_reads") == ["vfs://alpha/ro.py"], f"Read promotion must be staged against healed plan, got {staged_acts}"


@pytest.mark.parametrize("p_status", ["paused_for_user", "paused_for_budget"])
def test_paused_turn_missing_session_raises_per_status(agent_workspace, p_status):
    """Item 5: settle_paused_turn raises SessionNotFoundError when the session row does not exist (tested per pause status)."""
    agent_ctx = agent_bp.get_context("default")
    with pytest.raises(SessionNotFoundError):
        settle_paused_turn(
            agent_ctx, session_id=f"ses_missing_{p_status}", routine_id="code",
            routine_result={"status": p_status, "routine_id": "code", "pending_handoff": {"node_id": "n1"}, "checkpoint": {"status": p_status}, "envelope": RoutineEnvelope(session_id=f"ses_missing_{p_status}", routine_id="code")},
        )


def test_missing_session_and_unknown_task_id_raise_inside_transactions(agent_workspace):
    """Item 5: settle_completed_turn (s_row=None, live_row=None) raises SessionNotFoundError; complete_and_advance with unknown task_id raises SessionActionError(404)."""
    agent_ctx = agent_bp.get_context("default")

    with pytest.raises(SessionNotFoundError):
        settle_completed_turn(
            agent_ctx, session_id="ses_never_existed", s_row=None, user_prompt="Hi", mode="ask",
            attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
            updated_summary="", updated_compacted_view={},
            routine_result={"response": "Orphan.", "raw_response": "Orphan.", "mode": "ask", "routine_id": "ask", "envelope": RoutineEnvelope(session_id="ses_never_existed", routine_id="ask")},
        )
    orphan_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id='ses_never_existed'").fetchone()["cnt"]
    assert orphan_cnt == 0

    sid_tid = "ses_unknown_tid"
    plan_json = json.dumps({"title": "Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "S1", "completed": False, "targets": ["vfs://alpha/a.py"]}]})
    seed_chat_session(agent_ctx, sid_tid, active_plan_json=plan_json)
    with pytest.raises(SessionActionError) as exc_info:
        settle_plan_task_action(agent_ctx, session_id=sid_tid, action="complete_and_advance", task_id="T_NO_SUCH")
    assert exc_info.value.status_code == 404

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    r_404 = client.post("/api/default/agent/plan_task", json={"session_id": sid_tid, "action": "complete_and_advance", "task_id": "T_NO_SUCH"})
    assert r_404.status_code == 404


@pytest.mark.parametrize("case_kind", ["corrupt_compacted_view", "corrupt_web_chat_state_with_watermark"])
def test_paused_for_budget_heals_corrupt_compacted_view_and_web_chat_state(agent_workspace, case_kind):
    """Item 4a: settle_paused_turn(paused_for_budget) heals corrupt compacted_view_json and web_chat_state_json (with test watermark), quarantining raw bytes and emitting a repair event."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_budget_heal_{case_kind}"
    if case_kind == "corrupt_compacted_view":
        seed_chat_session(agent_ctx, sid, compacted_view_json="{corrupt_budget_cv")
        fresh_cv = {"compacted_up_to_seq": 1, "blocks": [{"summary_id": "sum_b", "seq_range": [1, 1], "message_ids": ["m1"], "summary_text": "Fresh budget summary"}]}
        out = settle_paused_turn(
            agent_ctx, session_id=sid, routine_id="code",
            routine_result={"status": "paused_for_budget", "routine_id": "code", "checkpoint": {"status": "paused_for_budget"}},
            updated_summary="Fresh budget summary", updated_compacted_view=fresh_cv,
        )
        notices = out["artifact"].get("repair_notices") or []
        assert any("compacted_view_json" in n for n in notices), f"Expected compacted_view_json notice, got {notices}"
        q_row = agent_ctx.db.execute("SELECT raw_value FROM session_json_quarantine WHERE session_id=? AND column_name='compacted_view_json'", (sid,)).fetchone()
        assert q_row is not None and q_row["raw_value"] == "{corrupt_budget_cv"
        s_after = agent_ctx.db.execute("SELECT compacted_view_json, summary FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        assert json.loads(s_after["compacted_view_json"])["compacted_up_to_seq"] == 1
        assert s_after["summary"] == "Fresh budget summary"
        evts = agent_ctx.db.execute("SELECT content FROM chat_messages WHERE session_id=? AND role='event'", (sid,)).fetchall()
        assert len(evts) == 1 and "compacted_view_json" in evts[0]["content"]
    else:
        seed_chat_session(agent_ctx, sid, web_chat_state_json="{corrupt_budget_wc")
        cp = {"status": "paused_for_budget", "pending_handoff": {"node_id": "n1", "handoff_test_watermark": 123.0, "handoff_test_run_id": "run_1"}}
        out = settle_paused_turn(
            agent_ctx, session_id=sid, routine_id="code",
            routine_result={"status": "paused_for_budget", "routine_id": "code", "checkpoint": cp},
        )
        notices = out["artifact"].get("repair_notices") or []
        assert any("web_chat_state_json" in n for n in notices), f"Expected web_chat_state_json notice, got {notices}"
        q_row = agent_ctx.db.execute("SELECT raw_value FROM session_json_quarantine WHERE session_id=? AND column_name='web_chat_state_json'", (sid,)).fetchone()
        assert q_row is not None and q_row["raw_value"] == "{corrupt_budget_wc"
        wc_after = json.loads(agent_ctx.db.execute("SELECT web_chat_state_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["web_chat_state_json"])
        assert wc_after.get("last_handoff_test_ts") == 123.0


def test_completed_turn_healing_preserves_fresh_compaction_when_stored_compacted_view_is_corrupt(agent_workspace):
    """Item 4b: When stored compacted_view_json is corrupt, settle_completed_turn quarantines and reports it while keeping the fresh updated_compacted_view and updated_summary computed for the turn."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_keep_fresh_compaction"
    seed_chat_session(agent_ctx, sid, compacted_view_json="{corrupt_stored_cv", summary="Old")
    s_row = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())
    fresh_cv = {"compacted_up_to_seq": 2, "blocks": [{"summary_id": "sum_fresh", "seq_range": [1, 2], "message_ids": ["m1"], "summary_text": "Fresh summary"}]}

    out = settle_completed_turn(
        agent_ctx, session_id=sid, s_row=s_row, user_prompt="Hi", mode="code",
        attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
        updated_summary="Fresh summary", updated_compacted_view=fresh_cv,
        routine_result={"response": "Done.", "raw_response": "Done.", "mode": "code", "routine_id": "code", "envelope": RoutineEnvelope(session_id=sid, routine_id="code")},
    )
    notices = out["artifact"].get("repair_notices") or []
    assert any("compacted_view_json" in n for n in notices)
    q_row = agent_ctx.db.execute("SELECT raw_value FROM session_json_quarantine WHERE session_id=? AND column_name='compacted_view_json'", (sid,)).fetchone()
    assert q_row is not None and q_row["raw_value"] == "{corrupt_stored_cv"
    s_after = agent_ctx.db.execute("SELECT compacted_view_json, summary FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
    assert json.loads(s_after["compacted_view_json"])["compacted_up_to_seq"] == 2
    assert s_after["summary"] == "Fresh summary"


def test_execute_agent_turn_clears_stale_summary_when_compacted_view_is_corrupt(agent_workspace):
    """Item 3: When a turn starts on a corrupt compacted_view_json with a stale summary, _execute_agent_turn clears the stale summary before compacting so it does not survive settlement."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_stale_summary_corrupt_cv"
    seed_chat_session(agent_ctx, sid, compacted_view_json="{corrupt_turn_cv", summary="STALE_ORPHAN_SUMMARY_TEXT")
    u_mid = settle_prompt_submission(
        agent_ctx, session_id=sid, is_resume=False, prompt_content="Hello", raw_prompt="Hello",
        envelope_snapshot={"working_set": [], "sent_hashes": {}}, auto_title="", job_id="j_stale", now=10.0,
    )

    def _fake_exec(ctx, **kwargs):
        return {"status": "completed", "response": "Ok.", "raw_response": "Ok.", "mode": "code", "routine_id": "code", "envelope": RoutineEnvelope(session_id=sid, routine_id="code")}

    with patch.object(engine_agent_mod, "execute_declarative_routine", side_effect=_fake_exec):
        _execute_agent_turn(agent_ctx, session_id=sid, user_prompt="Hello", mode="code", routine_id="code", turn_message_id=u_mid)

    s_after = agent_ctx.db.execute("SELECT summary, compacted_view_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
    assert "STALE_ORPHAN_SUMMARY_TEXT" not in (s_after["summary"] or ""), f"Stale summary survived corrupt compacted_view_json repair: {s_after['summary']!r}"
    q_row = agent_ctx.db.execute("SELECT raw_value FROM session_json_quarantine WHERE session_id=? AND column_name='compacted_view_json'", (sid,)).fetchone()
    assert q_row is not None and q_row["raw_value"] == "{corrupt_turn_cv"


def test_healing_respects_explicit_none_active_plan_in_newest_snapshot(agent_workspace):
    """Item 6: When the newest assistant snapshot explicitly records active_plan=None, healing stops there and restores no plan instead of resurrecting an older turn's plan."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_none_snap"
    old_plan = {"title": "Old Cleared Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "Old", "completed": False}]}
    seed_chat_session(agent_ctx, sid, active_plan_json="{corrupt_after_clear")
    _seed_assistant_snapshot(agent_ctx, sid, "msg_old_plan", 1, snap={"working_set": [], "active_plan": old_plan, "sent_hashes": {}})
    _seed_assistant_snapshot(agent_ctx, sid, "msg_cleared_plan", 2, snap={"working_set": [], "active_plan": None, "sent_hashes": {}})

    hydrated = load_session_state(agent_ctx, sid)
    assert hydrated["active_plan"] is None, f"Must not resurrect old plan past explicit active_plan=None snapshot: {hydrated['active_plan']}"


@pytest.mark.parametrize(
    "case,bad_action",
    [
        ("bad_uri", {"op": "add", "task_id": "T2", "kind": "edit", "targets": ["https://example.com/a.py"], "description": "Bad URI"}),
        ("bad_kind", {"op": "add", "task_id": "T2", "kind": "bogus_kind", "targets": ["vfs://alpha/a.py"], "description": "Bad kind"}),
    ],
)
def test_plan_task_apply_task_actions_returns_400_and_rolls_back_on_bad_uri_or_kind(agent_workspace, case, bad_action):
    """Item 2: POST agent/plan_task apply_task_actions with bad URI or kind returns 400 (not 500) and rolls back."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_pt_bad_{case}"
    init_plan = {"title": "Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "S1", "completed": False, "targets": ["vfs://alpha/a.py"]}]}
    seed_chat_session(agent_ctx, sid, active_plan_json=json.dumps(init_plan))

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    resp = client.post("/api/default/agent/plan_task", json={
        "session_id": sid,
        "action": "apply_task_actions",
        "task_actions": [{"op": "complete", "task_id": "T1"}, bad_action],
    })
    assert resp.status_code == 400, f"{case}: expected 400, got {resp.status_code}: {resp.get_json()}"
    saved = json.loads(agent_ctx.db.execute("SELECT active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["active_plan_json"])
    assert saved["tasks"][0]["completed"] is False, f"{case}: failed apply_task_actions must roll back earlier actions"


def test_record_transaction_rejects_bare_string_committed_files_with_400(agent_workspace):
    """Item 2: POST agent/record_transaction with committed_files as a bare string returns 400 instead of iterating char-by-char."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_rec_tx_str"
    seed_chat_session(agent_ctx, sid)

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    resp = client.post("/api/default/agent/record_transaction", json={
        "session_id": sid,
        "transaction_id": "tx_bad_str",
        "committed_files": "abc",
    })
    assert resp.status_code == 400, f"Bare string committed_files must return 400, got {resp.status_code}"
    row = agent_ctx.db.execute("SELECT last_transaction_id FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
    assert not row["last_transaction_id"]


@pytest.mark.parametrize(
    "bad_op,expected_status",
    [
        ({"op": "complete", "task_id": "T_MISSING"}, 404),
        ({"op": "reopen", "task_id": "T_MISSING"}, 404),
        ({"op": "drop", "task_id": "T_MISSING"}, 404),
        ({"op": "bogus_op", "task_id": "T1"}, 400),
    ],
)
def test_apply_task_actions_raises_and_rolls_back_on_missing_task_or_unknown_op(agent_workspace, bad_op, expected_status):
    """Item 3: apply_task_actions raises SessionActionError (404 for unknown task_id on complete/reopen/drop, 400 for unknown op) and rolls back."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_ata_{bad_op['op']}"
    init_plan = {"title": "Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "S1", "completed": False, "targets": ["vfs://alpha/a.py"]}]}
    seed_chat_session(agent_ctx, sid, active_plan_json=json.dumps(init_plan))

    with pytest.raises(SessionActionError) as exc_info:
        settle_plan_task_action(
            agent_ctx,
            session_id=sid,
            action="apply_task_actions",
            task_actions=[{"op": "add", "task_id": "T2", "kind": "verify", "description": "Temp"}, bad_op],
        )
    assert exc_info.value.status_code == expected_status
    saved = json.loads(agent_ctx.db.execute("SELECT active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["active_plan_json"])
    assert [t["id"] for t in saved["tasks"]] == ["T1"], "Failed apply_task_actions must roll back earlier add"


def test_rewind_quarantines_corrupt_ws_and_plan_and_raises_on_missing_session(agent_workspace):
    """Item 5: supersede_from_message quarantines corrupt working_set_json and active_plan_json (with restored_from metadata when available) and raises SessionNotFoundError when chat_sessions row is missing."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_rewind_ws_plan_corrupt"
    seed_chat_session(agent_ctx, sid, working_set_json="{corrupt_rw_ws", active_plan_json="[bad_rw_plan")
    _seed_assistant_snapshot(
        agent_ctx, sid, "msg_rw_asst", 1,
        snap={"working_set": [{"filepath": "vfs://alpha/a.py", "tier": "pinned"}], "active_plan": None, "sent_hashes": {}},
    )
    u_mid = settle_prompt_submission(
        agent_ctx, session_id=sid, is_resume=False, prompt_content="Turn 2", raw_prompt="Turn 2",
        envelope_snapshot={"working_set": [], "sent_hashes": {}}, auto_title="", job_id="j_rw", now=20.0,
    )

    out = settle_forward_rewind(agent_ctx, message_id=u_mid, restore_composer=False)
    assert out["status"] == "success"
    q_rows = {
        r["column_name"]: dict(r)
        for r in agent_ctx.db.execute(
            "SELECT column_name, raw_value, restored_from_msg_id, restored_from_seq FROM session_json_quarantine WHERE session_id=?",
            (sid,),
        ).fetchall()
    }
    assert {"working_set_json", "active_plan_json"}.issubset(set(q_rows.keys())), f"Expected ws & plan quarantined, got {q_rows}"
    assert q_rows["working_set_json"]["raw_value"] == "{corrupt_rw_ws"
    assert q_rows["working_set_json"]["restored_from_msg_id"] == "msg_rw_asst"
    assert q_rows["working_set_json"]["restored_from_seq"] == 1
    notices = out.get("repair_notices") or []
    assert any("working_set_json" in n for n in notices) and any("active_plan_json" in n for n in notices)

    # Missing chat_sessions row: must raise SessionNotFoundError and not append a rewind event
    sid_orphan = "ses_rewind_missing_row"
    agent_ctx.db.execute(
        "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp) "
        "VALUES ('msg_orphan_u1', ?, 1, 'user', 'Orphan', 'Orphan', 10.0)",
        (sid_orphan,),
    )
    agent_ctx.db.commit()
    with pytest.raises(SessionNotFoundError):
        settle_forward_rewind(agent_ctx, message_id="msg_orphan_u1", restore_composer=False)
    evt_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=? AND role='event'", (sid_orphan,)).fetchone()["cnt"]
    assert evt_cnt == 0, "Rewind on missing session row must not append an event"


def test_budget_ratchet_heals_corrupt_token_ledger_and_hydrate_clears_summary_on_corrupt_cv(agent_workspace):
    """Item 5: settle_budget_ratchet quarantines corrupt token_ledger_json before overwriting; hydrate_session_payload returns empty summary when compacted_view_json was healed."""
    agent_ctx = agent_bp.get_context("default")

    # 5b. settle_budget_ratchet heals corrupt token_ledger_json
    sid_br = "ses_ratchet_corrupt"
    seed_chat_session(agent_ctx, sid_br, token_ledger_json="{corrupt_ratchet_tl")
    settle_budget_ratchet(agent_ctx, sid_br, {"budget_limit_usd": 2.0, "budget_step_usd": 1.0})
    q_row = agent_ctx.db.execute("SELECT raw_value FROM session_json_quarantine WHERE session_id=? AND column_name='token_ledger_json'", (sid_br,)).fetchone()
    assert q_row is not None and q_row["raw_value"] == "{corrupt_ratchet_tl"
    evts = agent_ctx.db.execute("SELECT content FROM chat_messages WHERE session_id=? AND role='event'", (sid_br,)).fetchall()
    assert len(evts) == 1 and "token_ledger_json" in evts[0]["content"]

    # 5c. hydrate_session_payload returns empty summary when compacted_view_json is corrupt
    sid_hy = "ses_hydrate_corrupt_cv_summary"
    seed_chat_session(agent_ctx, sid_hy, compacted_view_json="{corrupt_hy_cv", summary="STALE_HYDRATE_SUMMARY")
    state = load_session_state(agent_ctx, sid_hy)
    assert state["summary"] == "", f"hydrate_session_payload must return empty summary when compacted_view_json was healed, got {state['summary']!r}"


def test_heal_session_row_returns_repaired_columns_and_parse_json_field_drops_strict():
    """Item 6: heal_session_row_in_memory returns repaired_columns; unused strict parameter is removed from parse_json_field."""
    healed = heal_session_row_in_memory({"compacted_view_json": "{bad", "working_set_json": "[]"}, [])
    assert healed.get("repaired_columns") == ["compacted_view_json"]
    assert "strict" not in inspect.signature(parse_json_field).parameters


def test_parse_json_field_handles_empty_and_null_cleanly():
    """Guard: None, '', and 'null' still return a fresh default, while non-strict reads stay resilient."""
    assert _parse_json_field({"k": None}, "k", {}) == {}
    assert _parse_json_field({"k": ""}, "k", []) == []
    assert _parse_json_field({"k": "null"}, "k", {}) == {}
    assert _parse_json_field({"k": "{corrupt"}, "k", {}) == {}


# --- Third Review Item 3: Batch-aware validate_strict_plan_actions ---

@pytest.mark.parametrize(
    "case,actions,expected_status",
    [
        ("set_active_unknown", [{"op": "set_active", "task_id": "T_MISSING"}], 404),
        ("stage_commit_unknown", [{"op": "stage_commit", "task_id": "T_MISSING", "transaction_id": "tx_1"}], 404),
        ("update_unknown", [{"op": "update", "task_id": "T_MISSING", "description": "Nope"}], 404),
        ("add_missing_id", [{"op": "add", "kind": "edit", "description": "No id"}], 400),
        ("update_missing_id", [{"op": "update", "description": "Would overwrite active"}], 400),
        ("drop_already_completed", [{"op": "drop", "task_id": "T0"}], 400),
        ("complete_then_drop_same_batch", [{"op": "complete", "task_id": "T1"}, {"op": "drop", "task_id": "T1"}], 400),
        ("drop_then_complete_same_batch", [{"op": "drop", "task_id": "T2"}, {"op": "complete", "task_id": "T2"}], 404),
    ],
)
def test_apply_task_actions_strict_batch_validation_and_rollback(agent_workspace, case, actions, expected_status):
    """Third Review Item 3: validate_strict_plan_actions checks each op against the evolving batch state and raises SessionActionError (400 missing task_id / completed drop, 404 unknown or dropped task)."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_strict_batch_{case}"
    init_plan = {
        "title": "Batch Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T0", "description": "Already done", "completed": True, "targets": ["vfs://alpha/a.py"]},
            {"id": "T1", "description": "Active step", "completed": False, "targets": ["vfs://alpha/a.py"]},
            {"id": "T2", "description": "Next step", "completed": False, "targets": ["vfs://alpha/b.py"]},
        ],
    }
    seed_chat_session(agent_ctx, sid, active_plan_json=json.dumps(init_plan))

    with pytest.raises(SessionActionError) as exc_info:
        settle_plan_task_action(agent_ctx, session_id=sid, action="apply_task_actions", task_actions=actions)
    assert exc_info.value.status_code == expected_status, (
        f"{case}: expected status {expected_status}, got {exc_info.value.status_code} ({exc_info.value.message})"
    )

    saved = json.loads(
        agent_ctx.db.execute("SELECT active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["active_plan_json"]
    )
    assert saved == init_plan, f"{case}: failed batch must roll back completely"

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    resp = client.post("/api/default/agent/plan_task", json={"session_id": sid, "action": "apply_task_actions", "task_actions": actions})
    assert resp.status_code == expected_status, f"{case}: HTTP route expected {expected_status}, got {resp.status_code}"


# --- Fourth Review Item 1: Session delete removes session_json_quarantine rows ---

def test_delete_session_removes_quarantine_rows(agent_workspace):
    """Fourth Review Item 1: Deleting a session deletes its session_json_quarantine rows alongside chat_messages and chat_sessions in the same transaction, leaving other sessions' quarantine rows intact."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_del_quarantine"
    sid_other = "ses_keep_quarantine"
    seed_chat_session(agent_ctx, sid, working_set_json="{corrupt_del")
    seed_chat_session(agent_ctx, sid_other, working_set_json="{corrupt_keep")

    settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text="Trigger heal for deleted session.")
    settle_ingested_reply(agent_ctx, session_id=sid_other, role="assistant", raw_text="Trigger heal for kept session.")

    assert agent_ctx.db.execute(
        "SELECT COUNT(*) AS cnt FROM session_json_quarantine WHERE session_id=?", (sid,)
    ).fetchone()["cnt"] == 1
    assert agent_ctx.db.execute(
        "SELECT COUNT(*) AS cnt FROM session_json_quarantine WHERE session_id=?", (sid_other,)
    ).fetchone()["cnt"] == 1

    settle_delete_session(agent_ctx, sid)

    assert agent_ctx.db.execute(
        "SELECT COUNT(*) AS cnt FROM chat_sessions WHERE session_id=?", (sid,)
    ).fetchone()["cnt"] == 0
    assert agent_ctx.db.execute(
        "SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid,)
    ).fetchone()["cnt"] == 0
    assert agent_ctx.db.execute(
        "SELECT COUNT(*) AS cnt FROM session_json_quarantine WHERE session_id=?", (sid,)
    ).fetchone()["cnt"] == 0, "Deleting a session must delete its session_json_quarantine rows"
    assert agent_ctx.db.execute(
        "SELECT COUNT(*) AS cnt FROM session_json_quarantine WHERE session_id=?", (sid_other,)
    ).fetchone()["cnt"] == 1, "Deleting one session must not affect another session's quarantine rows"
