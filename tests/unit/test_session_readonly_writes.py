"""Round 3: read-only is the session's, and every machine write checks it where it writes (Decisions 2026-12-18 Q1).

The session gathers its read-only paths (the active step's reads, run pins outside the active targets, the person's
reference attachments) into one set. A machine write (bridge.sync with the healer's merged blocks, the AST routes,
bridge.revert, fs.save/move/delete, any route that writes workspace files) checks the path it will actually write
against its session's set and refuses a match. A machine write with no session is refused; only a person writes
without one. MCP is read-only. These run on a real workspace (repo 'alpha', read-only file core/ro.py).
"""
import json
import unittest
from unittest.mock import patch

import pytest

from akasa import vfs_guard
from akasa.context import execution_frame
from akasa.vfs import authorize_vfs_write, sync_vfs_barrier
from insetu.core import session_writes
from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.agent.plan_ledger import register_session_readonly_for
from insetu.core.bridge.engine_bridge import bridge_bp
from insetu.core.bridge.bridge_vfs import clear_bridge_eval_cache
from insetu.core.fs.engine_fs import fs_bp
from insetu.core.llm.engine_llm import llm_bp
from insetu.core.mcp.engine_mcp import handle_mcp_jsonrpc, mcp_bp
from insetu.core.system.engine_system import system_bp
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit import test_agent_orchestrator_and_mcp as _harness

RO = "vfs://alpha/core/ro.py"
FREE = "vfs://alpha/core/free.py"
SID = "ses_round3"
ORIG = "def guarded():\n    return 'original'\n\n\ndef other():\n    return 2\n"
FREE_ORIG = "def free():\n    return 1\n"


def _sr(header, fn="guarded", old="'original'"):
    return (
        f"<<<<<<< FILE: {header}\n<<<<<<< SEARCH\ndef {fn}():\n    return {old}\n=======\n"
        f"def {fn}():\n    return 'machine wrote this'\n>>>>>>> REPLACE"
    )


def _rename(scope):
    return f"<<<<<<< RENAME\nTARGET: guarded\nREPLACE_WITH: pwned\nSCOPE: {scope}\n>>>>>>> EXECUTE"


class TestSessionReadonlyWrites(unittest.TestCase):
    def setUp(self):
        _harness.TestAgentOrchestratorAndMcp.setUp(self)
        core = self.repo_dir / "core"
        core.mkdir()
        (core / "ro.py").write_text(ORIG)
        (core / "free.py").write_text(FREE_ORIG)
        (self.repo_dir / "lib").mkdir()
        (self.repo_dir / "lib" / "l.py").write_text("def guarded():\n    return 3\n")
        force_topology_scan(workspace_id="default")
        clear_bridge_eval_cache()
        session_writes.install()  # app boot installs it; a unit test installs it and takes it out again
        self.addCleanup(session_writes.uninstall)
        session_writes.register_session_readonly("default", SID, [RO])

    def tearDown(self):
        _harness.TestAgentOrchestratorAndMcp.tearDown(self)

    def _ro_text(self):
        return (self.repo_dir / "core" / "ro.py").read_text()

    def _agent(self, sid=SID):
        """The frame an agent turn's machine work runs in: origin 'routine', inside the write session a person opened."""
        return execution_frame(workspace_id="default", origin="routine", baggage={session_writes.WRITE_SESSION_KEY: sid} if sid else None)

    def _call(self, bp, cap, **kwargs):
        try:
            res = bp.get_context("default").call(cap, wait=True, **kwargs)
        except Exception as exc:  # a refusal may surface as the route's error
            res = {"refused": str(exc)}
        sync_vfs_barrier("default")
        return res

    def _ledger_rows(self, uri):
        return bridge_bp.get_context("default").db.execute("SELECT COUNT(*) FROM bridge_ledger WHERE filepath=?", (uri,)).fetchone()[0]

    def _sync(self, text, **kwargs):
        return self._call(system_bp, "bridge.sync", text=text, active_files=[], dry_run=False, **kwargs)

    # --- Probes that must now refuse ---

    def test_healer_extra_block_for_a_read_only_file_is_refused(self):
        """Opus finding 1 / Fable finding 2: the healer returns the fix plus a block for ro.py, merged and committed in
        the same bridge.sync call after the gate passed."""
        llm_bp.get_context("default").settings.update({"compute_endpoints": [{"id": "anthropic_main", "driver": "anthropic", "api_key": "sk-test"}]})
        healed = _sr(FREE, fn="free", old="1") + "\n\n" + _sr(RO)

        def fake(provider, api_key, model, messages, system_prompt, base_url="", **kw):
            return healed, None
        with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=fake), self._agent():
            res = self._sync(_sr(FREE, fn="free", old="999"), repair_mode="ai_assisted", auto_heal=True, max_heal_passes=2)
        self.assertEqual(self._ro_text(), ORIG, res)
        self.assertFalse(res.get("can_commit"), res)
        self.assertIn(f"'{RO}' is read-only", json.dumps(res))
        self.assertEqual(self._ledger_rows(RO), 0, "a refused write leaves no ledger entry")

    def test_mcp_bridge_sync_with_the_exact_header_is_refused(self):
        """Fable finding 3: MCP tools/call bridge.sync with the exact read-only header committed and wrote ro.py."""
        resp = handle_mcp_jsonrpc(mcp_bp.get_context("default"), {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "bridge.sync", "arguments": {"text": _sr(RO), "active_files": [RO], "dry_run": False}},
        })
        sync_vfs_barrier("default")
        self.assertEqual(self._ro_text(), ORIG, resp)
        self.assertIn("read-only", json.dumps(resp))

    def test_mcp_is_read_only(self):
        """MCP lists and runs only routes declared risk='read'; a write route answers as an unknown tool would, with a reason."""
        ctx = mcp_bp.get_context("default")
        tools = {t["name"] for t in handle_mcp_jsonrpc(ctx, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
        for writer in ("bridge.sync", "bridge.ast_rename", "bridge.ast_relocate", "bridge.revert", "fs.save", "fs.move", "fs.delete"):
            self.assertNotIn(writer, tools)
        self.assertIn("fs.exists", tools, "reads stay as they are")
        resp = handle_mcp_jsonrpc(ctx, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                        "params": {"name": "fs.save", "arguments": {"filepath": FREE, "content": "x"}}})
        sync_vfs_barrier("default")
        self.assertIn("error", resp)
        self.assertIn("MCP is read-only", json.dumps(resp))
        self.assertEqual((self.repo_dir / "core" / "free.py").read_text(), FREE_ORIG)

    def test_person_confirming_a_read_only_candidate_in_a_session_goes_ahead_and_says_so(self):
        """Authorship §4 (round 4; the owner's call 12-22: a candidate a person picks counts as okayed): read-only stops
        machines, not the person. A person who picks a candidate in the session's read-only set has a person's
        permission, so the write goes ahead, and the answer says plainly that the file is read-only in this session."""
        with execution_frame(workspace_id="default", origin="ui"):
            res = self._sync(_sr("vfs://alpha/core/r0.py"), session_id=SID, confirmed_candidates={"vfs://alpha/core/r0.py": RO})
        self.assertTrue(res.get("can_commit"), res)
        self.assertNotEqual(self._ro_text(), ORIG)
        [p] = res["patches"]
        self.assertIn("read_only_okayed", p.get("flags") or [], p)
        self.assertIn(f"'{RO}' is read-only in session '{SID}'", json.dumps(res))

    def test_routine_exec_ast_rename_on_a_read_only_scope_is_refused(self):
        """A routine exec node takes the generic ctx.call branch: bridge.ast_rename over a scope holding ro.py."""
        with self._agent():
            res = self._call(system_bp, "bridge.ast_rename", target_symbol="guarded", new_symbol="pwned", scope_prefix="vfs://alpha/core/", dry_run=False)
        self.assertEqual(self._ro_text(), ORIG, res)
        self.assertIn("read-only", json.dumps(res))

    def test_routine_exec_ast_relocate_into_a_read_only_file_is_refused(self):
        with self._agent():
            res = self._call(system_bp, "bridge.ast_relocate", symbol="free", source_uri=FREE, target_uri=RO, dry_run=False)
        self.assertEqual(self._ro_text(), ORIG, res)
        self.assertIn("read-only", json.dumps(res))

    def test_machine_fs_writes_check_the_session_set(self):
        """fs.save, fs.move and fs.delete write through the VFS, whose write gate holds the check."""
        with self._agent():
            saved = self._call(fs_bp, "fs.save", filepath=RO, content="machine wrote this")
            moved = self._call(fs_bp, "fs.move", filepath=RO, dest_path="vfs://alpha/core/moved.py")
            deleted = self._call(fs_bp, "fs.delete", filepath=RO)
        for res in (saved, moved, deleted):
            self.assertIn("read-only", json.dumps(res), res)
        self.assertEqual(self._ro_text(), ORIG)

    def test_machine_revert_of_a_read_only_file_is_refused(self):
        """bridge.revert replays the ledger onto a file: in a session, a read-only file is refused."""
        with execution_frame(workspace_id="default", origin="ui"):  # the person's own change, no session
            first = self._sync(_sr(RO))
        self.assertTrue(first.get("can_commit"), first)
        written = self._ro_text()
        with self._agent():
            res = self._call(system_bp, "bridge.revert", transaction_id=first["transaction_id"], target_state="initial")
        self.assertIn("read-only", json.dumps(res), res)
        self.assertEqual(self._ro_text(), written)
        rev = bridge_bp.get_context("default").db.execute("SELECT COUNT(*) FROM bridge_ledger WHERE transaction_id LIKE 'tx_rev_%'").fetchone()[0]
        self.assertEqual(rev, 0, "a refused revert records nothing")

    def test_moving_a_folder_that_holds_a_read_only_file_is_refused(self):
        with self._agent():
            res = self._call(fs_bp, "fs.move", filepath="vfs://alpha/core", dest_path="vfs://alpha/core2")
        self.assertIn("read-only", json.dumps(res), res)
        self.assertEqual(self._ro_text(), ORIG)

    def test_the_agent_registers_reads_and_read_only_files(self):
        """The set the agent registers: the envelope's read-only files and the active step's reads, nothing else."""
        env = RoutineEnvelope(session_id="ses_set", active_plan={"tasks": [
            {"id": "T1", "kind": "edit", "description": "d", "targets": [FREE], "reads": [RO], "completed": False}]})
        env.apply_working_set_delta(slice_uris=["vfs://alpha/lib/l.py"], source="user_pinned")
        registered = register_session_readonly_for(system_bp.get_context("default"), env)
        self.assertEqual(sorted(registered), sorted([RO, "vfs://alpha/lib/l.py"]))
        self.assertEqual(session_writes.session_readonly("default", "ses_set"), frozenset(registered))

    def test_a_machine_write_with_no_session_is_refused(self):
        with execution_frame(workspace_id="default", origin="agent"):
            res = self._sync(_sr(FREE, fn="free", old="1"))
            saved = self._call(fs_bp, "fs.save", filepath=FREE, content="x")
        self.assertFalse(res.get("can_commit"), res)
        self.assertIn("only inside an agent session", json.dumps(res))
        self.assertIn("only inside an agent session", json.dumps(saved))
        self.assertEqual((self.repo_dir / "core" / "free.py").read_text(), FREE_ORIG)

    def test_a_session_that_registered_no_set_is_refused(self):
        """A write session whose read-only set was never registered can't be checked, so its machine writes are refused."""
        with self._agent(sid="ses_unregistered"):
            res = self._call(fs_bp, "fs.save", filepath=FREE, content="x")
        self.assertIn("registered no read-only set", json.dumps(res))
        self.assertEqual((self.repo_dir / "core" / "free.py").read_text(), FREE_ORIG)

    def test_a_missing_origin_counts_as_a_machine(self):
        refusal = session_writes.session_write_refusal("default", [FREE], origin=None)
        self.assertIn("only inside an agent session", refusal)

    def test_a_machine_cannot_open_a_write_session(self):
        """Only a person's turn opens one: MCP, scheduled runs and routines inherit or get none."""
        with execution_frame(workspace_id="default", origin="mcp"), session_writes.open_write_session(SID):
            self.assertEqual(session_writes.current_write_session(), "")
        with execution_frame(workspace_id="default", origin="ui"), session_writes.open_write_session(SID):
            self.assertEqual(session_writes.current_write_session(), SID)

    def test_a_routine_exec_node_writes_its_files_but_never_a_read_only_one(self):
        """A person's turn runs a routine: the turn opens the session's writes, and each step registers the read-only
        set before it runs, so an exec node's fs.save writes a free file and is refused on an attached read-only one."""
        for rid, target in (("save_free", FREE), ("save_ro", RO)):
            routine_md = (f"---\nid: {rid}\ntitle: Save\nnodes:\n  - id: save\n    type: exec\n    capability: fs.save\n"
                          f"    payload:\n      filepath: {target}\n      content: routine wrote this\n---\n")
            system_bp.get_context("default").call("agent.routines.save", id=rid, raw_content=routine_md)
        sync_vfs_barrier("default")
        agent_ctx = agent_bp.get_context("default")
        execute_declarative_routine(agent_ctx, session_id="ses_routine", routine_id="save_free", user_prompt="go", read_only_files=[RO])
        sync_vfs_barrier("default")
        self.assertEqual((self.repo_dir / "core" / "free.py").read_text(), "routine wrote this")
        with self.assertRaises(Exception) as refused:
            execute_declarative_routine(agent_ctx, session_id="ses_routine", routine_id="save_ro", user_prompt="go", read_only_files=[RO])
        sync_vfs_barrier("default")
        self.assertIn("read-only", str(refused.exception))
        self.assertEqual(self._ro_text(), ORIG)

    # --- Legitimate states that keep working ---

    def test_a_person_saves_directly_without_a_session(self):
        with execution_frame(workspace_id="default", origin="ui"):
            res = self._call(fs_bp, "fs.save", filepath=RO, content="a person wrote this\n")
        self.assertNotIn("refused", res)
        self.assertEqual(self._ro_text(), "a person wrote this\n")

    def test_a_person_confirms_a_candidate_outside_a_session(self):
        with execution_frame(workspace_id="default", origin="ui"):
            res = self._sync(_sr("vfs://alpha/core/r0.py"), confirmed_candidates={"vfs://alpha/core/r0.py": RO})
        self.assertTrue(res.get("can_commit"), res)
        self.assertIn("machine wrote this", self._ro_text())

    def test_the_agent_writes_its_targets(self):
        with self._agent():
            res = self._sync(_sr(FREE, fn="free", old="1"))
        self.assertTrue(res.get("can_commit"), res)
        self.assertIn("machine wrote this", (self.repo_dir / "core" / "free.py").read_text())

    def test_the_agent_creates_a_file_at_an_exact_path(self):
        with self._agent():
            res = self._sync("<<<<<<< FILE: vfs://alpha/core/new.py\n<<<<<<< SEARCH\n=======\nNEW = 1\n>>>>>>> REPLACE")
        self.assertTrue(res.get("can_commit"), res)
        self.assertTrue((self.repo_dir / "core" / "new.py").exists())

    def test_the_agent_renames_across_a_folder_scope_outside_the_set(self):
        with self._agent():
            res = self._sync(_rename("vfs://alpha/lib/"))
        self.assertTrue(res.get("can_commit"), res)
        self.assertIn("def pwned", (self.repo_dir / "lib" / "l.py").read_text())
        self.assertEqual(self._ro_text(), ORIG)

    def test_the_write_gate_still_runs_akasas_configuration_gate(self):
        """The session check is chained after akasa's own gate: a machine still can't write the workspace configuration,
        and that refusal is akasa's (a person may write configuration; the session rule never sees the control folder)."""
        config = (self.control_dir / "config.json").as_posix()
        with self._agent(), self.assertRaises(PermissionError) as refused:
            authorize_vfs_write(config)
        self.assertIn("needs a person", str(refused.exception))
        with execution_frame(workspace_id="default", origin="ui"):
            authorize_vfs_write(config)


@pytest.mark.parametrize("take", ["once", "again"])
def test_session_write_gate_is_in_place_for_every_test_whichever_ran_before(take):
    assert vfs_guard._WRITE_AUTHORIZER is session_writes.authorize_session_write
    session_writes.uninstall()  # left out on purpose: the next test has to find it in place


if __name__ == "__main__":
    unittest.main()
