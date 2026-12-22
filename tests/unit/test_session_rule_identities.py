"""The session rule inside akasa's write gate, on identities and in the write-rules order (the bridge cut, phase 4).

Order: (3) a path in the active step's read-only set is refused, nothing exempt; (4) a protected path is left to the
protected-change handler, path by path, never exempting the rest of the call; (5) a machine writes workspace files
only inside a session a person started, the real control folders exempt (not any folder with their name). Upkeep
('system') skips (5) but respects (3). Paths are compared as akasa's identities: `==` and `contains`, both ways.
"""
import os
import unittest
from pathlib import Path

import akasa.vfs_identity as vfs_identity
import insetu.core.session_writes as session_writes
from insetu.core.sdk import (execute_vfs_bulk, execute_vfs_save, execution_frame, get_tenant_control_dir,
                             is_protected_vfs_target, path_identity)
from tests.unit.bridge_harness import BridgeCase


class _SessionCase(BridgeCase):
    def setUp(self):
        super().setUp()
        session_writes.install()
        self.addCleanup(session_writes.uninstall)

    def _in_session(self, origin, readonly, write):
        """Runs `write()` as `origin` inside session s1 (opened by a person) with `readonly` registered."""
        session_writes.register_session_readonly("default", "s1", readonly)
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"), execution_frame(origin=origin):
            return write()

    def assertRefused(self, write):
        with self.assertRaises(PermissionError):
            answer = write()
            if isinstance(answer, tuple):
                answer = answer[0]
            if isinstance(answer, dict) and (answer.get("status") == "error" or answer.get("refused")):
                raise PermissionError(answer)


class TestReadOnlyComesFirst(_SessionCase):
    def test_a_read_only_folder_covers_the_files_in_it(self):
        self.put("alpha/docs/a.md", "a\n")
        self.assertRefused(lambda: self._in_session("agent", ["vfs://alpha/docs"],
                                                    lambda: execute_vfs_save("default", "vfs://alpha/docs/a.md", "b\n")))
        self.assertEqual(self.text("alpha/docs/a.md"), "a\n")

    def test_read_only_is_compared_by_identity_on_a_volume_that_folds_case(self):
        vfs_identity.set_case_probe(lambda _folder: True)
        self.addCleanup(vfs_identity.set_case_probe, None)
        self.put("alpha/Ro.py", "r = 1\n")
        self.assertRefused(lambda: self._in_session("agent", ["vfs://alpha/Ro.py"],
                                                    lambda: execute_vfs_save("default", "vfs://alpha/Ro.py", "r = 2\n")))
        self.assertEqual(self.text("alpha/Ro.py"), "r = 1\n")

    def test_a_protected_file_in_the_read_only_set_is_refused_not_proposed(self):
        self.put("alpha/pyproject.toml", "[project]\n")
        self.assertTrue(is_protected_vfs_target("vfs://alpha/pyproject.toml", "default"))
        self.assertRefused(lambda: self._in_session("agent", ["vfs://alpha/pyproject.toml"],
                                                    lambda: execute_vfs_save("default", "vfs://alpha/pyproject.toml", "[x]\n")))

    def test_a_read_only_file_in_the_real_control_folder_is_refused(self):
        """The control-folder exemption belongs to the no-session rule only: a ctx:// file under the real control
        folder in the session's read-only set is refused like any other (Gemini's insetu close)."""
        guide = Path(get_tenant_control_dir("default")) / "data" / "prompts" / "guide.md"
        guide.parent.mkdir(parents=True, exist_ok=True)
        guide.write_text("g\n", encoding="utf-8")
        self.assertRefused(lambda: self._in_session("agent", ["ctx://prompts/guide.md"],
                                                    lambda: execute_vfs_save("default", "ctx://prompts/guide.md", "changed\n")))
        self.assertEqual(guide.read_text(encoding="utf-8"), "g\n")

    def test_upkeep_respects_the_read_only_set(self):
        self.put("alpha/ro.py", "r = 1\n")
        self.assertRefused(lambda: self._in_session("system", ["vfs://alpha/ro.py"],
                                                    lambda: execute_vfs_save("default", "vfs://alpha/ro.py", "r = 2\n")))
        self.assertEqual(self.text("alpha/ro.py"), "r = 1\n")


class TestNoSession(_SessionCase):
    def test_one_protected_path_does_not_exempt_the_rest_of_the_call(self):
        self.put("alpha/pyproject.toml", "[project]\n")
        with execution_frame(origin="agent"):
            self.assertRefused(lambda: execute_vfs_bulk("default", [
                {"action": "save", "filepath": "vfs://alpha/pyproject.toml", "content": "[x]\n"},
                {"action": "save", "filepath": "vfs://alpha/x.py", "content": "x = 1\n"},
            ]))
        self.assertIsNone(self.text("alpha/x.py"))

    def test_a_folder_named_like_the_control_folder_is_a_workspace_folder(self):
        with execution_frame(origin="agent"):
            self.assertRefused(lambda: execute_vfs_save("default", "vfs://alpha/.insetu/note.txt", "x\n"))
        self.assertIsNone(self.text("alpha/.insetu/note.txt"))

    def test_the_real_control_folder_is_exempt(self):
        target = Path(get_tenant_control_dir("default")) / "cache" / "note.txt"
        with execution_frame(origin="agent", workspace_id="default"):
            session_writes.authorize_session_write(path_identity(target.as_posix(), "default"))  # no refusal

    def test_a_path_with_no_identity_is_refused_for_a_machine(self):
        """Rule 1: a path that doesn't resolve is refused, not skipped (the bridge's dry runs and bridge.revert ask
        session_write_refusal with URIs)."""
        refusal = session_writes.session_write_refusal("default", ["vfs://core/x.py"], origin="agent")
        self.assertIn("doesn't resolve", refusal)
        self.assertEqual(session_writes.session_write_refusal("default", ["vfs://core/x.py"], origin="ui"), "")

    def test_upkeep_writes_without_a_session(self):
        with execution_frame(origin="system"):
            answer = execute_vfs_save("default", "vfs://alpha/upkeep.txt", "u\n")
        self.assertNotEqual(answer.get("status"), "error", answer)
        self.assertEqual(self.text("alpha/upkeep.txt"), "u\n")


if __name__ == "__main__":
    unittest.main()
