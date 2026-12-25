"""Unit and fitness tests for Sprints A2.9 & A2.10: single-seam session ledger, atomic turn settlement, and append-only forward rewind."""

import ast
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from akasa.context import execution_frame
from flask import Flask

import akasa.utils as akasa_utils
from akasa.db import apply_declarative_schema, get_connection
from akasa.utils import load_config
from akasa.vfs import sync_vfs_barrier
from akasa.workers import _init_worker_schema

from insetu.core.agent import engine_agent
from insetu.core.agent.engine_agent import AGENT_SCHEMA, agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent import session_ledger
from insetu.core.agent.session_ledger import (
    SessionRewindError,
    get_session_first_message_ts,
    next_session_seq,
    session_transaction,
)
from insetu.core.agent.session_views import compact_session_history, load_session_messages_state
from insetu.core.agent.session_housekeeping import (
    settle_budget_ratchet,
    settle_delete_session,
    settle_worker_error,
)
from insetu.core.agent.turn_settlement import (
    load_session_state,
    settle_committed_transaction,
    settle_completed_turn,
    settle_forward_rewind,
    settle_ingested_reply,
    settle_paused_turn,
    settle_plan_task_action,
    settle_prompt_submission,
    settle_undo,
)
from insetu.core.gather.context_assemble import project_resource_lens
from insetu.core.sdk import reset_kernel_state
from insetu.core.bridge.bridge_telemetry import build_session_telemetry_files_map
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA
from insetu.core.cartographer.cartographer import CARTOGRAPHER_SCHEMA
from insetu.core.gather.engine_gather import VFS_INDEX_SCHEMA
from insetu.core.llm.engine_llm import LLM_SCHEMA
from insetu.core.topology.engine_topology import (
    TOPOLOGY_SCHEMA,
    force_topology_scan,
    mount_topology_volumes_dynamically,
)
from tests.fitness.rules_python import BackendFitnessVisitor
from tests.unit.person_entry import as_person


class TestTurnSettlement(unittest.TestCase):
    """Verifies atomic turn settlement, concurrent seq allocation, cross-DB recovery, and session-table fitness rules."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root_path = Path(self.temp_dir.name).resolve()
        self.control_dir = self.root_path / ".insetu"
        (self.control_dir / "cache" / "db").mkdir(parents=True, exist_ok=True)
        self.repo_dir = self.root_path / "alpha"
        self.repo_dir.mkdir(parents=True, exist_ok=True)

        self.orig_cwd = akasa_utils.get_daemon_cwd()
        self.orig_env_ctrl = os.environ.get("AKASA_CONTROL_DIR")
        reset_kernel_state(cwd=self.root_path.as_posix(), control_dir=".insetu")

        (self.control_dir / "host.json").write_text(json.dumps({"port": 5005}), encoding="utf-8")
        (self.control_dir / "workspaces.json").write_text(
            json.dumps({
                "workspaces": {"default": {"config_path": "config.json"}},
                "active_workspace": "default",
            }),
            encoding="utf-8",
        )
        (self.control_dir / "config.json").write_text(
            json.dumps({
                "workspace_root": self.root_path.as_posix(),
                "extensions": ["config"],
                "target_repos": [{"repo_dir": "alpha", "title": "Alpha", "exts": [".py", ".md"]}],
            }),
            encoding="utf-8",
        )
        _init_worker_schema("default")
        apply_declarative_schema("topology", TOPOLOGY_SCHEMA, "default")
        apply_declarative_schema("cartographer", CARTOGRAPHER_SCHEMA, "default")
        apply_declarative_schema("vfs_index", VFS_INDEX_SCHEMA, "default")
        apply_declarative_schema("bridge", BRIDGE_SCHEMA, "default")
        apply_declarative_schema("agent", AGENT_SCHEMA, "default")
        mount_topology_volumes_dynamically(load_config("default"), workspace_id="default")

    def tearDown(self):
        reset_kernel_state(cwd=self.orig_cwd, control_dir=self.orig_env_ctrl or ".insetu")
        try:
            self.temp_dir.cleanup()
        except OSError:
            pass

    def _seed_session(self, agent_ctx, sid: str, **extra) -> None:
        row = {
            "session_id": sid,
            "title": "Settlement Test",
            "updated_at": time.time(),
            "seq_counter": 0,
            "active_plan_json": "{}",
            "working_set_json": "[]",
            "checkpoint_json": "null",
            "last_transaction_id": None,
            **extra,
        }
        cols = ", ".join(row.keys())
        ph = ", ".join(["?"] * len(row))
        agent_ctx.db.execute(f"INSERT INTO chat_sessions ({cols}) VALUES ({ph})", tuple(row.values()))
        agent_ctx.db.commit()

    def test_completed_turn_settlement_rolls_back_atomically(self):
        """A failure after plan update and before assistant message append leaves active_plan_json, chat_messages, and chat_sessions untouched."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_completed"
        self._seed_session(agent_ctx, sid)
        s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

        c_open = "<" * 7
        c_close = ">" * 7 + " EXECUTE"
        raw_reply = (
            f"Summary prose.\n\n"
            f"{c_open} FILE: ctx://plan/active_plan.md\n"
            f"{c_open} TASK_MANAGE\n"
            f"ADD: T1 | kind: edit | targets: vfs://alpha/app.py | Update app\n"
            f"ACTIVE: T1\n"
            f"{c_close}"
        )
        routine_result = {
            "response": "Summary prose.",
            "raw_response": raw_reply,
            "unapplied_patches": raw_reply,
            "mode": "code",
            "routine_id": "code",
            "effective_intent": "EDIT_CODE",
            "envelope": RoutineEnvelope(session_id=sid, routine_id="code"),
        }

        with patch.object(session_ledger, "append_session_message", side_effect=RuntimeError("injected_completed_fail")):
            with self.assertRaises(RuntimeError):
                settle_completed_turn(
                    agent_ctx,
                    session_id=sid,
                    s_row=s_row,
                    user_prompt="Do T1",
                    mode="code",
                    attached_files=[],
                    read_only_files=[],
                    existing_ws_list=[],
                    existing_web_chat_state={},
                    updated_summary="",
                    updated_compacted_view={},
                    routine_result=routine_result,
                )

        after_row = agent_ctx.db.execute(
            "SELECT active_plan_json, working_set_json, seq_counter FROM chat_sessions WHERE session_id=?",
            (sid,),
        ).fetchone()
        msg_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid,)).fetchone()["cnt"]
        self.assertEqual(json.loads(after_row["active_plan_json"] or "{}"), {})
        self.assertEqual(json.loads(after_row["working_set_json"] or "[]"), [])
        self.assertEqual(after_row["seq_counter"], 0)
        self.assertEqual(msg_cnt, 0)

    def test_paused_turn_settlement_rolls_back_atomically(self):
        """A failure mid-settlement on paused_for_user or paused_for_budget leaves checkpoint_json, working_set_json, and active_plan_json untouched."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_paused"
        self._seed_session(agent_ctx, sid)
        env = RoutineEnvelope(
            session_id=sid,
            routine_id="code",
            active_plan={"title": "Paused Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "Step 1", "completed": False}]},
        )
        routine_result = {
            "status": "paused_for_user",
            "routine_id": "code",
            "pending_handoff": {"node_id": "generate_patch", "prompt_text": "Patch it"},
            "wavefronts": [["generate_patch"]],
            "envelope": env,
        }

        with patch.object(session_ledger, "save_session_checkpoint", side_effect=RuntimeError("injected_pause_fail")):
            with self.assertRaises(RuntimeError):
                settle_paused_turn(
                    agent_ctx,
                    session_id=sid,
                    routine_id="code",
                    routine_result=routine_result,
                    existing_ws_list=[],
                    existing_web_chat_state={},
                    attached_files=["vfs://alpha/app.py"],
                    read_only_files=[],
                    updated_summary="new summary",
                    updated_compacted_view={"compacted_up_to_seq": 0, "blocks": []},
                )

        after_row = agent_ctx.db.execute(
            "SELECT checkpoint_json, working_set_json, active_plan_json, summary FROM chat_sessions WHERE session_id=?",
            (sid,),
        ).fetchone()
        self.assertEqual(after_row["checkpoint_json"], "null")
        self.assertEqual(json.loads(after_row["working_set_json"] or "[]"), [])
        self.assertEqual(json.loads(after_row["active_plan_json"] or "{}"), {})
        self.assertEqual(after_row["summary"] or "", "")

    def test_ingested_reply_settlement_rolls_back_atomically(self):
        """A failure after TASK_MANAGE plan update and before message append in settle_ingested_reply leaves active_plan_json and chat_messages untouched."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_ingest"
        self._seed_session(agent_ctx, sid)

        c_open = "<" * 7
        c_close = ">" * 7 + " EXECUTE"
        raw_reply = (
            f"Added T1 to the plan.\n\n"
            f"{c_open} FILE: ctx://plan/active_plan.md\n"
            f"{c_open} TASK_MANAGE\n"
            f"ADD: T1 | kind: edit | targets: vfs://alpha/app.py | Update app\n"
            f"ACTIVE: T1\n"
            f"{c_close}"
        )

        with patch.object(session_ledger, "append_session_message", side_effect=RuntimeError("injected_ingest_fail")):
            with self.assertRaises(RuntimeError):
                settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=raw_reply)

        after_row = agent_ctx.db.execute("SELECT active_plan_json, seq_counter FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        msg_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid,)).fetchone()["cnt"]
        self.assertEqual(json.loads(after_row["active_plan_json"] or "{}"), {})
        self.assertEqual(after_row["seq_counter"], 0)
        self.assertEqual(msg_cnt, 0)

    def test_undo_settlement_rolls_back_atomically(self):
        """A failure after appending the undo message and before clearing last_transaction_id rolls back both."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_undo"
        self._seed_session(agent_ctx, sid, last_transaction_id="tx_prev_123")

        with patch.object(session_ledger, "set_session_last_transaction", side_effect=RuntimeError("injected_undo_fail")):
            with self.assertRaises(RuntimeError):
                settle_undo(agent_ctx, session_id=sid, transaction_id="tx_prev_123", revert_result={"message": "Restored."})

        after_row = agent_ctx.db.execute("SELECT last_transaction_id, seq_counter FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        msg_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid,)).fetchone()["cnt"]
        self.assertEqual(after_row["last_transaction_id"], "tx_prev_123")
        self.assertEqual(after_row["seq_counter"], 0)
        self.assertEqual(msg_cnt, 0)

    def test_committed_transaction_settlement_rolls_back_atomically(self):
        """A failure after updating last_transaction_id and before writing plan/working_set rolls back all session writes."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_commit"
        init_plan = {
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/app.py"]}],
        }
        self._seed_session(agent_ctx, sid, active_plan_json=json.dumps(init_plan))

        with patch.object(session_ledger, "set_session_plan_state", side_effect=RuntimeError("injected_commit_fail")):
            with self.assertRaises(RuntimeError):
                settle_committed_transaction(agent_ctx, sid, "tx_abc999", ["vfs://alpha/app.py"])

        after_row = agent_ctx.db.execute(
            "SELECT last_transaction_id, active_plan_json, working_set_json FROM chat_sessions WHERE session_id=?",
            (sid,),
        ).fetchone()
        self.assertIsNone(after_row["last_transaction_id"])
        self.assertIsNone(json.loads(after_row["active_plan_json"]).get("pending_commit_tx"))
        self.assertEqual(json.loads(after_row["working_set_json"] or "[]"), [])

    def test_concurrent_appends_allocate_distinct_consecutive_seq(self):
        """Two threads appending to one session concurrently receive distinct, consecutive seq numbers and message reads order by seq."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_concurrent_seq"
        self._seed_session(agent_ctx, sid)

        seqs = []
        errors = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def _worker(tag: str) -> None:
            ctx = agent_bp.get_context("default")
            barrier.wait()
            for i in range(10):
                try:
                    res = settle_ingested_reply(ctx, session_id=sid, role="user", raw_text=f"{tag}-{i}")
                    with lock:
                        seqs.append(int(res["seq"]))
                except Exception as exc:
                    with lock:
                        errors.append(exc)

        t1 = threading.Thread(target=_worker, args=("A",))
        t2 = threading.Thread(target=_worker, args=("B",))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        self.assertEqual(errors, [], f"Concurrent appends raised errors: {errors}")
        self.assertEqual(sorted(seqs), list(range(1, 21)))

        # Verify load_session_messages_state orders by seq even if timestamps are inverted
        sid_ord = "ses_seq_order"
        self._seed_session(agent_ctx, sid_ord, seq_counter=2)
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("msg_seq_1", sid_ord, 1, "user", "First by seq", "First by seq", 5000.0),
        )
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("msg_seq_2", sid_ord, 2, "assistant", "Second by seq", "Second by seq", 1000.0),
        )
        agent_ctx.db.commit()
        loaded = load_session_messages_state(agent_ctx, sid_ord)
        self.assertEqual([m["seq"] for m in loaded["messages"]], [1, 2])

    def test_session_transaction_refuses_nested_open_transaction(self):
        """Entering session_transaction on a connection with an open transaction raises RuntimeError and leaves outer writes uncommitted."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_nested_guard"
        self._seed_session(agent_ctx, sid)

        raw_conn = get_connection("agent", "default")
        raw_conn.execute("UPDATE chat_sessions SET title='Outer Uncommitted' WHERE session_id=?", (sid,))
        self.assertTrue(raw_conn.in_transaction)

        with self.assertRaises(RuntimeError):
            with session_transaction(agent_ctx):
                pass

        self.assertTrue(raw_conn.in_transaction, "session_transaction must neither commit nor roll back the outer transaction")
        raw_conn.rollback()
        row = agent_ctx.db.execute("SELECT title FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertEqual(row["title"], "Settlement Test")

    def test_missed_bridge_commit_settles_on_next_session_load(self):
        """When a bridge commit lands in bridge_ledger but session settlement failed, the next load_session_messages_state settles last_transaction_id and stage_commit."""
        (self.repo_dir / "target.py").write_text("X = 2\n", encoding="utf-8")
        force_topology_scan("default")

        agent_ctx = agent_bp.get_context("default")
        sid = "ses_bridge_recovery"
        t0 = time.time() - 10.0
        plan = {
            "title": "Recovery Plan",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "description": "Edit target.py", "completed": False, "targets": ["vfs://alpha/target.py"]}],
        }
        self._seed_session(agent_ctx, sid, updated_at=t0, active_plan_json=json.dumps(plan))

        bridge_db = agent_ctx.get_db("bridge")
        bridge_db.execute(
            "INSERT INTO bridge_ledger (patch_id, transaction_id, repo, filepath, search_block, replace_block, post_patch_hash, is_snapshot, timestamp, patch_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("ptc_rec_1", "tx_missed_777", "alpha", "vfs://alpha/target.py", "X = 1", "X = 2", "hash_2", 1, t0 + 5.0, 1),
        )
        bridge_db.commit()

        state = load_session_state(agent_ctx, sid)
        self.assertEqual(state["active_plan"].get("pending_commit_tx"), "tx_missed_777")
        s_row = agent_ctx.db.execute("SELECT last_transaction_id FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertEqual(s_row["last_transaction_id"], "tx_missed_777")

        # Cross-session isolation: a second session targeting the same file must not claim tx_missed_777
        sid_other = "ses_bridge_other"
        self._seed_session(agent_ctx, sid_other, updated_at=t0, active_plan_json=json.dumps(plan))
        other_state = load_session_state(agent_ctx, sid_other)
        self.assertIsNone(other_state["active_plan"].get("pending_commit_tx"))
        other_row = agent_ctx.db.execute("SELECT last_transaction_id FROM chat_sessions WHERE session_id=?", (sid_other,)).fetchone()
        self.assertIsNone(other_row["last_transaction_id"])

    def test_plan_file_tick_runs_post_commit_and_recovers(self):
        """If ticking the backing plan.md file fails after commit, active_plan_json remains committed and the next settlement re-applies the tick."""
        plans_dir = self.repo_dir / "docs" / "plans"
        plans_dir.mkdir(parents=True, exist_ok=True)
        plan_uri = "vfs://alpha/docs/plans/2026-11-27-tick.md"
        plan_md = (
            "---\ntier: sprint\ntitle: Tick Plan\n---\n\n"
            "# Tick Plan\n\n"
            "- [ ] [T1] First step <!-- targets: vfs://alpha/a.py -->\n"
            "- [ ] [T2] Second step <!-- targets: vfs://alpha/b.py -->\n"
        )
        (plans_dir / "2026-11-27-tick.md").write_text(plan_md, encoding="utf-8")
        force_topology_scan("default")

        agent_ctx = agent_bp.get_context("default")
        sid = "ses_post_commit_tick"
        init_plan = {
            "title": "Tick Plan",
            "plan_filepath": plan_uri,
            "is_ephemeral": False,
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "description": "First step", "completed": False, "targets": ["vfs://alpha/a.py"]},
                {"id": "T2", "description": "Second step", "completed": False, "targets": ["vfs://alpha/b.py"]},
            ],
        }
        self._seed_session(agent_ctx, sid, active_plan_path=plan_uri, active_plan_json=json.dumps(init_plan))

        person = {"workspace_id": "default", "origin": "cli"}  # a person ticks the plan's steps
        with execution_frame(**person), patch.object(agent_ctx.vfs, "save", side_effect=OSError("simulated disk error")):
            settle_plan_task_action(
                agent_ctx,
                session_id=sid,
                action="complete_and_advance",
                task_id="T1",
                transaction_id="tx_t1",
            )

        # DB commit must have succeeded despite the post-commit VFS tick failure
        row = agent_ctx.db.execute("SELECT active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        saved_plan = json.loads(row["active_plan_json"])
        self.assertTrue(saved_plan["tasks"][0]["completed"])
        self.assertEqual(saved_plan["active_task_id"], "T2")

        # Next settlement reconciles/re-applies the tick for completed tasks onto disk
        with execution_frame(**person):
            settle_plan_task_action(agent_ctx, session_id=sid, action="complete_and_advance", task_id="T2", transaction_id="tx_t2")
        sync_vfs_barrier("default")
        disk_md = agent_ctx.vfs.read(plan_uri)
        self.assertIn("- [x] [T1] First step (tx_t1)", disk_md)
        self.assertIn("- [x] [T2] Second step (tx_t2)", disk_md)

    def test_promote_to_file_leaves_plan_ephemeral_if_vfs_save_fails(self):
        """If writing the promoted plan.md file fails, active_plan_path and is_ephemeral remain unchanged in chat_sessions."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_promote_fail"
        ephemeral_plan = {
            "title": "Ephemeral Plan",
            "is_ephemeral": True,
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/a.py"]}],
        }
        self._seed_session(agent_ctx, sid, active_plan_json=json.dumps(ephemeral_plan))

        with patch.object(agent_ctx.vfs, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                settle_plan_task_action(agent_ctx, session_id=sid, action="promote_to_file", repo="alpha")

        row = agent_ctx.db.execute(
            "SELECT active_plan_path, active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)
        ).fetchone()
        self.assertEqual(row["active_plan_path"] or "", "")
        self.assertTrue(json.loads(row["active_plan_json"]).get("is_ephemeral"))

    def test_delete_message_restores_pre_turn_session_state(self):
        """Deleting message k is a forward rewind: restores working_set_json, active_plan_json, and web_chat_state_json to k's pre-turn snapshot."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_delete_forward_rewind"
        pre_ws = [{"filepath": "vfs://alpha/pre.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True}]
        post_ws = pre_ws + [{"filepath": "vfs://alpha/scouted.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False}]
        pre_plan = {"title": "Pre Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "Step 1", "completed": False}]}
        post_plan = {"title": "Post Plan", "active_task_id": "T2", "tasks": [{"id": "T1", "description": "Step 1", "completed": True}, {"id": "T2", "description": "Step 2", "completed": False}]}
        pre_hashes = {"vfs://alpha/pre.py": "full:1111"}
        post_hashes = {"vfs://alpha/pre.py": "full:1111", "vfs://alpha/scouted.py": "full:2222"}

        self._seed_session(
            agent_ctx,
            sid,
            seq_counter=2,
            working_set_json=json.dumps(post_ws),
            active_plan_json=json.dumps(post_plan),
            web_chat_state_json=json.dumps({"window_mode": "same_window", "sent_hashes": post_hashes}),
        )
        now = time.time()
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "msg_del_k",
                sid,
                1,
                "user",
                "Turn to delete",
                "Turn to delete",
                now,
                json.dumps({"__envelope__": {"working_set": pre_ws, "active_plan": pre_plan, "sent_hashes": pre_hashes}}),
            ),
        )
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("msg_del_reply", sid, 2, "assistant", "Reply to delete", "Reply to delete", now + 1, "{}"),
        )
        agent_ctx.db.commit()

        settle_forward_rewind(agent_ctx, message_id="msg_del_k", restore_composer=False)
        self.assertFalse(get_connection("agent", "default").in_transaction)

        s_after = agent_ctx.db.execute(
            "SELECT working_set_json, active_plan_json, web_chat_state_json FROM chat_sessions WHERE session_id=?",
            (sid,),
        ).fetchone()
        self.assertEqual([w["filepath"] for w in json.loads(s_after["working_set_json"])], ["vfs://alpha/pre.py"])
        self.assertEqual(json.loads(s_after["active_plan_json"])["active_task_id"], "T1")
        self.assertEqual(json.loads(s_after["web_chat_state_json"])["sent_hashes"], pre_hashes)

    def test_forward_rewind_marks_rows_superseded_and_appends_event(self):
        """After a delete or rewind from k, every row from k onward remains in chat_messages marked superseded_by=<event_id>, and the role='event' row is newest."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_supersede_append"
        self._seed_session(agent_ctx, sid, seq_counter=3)
        now = time.time()
        for seq_no, mid, role, body in (
            (1, "msg_keep_1", "user", "Keep me"),
            (2, "msg_sup_2", "user", "Rewind from here"),
            (3, "msg_sup_3", "assistant", "Reply after rewind target"),
        ):
            agent_ctx.db.execute(
                "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, sid, seq_no, role, body, body, now + seq_no, json.dumps({"__envelope__": {"working_set": [], "active_plan": None, "sent_hashes": {}}})),
            )
        agent_ctx.db.commit()

        res = settle_forward_rewind(agent_ctx, message_id="msg_sup_2", restore_composer=True)
        event_id = res.get("event_id")
        self.assertTrue(event_id and str(event_id).startswith("msg_"), f"Expected rewind event_id, got: {res}")

        rows = [
            dict(r) for r in agent_ctx.db.execute(
                "SELECT message_id, seq, role, content, superseded_by FROM chat_messages WHERE session_id=? ORDER BY seq ASC",
                (sid,),
            ).fetchall()
        ]
        self.assertEqual(len(rows), 4, "No rows may be deleted; original 3 rows plus 1 rewind event must remain")
        self.assertFalse(rows[0].get("superseded_by"))
        self.assertEqual(rows[1]["superseded_by"], event_id)
        self.assertEqual(rows[2]["superseded_by"], event_id)
        self.assertEqual(rows[3]["message_id"], event_id)
        self.assertEqual(rows[3]["role"], "event")
        self.assertEqual(rows[3]["seq"], 4)
        self.assertIn("#2", rows[3]["content"])
        self.assertFalse(rows[3].get("superseded_by"))

    def test_superseded_rows_excluded_from_procession_history_and_compaction_but_reachable_via_msg_uri(self):
        """Active procession, LLM history, and compaction exclude superseded rows (and events stay out of LLM history), while msg://<id> still resolves superseded rows and marks them superseded."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_superseded_reads"
        self._seed_session(agent_ctx, sid, seq_counter=3)
        now = time.time()
        for seq_no, mid, role, body in (
            (1, "msg_live_1", "user", "Live prompt 1"),
            (2, "msg_gone_2", "user", "Superseded prompt 2"),
            (3, "msg_gone_3", "assistant", "Superseded reply 3"),
        ):
            agent_ctx.db.execute(
                "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, sid, seq_no, role, body, body, now + seq_no, json.dumps({"__envelope__": {"working_set": [], "active_plan": None, "sent_hashes": {}}})),
            )
        agent_ctx.db.commit()

        res = settle_forward_rewind(agent_ctx, message_id="msg_gone_2", restore_composer=False)
        event_id = res.get("event_id")

        loaded = load_session_messages_state(agent_ctx, sid)
        live_ids = [m["message_id"] for m in loaded["messages"]]
        self.assertIn("msg_live_1", live_ids)
        self.assertIn(event_id, live_ids)
        self.assertNotIn("msg_gone_2", live_ids)
        self.assertNotIn("msg_gone_3", live_ids)
        evt_entry = next(m for m in loaded["messages"] if m["message_id"] == event_id)
        self.assertEqual(evt_entry.get("superseded_count"), 2)
        self.assertEqual([m["message_id"] for m in (evt_entry.get("superseded_messages") or [])], ["msg_gone_2", "msg_gone_3"])

        # Compaction / LLM history excludes both superseded rows and event rows
        history_msgs, _, _ = compact_session_history(agent_ctx, sid, loaded["messages"], "", {})
        joined_history = "\n".join(m["content"] for m in history_msgs)
        self.assertIn("Live prompt 1", joined_history)
        self.assertNotIn("Superseded prompt 2", joined_history)
        self.assertNotIn("Rewound to before", joined_history)

        # msg://<id> still resolves the superseded row and states it was superseded
        proj = project_resource_lens(agent_ctx, "msg://msg_gone_2", lens="full")
        self.assertIn("Superseded prompt 2", proj["content"])
        self.assertIn("SUPERSEDED", proj["content"].upper())
        self.assertIn(event_id, proj["content"])

    def test_rewind_restores_composer_and_delete_does_not(self):
        """POST agent/rewind restores composer metadata (prompt_text, mode, routine_id, scope); DELETE agent/messages/<id> does not."""
        agent_ctx = agent_bp.get_context("default")
        app = as_person(Flask(__name__))
        app.register_blueprint(agent_bp.bp)
        client = app.test_client()

        for sid, mid in (("ses_comp_rewind", "msg_cr_1"), ("ses_comp_delete", "msg_cd_1")):
            self._seed_session(agent_ctx, sid, seq_counter=1)
            snap = {
                "mode": "plan",
                "routine_id": "plan",
                "scope": "docs",
                "prompt_clean": "Draft the migration plan",
                "working_set": [],
                "active_plan": None,
                "sent_hashes": {},
            }
            agent_ctx.db.execute(
                "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, sid, 1, "user", "Draft the migration plan", "/plan Draft the migration plan", time.time(), json.dumps({"__envelope__": snap})),
            )
        agent_ctx.db.commit()

        r_rewind = client.post("/api/default/agent/rewind", json={"message_id": "msg_cr_1", "session_id": "ses_comp_rewind"})
        self.assertEqual(r_rewind.status_code, 200)
        d_rewind = r_rewind.get_json()
        self.assertTrue(d_rewind.get("restore_composer"))
        self.assertEqual(d_rewind.get("prompt_text"), "Draft the migration plan")
        self.assertEqual(d_rewind.get("mode"), "plan")
        self.assertTrue(d_rewind.get("event_id"))

        r_del = client.delete("/api/default/agent/messages/msg_cd_1")
        self.assertEqual(r_del.status_code, 200)
        d_del = r_del.get_json()
        self.assertFalse(d_del.get("restore_composer", True))
        self.assertNotIn("prompt_text", d_del)
        self.assertTrue(d_del.get("event_id"))

    def test_consecutive_forward_rewinds_supersede_correctly_and_seq_never_repeats(self):
        """Two forward rewinds in a row supersede the right live rows each time and seq numbers never repeat."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_double_rewind"
        self._seed_session(agent_ctx, sid, seq_counter=0)

        m1 = settle_ingested_reply(agent_ctx, session_id=sid, role="user", raw_text="Turn 1")
        m2 = settle_ingested_reply(agent_ctx, session_id=sid, role="user", raw_text="Turn 2")
        rw1 = settle_forward_rewind(agent_ctx, message_id=m2["message_id"], restore_composer=True)
        m3 = settle_ingested_reply(agent_ctx, session_id=sid, role="user", raw_text="Turn 3 after first rewind")
        rw2 = settle_forward_rewind(agent_ctx, message_id=m1["message_id"], restore_composer=False)

        rows = [
            dict(r) for r in agent_ctx.db.execute(
                "SELECT message_id, seq, role, superseded_by FROM chat_messages WHERE session_id=? ORDER BY seq ASC",
                (sid,),
            ).fetchall()
        ]
        seqs = [r["seq"] for r in rows]
        self.assertEqual(seqs, list(range(1, len(rows) + 1)), "seq values must be strictly consecutive and never repeat")
        self.assertEqual(len(rows), 5, "Expected 3 user messages + 2 rewind event rows, zero deletions")

        by_id = {r["message_id"]: r for r in rows}
        self.assertEqual(by_id[m2["message_id"]]["superseded_by"], rw1["event_id"])
        self.assertEqual(by_id[m1["message_id"]]["superseded_by"], rw2["event_id"])
        self.assertEqual(by_id[rw1["event_id"]]["superseded_by"], rw2["event_id"])
        self.assertEqual(by_id[m3["message_id"]]["superseded_by"], rw2["event_id"])
        self.assertFalse(by_id[rw2["event_id"]].get("superseded_by"))

    def test_forward_rewind_rolls_back_atomically_on_mid_settlement_error(self):
        """A failure mid-settlement inside settle_forward_rewind leaves chat_messages and chat_sessions untouched."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_rewind_atomic"
        self._seed_session(agent_ctx, sid, seq_counter=1, working_set_json=json.dumps([{"filepath": "vfs://alpha/live.py", "tier": "pinned"}]))
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("msg_atom_1", sid, 1, "user", "Prompt 1", "Prompt 1", time.time(), json.dumps({"__envelope__": {"working_set": [], "active_plan": None, "sent_hashes": {}}})),
        )
        agent_ctx.db.commit()

        # Trigger fails on chat_sessions UPDATE inside the settlement transaction
        agent_ctx.db.execute(
            "CREATE TEMP TRIGGER fail_session_update_on_rewind BEFORE UPDATE ON chat_sessions "
            "BEGIN SELECT RAISE(ABORT, 'injected_rewind_session_fail'); END"
        )
        agent_ctx.db.commit()
        try:
            with self.assertRaises(Exception):
                settle_forward_rewind(agent_ctx, message_id="msg_atom_1", restore_composer=False)
        finally:
            agent_ctx.db.execute("DROP TRIGGER IF EXISTS fail_session_update_on_rewind")
            agent_ctx.db.commit()

        rows = agent_ctx.db.execute("SELECT message_id, role FROM chat_messages WHERE session_id=?", (sid,)).fetchall()
        self.assertEqual(len(rows), 1, "Failed forward rewind must neither delete the row nor leave a partial event row")
        self.assertEqual(rows[0]["message_id"], "msg_atom_1")
        ws_after = json.loads(
            agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"]
        )
        self.assertEqual([w["filepath"] for w in ws_after], ["vfs://alpha/live.py"])

    def test_session_table_single_reader_fitness_rule(self):
        """SESSION_TABLE_SINGLE_READER catches plain, f-string, concatenated SELECTs and get_by_id/get_all reads of chat_sessions/chat_messages outside session_ledger.py, while allowing them inside session_ledger.py."""
        bad_read_src = (
            "def bad_reads(ctx, cols):\n"
            "    ctx.db.execute('SELECT * FROM chat_messages WHERE session_id=?', ('s1',))\n"
            "    ctx.db.execute(f'SELECT {cols} FROM chat_messages WHERE message_id=?', ('m1',))\n"
            "    ctx.db.execute('SELECT message_id ' + 'FROM chat_messages LIMIT 1')\n"
            "    ctx.db.execute('SELECT * FROM chat_sessions WHERE session_id=?', ('s1',))\n"
            "    ctx.db.get_by_id('chat_sessions', 's1', id_col='session_id')\n"
            "    ctx.get_db('agent').get_all('chat_messages')\n"
            "    ctx.db.execute('SELECT * FROM session_json_quarantine WHERE session_id=?', ('s1',))\n"
            "    ctx.db.get_all('session_json_quarantine')\n"
            "    ctx.db.execute('SELECT prompt FROM waiting_prompts WHERE session_id=?', ('s1',))\n"
            "    ctx.get_db('agent').get_all('waiting_prompts')\n"
        )
        violations = []
        with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
            eng_path = Path("insetu/core/agent/engine_agent.py")
            BackendFitnessVisitor(eng_path, eng_path.name, is_test=False).visit(ast.parse(bad_read_src))
            hits = [v for v in violations if v[0] == "SESSION_TABLE_SINGLE_READER"]
            self.assertEqual(len(hits), 10, f"Expected 10 SESSION_TABLE_SINGLE_READER violations, got: {hits}")

            violations.clear()
            sl_path = Path("insetu/core/agent/session_ledger.py")
            BackendFitnessVisitor(sl_path, sl_path.name, is_test=False).visit(ast.parse(bad_read_src))
            self.assertEqual([v for v in violations if v[0] == "SESSION_TABLE_SINGLE_READER"], [])

            violations.clear()
            docstring_sql_src = (
                '"""Module docs mentioning SELECT * FROM chat_messages and UPDATE chat_sessions SET title=\'x\'."""\n'
                'def helper():\n'
                '    """Function docs mentioning SELECT message_id FROM chat_sessions."""\n'
                '    return 1\n'
            )
            BackendFitnessVisitor(eng_path, eng_path.name, is_test=False).visit(ast.parse(docstring_sql_src))
            self.assertEqual(
                [v for v in violations if v[0] in ("SESSION_TABLE_SINGLE_READER", "SESSION_TABLE_SINGLE_WRITER")],
                [],
                "Docstring SQL examples must not trigger false-positive single-reader/writer violations",
            )

    def test_submit_prompt_commits_user_message_before_job_dispatch(self):
        """submit_prompt commits the user message and the turn's job id before ctx.jobs.submit runs, so a fast-failing worker's NULL active_job_id is never clobbered."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_prompt_order"
        self._seed_session(agent_ctx, sid)

        observed_in_submit = {}

        def _fake_submit(job_mgr_self, task_name, **kwargs):
            row_msg = agent_ctx.db.execute(
                "SELECT content FROM chat_messages WHERE session_id=? ORDER BY seq DESC LIMIT 1",
                (sid,),
            ).fetchone()
            observed_in_submit["message"] = row_msg["content"] if row_msg else None
            observed_in_submit["job_id"] = session_ledger.get_session_row(agent_ctx, sid)["active_job_id"]
            settle_worker_error(agent_ctx, sid, turn=kwargs["job_id"])  # a worker that fails before submit returns
            return kwargs["job_id"]

        with patch.object(type(agent_ctx.jobs), "submit", _fake_submit):
            res = agent_ctx.call("agent.prompt", wait=False, session_id=sid, prompt="Hello before dispatch")

        self.assertEqual(res["job_id"], observed_in_submit["job_id"], "the turn's id is on the session before its job is queued")
        self.assertEqual(observed_in_submit.get("message"), "Hello before dispatch")
        s_row = agent_ctx.db.execute("SELECT active_job_id FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertIsNone(s_row["active_job_id"], "nothing puts the failed turn's id back")

    def test_a_turns_failure_clears_only_its_own_job_id(self):
        """A stopped turn's thread can end after the session's next turn was recorded; its failure leaves that one alone."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_own_failure"
        self._seed_session(agent_ctx, sid)
        with session_transaction(agent_ctx):
            session_ledger.set_session_active_job(agent_ctx, sid, "age_next")
        settle_worker_error(agent_ctx, sid, turn="age_stopped")
        self.assertEqual(session_ledger.get_session_row(agent_ctx, sid)["active_job_id"], "age_next")
        settle_worker_error(agent_ctx, sid, turn="age_next")
        self.assertIsNone(session_ledger.get_session_row(agent_ctx, sid)["active_job_id"])

    def test_completed_turn_preserves_mid_turn_mutations_and_skips_deleted_session(self):
        """settle_completed_turn re-reads live session state inside the transaction so mid-turn budget ratchets and plan promotions are never clobbered, and deleted sessions leave no orphan messages."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_stale_srow"
        init_plan = {
            "title": "Mid-Turn Plan",
            "is_ephemeral": True,
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/a.py"]}],
        }
        self._seed_session(agent_ctx, sid, active_plan_json=json.dumps(init_plan))
        stale_s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

        # Concurrent mid-turn mutations: budget ratchet + promote_to_file
        settle_budget_ratchet(agent_ctx, sid, {"budget_limit_usd": 5.0, "budget_step_usd": 2.0, "prompt_tokens": 100})
        with execution_frame(workspace_id="default", origin="cli"):  # a person promotes the plan
            prom = settle_plan_task_action(agent_ctx, session_id=sid, action="promote_to_file", repo="alpha")
        self.assertEqual(prom["status"], "success")
        promoted_uri = prom["plan_filepath"]

        env = RoutineEnvelope(session_id=sid, routine_id="code", active_plan=dict(init_plan), budget_limit_usd=1.0, budget_step_usd=1.0)
        settle_completed_turn(
            agent_ctx,
            session_id=sid,
            s_row=stale_s_row,
            user_prompt="Finish T1",
            mode="code",
            attached_files=[],
            read_only_files=[],
            existing_ws_list=[],
            existing_web_chat_state={},
            updated_summary="",
            updated_compacted_view={},
            routine_result={"response": "Done.", "raw_response": "Done.", "mode": "code", "routine_id": "code", "envelope": env},
        )

        after_row = agent_ctx.db.execute("SELECT token_ledger_json, active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        ledger = json.loads(after_row["token_ledger_json"])
        saved_plan = json.loads(after_row["active_plan_json"])
        self.assertEqual(ledger["budget_limit_usd"], 5.0)
        self.assertEqual(saved_plan.get("plan_filepath"), promoted_uri)
        self.assertFalse(saved_plan.get("is_ephemeral"))

        # Mid-turn deleted session must not insert an orphaned assistant message
        sid_del = "ses_deleted_mid_turn"
        self._seed_session(agent_ctx, sid_del)
        s_row_del = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid_del,)).fetchone()
        settle_delete_session(agent_ctx, sid_del)
        settle_completed_turn(
            agent_ctx,
            session_id=sid_del,
            s_row=s_row_del,
            user_prompt="Orphan check",
            mode="ask",
            attached_files=[],
            read_only_files=[],
            existing_ws_list=[],
            existing_web_chat_state={},
            updated_summary="",
            updated_compacted_view={},
            routine_result={"response": "Should not insert.", "raw_response": "Should not insert.", "mode": "ask", "routine_id": "ask"},
        )
        orphan_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid_del,)).fetchone()["cnt"]
        self.assertEqual(orphan_cnt, 0)

    def test_completed_turn_auto_complete_with_task_manage_does_not_double_complete(self):
        """When auto_complete_plan_tasks=True and a reply both commits tx_1 and emits TASK_MANAGE COMPLETE: T1, T2 must remain incomplete and active."""
        agent_ctx = agent_bp.get_context("default")
        with execution_frame(workspace_id="default", origin="cli"):  # settings are changed by a person
            agent_ctx.settings.set("auto_complete_plan_tasks", True)
        sid = "ses_no_double_complete"
        init_plan = {
            "title": "Two Step Plan",
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "description": "First", "completed": False, "targets": ["vfs://alpha/a.py"]},
                {"id": "T2", "description": "Second", "completed": False, "targets": ["vfs://alpha/b.py"]},
            ],
        }
        self._seed_session(agent_ctx, sid, active_plan_json=json.dumps(init_plan))
        s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

        c_open = "<" * 7
        c_close = ">" * 7 + " EXECUTE"
        raw_reply = f"Completed T1.\n\n{c_open} FILE: ctx://plan/active_plan.md\n{c_open} TASK_MANAGE\nCOMPLETE: T1\n{c_close}"
        out = settle_completed_turn(
            agent_ctx,
            session_id=sid,
            s_row=s_row,
            user_prompt="Do T1",
            mode="code",
            attached_files=[],
            read_only_files=[],
            existing_ws_list=[],
            existing_web_chat_state={},
            updated_summary="",
            updated_compacted_view={},
            routine_result={
                "response": "Completed T1.",
                "raw_response": raw_reply,
                "unapplied_patches": "",
                "transaction_id": "tx_only_t1",
                "committed_files": ["vfs://alpha/a.py"],
                "mode": "code",
                "routine_id": "code",
                "envelope": RoutineEnvelope(session_id=sid, routine_id="code", active_plan=init_plan),
            },
        )
        final_plan = out["artifact"]["active_plan"]
        self.assertTrue(final_plan["tasks"][0]["completed"])
        self.assertEqual(final_plan["tasks"][0]["transaction_id"], "tx_only_t1")
        self.assertFalse(final_plan["tasks"][1]["completed"], "T2 must not be auto-completed by T1's transaction")
        self.assertEqual(final_plan["active_task_id"], "T2")

    def test_paused_for_budget_persists_compaction_and_rolls_back_atomically(self):
        """settle_paused_turn with status=paused_for_budget persists compaction markers alongside checkpoint_json and rolls back atomically on error."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_budget_pause"
        self._seed_session(agent_ctx, sid, seq_counter=1)
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("msg_b1", sid, 1, "user", "Old turn", "Old turn", time.time()),
        )
        agent_ctx.db.commit()

        comp_view = {
            "compacted_up_to_seq": 1,
            "blocks": [{"summary_id": "sum_b1", "seq_range": [1, 1], "message_ids": ["msg_b1"], "summary_text": "Old summary"}],
        }
        routine_res = {"status": "paused_for_budget", "routine_id": "code", "checkpoint": {"status": "paused_for_budget", "wavefront_index": 2}}

        # Rollback on injected failure
        with patch.object(session_ledger, "save_session_checkpoint", side_effect=RuntimeError("injected_budget_fail")):
            with self.assertRaises(RuntimeError):
                settle_paused_turn(
                    agent_ctx,
                    session_id=sid,
                    routine_id="code",
                    routine_result=routine_res,
                    updated_summary="Old summary",
                    updated_compacted_view=comp_view,
                )
        self.assertEqual(agent_ctx.db.execute("SELECT summary FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["summary"] or "", "")
        self.assertEqual(agent_ctx.db.execute("SELECT compacted_into_id FROM chat_messages WHERE message_id='msg_b1'").fetchone()["compacted_into_id"] or "", "")

        # Happy path commits both compaction and checkpoint
        settle_paused_turn(
            agent_ctx,
            session_id=sid,
            routine_id="code",
            routine_result=routine_res,
            updated_summary="Old summary",
            updated_compacted_view=comp_view,
        )
        row_ok = agent_ctx.db.execute("SELECT summary, checkpoint_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertEqual(row_ok["summary"], "Old summary")
        self.assertEqual(json.loads(row_ok["checkpoint_json"])["status"], "paused_for_budget")
        self.assertEqual(agent_ctx.db.execute("SELECT compacted_into_id FROM chat_messages WHERE message_id='msg_b1'").fetchone()["compacted_into_id"], "sum_b1")

    def test_next_session_seq_increments_without_session_row(self):
        """next_session_seq falls back to MAX(seq) + 1 on chat_messages when chat_sessions has no row for session_id."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_unseeded_seq"
        with session_transaction(agent_ctx):
            s1 = next_session_seq(agent_ctx, sid)
            agent_ctx.db.execute(
                "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("msg_un_1", sid, s1, "user", "First", "First", time.time()),
            )
            s2 = next_session_seq(agent_ctx, sid)
        self.assertEqual((s1, s2), (1, 2))

    def test_failed_session_delete_leaves_its_messages(self):
        """Deleting a session is one transaction: if deleting the session row fails, its messages are still there."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_delete_session"
        self._seed_session(agent_ctx, sid)
        with session_ledger.session_transaction(agent_ctx):
            session_ledger.append_session_message(agent_ctx, sid, "user", "keep me")
        # A trigger makes the session-row delete fail after the messages are deleted, the way a real failure would.
        agent_ctx.db.execute(
            "CREATE TEMP TRIGGER fail_session_row_delete BEFORE DELETE ON chat_sessions "
            "BEGIN SELECT RAISE(ABORT, 'injected_session_row_delete_fail'); END"
        )
        agent_ctx.db.commit()
        try:
            with self.assertRaises(Exception):
                settle_delete_session(agent_ctx, sid)
        finally:
            agent_ctx.db.execute("DROP TRIGGER IF EXISTS fail_session_row_delete")
            agent_ctx.db.commit()
        msg_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid,)).fetchone()["cnt"]
        row = agent_ctx.db.execute("SELECT session_id FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertEqual(msg_cnt, 1, "A failed session delete must leave its messages")
        self.assertIsNotNone(row)

    def test_failed_message_delete_leaves_the_message(self):
        """Deleting a message is one transaction: a failure while invalidating its compaction blocks leaves it in place."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_atomic_delete_message"
        self._seed_session(agent_ctx, sid)
        with session_ledger.session_transaction(agent_ctx):
            msg = session_ledger.append_session_message(agent_ctx, sid, "user", "keep me")
        mid = msg["message_id"]
        # A malformed earlier block (no seq_range end) makes the watermark step fail after the message row is deleted.
        broken_view = {"compacted_up_to_seq": 1, "blocks": [
            {"summary_id": "sum_a", "seq_range": [], "message_ids": ["msg_other"], "summary_text": "a"},
            {"summary_id": "sum_b", "seq_range": [1, 1], "message_ids": [mid], "summary_text": "b"},
        ]}
        agent_ctx.db.execute("UPDATE chat_sessions SET compacted_view_json=? WHERE session_id=?", (json.dumps(broken_view), sid))
        agent_ctx.db.commit()
        with self.assertRaises(IndexError):
            settle_forward_rewind(agent_ctx, message_id=mid, restore_composer=False)
        still_there = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE message_id=?", (mid,)).fetchone()["cnt"]
        self.assertEqual(still_there, 1, "A failed message delete must leave the message")

    def test_paused_turn_keeps_a_ratcheted_budget_ceiling(self):
        """A web-chat pause after a mid-turn budget ratchet keeps the raised ceiling and the existing step."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_pause_keeps_ratchet"
        self._seed_session(agent_ctx, sid, token_ledger_json=json.dumps({"budget_limit_usd": 3.0, "budget_step_usd": 1.0}))
        env = RoutineEnvelope(session_id=sid, routine_id="code", budget_limit_usd=1.0, budget_step_usd=0.5)
        routine_result = {
            "status": "paused_for_user",
            "routine_id": "code",
            "pending_handoff": {"node_id": "generate_patch", "prompt_text": "Patch it"},
            "wavefronts": [["generate_patch"]],
            "envelope": env,
        }
        settle_paused_turn(
            agent_ctx,
            session_id=sid,
            routine_id="code",
            routine_result=routine_result,
            existing_ws_list=[],
            existing_web_chat_state={},
            attached_files=[],
            read_only_files=[],
            updated_summary="",
            updated_compacted_view={"compacted_up_to_seq": 0, "blocks": []},
        )
        ledger = json.loads(agent_ctx.db.execute("SELECT token_ledger_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["token_ledger_json"])
        self.assertEqual(ledger["budget_limit_usd"], 3.0, "A pause must not lower a ceiling raised mid-turn")
        self.assertEqual(ledger["budget_step_usd"], 1.0, "A pause must keep the existing budget step")

    def test_session_table_single_writer_fitness_rule(self):
        """SESSION_TABLE_SINGLE_WRITER catches plain, f-string, concatenated, aliased, and get_db('agent') writes to chat_sessions/chat_messages outside session_ledger.py, while allowing SELECT reads."""
        bad_src = (
            "def bad(ctx, ph):\n"
            "    ctx.db.execute('UPDATE chat_sessions SET title=? WHERE session_id=?', ('x', 's1'))\n"
            "    ctx.db.execute(f'DELETE FROM chat_messages WHERE session_id=? AND message_id IN ({ph})', ('s1',))\n"
            "    ctx.db.execute('INSERT INTO ' + 'chat_sessions (session_id) VALUES (?)', ('s2',))\n"
            "    ctx.db.insert_or_replace('chat_sessions', {'session_id': 's3'})\n"
            "    ctx.db.delete('chat_messages', 'session_id', 's1')\n"
            "    db_alias = ctx.db\n"
            "    db_alias.delete('chat_sessions', 'session_id', 's1')\n"
            "    ctx.get_db('agent').insert_or_replace('chat_messages', {'message_id': 'm1'})\n"
            "    ctx.db.execute('INSERT INTO session_json_quarantine (quarantine_id) VALUES (?)', ('q1',))\n"
            "    ctx.db.delete('session_json_quarantine', 'session_id', 's1')\n"
            "    ctx.db.execute('DELETE FROM waiting_prompts WHERE session_id=?', ('s1',))\n"
            "    ctx.db.insert_or_replace('waiting_prompts', {'waiting_id': 'w1'})\n"
        )
        ok_read_src = (
            "def ok_read(ctx):\n"
            "    return ctx.db.execute('SELECT * FROM chat_sessions WHERE session_id=?', ('s1',)).fetchall()\n"
        )
        violations = []
        with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
            eng_path = Path("insetu/core/agent/engine_agent.py")
            BackendFitnessVisitor(eng_path, eng_path.name, is_test=False).visit(ast.parse(bad_src))
            single_writer_hits = [v for v in violations if v[0] == "SESSION_TABLE_SINGLE_WRITER"]
            self.assertEqual(len(single_writer_hits), 11, f"Expected 11 SESSION_TABLE_SINGLE_WRITER violations, got: {single_writer_hits}")

            violations.clear()
            BackendFitnessVisitor(eng_path, eng_path.name, is_test=False).visit(ast.parse(ok_read_src))
            self.assertEqual([v for v in violations if v[0] == "SESSION_TABLE_SINGLE_WRITER"], [])

            violations.clear()
            sl_path = Path("insetu/core/agent/session_ledger.py")
            BackendFitnessVisitor(sl_path, sl_path.name, is_test=False).visit(ast.parse(bad_src))
            self.assertEqual([v for v in violations if v[0] == "SESSION_TABLE_SINGLE_WRITER"], [])

    def test_session_commit_single_owner_fitness_rule(self):
        """SESSION_COMMIT_SINGLE_OWNER catches direct, aliased, and get_db('agent') commits in engine_agent.py, plan_ledger.py, turn_settlement.py, and session_ledger.py outside session_transaction()."""
        commit_src = (
            "def do_commit(ctx):\n"
            "    ctx.db.commit()\n"
            "    db_alias = ctx.db\n"
            "    db_alias.commit()\n"
            "    ctx.get_db('agent').commit()\n"
            "    w_conn = ctx.get_db('workers')\n"
            "    w_conn.commit()\n"
        )
        for rel in (
            "insetu/core/agent/engine_agent.py",
            "insetu/core/agent/plan_ledger.py",
            "insetu/core/agent/turn_settlement.py",
            "insetu/core/agent/session_housekeeping.py",
            "insetu/core/agent/session_views.py",
            "insetu/core/agent/session_heal.py",
            "insetu/core/agent/session_rewind.py",
            "insetu/core/agent/session_ledger.py",
        ):
            violations = []
            with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
                p = Path(rel)
                BackendFitnessVisitor(p, p.name, is_test=False).visit(ast.parse(commit_src))
            hits = [v for v in violations if v[0] == "SESSION_COMMIT_SINGLE_OWNER"]
            self.assertEqual(len(hits), 3, f"Expected 3 SESSION_COMMIT_SINGLE_OWNER violations in {rel}, got: {hits}")

        tx_owner_src = (
            "def session_transaction(ctx):\n"
            "    ctx.db.commit()\n"
        )
        violations = []
        with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
            sl_path = Path("insetu/core/agent/session_ledger.py")
            BackendFitnessVisitor(sl_path, sl_path.name, is_test=False).visit(ast.parse(tx_owner_src))
        self.assertEqual([v for v in violations if v[0] == "SESSION_COMMIT_SINGLE_OWNER"], [])

        # The ctx.db / _agent_db(ctx) wrapper's delete/update/insert_or_replace commit internally, so the rule treats
        # them as commits in session_ledger.py too (a writer that calls one ends the settlement's transaction early).
        wrapper_src = (
            "def delete_rows(ctx, sid):\n"
            "    ctx.db.delete('chat_messages', 'session_id', sid)\n"
            "    ctx.db.update('chat_sessions', {'title': 't'}, 'session_id', sid)\n"
            "    ctx.db.insert_or_replace('chat_sessions', {'session_id': sid})\n"
            "    _agent_db(ctx).commit()\n"
            "    adb = _agent_db(ctx)\n"
            "    adb.delete('chat_sessions', 'session_id', sid)\n"
            "    _agent_db(ctx).execute('DELETE FROM chat_messages WHERE session_id=?', (sid,))\n"
        )
        violations = []
        with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
            sl_path = Path("insetu/core/agent/session_ledger.py")
            BackendFitnessVisitor(sl_path, sl_path.name, is_test=False).visit(ast.parse(wrapper_src))
        self.assertEqual(
            sorted(ln for rule, ln, _ in violations if rule == "SESSION_COMMIT_SINGLE_OWNER"), [2, 3, 4, 5, 7],
            "Committing wrapper and _agent_db(ctx) commit calls must be flagged and a plain execute must not",
        )

    def test_deleting_assistant_message_restores_pre_message_state_not_post_turn_state(self):
        """Deleting an assistant message restores prior_snap (state before the reply) rather than the assistant row's own post-turn snapshot."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_del_assistant"
        pre_ws = [{"filepath": "vfs://alpha/pre.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True}]
        post_ws = pre_ws + [{"filepath": "vfs://alpha/post.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False}]
        pre_plan = {"title": "Plan", "active_task_id": "T1", "tasks": [{"id": "T1", "description": "Step 1", "completed": False}]}
        post_plan = {"title": "Plan", "active_task_id": "T2", "tasks": [{"id": "T1", "description": "Step 1", "completed": True}, {"id": "T2", "description": "Step 2", "completed": False}]}

        self._seed_session(
            agent_ctx,
            sid,
            seq_counter=2,
            working_set_json=json.dumps(post_ws),
            active_plan_json=json.dumps(post_plan),
        )
        now = time.time()
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("msg_u1", sid, 1, "user", "User prompt", "User prompt", now, json.dumps({"__envelope__": {"working_set": pre_ws, "active_plan": pre_plan, "sent_hashes": {}}})),
        )
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("msg_a2", sid, 2, "assistant", "Assistant reply", "Assistant reply", now + 1, json.dumps({"__envelope__": {"working_set": post_ws, "active_plan": post_plan, "sent_hashes": {"vfs://alpha/post.py": "full:abc"}}})),
        )
        agent_ctx.db.commit()

        res = settle_forward_rewind(agent_ctx, message_id="msg_a2", restore_composer=False)
        s_after = agent_ctx.db.execute("SELECT working_set_json, active_plan_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertEqual([w["filepath"] for w in json.loads(s_after["working_set_json"])], ["vfs://alpha/pre.py"])
        self.assertEqual(json.loads(s_after["active_plan_json"])["active_task_id"], "T1")
        self.assertEqual(res["superseded_count"], 1)

    def test_consecutive_forward_rewinds_hydrate_all_superseded_messages_transitively(self):
        """When Rewind 2 supersedes Rewind 1, load_session_messages_state attaches all transitively superseded user/assistant messages to Rewind 2 without orphaning earlier messages or counting nested events."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_transitive_hydrate"
        self._seed_session(agent_ctx, sid, seq_counter=0)

        m1 = settle_ingested_reply(agent_ctx, session_id=sid, role="user", raw_text="Turn 1")
        m2 = settle_ingested_reply(agent_ctx, session_id=sid, role="user", raw_text="Turn 2")
        settle_forward_rewind(agent_ctx, message_id=m2["message_id"], restore_composer=True)
        m3 = settle_ingested_reply(agent_ctx, session_id=sid, role="user", raw_text="Turn 3")
        rw2 = settle_forward_rewind(agent_ctx, message_id=m1["message_id"], restore_composer=False)

        loaded = load_session_messages_state(agent_ctx, sid)
        self.assertEqual([m["message_id"] for m in loaded["messages"]], [rw2["event_id"]])
        evt = loaded["messages"][0]
        self.assertEqual(evt["superseded_count"], 3)
        self.assertEqual(
            [m["message_id"] for m in evt["superseded_messages"]],
            [m1["message_id"], m2["message_id"], m3["message_id"]],
        )

    def test_rewind_clears_promoted_plan_path_and_preserves_prior_snap_across_undo_receipt(self):
        """Rewinding before a promoted plan clears active_plan_path, and rewinding after a snapshot-less /undo message still restores the last __envelope__ working set and plan."""
        plans_dir = self.repo_dir / "docs" / "plans"
        plans_dir.mkdir(parents=True, exist_ok=True)
        plan_uri = "vfs://alpha/docs/plans/2026-11-28-promoted.md"
        (plans_dir / "2026-11-28-promoted.md").write_text("# Promoted\n\n- [ ] [T1] Step 1\n", encoding="utf-8")
        force_topology_scan("default")

        agent_ctx = agent_bp.get_context("default")
        sid = "ses_plan_path_and_undo_snap"
        promoted_plan = {
            "title": "Promoted",
            "plan_filepath": plan_uri,
            "is_ephemeral": False,
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "description": "Step 1", "completed": False, "targets": ["vfs://alpha/a.py"]}],
        }
        kept_ws = [{"filepath": "vfs://alpha/a.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True}]
        self._seed_session(
            agent_ctx,
            sid,
            seq_counter=0,
            active_plan_path=plan_uri,
            active_plan_json=json.dumps(promoted_plan),
            working_set_json=json.dumps(kept_ws),
        )
        now = time.time()
        with session_transaction(agent_ctx):
            u1 = session_ledger.append_session_message(
                agent_ctx,
                sid,
                "user",
                "Create and promote plan",
                envelope_snapshot={"working_set": [], "active_plan": None, "sent_hashes": {}},
                now=now,
            )
            session_ledger.append_session_message(
                agent_ctx,
                sid,
                "assistant",
                "Promoted plan.",
                envelope_snapshot={"working_set": kept_ws, "active_plan": promoted_plan, "sent_hashes": {}},
                now=now + 1,
            )
        # Append a snapshot-less /undo receipt followed by another assistant reply
        settle_undo(agent_ctx, session_id=sid, transaction_id="tx_undo_1", revert_result={"message": "Reverted."})
        a_after_undo = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text="Follow-up reply after undo")

        # Deleting the reply after /undo must scan past the snapshot-less undo row and preserve kept_ws + promoted_plan
        settle_forward_rewind(agent_ctx, message_id=a_after_undo["message_id"], restore_composer=False)
        mid_state = load_session_state(agent_ctx, sid)
        self.assertEqual([w["filepath"] for w in mid_state["working_set"]], ["vfs://alpha/a.py"])
        self.assertEqual(mid_state["active_plan_path"], plan_uri)
        self.assertEqual(mid_state["active_plan"]["active_task_id"], "T1")

        # Rewinding to u1 (before the plan existed) must clear active_plan_path even though plan.md still exists on disk
        settle_forward_rewind(agent_ctx, message_id=u1["message_id"], restore_composer=False)
        reset_state = load_session_state(agent_ctx, sid)
        self.assertIsNone(reset_state["active_plan"])
        self.assertEqual(reset_state["active_plan_path"], "")

    def test_rewind_validation_errors_raise_and_rollback_cleanly(self):
        """Missing, superseded, cross-session mismatched, and role='event' targets raise SessionRewindError without committing or advancing seq_counter."""
        agent_ctx = agent_bp.get_context("default")
        self._seed_session(agent_ctx, "ses_val_a", seq_counter=0)
        self._seed_session(agent_ctx, "ses_val_b", seq_counter=0)
        m_a = settle_ingested_reply(agent_ctx, session_id="ses_val_a", role="user", raw_text="Hello A")

        with self.assertRaises(SessionRewindError) as ctx_miss:
            settle_forward_rewind(agent_ctx, message_id="msg_nonexistent", restore_composer=False)
        self.assertEqual(ctx_miss.exception.status_code, 404)

        with self.assertRaises(SessionRewindError) as ctx_mismatch:
            settle_forward_rewind(agent_ctx, message_id=m_a["message_id"], session_id="ses_val_b", restore_composer=True)
        self.assertEqual(ctx_mismatch.exception.status_code, 400)

        rw = settle_forward_rewind(agent_ctx, message_id=m_a["message_id"], restore_composer=False)
        with self.assertRaises(SessionRewindError) as ctx_sup:
            settle_forward_rewind(agent_ctx, message_id=m_a["message_id"], restore_composer=False)
        self.assertEqual(ctx_sup.exception.status_code, 404)

        with self.assertRaises(SessionRewindError) as ctx_evt:
            settle_forward_rewind(agent_ctx, message_id=rw["event_id"], restore_composer=False)
        self.assertEqual(ctx_evt.exception.status_code, 400)
        self.assertFalse(get_connection("agent", "default").in_transaction)

        app = as_person(Flask(__name__))
        app.register_blueprint(agent_bp.bp)
        client = app.test_client()
        self.assertEqual(client.delete("/api/default/agent/messages/msg_nonexistent").status_code, 404)
        self.assertEqual(client.delete(f"/api/default/agent/messages/{rw['event_id']}").status_code, 400)
        self.assertEqual(client.post("/api/default/agent/rewind", json={"session_id": "ses_val_b"}).status_code, 404)

    def test_superseded_turn_dossier_isolates_branch_reply_and_preserves_first_ts(self):
        """msg://<superseded_user>#telemetry pairs with its superseded reply (excluding post-rewind calls), diff lens marks SUPERSEDED, and get_session_first_message_ts preserves Turn #1's timestamp."""
        apply_declarative_schema("llm", LLM_SCHEMA, "default")

        agent_ctx = agent_bp.get_context("default")
        sid = "ses_sup_dossier"
        t0 = 1_700_000_000.0
        self._seed_session(agent_ctx, sid, seq_counter=0, updated_at=t0)
        with session_transaction(agent_ctx):
            u1 = session_ledger.append_session_message(agent_ctx, sid, "user", "Superseded user turn", now=t0 + 10.0)
            a1 = session_ledger.append_session_message(
                agent_ctx, sid, "assistant", "Superseded assistant reply", transaction_id="tx_sup_diff", now=t0 + 15.0
            )

        llm_db = agent_ctx.get_db("llm")
        llm_db.execute(
            "INSERT INTO llm_telemetry (call_id, timestamp, session_id, turn_msg_id, caller_tag, tier, model, status, attempts, latency_ms, prompt_chars, response_chars, prompt_excerpt, response_excerpt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("call_sup_1", t0 + 12.0, sid, u1["message_id"], "agent:node:old", "thinking", "m1", "ok", 1, 50, 100, 100, "old prompt", "old resp"),
        )
        llm_db.commit()

        rw = settle_forward_rewind(agent_ctx, message_id=u1["message_id"], restore_composer=False)
        with session_transaction(agent_ctx):
            u2 = session_ledger.append_session_message(agent_ctx, sid, "user", "New post-rewind turn", now=t0 + 30.0)
            session_ledger.append_session_message(agent_ctx, sid, "assistant", "New post-rewind reply", now=t0 + 35.0)
        llm_db.execute(
            "INSERT INTO llm_telemetry (call_id, timestamp, session_id, turn_msg_id, caller_tag, tier, model, status, attempts, latency_ms, prompt_chars, response_chars, prompt_excerpt, response_excerpt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("call_new_2", t0 + 32.0, sid, u2["message_id"], "agent:node:new", "thinking", "m1", "ok", 1, 50, 100, 100, "new prompt", "new resp"),
        )
        llm_db.commit()

        dossier = project_resource_lens(agent_ctx, f"msg://{u1['message_id']}#telemetry", lens="full")["content"]
        self.assertIn("SUPERSEDED", dossier)
        self.assertIn("Superseded assistant reply", dossier)
        self.assertIn("agent:node:old", dossier)
        self.assertNotIn("New post-rewind reply", dossier)
        self.assertNotIn("agent:node:new", dossier)

        with patch.object(type(agent_ctx), "call", return_value={"diff_text": "--- a.py\n+++ a.py"}):
            diff_proj = project_resource_lens(agent_ctx, f"msg://{a1['message_id']}", lens="diff")["content"]
        self.assertIn(f"[SUPERSEDED by {rw['event_id']}]", diff_proj)
        self.assertEqual(get_session_first_message_ts(agent_ctx, sid), t0 + 10.0)

        # Live paused checkpoint on chat_sessions must not bleed into a superseded turn's dossier
        with session_transaction(agent_ctx):
            session_ledger.save_session_checkpoint(
                agent_ctx,
                sid,
                {"status": "paused_for_user", "execution_trace": [{"id": "live_paused_step", "status": "running"}]},
            )
        dossier_with_live_cp = project_resource_lens(agent_ctx, f"msg://{u1['message_id']}#telemetry", lens="full")["content"]
        self.assertNotIn("live_paused_step", dossier_with_live_cp)

        # Transitive multi-rewind must not pair an unanswered prompt across an intervening rewind event
        sid_trans = "ses_trans_boundary"
        self._seed_session(agent_ctx, sid_trans, seq_counter=0)
        u_lone = settle_ingested_reply(agent_ctx, session_id=sid_trans, role="user", raw_text="Unanswered turn 1")
        u_drop = settle_ingested_reply(agent_ctx, session_id=sid_trans, role="user", raw_text="Dropped turn 2")
        settle_forward_rewind(agent_ctx, message_id=u_drop["message_id"], restore_composer=False)
        settle_ingested_reply(agent_ctx, session_id=sid_trans, role="assistant", raw_text="Post-rewind assistant note")
        settle_forward_rewind(agent_ctx, message_id=u_lone["message_id"], restore_composer=False)
        lone_dossier = project_resource_lens(agent_ctx, f"msg://{u_lone['message_id']}#telemetry", lens="full")["content"]
        self.assertNotIn("Post-rewind assistant note", lone_dossier)

        # settle_ingested_reply records __envelope__ so rewinding a later note preserves ingested TASK_MANAGE plans,
        # and msg:// scrubs workspace secrets across slice and non-telemetry full lenses
        sid_ing = "ses_ingest_snap_and_scrub"
        self._seed_session(agent_ctx, sid_ing, seq_counter=0)
        c_open, c_close = "<" * 7, ">" * 7 + " EXECUTE"
        ing_plan_reply = (
            f"Plan ready with secret sk-supersecret999.\n\n"
            f"{c_open} FILE: ctx://plan/active_plan.md\n"
            f"{c_open} TASK_MANAGE\n"
            f"ADD: T1 | kind: edit | targets: vfs://alpha/app.py | Step 1\n"
            f"ACTIVE: T1\n"
            f"{c_close}"
        )
        m_plan = settle_ingested_reply(agent_ctx, session_id=sid_ing, role="assistant", raw_text=ing_plan_reply)
        m_later = settle_ingested_reply(agent_ctx, session_id=sid_ing, role="assistant", raw_text="Later note")
        settle_forward_rewind(agent_ctx, message_id=m_later["message_id"], restore_composer=False)
        after_ing_rw = load_session_state(agent_ctx, sid_ing)
        self.assertEqual(after_ing_rw["active_plan"]["active_task_id"], "T1")

        with patch("insetu.core.gather.context_assemble.collect_workspace_secrets", return_value=["sk-supersecret999"]):
            slice_txt = project_resource_lens(agent_ctx, f"msg://{m_plan['message_id']}", lens="slice")["content"]
            full_txt = project_resource_lens(agent_ctx, f"msg://{m_plan['message_id']}", lens="full")["content"]
        self.assertNotIn("sk-supersecret999", slice_txt)
        self.assertNotIn("sk-supersecret999", full_txt)


    # --- A rewind landing while a turn runs (A2.10 review, 2026-12-01) ---

    def _submit_prompt(self, agent_ctx, sid: str, text: str) -> dict:
        """Sends a prompt through agent.prompt with job dispatch captured, returning the route result and the job kwargs."""
        captured = {}

        def _fake_submit(job_mgr_self, task_name, **kwargs):
            captured.update(kwargs)
            return f"job_{len(captured)}_{text[:4]}"

        with patch.object(type(agent_ctx.jobs), "submit", _fake_submit):
            res = agent_ctx.call("agent.prompt", wait=False, session_id=sid, prompt=text)
        return {"result": res, "job_kwargs": captured}

    def _turn_result(self, env_routine: str = "code", **extra) -> dict:
        env = RoutineEnvelope(session_id="x", routine_id=env_routine)
        return {
            "response": "Stale reply.", "raw_response": "Stale reply.", "mode": "code", "routine_id": env_routine,
            "envelope": env, "unapplied_patches": "<" * 7 + " FILE: vfs://alpha/a.py\n", **extra,
        }

    def test_submit_prompt_hands_the_worker_its_own_prompt_id(self):
        """The worker learns which prompt it answers at dispatch, not from whatever is latest when it starts."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_turn_msg_id"
        self._seed_session(agent_ctx, sid)
        sent = self._submit_prompt(agent_ctx, sid, "First prompt")
        self.assertEqual(sent["job_kwargs"].get("turn_message_id"), sent["result"]["message_id"])

    def test_a_reply_that_lands_after_its_prompt_was_rewound_records_nothing(self):
        """Rewinding a running turn, then sending a new prompt: the old turn's late settlement adds no live reply,
        stages nothing, and leaves the session as the rewind and the new prompt left it."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_late_reply"
        self._seed_session(agent_ctx, sid)
        first = self._submit_prompt(agent_ctx, sid, "Old prompt")
        old_turn = first["job_kwargs"]["turn_message_id"]
        settle_forward_rewind(agent_ctx, message_id=old_turn, restore_composer=True)
        second = self._submit_prompt(agent_ctx, sid, "New prompt")
        before = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())

        late = settle_completed_turn(
            agent_ctx, session_id=sid, s_row=before, user_prompt="Old prompt", mode="code",
            attached_files=["vfs://alpha/a.py"], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
            updated_summary="stale summary", updated_compacted_view={}, routine_result=self._turn_result(),
            turn_message_id=old_turn,
        )

        art = late["artifact"]
        self.assertTrue(art["superseded"])
        self.assertEqual((art["unapplied_patches"], art["message_id"], art["task_actions"]), ("", "", []))
        after = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())
        self.assertEqual(after, before, "a superseded turn must not write the session row")
        live = session_ledger.list_live_session_messages(agent_ctx, sid)
        self.assertEqual([(m["role"], m["content"]) for m in live], [("user", "New prompt")])
        self.assertEqual(second["job_kwargs"]["turn_message_id"], live[0]["message_id"])

    def test_paused_settlements_of_a_rewound_turn_record_nothing(self):
        """A handoff pause or a budget pause from a turn whose prompt was rewound saves no checkpoint and no session state."""
        agent_ctx = agent_bp.get_context("default")
        for status in ("paused_for_user", "paused_for_budget"):
            with self.subTest(status=status):
                sid = f"ses_late_{status}"
                self._seed_session(agent_ctx, sid)
                turn = self._submit_prompt(agent_ctx, sid, "Pausing prompt")["job_kwargs"]["turn_message_id"]
                settle_forward_rewind(agent_ctx, message_id=turn)
                before = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())
                res = settle_paused_turn(
                    agent_ctx, session_id=sid, routine_id="code",
                    routine_result=self._turn_result(status=status, checkpoint={"status": status}, pending_handoff={"node_id": "n1"}),
                    updated_summary="stale", turn_message_id=turn,
                )
                self.assertEqual(res["artifact"]["status"], "superseded")
                after = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())
                self.assertEqual(after, before)

    def test_live_turns_still_settle_with_their_prompt_id(self):
        """Passing the turn's prompt id changes nothing for a turn nobody rewound."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_live_turn"
        self._seed_session(agent_ctx, sid)
        turn = self._submit_prompt(agent_ctx, sid, "Live prompt")["job_kwargs"]["turn_message_id"]
        s_row = dict(agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone())
        res = settle_completed_turn(
            agent_ctx, session_id=sid, s_row=s_row, user_prompt="Live prompt", mode="code", attached_files=[],
            read_only_files=[], existing_ws_list=[], existing_web_chat_state={}, updated_summary="",
            updated_compacted_view={}, routine_result=self._turn_result(), turn_message_id=turn,
        )
        self.assertFalse(res["artifact"].get("superseded"))
        self.assertTrue(res["artifact"]["unapplied_patches"])
        roles = [m["role"] for m in session_ledger.list_live_session_messages(agent_ctx, sid)]
        self.assertEqual(roles, ["user", "assistant"])

    def test_worker_runs_nothing_for_a_prompt_rewound_before_it_started(self):
        """A turn whose prompt was rewound before the worker picked it up returns at once and calls no routine."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_rewound_before_start"
        self._seed_session(agent_ctx, sid)
        turn = self._submit_prompt(agent_ctx, sid, "Never runs")["job_kwargs"]["turn_message_id"]
        settle_forward_rewind(agent_ctx, message_id=turn)
        worker = engine_agent._execute_agent_turn
        for cell in (getattr(worker, "__closure__", None) or ()):
            if callable(cell.cell_contents) and getattr(cell.cell_contents, "__name__", "") == "_execute_agent_turn":
                worker = cell.cell_contents
        with patch.object(engine_agent, "execute_declarative_routine", side_effect=AssertionError("routine ran")):
            res = worker(agent_ctx, session_id=sid, user_prompt="Never runs", turn_message_id=turn)
        self.assertEqual(res["artifact"]["status"], "superseded")

    def test_telemetry_export_keeps_rewound_turns_and_the_overview_lists_them(self):
        """The telemetry zip carries a dossier for each rewound turn, named *_superseded_dossier.txt, and the session
        overview lists the rewound turns, while the live procession and LLM history still leave them out."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_telemetry_rewound"
        self._seed_session(agent_ctx, sid)
        old_turn = self._submit_prompt(agent_ctx, sid, "Rewound prompt")["job_kwargs"]["turn_message_id"]
        settle_forward_rewind(agent_ctx, message_id=old_turn)
        new_turn = self._submit_prompt(agent_ctx, sid, "Kept prompt")["job_kwargs"]["turn_message_id"]

        files = build_session_telemetry_files_map(agent_ctx, session_id=sid)
        self.assertTrue(any(k.endswith(f"{old_turn}_superseded_dossier.txt") for k in files), sorted(files))
        self.assertTrue(any(k.endswith(f"{new_turn}_dossier.txt") and "superseded" not in k for k in files), sorted(files))
        self.assertIn("REWOUND TURNS", files["00_session_overview.txt"])
        self.assertIn(old_turn, files["00_session_overview.txt"])
        live_ids = [m["message_id"] for m in session_ledger.list_live_session_messages(agent_ctx, sid)]
        self.assertEqual(live_ids, [new_turn])

    def test_llm_telemetry_never_reads_the_agent_tables(self):
        """The LLM layer takes the turn id from its caller or the enclosing frame; it imports nothing from the agent layer."""
        src = (Path(__file__).resolve().parents[2] / "insetu" / "core" / "llm" / "llm_telemetry.py").read_text(encoding="utf-8")
        imported = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
        self.assertFalse([m for m in imported if m.startswith("insetu.core.agent")], imported)


if __name__ == "__main__":
    unittest.main()
