"""One resolve stage on akasa identities (the bridge cut, phase 3; uris model §4).

Every path a batch touches, FILE headers and every directive end, is resolved once by the resolve stage to akasa's
file identity: the real file, links followed. The checks compare identities, never spellings. A path with no identity
is refused, and a header or end that isn't written as its canonical URI is flagged for a person, never fixed silently.
"""
import os
import unittest
from collections import Counter
from unittest.mock import patch

from insetu.core.bridge import bridge_resolve
from tests.unit.bridge_harness import MARK, BridgeCase, directive, file_patch

B_TEXT = "def b():\n    return 1\n"
B_SEARCH, B_REPLACE = "def b():\n    return 1", "def b():\n    return 2"


class _LinkedCase(BridgeCase):
    """alpha/linkbeta is a link to the repository beta; alpha/notes.txt is a link to alpha/.env."""

    def setUp(self):
        super().setUp()
        self.put("beta/b.py", B_TEXT)
        os.symlink(self.root / "beta", self.root / "alpha" / "linkbeta")
        self.put("alpha/.env", "SECRET=1\n")
        os.symlink(self.root / "alpha" / ".env", self.root / "alpha" / "notes.txt")


class TestHeadersResolveToIdentities(_LinkedCase):
    def test_a_header_through_a_link_names_the_real_file(self):
        [patch_tel] = self.sync(file_patch("vfs://alpha/linkbeta/b.py", B_SEARCH, B_REPLACE), dry_run=True)["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["resolved_file"]), ("resolved", "vfs://beta/b.py"))

    def test_the_pinned_repository_check_compares_identities(self):
        answer = self.sync(file_patch("vfs://alpha/linkbeta/b.py", B_SEARCH, B_REPLACE), dry_run=True, pinned_repos=["alpha"])
        [patch_tel] = answer["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["execution_locked"]))
        self.assertIn("'beta'", patch_tel["error_message"])

    def test_the_banned_target_check_compares_identities(self):
        [patch_tel] = self.sync(file_patch("vfs://alpha/notes.txt", "SECRET=1", "SECRET=2"), dry_run=True)["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["banned_target"]))
        self.assertEqual(self.text("alpha/.env"), "SECRET=1\n")

    def test_a_directive_end_is_checked_by_its_identity(self):
        text = f"{MARK} FILE: vfs://alpha/notes.txt\n" + directive("DELETE_FILE", FILE="vfs://alpha/notes.txt")
        [patch_tel] = self.sync(text, dry_run=True)["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["banned_target"]))

    def test_a_move_onto_a_link_is_checked_by_what_the_link_names(self):
        self.put("alpha/ok.py", "x = 1\n")
        [patch_tel] = self.sync(directive("MOVE_FILE", FROM="vfs://alpha/ok.py", TO="vfs://alpha/notes.txt"), dry_run=True)["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["banned_target"]))
        self.assertEqual(self.text("alpha/ok.py"), "x = 1\n")

    def test_the_active_files_filter_compares_identities(self):
        answer = self.sync(file_patch("vfs://alpha/linkbeta/b.py", B_SEARCH, B_REPLACE), dry_run=True,
                           active_files=["vfs://beta/b.py"])
        self.assertEqual([p["status"] for p in answer["patches"]], ["resolved"])

    def test_each_path_is_resolved_once(self):
        self.put("alpha/a.py", "x = 1\n")
        calls = Counter()
        real = bridge_resolve.file_identity

        def counting(uri, *args, **kwargs):
            calls[str(uri)] += 1
            return real(uri, *args, **kwargs)

        text = "\n".join([
            file_patch("vfs://alpha/a.py", "x = 1", "x = 2"),
            file_patch("vfs://alpha/a.py", "x = 2", "x = 3"),
            directive("MOVE_FILE", FROM="vfs://alpha/a.py", TO="vfs://alpha/b.py"),
        ])
        with patch.object(bridge_resolve, "file_identity", side_effect=counting):
            self.sync(text, dry_run=True)
        self.assertTrue(calls, "the resolve stage asks akasa")
        self.assertEqual({u: n for u, n in calls.items() if n > 1}, {})


class TestUnresolvablePathsAreRefused(BridgeCase):
    def test_a_move_to_an_unmounted_repository_is_refused_before_anything_is_recorded(self):
        self.put("alpha/a.py", "x = 1\n")
        text = directive("MOVE_FILE", FROM="vfs://alpha/a.py", TO="vfs://core/a.py")
        [patch_tel] = self.sync(text, dry_run=True)["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["unresolvable"]))
        self.assertIn("vfs://core/a.py", patch_tel["error_message"])
        live = self.sync(text)
        self.assertEqual(live["status"], "failed")
        self.assertEqual((self.text("alpha/a.py"), self.ledger()), ("x = 1\n", []))


class TestPathsWithNoIdentity(BridgeCase):
    def test_a_header_with_no_identity_is_refused(self):
        [patch_tel] = self.sync(file_patch("ctx://nowhere/x.md", "a", "b"), dry_run=True)["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["flags"]), ("failed", ["unresolvable"]))

    def test_a_persons_choice_that_doesnt_resolve_is_refused(self):
        self.put("alpha/real.py", "v = 0\n")
        answer = self.sync(file_patch("vfs://alpha/missing.py", "v = 0", "v = 1"),
                           confirmed_candidates={"vfs://alpha/missing.py": "vfs://core/real.py"})
        [patch_tel] = answer["patches"]
        self.assertEqual((answer["status"], patch_tel["status"], patch_tel["flags"]), ("failed", "failed", ["unresolvable"]))


class TestTheEdge(BridgeCase):
    """External input becomes a canonical URI at the edge; a spelling that isn't one is flagged for a person."""

    def setUp(self):
        super().setUp()
        self.put("alpha/x.py", "v = 0\n")

    def test_a_header_without_a_scheme_waits_for_a_person_with_a_suggestion(self):
        answer = self.sync(file_patch("alpha/x.py", "v = 0", "v = 1"), dry_run=True)
        [patch_tel] = answer["patches"]
        self.assertEqual((patch_tel["status"], patch_tel["resolution_type"]), ("needs_confirmation", "inexact_uri"))
        self.assertEqual([c["filepath"] for c in patch_tel["candidates"]], ["vfs://alpha/x.py"])
        self.assertIn("did you mean 'vfs://alpha/x.py'", patch_tel["error_message"])
        self.assertFalse(answer["can_commit"])

    def test_the_persons_choice_applies_it(self):
        answer = self.sync(file_patch("alpha/x.py", "v = 0", "v = 1"), confirmed_candidates={"vfs://alpha/x.py": "vfs://alpha/x.py"})
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual(self.text("alpha/x.py"), "v = 1\n")

    def test_an_inexact_directive_end_is_refused_with_a_suggestion(self):
        [patch_tel] = self.sync(directive("MOVE_FILE", FROM="vfs:/alpha/x.py", TO="vfs://alpha/y.py"), dry_run=True)["patches"]
        self.assertEqual(patch_tel["status"], "failed")
        self.assertIn("did you mean 'vfs://alpha/x.py'", patch_tel["error_message"])
        self.assertEqual(self.text("alpha/x.py"), "v = 0\n")


if __name__ == "__main__":
    unittest.main()
