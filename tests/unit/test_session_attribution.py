"""Unit, fitness, and JS behavioral tests for Sprint A2.11: session_id attribution and LLM gateway origin enforcement."""

import ast
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from akasa.context import execution_frame

from flask import Flask
import akasa.auth as akasa_auth
import akasa.context as akasa_context
import akasa.utils as akasa_utils
from akasa.db import apply_declarative_schema
from akasa.utils import load_config
from akasa.vfs import sync_vfs_barrier
from akasa.workers import _init_worker_schema

from insetu.core.agent.engine_agent import AGENT_SCHEMA, _execute_agent_turn, agent_bp
from insetu.core.agent.turn_settlement import load_session_state
from insetu.core.bridge.bridge_telemetry import (
    build_session_telemetry_files_map,
    compile_ai_telemetry_context,
    find_unsettled_bridge_commit,
    log_bridge_heal_audit,
)
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA, bridge_bp
from insetu.core.cartographer.cartographer import CARTOGRAPHER_SCHEMA, cartographer_bp, extract_existing_comments, map_repositories
from insetu.core.cartographer.cartographer_enrich import execute_cartographer_enrich
from insetu.core.gather.context_assemble import assemble_context_payload
from insetu.core.gather.engine_gather import VFS_INDEX_SCHEMA, gather_bp
from insetu.core.llm.engine_llm import LLM_SCHEMA, llm_bp
from insetu.core.llm.llm_telemetry import (
    LLM_ORIGIN_ATTRIBUTION_RULE,
    LLMOriginAttributionError,
    compute_session_tier_telemetry,
    record_llm_call_telemetry,
    select_session_llm_calls,
    telemetry_session_scope,
)
from insetu.core.sdk import is_test_mode, reset_kernel_state
from insetu.core.system.engine_system import system_bp
from insetu.core.topology.engine_topology import (
    TOPOLOGY_SCHEMA,
    force_topology_scan,
    mount_topology_volumes_dynamically,
)
from insetu.core.utils_core import execute_binary
from tests.fitness.rules_python import BackendFitnessVisitor


class TestSessionAttribution(unittest.TestCase):
    """Verifies Sprint A2.11 session_id attribution across bridge_ledger, bridge_heal_audit, llm_telemetry, recovery, and JS stack provenance."""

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
        apply_declarative_schema("llm", LLM_SCHEMA, "default")
        apply_declarative_schema("agent", AGENT_SCHEMA, "default")
        mount_topology_volumes_dynamically(load_config("default"), workspace_id="default")

        # These tests act as the person at the command line (Origins and Authority): settings and jobs need an origin.
        person = execution_frame(workspace_id="default", origin="cli")
        person.__enter__()
        self.addCleanup(person.__exit__, None, None, None)
        llm_ctx = llm_bp.get_context("default")
        llm_ctx.settings.update({
            "compute_endpoints": [{"id": "anthropic_main", "driver": "anthropic", "api_key": "sk-test"}],
        })

    def tearDown(self):
        reset_kernel_state(cwd=self.orig_cwd, control_dir=self.orig_env_ctrl or ".insetu")
        try:
            self.temp_dir.cleanup()
        except OSError:
            pass

    def _seed_session(self, agent_ctx, sid: str, **extra) -> None:
        row = {
            "session_id": sid,
            "title": sid,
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

    def test_bridge_sync_valid_session_tags_ledger(self):
        """Row 1: Apply from Chat session A writes bridge_ledger rows with session_id = A via ExecutionFrame baggage."""
        (self.repo_dir / "app.py").write_text("X = 1\n", encoding="utf-8")
        force_topology_scan("default")
        patch_text = "<<<<<<< FILE: vfs://alpha/app.py\n<<<<<<< SEARCH\nX = 1\n=======\nX = 2\n>>>>>>> REPLACE"
        sys_ctx = system_bp.get_context("default")
        res = sys_ctx.call(
            "bridge.sync",
            text=patch_text,
            active_files=["vfs://alpha/app.py"],
            dry_run=False,
            session_id="ses_apply_a",
            wait=True,
        )
        sync_vfs_barrier("default")
        self.assertTrue(res.get("can_commit"))
        row = sys_ctx.get_db("bridge").execute(
            "SELECT session_id FROM bridge_ledger WHERE transaction_id=?",
            (res["transaction_id"],),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["session_id"], "ses_apply_a")

    def test_bridge_sync_absent_or_empty_session_writes_empty(self):
        """Row 2 (Guard): Bridge-tab sync with absent or empty session_id succeeds and writes session_id = ''."""
        (self.repo_dir / "app.py").write_text("X = 1\n", encoding="utf-8")
        force_topology_scan("default")
        sys_ctx = system_bp.get_context("default")
        for idx, extra in enumerate(({}, {"session_id": ""})):
            p_txt = f"<<<<<<< FILE: vfs://alpha/app.py\n<<<<<<< SEARCH\nX = {idx + 1}\n=======\nX = {idx + 2}\n>>>>>>> REPLACE"
            res = sys_ctx.call("bridge.sync", text=p_txt, active_files=["vfs://alpha/app.py"], dry_run=False, wait=True, **extra)
            sync_vfs_barrier("default")
            self.assertTrue(res.get("can_commit"))
            row = sys_ctx.get_db("bridge").execute(
                "SELECT session_id FROM bridge_ledger WHERE transaction_id=?",
                (res["transaction_id"],),
            ).fetchone()
            self.assertEqual(row["session_id"], "")

    def test_bridge_sync_rejects_malformed_or_oversized_session_id(self):
        """Row 3: 'bridge/sync checks session_id by format only' — malformed or >128 char session_id returns HTTP 400."""
        app = Flask(__name__)
        app.register_blueprint(bridge_bp.bp)
        client = app.test_client()
        for bad_sid in ("bad/session", "bad session", "x" * 129, "ses;DROP"):
            with self.subTest(bad_sid=bad_sid):
                resp = client.post(
                    "/api/default/bridge/sync",
                    json={"text": "", "dry_run": True, "session_id": bad_sid},
                )
                self.assertEqual(resp.status_code, 400)

    def test_bridge_heal_during_session_apply_tags_llm_and_audit(self):
        """Row 4a: AI heal during session A Apply records both llm_telemetry and bridge_heal_audit with session_id = A."""
        (self.repo_dir / "heal_me.py").write_text("def run():\n    return 1\n", encoding="utf-8")
        force_topology_scan("default")
        bad_patch = "<<<<<<< FILE: vfs://alpha/heal_me.py\n<<<<<<< SEARCH\ndef wrong():\n    return 9\n=======\ndef run():\n    return 2\n>>>>>>> REPLACE"
        good_patch = "<<<<<<< FILE: vfs://alpha/heal_me.py\n<<<<<<< SEARCH\ndef run():\n    return 1\n=======\ndef run():\n    return 2\n>>>>>>> REPLACE"
        sys_ctx = system_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(good_patch, None)):
            res = sys_ctx.call(
                "bridge.sync",
                text=bad_patch,
                active_files=["vfs://alpha/heal_me.py"],
                dry_run=True,
                auto_heal=True,
                session_id="ses_heal_a",
                wait=True,
            )
        self.assertTrue(res.get("can_commit"))
        llm_row = sys_ctx.get_db("llm").execute("SELECT session_id, caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        audit_row = sys_ctx.get_db("bridge").execute("SELECT session_id FROM bridge_heal_audit ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertEqual(llm_row["session_id"], "ses_heal_a")
        self.assertEqual(audit_row["session_id"], "ses_heal_a")

    def test_bridge_parallel_heals_carry_session_id(self):
        """Row 4b (Guard): Two failing files healed in parallel via map_parallel both carry session_id = A."""
        (self.repo_dir / "f1.py").write_text("A = 1\n", encoding="utf-8")
        (self.repo_dir / "f2.py").write_text("B = 1\n", encoding="utf-8")
        force_topology_scan("default")
        bad_both = (
            "<<<<<<< FILE: vfs://alpha/f1.py\n<<<<<<< SEARCH\nA = 9\n=======\nA = 2\n>>>>>>> REPLACE\n\n"
            "<<<<<<< FILE: vfs://alpha/f2.py\n<<<<<<< SEARCH\nB = 9\n=======\nB = 2\n>>>>>>> REPLACE"
        )

        def fake_heal(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
            p = messages[-1]["content"]
            if "f1.py" in p:
                return "<<<<<<< FILE: vfs://alpha/f1.py\n<<<<<<< SEARCH\nA = 1\n=======\nA = 2\n>>>>>>> REPLACE", None
            return "<<<<<<< FILE: vfs://alpha/f2.py\n<<<<<<< SEARCH\nB = 1\n=======\nB = 2\n>>>>>>> REPLACE", None

        sys_ctx = system_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=fake_heal):
            res = sys_ctx.call(
                "bridge.sync",
                text=bad_both,
                active_files=["vfs://alpha/f1.py", "vfs://alpha/f2.py"],
                dry_run=True,
                auto_heal=True,
                session_id="ses_heal_par",
                wait=True,
            )
        self.assertTrue(res.get("can_commit"))
        llm_sids = [r["session_id"] for r in sys_ctx.get_db("llm").execute("SELECT session_id FROM llm_telemetry").fetchall()]
        audit_sids = [r["session_id"] for r in sys_ctx.get_db("bridge").execute("SELECT session_id FROM bridge_heal_audit").fetchall()]
        self.assertEqual(llm_sids, ["ses_heal_par", "ses_heal_par"])
        self.assertEqual(audit_sids, ["ses_heal_par", "ses_heal_par"])

    def test_agent_turn_compaction_runs_inside_session_scope(self):
        """Row 5: compact_session_history triggered during _execute_agent_turn records its llm.complete call with session_id."""
        agent_ctx = agent_bp.get_context("default")
        sid = "ses_compact_scope"
        now = time.time()
        self._seed_session(agent_ctx, sid, seq_counter=14)
        for i in range(1, 15):
            agent_ctx.db.execute(
                "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, receipt, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (f"m_c_{i}", sid, i, "user" if i % 2 else "assistant", f"Msg {i}", f"Msg {i}", f"R{i}", now + i),
            )
        agent_ctx.db.commit()

        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("Compacted summary.", None)), \
             patch("insetu.core.agent.engine_agent.execute_declarative_routine", return_value={"status": "completed", "response": "Ok", "mode": "ask", "routine_id": "ask"}):
            _execute_agent_turn(agent_ctx, session_id=sid, user_prompt="Next", mode="ask")

        row = agent_ctx.get_db("llm").execute(
            "SELECT session_id, caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["session_id"], sid)
        self.assertEqual(row["caller_tag"], "agent.compact_history")

    def test_llm_complete_uses_frame_baggage_not_loose_session_id(self):
        """Row 6: llm.complete ignores any loose session_id payload kwarg and attributes strictly from the active ExecutionFrame."""
        sys_ctx = system_bp.get_context("default")
        with telemetry_session_scope("ses_frame_real", "default"), \
             patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("hi", None)):
            sys_ctx.call(
                "llm.complete",
                messages=[{"role": "user", "content": "hi"}],
                caller_tag="test.origin",
                session_id="ses_loose_spoof",
            )
        row = sys_ctx.get_db("llm").execute("SELECT session_id FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertEqual(row["session_id"], "ses_frame_real")

    def _seed_recovery_session(self, agent_ctx, sid: str, t0: float, target_uri: str = "vfs://alpha/target.py"):
        plan = {
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "description": "Edit", "completed": False, "targets": [target_uri]}],
        }
        self._seed_session(agent_ctx, sid, updated_at=t0, active_plan_json=json.dumps(plan))

    def _insert_ledger_row(self, ctx, patch_id: str, tx_id: str, session_id: str, filepath: str, ts: float):
        ctx.get_db("bridge").execute(
            "INSERT INTO bridge_ledger (patch_id, transaction_id, session_id, repo, filepath, search_block, replace_block, post_patch_hash, is_snapshot, timestamp, patch_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (patch_id, tx_id, session_id, "alpha", filepath, "a", "b", "h", 1, ts, 1),
        )
        ctx.get_db("bridge").commit()

    def test_recovery_claims_own_tagged_commit_on_tracked_file(self):
        """Row 7 (Guard): Session A recovers its own session_id=A commit touching an active target."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time() - 10.0
        self._seed_recovery_session(agent_ctx, "ses_rec_a", t0)
        self._insert_ledger_row(agent_ctx, "p1", "tx_own_1", "ses_rec_a", "vfs://alpha/target.py", t0 + 2.0)
        st = load_session_state(agent_ctx, "ses_rec_a")
        self.assertEqual(st["active_plan"].get("pending_commit_tx"), "tx_own_1")

    def test_recovery_ignores_own_commit_on_untracked_file(self):
        """Row 8 (Guard): 'Recovery keeps its file and time filters' — own commit on untracked file is not claimed."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time() - 10.0
        self._seed_recovery_session(agent_ctx, "ses_rec_untracked", t0)
        self._insert_ledger_row(agent_ctx, "p1", "tx_other_file", "ses_rec_untracked", "vfs://alpha/unrelated.py", t0 + 2.0)
        st = load_session_state(agent_ctx, "ses_rec_untracked")
        self.assertIsNone(st["active_plan"].get("pending_commit_tx"))

    def test_recovery_never_claims_other_sessions_commit(self):
        """Row 9: Sessions A and B commit to the same file 1 s apart; A never claims B's transaction."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time() - 10.0
        self._seed_recovery_session(agent_ctx, "ses_iso_a", t0)
        self._seed_recovery_session(agent_ctx, "ses_iso_b", t0)
        self._insert_ledger_row(agent_ctx, "p_a", "tx_from_a", "ses_iso_a", "vfs://alpha/target.py", t0 + 1.0)
        self._insert_ledger_row(agent_ctx, "p_b", "tx_from_b", "ses_iso_b", "vfs://alpha/target.py", t0 + 2.0)
        st_a = load_session_state(agent_ctx, "ses_iso_a")
        self.assertEqual(st_a["active_plan"].get("pending_commit_tx"), "tx_from_a")

    def test_recovery_claims_pre_upgrade_empty_session_row(self):
        """Row 10 (Guard): Pre-upgrade row with session_id='' (timestamp < migration cutoff) is still recovered."""
        agent_ctx = agent_bp.get_context("default")
        t0 = 1_000_000.0
        self._seed_recovery_session(agent_ctx, "ses_pre_upg", t0)
        self._insert_ledger_row(agent_ctx, "p_old", "tx_legacy_1", "", "vfs://alpha/target.py", t0 + 2.0)
        st = load_session_state(agent_ctx, "ses_pre_upg")
        self.assertEqual(st["active_plan"].get("pending_commit_tx"), "tx_legacy_1")

    def test_recovery_ignores_post_upgrade_empty_session_row(self):
        """Row 11: 'No session claims an untagged row written after the upgrade' — post-upgrade session_id='' row is never claimed."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time() + 10.0
        self._seed_recovery_session(agent_ctx, "ses_post_upg", t0)
        self._insert_ledger_row(agent_ctx, "p_new", "tx_untagged_post", "", "vfs://alpha/target.py", t0 + 5.0)
        st = load_session_state(agent_ctx, "ses_post_upg")
        self.assertIsNone(st["active_plan"].get("pending_commit_tx"))

    def test_recovery_fails_closed_when_migration_marker_missing(self):
        """Fix 1: When _schema_migrations has no marker for bridge_ledger.session_id, find_unsettled_bridge_commit claims no '' row."""
        agent_ctx = agent_bp.get_context("default")
        t0 = 1_000_000.0
        self._insert_ledger_row(agent_ctx, "p_nomark", "tx_no_marker", "", "vfs://alpha/target.py", t0 + 2.0)
        agent_ctx.get_db("bridge").execute(
            "DELETE FROM _schema_migrations WHERE table_name='bridge_ledger' AND col_name='session_id'"
        )
        agent_ctx.get_db("bridge").commit()
        tx_id, files = find_unsettled_bridge_commit(
            agent_ctx, session_id="ses_a", since_ts=t0, tracked_files={"vfs://alpha/target.py"}, excluded_tx_ids=set()
        )
        self.assertIsNone(tx_id)
        self.assertEqual(files, [])

    def test_recovery_fails_closed_on_empty_session_id(self):
        """Fix 2: find_unsettled_bridge_commit with empty session_id fails closed and claims no tagged row."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time() - 10.0
        self._insert_ledger_row(agent_ctx, "p_tag", "tx_tagged_other", "ses_other", "vfs://alpha/target.py", t0 + 2.0)
        tx_id, files = find_unsettled_bridge_commit(
            agent_ctx, session_id="", since_ts=t0, tracked_files={"vfs://alpha/target.py"}, excluded_tx_ids=set()
        )
        self.assertIsNone(tx_id)
        self.assertEqual(files, [])

    def test_recovery_finds_session_commit_past_40_other_session_rows(self):
        """Blind review #1: 45 newer bridge_ledger rows from another session must not push session A's commit past LIMIT 40."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time() - 100.0
        self._seed_recovery_session(agent_ctx, "ses_target", t0)
        self._insert_ledger_row(agent_ctx, "p_target", "tx_target_under_noise", "ses_target", "vfs://alpha/target.py", t0 + 1.0)
        for i in range(45):
            self._insert_ledger_row(agent_ctx, f"p_noise_{i}", f"tx_noise_{i}", "ses_noise", "vfs://alpha/other.py", t0 + 2.0 + i)
        st = load_session_state(agent_ctx, "ses_target")
        self.assertEqual(st["active_plan"].get("pending_commit_tx"), "tx_target_under_noise")

    def test_agent_undo_tags_revert_rows_with_session_id(self):
        """Blind review #2: /undo records tx_rev_* rows in bridge_ledger with the active session's session_id."""
        (self.repo_dir / "undo_me.py").write_text("U = 1\n", encoding="utf-8")
        force_topology_scan("default")
        agent_ctx = agent_bp.get_context("default")
        self._seed_session(agent_ctx, "ses_undo_tag")
        patch_text = "<<<<<<< FILE: vfs://alpha/undo_me.py\n<<<<<<< SEARCH\nU = 1\n=======\nU = 2\n>>>>>>> REPLACE"
        sync_res = agent_ctx.call(
            "bridge.sync",
            text=patch_text,
            active_files=["vfs://alpha/undo_me.py"],
            dry_run=False,
            session_id="ses_undo_tag",
            wait=True,
        )
        sync_vfs_barrier("default")
        tx_id = sync_res["transaction_id"]
        agent_ctx.db.execute("UPDATE chat_sessions SET last_transaction_id=? WHERE session_id='ses_undo_tag'", (tx_id,))
        agent_ctx.db.commit()

        agent_ctx.call("agent.undo", session_id="ses_undo_tag", wait=True)
        sync_vfs_barrier("default")
        rev_row = agent_ctx.get_db("bridge").execute(
            "SELECT transaction_id, session_id FROM bridge_ledger WHERE transaction_id LIKE 'tx_rev_%' ORDER BY timestamp DESC LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(rev_row)
        self.assertEqual(rev_row["session_id"], "ses_undo_tag")

    def test_telemetry_zip_rejects_malformed_session_id(self):
        """Blind review #7: bridge/telemetry_zip rejects malformed session_id (e.g. '../' or quotes) with 400 and builds no filename."""
        app = Flask(__name__)
        app.register_blueprint(bridge_bp.bp)
        client = app.test_client()
        for bad_sid in ("../evil", 'ses"bad', "bad/path"):
            with self.subTest(bad_sid=bad_sid):
                resp = client.post("/api/default/bridge/telemetry_zip", json={"session_id": bad_sid})
                self.assertEqual(resp.status_code, 400)
                body = resp.get_json() or {}
                self.assertNotIn("filename", body)

    def test_recovery_ignores_revert_excluded_and_stale_commits(self):
        """Row 12 (Guard): 'Recovery keeps its file and time filters' — tx_rev_, excluded tx, and commits older than since_ts are ignored."""
        agent_ctx = agent_bp.get_context("default")
        t0 = time.time()
        self._seed_recovery_session(agent_ctx, "ses_filt", t0)
        agent_ctx.db.execute("UPDATE chat_sessions SET last_transaction_id='tx_excl' WHERE session_id='ses_filt'")
        agent_ctx.db.commit()
        self._insert_ledger_row(agent_ctx, "p1", "tx_rev_1", "ses_filt", "vfs://alpha/target.py", t0 + 1.0)
        self._insert_ledger_row(agent_ctx, "p2", "tx_excl", "ses_filt", "vfs://alpha/target.py", t0 + 2.0)
        self._insert_ledger_row(agent_ctx, "p3", "tx_stale", "ses_filt", "vfs://alpha/target.py", t0 - 5.0)
        st = load_session_state(agent_ctx, "ses_filt")
        self.assertIsNone(st["active_plan"].get("pending_commit_tx"))

    def test_telemetry_export_scopes_heals_to_session(self):
        """Row 13: Session A's telemetry export lists only A's bridge_heal_audit rows, excluding B's and untagged heals."""
        agent_ctx = agent_bp.get_context("default")
        self._seed_session(agent_ctx, "ses_h_a")
        self._seed_session(agent_ctx, "ses_h_b")
        for sid, fp in (("ses_h_a", "vfs://alpha/a_only.py"), ("ses_h_b", "vfs://alpha/b_only.py"), ("", "vfs://alpha/untagged_only.py")):
            with telemetry_session_scope(sid, "default"):
                log_bridge_heal_audit(
                    agent_ctx, t_heal_start=time.time(), transaction_id="", filepath=fp, cell_id="c1",
                    pass_number=1, failure_type="anchor_failed", original_error="err", original_block="blk",
                    windowed_context_sent="ctx", instructions_sent="ins", healer_raw_output="raw",
                    healed_block="ok", verification_status="verified", verification_error="", model="m",
                )
        fmap = build_session_telemetry_files_map(agent_ctx, session_id="ses_h_a")
        heals_txt = fmap.get("99_bridge_heal_case_studies.txt", "")
        self.assertIn("a_only.py", heals_txt)
        self.assertNotIn("b_only.py", heals_txt)
        self.assertNotIn("untagged_only.py", heals_txt)

    def test_telemetry_export_excludes_untagged_llm_calls(self):
        """Row 14: Untagged LLM call during A's time window is excluded from A's export and select_session_llm_calls(ctx, A), but present workspace-wide."""
        agent_ctx = agent_bp.get_context("default")
        llm_ctx = llm_bp.get_context("default")
        now = time.time()
        self._seed_session(agent_ctx, "ses_tel_a", updated_at=now)
        agent_ctx.db.execute(
            "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("m_ta_1", "ses_tel_a", 1, "user", "hi", "hi", now),
        )
        agent_ctx.db.commit()

        with telemetry_session_scope("ses_tel_a", "default"):
            record_llm_call_telemetry(
                llm_ctx, t_start=now, caller_tag="routine.code.step", tier="fast", endpoint_id="ep",
                provider="test", model="m", output_schema=None, prompt_joined="p", system_prompt="",
                status_str="ok", attempts_used=1, resp_str="r",
            )
        record_llm_call_telemetry(
            llm_ctx, t_start=now + 1.0, caller_tag="bridge.patch_heal.anchor", tier="fast", endpoint_id="ep",
            provider="test", model="m", output_schema=None, prompt_joined="p", system_prompt="",
            status_str="ok", attempts_used=1, resp_str="r",
        )

        scoped_tags = [dict(r)["caller_tag"] for r in select_session_llm_calls(llm_ctx, "ses_tel_a")]
        self.assertEqual(scoped_tags, ["routine.code.step"])
        all_tags = {dict(r)["caller_tag"] for r in select_session_llm_calls(llm_ctx, None)}
        self.assertEqual(all_tags, {"routine.code.step", "bridge.patch_heal.anchor"})

        res = compile_ai_telemetry_context(agent_ctx, session_id="ses_tel_a")
        sync_vfs_barrier("default")
        text = "".join(agent_ctx.read_compiled_context(u) or "" for u in res["chunks"])
        self.assertIn("routine.code.step", text)
        self.assertNotIn("bridge.patch_heal.anchor", text)

    def test_compute_session_tier_telemetry_excludes_untagged(self):
        """Row 15: compute_session_tier_telemetry excludes untagged calls made during session A's time window."""
        llm_ctx = llm_bp.get_context("default")
        now = time.time()
        record_llm_call_telemetry(
            llm_ctx, t_start=now, caller_tag="cartographer.enrich", tier="fast", endpoint_id="ep",
            provider="test", model="m", output_schema=None, prompt_joined="x" * 400, system_prompt="",
            status_str="ok", attempts_used=1, resp_str="y" * 400,
        )
        agg = compute_session_tier_telemetry(llm_ctx, since_ts=now - 5.0, session_id="ses_spend_empty")
        self.assertEqual(agg["by_tier"]["fast"]["calls"], 0)
        self.assertEqual(agg["total_cost_usd"], 0.0)

    def test_compute_session_tier_telemetry_none_session_counts_untagged_only(self):
        """Fix 3: With session_id=None and since_ts>0, compute_session_tier_telemetry counts only untagged calls since since_ts."""
        llm_ctx = llm_bp.get_context("default")
        now = time.time()
        with telemetry_session_scope("ses_tagged_spend", "default"):
            record_llm_call_telemetry(
                llm_ctx, t_start=now, caller_tag="routine.code.step", tier="fast", endpoint_id="ep",
                provider="test", model="m", output_schema=None, prompt_joined="x" * 400, system_prompt="",
                status_str="ok", attempts_used=1, resp_str="y" * 400,
            )
        record_llm_call_telemetry(
            llm_ctx, t_start=now + 1.0, caller_tag="cartographer.enrich", tier="fast", endpoint_id="ep",
            provider="test", model="m", output_schema=None, prompt_joined="x" * 400, system_prompt="",
            status_str="ok", attempts_used=1, resp_str="y" * 400,
        )
        agg = compute_session_tier_telemetry(llm_ctx, since_ts=now - 5.0, session_id=None)
        self.assertEqual(agg["by_tier"]["fast"]["calls"], 1)

    def test_caller_origin_agent_turn(self):
        """Row 16: Agent turn LLM calls record session_id and dot-separated routine.<id>.<node> caller_tag."""
        agent_ctx = agent_bp.get_context("default")
        self._seed_session(agent_ctx, "ses_orig_turn")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("Answer.", None)):
            _execute_agent_turn(agent_ctx, session_id="ses_orig_turn", user_prompt="Hello", mode="ask")
        row = agent_ctx.get_db("llm").execute("SELECT session_id, caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertEqual(row["session_id"], "ses_orig_turn")
        self.assertTrue(row["caller_tag"].startswith("routine."), row["caller_tag"])

    def test_caller_origin_bridge_heal(self):
        """Row 17: Bridge heal records dot-separated bridge.patch_heal.<kind> caller_tag."""
        (self.repo_dir / "h.py").write_text("V = 1\n", encoding="utf-8")
        force_topology_scan("default")
        bad = "<<<<<<< FILE: vfs://alpha/h.py\n<<<<<<< SEARCH\nV = 9\n=======\nV = 2\n>>>>>>> REPLACE"
        good = "<<<<<<< FILE: vfs://alpha/h.py\n<<<<<<< SEARCH\nV = 1\n=======\nV = 2\n>>>>>>> REPLACE"
        sys_ctx = system_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(good, None)):
            sys_ctx.call("bridge.sync", text=bad, active_files=["vfs://alpha/h.py"], dry_run=True, auto_heal=True, wait=True)
        row = sys_ctx.get_db("llm").execute("SELECT caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertTrue(row["caller_tag"].startswith("bridge.patch_heal."), row["caller_tag"])

    def test_caller_origin_cartographer_enrich(self):
        """Row 18: Cartographer enrich records caller_tag='cartographer.enrich'."""
        (self.repo_dir / "undoc.py").write_text("def foo():\n    return 1\n", encoding="utf-8")
        force_topology_scan("default")
        c_ctx = cartographer_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(json.dumps({"undoc.py/def foo()": "Returns one."}), None)):
            execute_cartographer_enrich(c_ctx, [{"repo_dir": "alpha"}], extract_existing_comments, map_repositories, {})
        row = c_ctx.get_db("llm").execute("SELECT caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["caller_tag"], "cartographer.enrich")

    def test_caller_origin_gather_context_slice(self):
        """Row 19: Gather context_assemble llm_scout records caller_tag='gather.context_slice'."""
        (self.repo_dir / "slice_me.py").write_text("def bar():\n    return 1\n", encoding="utf-8")
        force_topology_scan("default")
        g_ctx = gather_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(json.dumps({"reference_targets": []}), None)):
            assemble_context_payload(g_ctx, ["vfs://alpha/slice_me.py"], user_message="bar", strategy="llm_scout")
        row = g_ctx.get_db("llm").execute("SELECT caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["caller_tag"], "gather.context_slice")

    def test_llm_call_origin_mandate_fitness_rule(self):
        """Row 20: LLM_CALL_ORIGIN_MANDATE flags missing/bare-literal/**kwargs caller_tag across llm.complete, llm.decide, and record_llm_call_telemetry."""
        good_src = (
            "MY_ORIGIN = 'x.y'\n"
            "def ok(ctx, sys_ctx, self):\n"
            "    ctx.call('llm.complete', messages=[], caller_tag=MY_ORIGIN)\n"
            "    sys_ctx.call('llm.complete', messages=[], caller_tag=MOD.ORIGIN)\n"
            "    self.ctx.call('llm.decide', context='c', questions={'a': 'b'}, caller_tag=f'{MY_ORIGIN}.sub')\n"
            "    record_llm_call_telemetry(ctx, caller_tag=f'{MY_ORIGIN}.wc')\n"
        )
        bad_src = (
            "def bad(ctx, sys_ctx, self, kw):\n"
            "    x = 'free.literal'\n"
            "    ctx.call('llm.complete', messages=[])\n"
            "    sys_ctx.call('llm.complete', messages=[], caller_tag='free.literal')\n"
            "    self.ctx.call('llm.decide', context='c', questions={'a': 'b'})\n"
            "    ctx.call('llm.complete', messages=[], **kw)\n"
            "    record_llm_call_telemetry(ctx, caller_tag='free.wc')\n"
            "    ctx.call('llm.complete', messages=[], caller_tag=x)\n"
            "    ctx.call('llm.complete', messages=[], caller_tag=self.tag)\n"
            "    ctx.call('llm.complete', messages=[], caller_tag=f'{x}.sub')\n"
        )
        hits = []
        with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: hits.append((rule, ln, msg))):
            p = Path("insetu/core/agent/sample_caller.py")
            BackendFitnessVisitor(p, p.name, is_test=False).visit(ast.parse(good_src))
            self.assertEqual([h for h in hits if h[0] == "LLM_CALL_ORIGIN_MANDATE"], [])

            hits.clear()
            BackendFitnessVisitor(p, p.name, is_test=False).visit(ast.parse(bad_src))
            bad_hits = [h for h in hits if h[0] == "LLM_CALL_ORIGIN_MANDATE"]
            self.assertEqual(len(bad_hits), 8, f"Expected 8 LLM_CALL_ORIGIN_MANDATE violations, got: {bad_hits}")

    def test_llm_complete_refuses_unattributed_under_tests(self):
        """Row 21a: llm.complete raises LLMOriginAttributionError naming LLM_ORIGIN_ATTRIBUTION when unattributed under test mode; inside a heal, bridge_heal_audit records verification_status='exception' naming the rule and nothing commits."""
        sys_ctx = system_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("ok", None)):
            with self.assertRaises(LLMOriginAttributionError) as ctx_err:
                sys_ctx.call("llm.complete", messages=[{"role": "user", "content": "hi"}])
        self.assertIn(LLM_ORIGIN_ATTRIBUTION_RULE, str(ctx_err.exception))

        # Inside a bridge heal: if enforce_llm_call_origin raises, bridge_heal_audit records 'exception' naming the rule and nothing commits
        (self.repo_dir / "h2.py").write_text("Z = 1\n", encoding="utf-8")
        force_topology_scan("default")
        bad = "<<<<<<< FILE: vfs://alpha/h2.py\n<<<<<<< SEARCH\nZ = 9\n=======\nZ = 2\n>>>>>>> REPLACE"
        with patch("insetu.core.llm.engine_llm.enforce_llm_call_origin", side_effect=LLMOriginAttributionError(f"{LLM_ORIGIN_ATTRIBUTION_RULE}: missing origin")):
            res = sys_ctx.call("bridge.sync", text=bad, active_files=["vfs://alpha/h2.py"], dry_run=False, auto_heal=True, wait=True)
        self.assertFalse(res.get("can_commit"))
        audit_row = sys_ctx.get_db("bridge").execute(
            "SELECT verification_status, verification_error FROM bridge_heal_audit ORDER BY timestamp DESC LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(audit_row)
        self.assertEqual(audit_row["verification_status"], "exception")
        self.assertIn(LLM_ORIGIN_ATTRIBUTION_RULE, audit_row["verification_error"])

    def test_llm_decide_refuses_unattributed_and_forwards_tag(self):
        """Row 21b: 'llm.decide is a gateway' — refuses unattributed calls under tests and forwards explicit caller_tag."""
        sys_ctx = system_bp.get_context("default")
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=('{"selected": "a"}', None)):
            with self.assertRaises(LLMOriginAttributionError) as ctx_err:
                sys_ctx.call("llm.decide", context="ctx", questions={"a": "opt a"})
            self.assertIn(LLM_ORIGIN_ATTRIBUTION_RULE, str(ctx_err.exception))

            res = sys_ctx.call("llm.decide", context="ctx", questions={"a": "opt a"}, caller_tag="custom.router")
            self.assertEqual(res.get("selected"), "a")
        row = sys_ctx.get_db("llm").execute("SELECT caller_tag FROM llm_telemetry ORDER BY timestamp DESC LIMIT 1").fetchone()
        self.assertEqual(row["caller_tag"], "custom.router")

    def test_chat_completions_refuses_unattributed_before_stream(self):
        """Row 22: POST llm/chat/completions returns JSON 400 naming LLM_ORIGIN_ATTRIBUTION before starting the SSE stream."""
        app = Flask(__name__)
        app.register_blueprint(llm_bp.bp)
        client = app.test_client()
        resp = client.post("/api/default/llm/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.mimetype, "application/json")
        self.assertIn(LLM_ORIGIN_ATTRIBUTION_RULE, resp.get_json().get("error", ""))

    def test_unattributed_call_refused_under_runner_without_reset_state(self):
        """Row 23a: Under AKASA_TEST_MODE=1 (without _in_test_sandbox / reset_state), an unattributed llm.complete is still refused."""
        sys_ctx = system_bp.get_context("default")
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
        with patch.dict(os.environ, {**clean_env, "AKASA_TEST_MODE": "1"}, clear=True), \
             patch.object(akasa_context, "_in_test_sandbox", False), \
             patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("ok", None)):
            self.assertTrue(is_test_mode())
            with self.assertRaises(LLMOriginAttributionError):
                sys_ctx.call("llm.complete", messages=[{"role": "user", "content": "hi"}])

    def test_llm_gateway_warns_outside_tests(self):
        """Row 23b: When is_test_mode() is False, an unattributed call logs a warning naming LLM_ORIGIN_ATTRIBUTION instead of refusing."""
        sys_ctx = system_bp.get_context("default")
        with patch("insetu.core.llm.llm_telemetry.is_test_mode", return_value=False), \
             patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("ok", None)), \
             self.assertLogs("insetu.core.llm.llm_telemetry", level="WARNING") as cm:
            res = sys_ctx.call("llm.complete", messages=[{"role": "user", "content": "hi"}])
        self.assertEqual(res.get("text"), "ok")
        self.assertTrue(any(LLM_ORIGIN_ATTRIBUTION_RULE in line for line in cm.output))

    def test_get_master_key_isolates_under_test_mode_without_reset_state(self):
        """Condition 1: Under AKASA_TEST_MODE=1 without _in_test_sandbox, get_master_key() resolves under get_daemon_cwd() instead of Path.home()."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp).resolve()
            clean_env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", "AKASA_MASTER_KEY_PATH")}
            with patch.dict(os.environ, {**clean_env, "AKASA_TEST_MODE": "1"}, clear=True), \
                 patch.object(akasa_context, "_in_test_sandbox", False), \
                 patch("akasa.state.get_daemon_cwd", return_value=tmp_root.as_posix()):
                resolved = akasa_auth._resolve_global_key_path(".insetu")
                self.assertEqual(resolved, tmp_root / ".insetu" / "master_key.txt")

    def test_js_stack_provenance_all_cases(self):
        """Rows 24a-24g: JS BridgeStore.sourceSessionId provenance, each case run in its own Node process via subTest."""
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")
        loader_path = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()
        preamble = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const { BridgeStore } = await import('/static/extensions/bridge/bridge.js');
const { AgentStore, InSetuCoreAgent, InSetuAgentStagedStacks } = await import('/static/extensions/agent/agent.js');
const p1 = '<<<<<<< FILE: vfs://alpha/a.py\\n<<<<<<< SEARCH\\n1\\n=======\\n2\\n>>>>>>> REPLACE';
const p2 = '<<<<<<< FILE: vfs://alpha/b.py\\n<<<<<<< SEARCH\\n3\\n=======\\n4\\n>>>>>>> REPLACE';
BridgeStore.getState().clearPayload();
"""
        cases = {
            "24a_agent_turn": """
AgentStore.getState().applyTurnSettlement({ unapplied_patches: p1 }, { clearBridgeFirst: true, sourceSessionId: 'ses_A' });
assert.equal(BridgeStore.getState().sourceSessionId, 'ses_A', '24a: applyTurnSettlement must set sourceSessionId');
""",
            "24b_chat_paste": """
const agentEl = Object.create(InSetuCoreAgent.prototype);
agentEl.activeSessionId = 'ses_A';
agentEl._clearComposerDomValue = () => {};
agentEl._ensureActiveSession = async () => 'ses_A';
agentEl.requestUpdate = () => {};
agentEl.setStatus = () => {};
Object.defineProperty(agentEl, 'api', {
    value: { postJson: async () => ({ unapplied_patches: p1 }) },
    configurable: true
});
await agentEl._ingestPastedPatchesAndProse(p1);
assert.equal(BridgeStore.getState().sourceSessionId, 'ses_A', '24b: chat paste must set sourceSessionId');
""",
            "24c_bridge_tab_paste": """
BridgeStore.getState().parseAndAppendCells(p1);
assert.equal(BridgeStore.getState().sourceSessionId, null, '24c: Bridge-tab paste must keep sourceSessionId null');
""",
            "24d_heal_restaging": """
BridgeStore.getState().parseAndAppendCells(p1, { stayOnCurrentSurface: true, sourceSessionId: 'ses_A' });
const prevSid = BridgeStore.getState().sourceSessionId;
assert.equal(prevSid, 'ses_A', '24d: initial stage must carry ses_A before heal re-staging');
BridgeStore.getState().clearPayload();
BridgeStore.getState().parseAndAppendCells(p1, { stayOnCurrentSurface: true, sourceSessionId: prevSid });
assert.equal(BridgeStore.getState().sourceSessionId, 'ses_A', '24d: heal re-staging must preserve sourceSessionId');
""",
            "24e_clear_payload": """
BridgeStore.setState({ sourceSessionId: 'ses_A' });
BridgeStore.getState().clearPayload();
assert.equal(BridgeStore.getState().sourceSessionId, null, '24e: clearPayload must reset sourceSessionId');
""",
            "24f_mixed_sessions": """
BridgeStore.getState().parseAndAppendCells(p1, { stayOnCurrentSurface: true, sourceSessionId: 'ses_A' });
assert.equal(BridgeStore.getState().sourceSessionId, 'ses_A', '24f: stack must carry ses_A before adding ses_B cells');
BridgeStore.getState().parseAndAppendCells(p2, { stayOnCurrentSurface: true, sourceSessionId: 'ses_B' });
assert.equal(BridgeStore.getState().sourceSessionId, null, '24f: mixed sessions must clear sourceSessionId to null');
""",
            "24g_apply_and_record_use_captured_session": """
BridgeStore.getState().parseAndAppendCells(p1, { stayOnCurrentSurface: true, sourceSessionId: 'ses_A' });
BridgeStore.setState({ sourceSessionId: 'ses_A' });
AgentStore.setState({ activeSessionId: 'ses_B' });
const capturedSyncPayloads = [];
const capturedRecordPayloads = [];
const stacksEl = new InSetuAgentStagedStacks();
stacksEl.cells = BridgeStore.getState().cells;
stacksEl.activeProfileId = 'default';
stacksEl.setStatus = () => {};
Object.defineProperty(stacksEl, 'api', {
    value: {
        bindJobAction: (endpoint, payload, opts) => async () => {
            capturedSyncPayloads.push({ endpoint, payload });
            await opts.onComplete({ artifact: { can_commit: true, mode: 'live', transaction_id: 'tx_cross_1' } });
        },
        postJson: async (endpoint, payload) => {
            capturedRecordPayloads.push({ endpoint, payload });
            return { active_plan: null };
        }
    },
    configurable: true
});
const findApplyOnClick = (val) => {
    if (!val || typeof val !== 'object') return null;
    if (Array.isArray(val)) {
        for (const item of val) { const r = findApplyOnClick(item); if (r) return r; }
        return null;
    }
    if (Array.isArray(val.strings) && Array.isArray(val.values)) {
        for (let i = 0; i < val.strings.length; i++) {
            if (val.strings[i].includes('Apply (') && i < val.values.length) {
                for (let j = i; j < val.values.length; j++) {
                    if (typeof val.values[j] === 'function') return val.values[j];
                }
            }
            if (i < val.values.length) {
                const r = findApplyOnClick(val.values[i]);
                if (r) return r;
            }
        }
    }
    return null;
};
const applyClick = findApplyOnClick(stacksEl.render());
assert.equal(typeof applyClick, 'function', '24g: expected Apply button onClick handler');
await applyClick();
assert.equal(capturedSyncPayloads[0]?.payload?.session_id, 'ses_A', '24g: bridge/sync must send captured ses_A, not active ses_B');
assert.equal(capturedRecordPayloads[0]?.payload?.session_id, 'ses_A', '24g: agent/record_transaction must send captured ses_A, not active ses_B');
""",
            "24h_clean_files_commit_empties_stack_clears_session": """
const { InSetuExtBridge } = await import('/static/extensions/bridge/bridge.js');
BridgeStore.getState().parseAndAppendCells(p1, { stayOnCurrentSurface: true, sourceSessionId: 'ses_A' });
const cellId = BridgeStore.getState().cells[0].id;
BridgeStore.setState({
    telemetry: {
        transaction_id: 'tx_dry',
        mode: 'dry_run',
        can_commit: false,
        patches: [{ cell_id: cellId, resolved_file: 'vfs://alpha/a.py', status: 'resolved' }]
    }
});
const bridgeEl = Object.create(InSetuExtBridge.prototype);
bridgeEl.ecosystem = { pinnedRepos: new Set(['ALL']) };
bridgeEl.setStatus = () => {};
Object.defineProperty(bridgeEl, 'api', {
    value: {
        bindJobAction: (_endpoint, _payload, opts) => async () => {
            await opts.onComplete({ artifact: { can_commit: true, mode: 'live', transaction_id: 'tx_clean_1' } });
        }
    },
    configurable: true
});
await bridgeEl._commitCleanFilesOnly();
assert.equal(BridgeStore.getState().cells.length, 0, '24h: clean-files commit must empty cells');
assert.equal(BridgeStore.getState().sourceSessionId, null, '24h: clean-files commit emptying stack must clear sourceSessionId');
""",
        }
        for case_name, body in cases.items():
            with self.subTest(case=case_name):
                res = execute_binary(
                    ["node", "--import", loader_path.as_posix(), "--input-type=module", "-e", preamble + body],
                    capture_output=True,
                    text=True,
                    timeout=15.0,
                )
                self.assertEqual(res.returncode, 0, f"JS case {case_name} failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
