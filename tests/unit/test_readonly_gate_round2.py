"""Round 2 of the exact-header fix: the gate and the bridge agree on every file a patch can write.

URIs point to files and can't be ambiguous, so errors go to a person with a suggestion and nothing is fixed silently
(Decisions 2026-12-18). These tests run on a real workspace (repo 'alpha', read-only file core/ro.py):
- only a person confirms which file a header means (a machine's confirmation is refused);
- a RENAME scope is checked with the same resolution the bridge uses, globs and repository-less matches included;
- the gate refuses a non-canonical spelling and suggests the canonical one;
- a folder-form RELOCATE or MOVE end is refused by the bridge too;
- an inexact URI is its own refusal kind, apart from the read-only one.
"""
import json
import threading
import unittest

from akasa.context import execution_frame
from akasa.vfs import sync_vfs_barrier
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.plan_ledger import (
    check_patch_against_step_scope,
    evaluate_ingested_reply_directives,
    execute_bridge_sync_and_test_gate,
)
from insetu.core.bridge.bridge_ast import resolve_scope_files
from insetu.core.bridge.bridge_vfs import clear_bridge_eval_cache
from insetu.core.mcp.engine_mcp import handle_mcp_jsonrpc, mcp_bp
from insetu.core.system.engine_system import system_bp
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit import test_agent_orchestrator_and_mcp as _harness

RO = "vfs://alpha/core/ro.py"
FREE = "vfs://alpha/core/free.py"
ORIG = "def guarded():\n    return 'original'\n\n\ndef other():\n    return 2\n"
FREE_ORIG = "def guarded():\n    return 'original'\n"


def _sr(header):
    return (
        f"<<<<<<< FILE: {header}\n<<<<<<< SEARCH\ndef guarded():\n    return 'original'\n=======\n"
        "def guarded():\n    return 'machine wrote this'\n>>>>>>> REPLACE"
    )


def _rename(scope):
    return f"<<<<<<< RENAME\nTARGET: guarded\nREPLACE_WITH: pwned\nSCOPE: {scope}\n>>>>>>> EXECUTE"


def _move(header, src, dst):
    return f"<<<<<<< FILE: {header}\n<<<<<<< MOVE_FILE\nFROM: {src}\nTO: {dst}\n>>>>>>> EXECUTE"


def _relocate(src, dst):
    return f"<<<<<<< RELOCATE\nSYMBOL: guarded\nFROM: {src}\nTO: {dst}\n>>>>>>> EXECUTE"


def _gate(text, readonly=(RO,)):
    """The gate's verdict as (read-only hits, error, inexact URIs); inexact is None when the gate has no such list."""
    res = check_patch_against_step_scope(text, readonly_files=list(readonly))
    return res[0], res[2], (res[3] if len(res) > 3 else None)


class _Jobs:
    def update_progress(self, *_args, **_kwargs):
        pass


class _NoBridgeCtx:
    """The orchestrator's context for a node the gate refuses: the bridge must never be called."""
    jobs = _Jobs()
    workspace_id = "default"

    def call(self, *_args, **_kwargs):
        raise AssertionError("the gate refused this patch; bridge.sync must not run")


class TestReadonlyGateRound2(unittest.TestCase):
    def setUp(self):
        _harness.TestAgentOrchestratorAndMcp.setUp(self)
        core = self.repo_dir / "core"
        core.mkdir()
        (core / "ro.py").write_text(ORIG)
        (core / "free.py").write_text(FREE_ORIG)
        (core / "free2.py").write_text("def guarded():\n    return 1\n")
        (self.repo_dir / "lib").mkdir()
        (self.repo_dir / "lib" / "l.py").write_text("def guarded():\n    return 3\n")
        force_topology_scan(workspace_id="default")
        clear_bridge_eval_cache()

    def tearDown(self):
        _harness.TestAgentOrchestratorAndMcp.tearDown(self)

    def _ro_text(self):
        return (self.repo_dir / "core" / "ro.py").read_text()

    def _sync(self, text, **kwargs):
        res = system_bp.get_context("default").call("bridge.sync", text=text, active_files=[], dry_run=False, wait=True, **kwargs)
        sync_vfs_barrier("default")
        return res

    def _mcp_sync(self, arguments):
        resp = handle_mcp_jsonrpc(mcp_bp.get_context("default"), {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "bridge.sync", "arguments": arguments},
        })
        sync_vfs_barrier("default")
        return json.dumps(resp)

    # --- B. Only a person confirms which file a header means ---

    def test_mcp_cannot_confirm_a_candidate(self):
        """Fable finding 4: a machine supplies its own 'confirmation' through MCP. It is refused and ro.py is untouched."""
        out = self._mcp_sync({
            "text": _sr("vfs://core/ro.py"), "active_files": ["vfs://core/ro.py"], "dry_run": False,
            "confirmed_candidates": {"vfs://core/ro.py": RO},
        })
        self.assertEqual(self._ro_text(), ORIG, out)
        self.assertNotIn('\\"status\\": \\"committed\\"', out)
        self.assertIn("MCP is read-only", out, "since round 3 MCP can't call bridge.sync at all")
        with execution_frame(workspace_id="default", origin="agent"):  # the bridge's own refusal, for any machine
            res = self._sync(_sr("vfs://alpha/core/r0.py"), confirmed_candidates={"vfs://alpha/core/r0.py": RO})
        self.assertIn("only a person", str(res.get("error") or res.get("message")))
        self.assertEqual(self._ro_text(), ORIG)

    def test_machine_selected_uri_is_refused(self):
        """resolutions[...].selected_uri is the same confirmation by another name: refused for an agent."""
        with execution_frame(workspace_id="default", origin="agent"):
            res = self._sync(_sr("vfs://core/ro.py"), resolutions={"vfs://core/ro.py": {"selected_uri": RO}})
        self.assertFalse(res.get("can_commit"))
        self.assertIn("only a person", str(res.get("error") or res.get("message")))
        self.assertEqual(self._ro_text(), ORIG)

    def test_person_can_still_confirm(self):
        """The harness runs as the person at the command line: their confirmation resolves a header naming a missing file."""
        res = self._sync(_sr("vfs://alpha/core/fre.py"), confirmed_candidates={"vfs://alpha/core/fre.py": FREE})
        self.assertTrue(res.get("can_commit"), res)
        self.assertEqual(res["patches"][0]["resolution_type"], "confirmed_candidate")
        self.assertIn("machine wrote this", (self.repo_dir / "core" / "free.py").read_text())

    def test_repo_less_header_says_what_to_do(self):
        """Fable finding 8: the refusal names the file it would mean, so the agent gets a suggested fix. 'vfs://core/…'
        names a repository 'core' (Decisions 12-18 10:44), so it is refused as unknown, not asked about."""
        res = self._sync(_sr("vfs://core/ro.py"))
        patch_tel = res["patches"][0]
        self.assertEqual((patch_tel["status"], patch_tel["resolution_type"]), ("failed", "unknown_repository"))
        self.assertIn(f"did you mean '{RO}'", patch_tel.get("error_message") or "")
        self.assertEqual(self._ro_text(), ORIG)

    # --- C. RENAME scope coverage uses the bridge's own resolution ---

    def test_gate_refuses_every_scope_the_bridge_would_resolve_to_ro(self):
        """Fable finding 1: each scope reaches ro.py in the bridge (repo-less path, '*', '?', '[...]' globs)."""
        for scope in ("core/ro.py", "core/*", "c?re/ro.py", "[c]ore/ro.py", "vfs://alpha/core/[r]o.py", "vfs://alpha/core/", "vfs://"):
            with self.subTest(scope=scope):
                self.assertIn(RO, resolve_scope_files("default", scope, allowed_repos=["alpha"]))
                hits, err, _inexact = _gate(_rename(scope))
                self.assertEqual(hits, [RO], err)

    def test_gate_and_bridge_agree_on_a_scope_that_misses_ro(self):
        for scope in ("vfs://alpha/lib/", "lib/*", "vfs://alpha/core/f*.py"):
            with self.subTest(scope=scope):
                self.assertNotIn(RO, resolve_scope_files("default", scope, allowed_repos=["alpha"]))
                hits, err, _inexact = _gate(_rename(scope))
                self.assertEqual(hits, [], err)

    def test_bridge_still_renames_across_a_folder_scope(self):
        """A RENAME's SCOPE is a folder on purpose: the bridge's folder-form rule must not refuse it."""
        res = self._sync(_rename("vfs://alpha/lib/"))
        self.assertTrue(res.get("can_commit"), res)
        self.assertEqual(res["patches"][0]["resolution_type"], "ast_rename")
        self.assertIn("def pwned", (self.repo_dir / "lib" / "l.py").read_text())

    # --- D. Non-canonical spellings are refused with the canonical one suggested ---

    def test_gate_refuses_non_canonical_spellings(self):
        """Fable finding 7: each of these writes free.py, but none is how the URI is written; the person chooses."""
        for raw in (
            "VFS://alpha/core/free.py", "vfs://alpha\\core\\free.py", "vfs://alpha//core//free.py", "vfs:////alpha/core/free.py",
            "vfs://alpha/core/./free.py", "vfs://alpha/core/x/../free.py", "alpha/core/free.py", "vfs:/alpha/core/free.py",
        ):
            with self.subTest(raw=raw):
                hits, err, inexact = _gate(_sr(raw))
                self.assertEqual(hits, [], "a free file isn't read-only")
                self.assertEqual(inexact, [raw])
                self.assertIn(f"did you mean '{FREE}'", err)

    def test_gate_refuses_uris_with_no_canonical_file_form(self):
        for raw in ("vfs://alpha/../alpha/core/free.py", "/alpha/core/free.py", "vfs://alpha/core/free.py:1"):
            with self.subTest(raw=raw):
                _hits, err, inexact = _gate(_sr(raw))
                self.assertEqual(inexact, [raw])
                self.assertIn("vfs://<repo>/<path>", err)

    def test_gate_refuses_a_non_canonical_move_end(self):
        _hits, err, inexact = _gate(_move(FREE, FREE, "VFS://alpha/core/moved.py"))
        self.assertEqual(inexact, ["VFS://alpha/core/moved.py"])
        self.assertIn("did you mean 'vfs://alpha/core/moved.py'", err)

    def test_canonical_headers_keep_working(self):
        for text in (_sr(FREE), _move(FREE, FREE, "vfs://alpha/core/moved.py"), _relocate("vfs://alpha/core/free2.py", FREE)):
            with self.subTest(text=text):
                hits, err, inexact = _gate(text)
                self.assertEqual((hits, err, inexact), ([], "", []))

    def test_suggestions_never_name_an_empty_or_scheme_only_uri(self):
        """'/' and 'vfs://' are folders with no file in them: the suggestion asks for a full URI instead."""
        for raw in ("/", "vfs://", "vfs://alpha/"):
            with self.subTest(raw=raw):
                _hits, err, _inexact = _gate(_sr(raw))
                self.assertNotIn("did you mean ''", err)
                self.assertNotIn("did you mean 'vfs:'", err)
                self.assertIn("vfs://<repo>/<path>", err)

    # --- E. The bridge refuses folder-form RELOCATE and MOVE ends ---

    def test_bridge_refuses_folder_form_relocate_end(self):
        """Fable finding 5: 'TO: .../ro.py/' resolved to ro.py in the bridge and wrote it."""
        res = self._sync(_relocate("vfs://alpha/core/free2.py", RO + "/"))
        self.assertFalse(res.get("can_commit"), res)
        self.assertIn(f"did you mean '{RO}'", json.dumps(res["patches"]))
        self.assertEqual(self._ro_text(), ORIG)

    def test_bridge_refuses_folder_form_move_source(self):
        res = self._sync(_move(FREE, FREE + "/", "vfs://alpha/core/moved.py"))
        self.assertFalse(res.get("can_commit"), res)
        self.assertIn(f"did you mean '{FREE}'", json.dumps(res["patches"]))
        self.assertTrue((self.repo_dir / "core" / "free.py").exists())

    def test_bridge_refuses_folder_form_move_destination(self):
        res = self._sync(_move(FREE, FREE, "vfs://alpha/core/moved.py/"))
        self.assertFalse(res.get("can_commit"), res)
        self.assertIn("did you mean 'vfs://alpha/core/moved.py'", json.dumps(res["patches"]))
        self.assertTrue((self.repo_dir / "core" / "free.py").exists())

    # --- F. An inexact URI is its own refusal kind ---

    def test_inexact_uri_is_not_a_read_only_refusal(self):
        hits, err, inexact = _gate(_sr(RO + "/"))
        self.assertEqual(hits, [], "the read-only list holds only read-only files")
        self.assertEqual(inexact, [RO + "/"])
        self.assertIn("don't resolve exactly", err)

    def test_node_records_refused_inexact_uri(self):
        env = RoutineEnvelope(session_id="ses_inexact", pinned_repos=["alpha"])
        env.set_node("generate_patch", {"status": "completed", "text": _sr("VFS://alpha/core/free.py")})
        execute_bridge_sync_and_test_gate(
            _NoBridgeCtx(), {"id": "apply_and_verify", "payload": {"dry_run": True}}, {"id": "code"}, "code", env, threading.RLock(),
            cur_step=1, total_nodes=1, user_prompt="Edit", has_raw_patches=False, is_ai_assisted=False,
            active_profile_id=None, primary_repo_name="alpha", run_tests_val=False, strict_test_val=False,
            history_messages=None, final_response_text="", last_transaction_id=None,
            turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None, set_node_state_fn=env.set_node,
        )
        node = env.get_node("apply_and_verify") or {}
        self.assertIs(node.get("refused_inexact_uri"), True, node)
        self.assertFalse(node.get("refused_readonly"), node)
        self.assertIn(f"did you mean '{FREE}'", node.get("error") or "")

    def test_pasted_reply_reports_inexact_uri_apart_from_read_only(self):
        res = evaluate_ingested_reply_directives(_sr("VFS://alpha/core/free.py"), active_plan=None, working_set=[])
        self.assertEqual(len(res), 7, "the pasted-reply gate returns the inexact-URI refusal as its own value")
        _ops, _staged, cleaned, _prose, _warnings, ro_err, uri_err = res
        self.assertEqual(ro_err, "")
        self.assertIn(f"did you mean '{FREE}'", uri_err)
        self.assertEqual(cleaned, "", "a refused patch is not staged")


if __name__ == "__main__":
    unittest.main()
