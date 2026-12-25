"""Bridge cut, round 2 (Fable's check of v2): destinations are never redirected; a scheme-less RENAME scope is an
inexact URI; a path outside every named repository is refused at resolve; tests that give the remaining rules teeth."""
import json
import os
import unittest
import zlib
from unittest.mock import patch

from insetu.core.bridge import bridge_check, bridge_transaction
from insetu.core.bridge.bridge_transaction import FileTimeline
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit.bridge_harness import MARK, BridgeCase, directive, file_patch


def _patches(answer):
    return [(p["status"], p.get("resolution_type"), p.get("flags")) for p in answer["patches"]]


class TestDestinationsAreTakenAsWritten(BridgeCase):
    def test_a_destination_that_reuses_a_moved_away_name_keeps_both_files(self):
        self.put("alpha/n.py", "x = 1\n")
        self.put("alpha/c.py", "c = 3\n")
        answer = self.sync("\n".join([directive("MOVE_FILE", FROM="vfs://alpha/n.py", TO="vfs://alpha/n1.py"),
                                      directive("MOVE_FILE", FROM="vfs://alpha/c.py", TO="vfs://alpha/n.py")]))
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual((self.text("alpha/n1.py"), self.text("alpha/n.py"), self.text("alpha/c.py")), ("x = 1\n", "c = 3\n", None))

    def test_a_move_there_and_back_resolves(self):
        self.put("alpha/a.py", "a = 1\n")
        answer = self.sync("\n".join([directive("MOVE_FILE", FROM="vfs://alpha/a.py", TO="vfs://alpha/b.py"),
                                      directive("MOVE_FILE", FROM="vfs://alpha/b.py", TO="vfs://alpha/a.py")]), dry_run=True)
        self.assertEqual([s for s, _r, _f in _patches(answer)], ["resolved", "resolved"], answer)


class TestTheEdgeForRenameScopes(BridgeCase):
    def test_a_scheme_less_rename_scope_is_an_inexact_uri(self):
        self.put("alpha/r.py", "y = 1\n")
        answer = self.sync(directive("RENAME", SCOPE="alpha/", TARGET="y", REPLACE_WITH="z"), dry_run=True)
        self.assertNotIn("System processing fault", answer.get("message", ""))
        [(status, _rt, flags)] = _patches(answer)
        self.assertEqual((status, flags), ("failed", ["inexact_uri"]))
        self.assertIn("vfs://alpha/", answer["patches"][0]["error_message"])


class TestOutsideEveryRepository(BridgeCase):
    def setUp(self):
        super().setUp()
        (self.root / "outside").mkdir()
        (self.root / "outside" / "w.py").write_text("w = 1\n", encoding="utf-8")
        os.symlink(self.root / "outside", self.root / "alpha" / "dirout")

    def test_an_edit_there_is_refused_with_a_reason_in_dry_run_and_live(self):
        text = file_patch("vfs://alpha/dirout/w.py", "w = 1", "w = 2")
        for dry in (True, False):
            answer = self.sync(text, dry_run=dry)
            [patch_tel] = answer["patches"]
            self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["unresolvable"]), (dry, answer))
            self.assertIn("outside every repository", patch_tel["error_message"])
        self.assertEqual((self.root / "outside" / "w.py").read_text(encoding="utf-8"), "w = 1\n")

    def test_a_move_there_is_refused(self):
        self.put("alpha/m.py", "m = 1\n")
        answer = self.sync(directive("MOVE_FILE", FROM="vfs://alpha/m.py", TO="vfs://alpha/dirout/m.py"), dry_run=True)
        self.assertEqual(_patches(answer), [("failed", "move_file", ["unresolvable"])])


class TestRulesWithTeeth(BridgeCase):
    def test_renamed_files_are_checked_by_identity(self):
        self.put("alpha/a.py", "def y():\n    return 1\n")
        self.put("beta/b.py", "def y():\n    return 2\n")
        os.symlink(self.root / "beta" / "b.py", self.root / "alpha" / "tob.py")
        force_topology_scan(workspace_id="default")
        answer = self.sync(directive("RENAME", SCOPE="vfs://alpha/", TARGET="y", REPLACE_WITH="z"), pinned_repos=["alpha"])
        self.assertEqual(_patches(answer), [("failed", "ast_rename", ["execution_locked"])], answer)
        self.assertEqual(self.text("beta/b.py"), "def y():\n    return 2\n")

    def test_a_deletion_after_earlier_entries_snapshots_the_file(self):
        self.put("alpha/d.py", "v = 0\n")
        self.sync(file_patch("vfs://alpha/d.py", "v = 0", "v = 1"))
        self.sync(file_patch("vfs://alpha/d.py", "v = 1", "v = 2"))
        self.sync(f"{MARK} FILE: vfs://alpha/d.py\n" + directive("DELETE_FILE", FILE="vfs://alpha/d.py"))
        last = self.ledger("vfs://alpha/d.py")[-1]
        self.assertEqual((last["is_snapshot"], zlib.decompress(last["compressed_state"]).decode()), (1, "v = 2\n"))

    def test_crlf_line_ends_are_kept_in_what_the_commit_writes(self):
        """The commit stage's rule on a baseline with CRLF. (Through the real kernel it never fires: akasa reads text
        with universal newlines, so the bridge never sees a CR; an akasa earmark, in notes.md.)"""
        tl = FileTimeline("vfs://alpha/w.py", "a = 1\r\nb = 2\r\n")
        tl.current = "a = 3\nb = 2\n"
        self.assertEqual(bridge_transaction._content(tl), "a = 3\r\nb = 2\r\n")

    def test_a_file_changed_on_disk_during_the_transaction_stops_the_commit(self):
        self.put("alpha/g.py", "g = 1\n")
        real = bridge_check.close_checks

        def meanwhile(tx):
            real(tx)
            (self.root / "alpha" / "g.py").write_text("g = 9\n", encoding="utf-8")

        with patch.object(bridge_check, "close_checks", meanwhile):
            answer = self.sync(file_patch("vfs://alpha/g.py", "g = 1", "g = 2"))
        self.assertEqual(answer["status"], "failed")
        self.assertIn("Concurrency Guard", answer["message"])
        self.assertEqual(self.text("alpha/g.py"), "g = 9\n")

    def test_a_replacement_already_in_the_file_waits_for_the_expansion_gate(self):
        self.put("alpha/e.py", "x = 1\nx = 1\ny = 2\n")
        answer = self.sync(file_patch("vfs://alpha/e.py", "x = 1", "x = 1\ny = 2"), dry_run=True)
        [patch_tel] = answer["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["gate"]["code"]), ("needs_confirmation", "EXPANSION_RISK"))

    def test_a_cross_workspace_header_is_refused(self):
        answer = self.sync(file_patch("ws://hub/x.md", "a", "b"), dry_run=True)
        self.assertEqual(_patches(answer)[0][0::2], ("failed", ["read_only_mount"]))


if __name__ == "__main__":
    unittest.main()
