"""The commit stage writes through akasa's one door (the bridge cut, phase 4).

The apply stage's result compiles to plain operations (save, delete, move, a save with delete_source) and goes to
akasa as one batch: checked whole, written whole or not at all, protected changes held for a person and answered
before the ledger is recorded. The ledger records only what the door accepted.
"""
import unittest
from unittest.mock import patch

import akasa.vfs as akasa_vfs
import insetu.core.session_writes as session_writes
from insetu.core.bridge import bridge_check, bridge_commit
from insetu.core.sdk import execution_frame
from tests.unit.bridge_harness import MARK, BridgeCase, directive, file_patch


class TestOneBatch(BridgeCase):
    def test_a_transaction_reaches_akasa_as_one_batch_of_plain_operations(self):
        self.put("alpha/edit.py", "v = 0\n")
        self.put("alpha/move.py", "m = 1\n")
        self.put("alpha/gone.py", "g = 1\n")
        self.put("alpha/pkg/old.py", "o = 1\n")
        text = "\n".join([
            file_patch("vfs://alpha/edit.py", "v = 0", "v = 1"),
            directive("MOVE_FILE", FROM="vfs://alpha/move.py", TO="vfs://alpha/moved.py"),
            f"{MARK} FILE: vfs://alpha/gone.py\n" + directive("DELETE_FILE", FILE="vfs://alpha/gone.py"),
            f"{MARK} FILE: vfs://alpha/pkg/old.py\n" + directive("ARCHIVE_FILE", FILE="vfs://alpha/pkg/old.py"),
        ])
        with patch.object(bridge_commit, "execute_vfs_batch", wraps=akasa_vfs.execute_vfs_batch) as batch:
            answer = self.sync(text)
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual(batch.call_count, 1)
        ops = sorted(({k: op.get(k) for k in ("action", "filepath", "dest_path") if op.get(k)} for op in batch.call_args[0][1]),
                     key=lambda op: op["filepath"])
        self.assertEqual(ops, [
            {"action": "save", "filepath": "vfs://alpha/edit.py"},
            {"action": "delete", "filepath": "vfs://alpha/gone.py"},
            {"action": "move", "filepath": "vfs://alpha/move.py", "dest_path": "vfs://alpha/moved.py"},
            {"action": "move", "filepath": "vfs://alpha/pkg/old.py", "dest_path": "vfs://alpha/pkg/archived/old.py"},
        ])
        self.assertEqual((self.text("alpha/edit.py"), self.text("alpha/moved.py"), self.text("alpha/gone.py")), ("v = 1\n", "m = 1\n", None))
        self.assertEqual(self.text("alpha/pkg/archived/old.py"), "o = 1\n")

    def test_a_moved_file_that_is_also_edited_is_one_save_that_removes_its_old_name(self):
        self.put("alpha/move.py", "m = 1\n")
        text = "\n".join([
            directive("MOVE_FILE", FROM="vfs://alpha/move.py", TO="vfs://alpha/moved.py"),
            file_patch("vfs://alpha/moved.py", "m = 1", "m = 2"),
        ])
        with patch.object(bridge_commit, "execute_vfs_batch", wraps=akasa_vfs.execute_vfs_batch) as batch:
            answer = self.sync(text)
        self.assertEqual(answer["status"], "committed", answer)
        [op] = batch.call_args[0][1]
        self.assertEqual((op["action"], op["filepath"], op["delete_source"]), ("save", "vfs://alpha/moved.py", "vfs://alpha/move.py"))
        self.assertEqual((self.text("alpha/move.py"), self.text("alpha/moved.py")), (None, "m = 2\n"))


class TestTheDoorDecides(BridgeCase):
    def setUp(self):
        super().setUp()
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        session_writes.register_session_readonly("default", "s1", [])

    def test_a_batch_the_door_refuses_writes_nothing_and_records_nothing(self):
        """The door has the last word: with the bridge's own session pre-check out of the way, the session rule in
        akasa's write gate refuses a machine's batch (no session), whole, and no ledger entry is left behind."""
        self.put("alpha/ok.py", "v = 0\n")
        self.put("alpha/two.py", "w = 0\n")
        text = file_patch("vfs://alpha/ok.py", "v = 0", "v = 1") + "\n" + file_patch("vfs://alpha/two.py", "w = 0", "w = 1")
        with patch.object(bridge_check, "session_rule", lambda tx: None):
            answer = self.sync(text, origin="agent")
        self.assertEqual(answer["status"], "failed", answer)
        self.assertIn("Refused", answer["message"])
        self.assertNotIn("System processing fault", answer["message"])
        self.assertEqual((self.text("alpha/ok.py"), self.text("alpha/two.py")), ("v = 0\n", "w = 0\n"))
        self.assertEqual(self.ledger(), [])

    def test_a_file_a_machine_may_not_read_is_a_refusal_not_a_fault(self):
        """git's configuration is closed to machines (akasa's read gate): the transaction is refused cleanly."""
        self.put("alpha/.gitconfig", "[core]\n")
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"):
            answer = self.sync(file_patch("vfs://alpha/.gitconfig", "[core]", "[core]\n\tfsmonitor = x"), origin="agent")
        self.assertEqual(answer["status"], "failed", answer)
        self.assertIn(".gitconfig", answer["message"])
        self.assertNotIn("System processing fault", answer["message"])
        self.assertEqual((self.text("alpha/.gitconfig"), self.ledger()), ("[core]\n", []))

    def test_a_machine_without_a_session_is_refused_by_the_door_too(self):
        self.put("alpha/ok.py", "v = 0\n")
        answer = self.sync(file_patch("vfs://alpha/ok.py", "v = 0", "v = 1"), origin="agent")
        self.assertEqual(answer["status"], "failed", answer)
        self.assertEqual((self.text("alpha/ok.py"), self.ledger()), ("v = 0\n", []))


if __name__ == "__main__":
    unittest.main()
