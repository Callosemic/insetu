"""Unit and fitness tests for Sprint A2.9: one SQL writer per session table and atomic turn settlement."""

import ast
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import akasa.utils as akasa_utils
from akasa.db import apply_declarative_schema, get_connection
from akasa.utils import load_config
from akasa.vfs import sync_vfs_barrier
from akasa.workers import _init_worker_schema

from insetu.core.agent.engine_agent import AGENT_SCHEMA, agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent import session_ledger
from insetu.core.agent.session_ledger import (
    load_session_messages_state,
    next_session_seq,
    session_transaction,
)
from insetu.core.agent.turn_settlement import (
    load_session_state,
    settle_bind_active_job,
    settle_budget_ratchet,
    settle_committed_transaction,
    settle_completed_turn,
    settle_delete_message,
    settle_delete_session,
    settle_ingested_reply,
    settle_paused_turn,
    settle_plan_task_action,
    settle_prompt_submission,
    settle_undo,
    settle_worker_error,
)
from insetu.core.sdk import reset_kernel_state
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA
from insetu.core.cartographer.cartographer import CARTOGRAPHER_SCHEMA
from insetu.core.gather.engine_gather import VFS_INDEX_SCHEMA
from insetu.core.topology.engine_topology import (
    TOPOLOGY_SCHEMA,
    force_topology_scan,
    mount_topology_volumes_dynamically,
)
from tests.fitness.rules_python import BackendFitnessVisitor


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

        with patch.object(agent_ctx.vfs, "save", side_effect=OSError("simulated disk error")):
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
        settle_plan_task_action(
            agent_ctx,
            session_id=sid,
            action="complete_and_advance",
            task_id="T2",
            transaction_id="tx_t2",
        )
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

    def test_delete_newest_message_does_not_rewind_session_state(self):
        """Deleting the newest message removes the row without implicitly rewinding working_set_json or active_plan_json."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_delete_no_rewind"
        kept_ws = [{"filepath": "vfs://alpha/kept.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True}]
        self._seed_session(agent_ctx, sid, seq_counter=1, working_set_json=json.dumps(kept_ws))
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "msg_newest_1",
                sid,
                1,
                "user",
                "Hello",
                "Hello",
                time.time(),
                json.dumps({"__envelope__": {"working_set": [], "active_plan": None}}),
            ),
        )
        agent_ctx.db.commit()

        settle_delete_message(agent_ctx, "msg_newest_1")
        self.assertFalse(get_connection("agent", "default").in_transaction)

        msg_cnt = agent_ctx.db.execute("SELECT COUNT(*) AS cnt FROM chat_messages WHERE session_id=?", (sid,)).fetchone()["cnt"]
        ws_after = json.loads(
            agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"]
        )
        self.assertEqual(msg_cnt, 0)
        self.assertEqual([w["filepath"] for w in ws_after], ["vfs://alpha/kept.py"])

    def test_submit_prompt_commits_user_message_before_job_dispatch(self):
        """submit_prompt commits the user message before ctx.jobs.submit runs, and a fast-failing worker's NULL active_job_id is never clobbered."""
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
            # Simulate a fast-failing worker clearing active_job_id before settle_bind_active_job runs
            settle_worker_error(agent_ctx, sid)
            return "job_fast_fail_1"

        with patch.object(type(agent_ctx.jobs), "submit", _fake_submit):
            res = agent_ctx.call("agent.prompt", wait=False, session_id=sid, prompt="Hello before dispatch")

        self.assertEqual(res["job_id"], "job_fast_fail_1")
        self.assertEqual(observed_in_submit.get("message"), "Hello before dispatch")
        s_row = agent_ctx.db.execute("SELECT active_job_id FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertIsNone(s_row["active_job_id"], "Conditional bind must not overwrite active_job_id=NULL set by a fast-settling worker")

        # Normal path: pending token still matches -> active_job_id binds cleanly
        now = time.time()
        settle_prompt_submission(
            agent_ctx,
            session_id=sid,
            is_resume=True,
            prompt_content="resume",
            raw_prompt="resume",
            envelope_snapshot=None,
            auto_title="",
            job_id="pending_tok_2",
            now=now,
        )
        settle_bind_active_job(agent_ctx, session_id=sid, job_id="job_normal_2", expected_current="pending_tok_2", now=now)
        s_row2 = agent_ctx.db.execute("SELECT active_job_id FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
        self.assertEqual(s_row2["active_job_id"], "job_normal_2")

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
            settle_delete_message(agent_ctx, mid)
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
            self.assertEqual(len(single_writer_hits), 7, f"Expected 7 SESSION_TABLE_SINGLE_WRITER violations, got: {single_writer_hits}")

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

        # The ctx.db wrapper's delete/update/insert_or_replace commit internally, so the rule treats them as commits,
        # in session_ledger.py too (a writer that calls one ends the settlement's transaction early).
        wrapper_src = (
            "def delete_rows(ctx, sid):\n"
            "    ctx.db.delete('chat_messages', 'session_id', sid)\n"
            "    ctx.db.update('chat_sessions', {'title': 't'}, 'session_id', sid)\n"
            "    ctx.db.insert_or_replace('chat_sessions', {'session_id': sid})\n"
            "    ctx.db.execute('DELETE FROM chat_messages WHERE session_id=?', (sid,))\n"
        )
        violations = []
        with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
            sl_path = Path("insetu/core/agent/session_ledger.py")
            BackendFitnessVisitor(sl_path, sl_path.name, is_test=False).visit(ast.parse(wrapper_src))
        self.assertEqual(
            sorted(ln for rule, ln, _ in violations if rule == "SESSION_COMMIT_SINGLE_OWNER"), [2, 3, 4],
            "Committing wrapper calls must be flagged and a plain execute must not",
        )


if __name__ == "__main__":
    unittest.main()
