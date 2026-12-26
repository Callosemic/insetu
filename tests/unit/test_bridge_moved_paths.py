"""Round 3, the owner's ruling on Fable's finding 1 (Decisions 2026-12-19 15:20-15:47 ET; ADR 0113 §2 amends ADR 0103).

What is written is meant: no FILE header, directive source or RELOCATE FROM follows a move earlier in the same patch
(a path names the file at that path now). When a path isn't found and an earlier move in the patch explains it, the
moved path is offered for approval: a person rewrites the path in place ("Use This File"), an agent resends the block
naming it. Every such failure is listed at once, and a chain of moves is walked and named. A header whose path exists
(a moved-away name reused) but whose SEARCH fails there gets the same offer, guarded: the SEARCH matches exactly once
at the moved path, and this patch moved a file away from the header's path. Destinations were never followed.
"""
from tests.unit.bridge_harness import BridgeCase, directive, file_patch

N = "vfs://alpha/n.py"
N1 = "vfs://alpha/n1.py"
N2 = "vfs://alpha/n2.py"
BODY = "LEVEL = 1\nMODE = 'legacy'\n"


def _by_status(answer):
    return [(p["status"], p.get("resolution_type")) for p in answer["patches"]]


class MovedCase(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/n.py", BODY)

    def move(self, src=N, dst=N1):
        return directive("MOVE_FILE", FROM=src, TO=dst)

    def offer_of(self, patch):
        self.assertEqual(patch["status"], "needs_confirmation", patch)
        self.assertEqual(patch.get("resolution_type"), "moved_path", patch)
        [cand] = patch["candidates"]
        self.assertEqual(cand["match_type"], "moved_path")
        return cand


class TestADirectivesSourceDoesntFollowAMove(MovedCase):
    def test_delete_of_a_moved_away_path_deletes_nothing_and_offers_the_moved_path(self):
        answer = self.sync("\n".join([self.move(), directive("DELETE_FILE", FILE=N)]))
        self.assertFalse(answer["can_commit"], answer)
        cand = self.offer_of(answer["patches"][1])
        self.assertEqual(cand["filepath"], N1)
        self.assertEqual(self.text("alpha/n.py"), BODY, "nothing committed")
        self.assertIsNone(self.text("alpha/n1.py"))

    def test_a_second_move_of_the_old_path_is_offered_the_moved_path(self):
        answer = self.sync("\n".join([self.move(), self.move(N, N2)]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], N1)

    def test_archive_of_the_old_path_is_offered_the_moved_path(self):
        answer = self.sync("\n".join([self.move(), directive("ARCHIVE_FILE", FILE=N)]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], N1)

    def test_relocate_from_the_old_path_is_offered_the_moved_path(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("alpha/dest.py", "X = 1\n")
        answer = self.sync("\n".join([self.move(), directive("RELOCATE", FROM=N, TO="vfs://alpha/dest.py", SYMBOL="g")]),
                           dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], N1)

    def test_a_path_never_moved_is_plainly_not_found(self):
        answer = self.sync(directive("DELETE_FILE", FILE="vfs://alpha/gone.py"), dry_run=True)
        [patch] = answer["patches"]
        self.assertNotEqual(patch.get("resolution_type"), "moved_path")
        self.assertFalse(patch.get("candidates"))


class TestAFileHeaderDoesntFollowAMove(MovedCase):
    def test_an_edit_under_the_old_header_is_offered_the_moved_path(self):
        text = "\n".join([self.move(), file_patch(N, "LEVEL = 1", "LEVEL = 2")])
        for dry in (True, False):
            with self.subTest(dry_run=dry):
                answer = self.sync(text, dry_run=dry)
                self.assertFalse(answer["can_commit"], answer)
                self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], N1)
        self.assertEqual(self.text("alpha/n.py"), BODY)

    def test_an_edit_under_the_new_header_applies(self):
        answer = self.sync("\n".join([self.move(), file_patch(N1, "LEVEL = 1", "LEVEL = 2")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n1.py"), "LEVEL = 2\nMODE = 'legacy'\n")

    def test_a_chain_of_moves_is_walked_and_named(self):
        answer = self.sync("\n".join([self.move(), self.move(N1, N2), file_patch(N, "LEVEL = 1", "LEVEL = 2")]),
                           dry_run=True)
        patch = answer["patches"][2]
        cand = self.offer_of(patch)
        self.assertEqual(cand["filepath"], N2)
        self.assertEqual(cand["chain"], [N, N1, N2])
        self.assertIn(f"{N} → {N1} → {N2}", patch["error_message"])

    def test_every_such_failure_is_listed_at_once(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "LEVEL = 1", "LEVEL = 2"),
                                      file_patch(N, "MODE = 'legacy'", "MODE = 'modern'"),
                                      directive("DELETE_FILE", FILE=N)]), dry_run=True)
        self.assertEqual([s for s, _ in _by_status(answer)][1:], ["needs_confirmation"] * 3, answer)
        self.assertEqual({p["resolution_type"] for p in answer["patches"][1:]}, {"moved_path"})

    def test_the_offer_tells_an_agent_to_resend_naming_the_moved_path(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "LEVEL = 1", "LEVEL = 2")]), dry_run=True)
        message = answer["patches"][1]["error_message"]
        self.assertIn("resend", message)
        self.assertIn(N1, message)

    def test_a_new_file_at_a_moved_away_name_is_created_as_written(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "", "FRESH = 1\n")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n.py"), "FRESH = 1\n")
        self.assertEqual(self.text("alpha/n1.py"), BODY)


class TestAReusedNameIsOfferedTheMovedPathWhenGuarded(MovedCase):
    def reuse(self, search):
        return "\n".join([self.move(), file_patch(N, "", "FRESH = 1\n"), file_patch(N, search, "LEVEL = 9")])

    def test_a_search_that_matches_once_at_the_moved_path_gets_the_offer(self):
        answer = self.sync(self.reuse("LEVEL = 1"), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][2])["filepath"], N1)

    def test_a_search_that_matches_nowhere_at_the_moved_path_is_an_ordinary_anchor_failure(self):
        answer = self.sync(self.reuse("NOWHERE = 0"), dry_run=True)
        self.assertEqual(answer["patches"][2].get("resolution_type"), "anchor_failed", answer)

    def test_a_search_that_matches_twice_at_the_moved_path_gets_no_offer(self):
        self.put("alpha/n.py", "LEVEL = 1\nLEVEL = 1\n")
        answer = self.sync(self.reuse("LEVEL = 1"), dry_run=True)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)

    def test_a_path_this_patch_never_moved_away_gets_no_offer(self):
        self.put("alpha/m.py", "M = 1\n")
        answer = self.sync("\n".join([self.move(), file_patch("vfs://alpha/m.py", "LEVEL = 1", "LEVEL = 9")]), dry_run=True)
        self.assertNotEqual(answer["patches"][1].get("resolution_type"), "moved_path", answer)

    def test_with_deep_search_on_a_reused_name_that_matches_is_not_offered_the_moved_path(self):
        text = "\n".join([self.move(), file_patch(N, "", "FRESH = 1\n"), file_patch(N, "FRESH = 1", "FRESH = 2")])
        answer = self.sync(text, dry_run=True, allow_deep_search=True)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)


class TestRoundF1b(MovedCase):
    """The f1 check's finds: a RENAME's scope reads the files as they are now in the patch; JSON_PATCH gets the offer;
    the offer names the file a move took away (walked in patch order) and only one that is still there; a reused
    name's offer says so, blocks the commit and also comes with deep search on; a reused name is never rebased on the
    text of the file moved away from it."""

    def rename_everywhere(self, scope):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("alpha/k.py", "from n1 import g\nprint(g())\n")
        answer = self.sync("\n".join([self.move(), directive("RENAME", SCOPE=scope, TARGET="g", REPLACE_WITH="gg")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n1.py"), "def gg():\n    return 1\n", "the moved file is renamed where it is now")
        self.assertEqual(self.text("alpha/k.py"), "from n1 import gg\nprint(gg())\n")

    def test_a_rename_over_a_folder_reaches_a_file_moved_earlier_in_the_patch(self):
        self.rename_everywhere("vfs://alpha/")

    def test_a_rename_over_everything_reaches_a_file_moved_earlier_in_the_patch(self):
        self.rename_everywhere("*")

    def test_a_rename_scoped_to_the_moved_file_by_its_new_name_renames_it(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        answer = self.sync("\n".join([self.move(), directive("RENAME", SCOPE=N1, TARGET="g", REPLACE_WITH="gg")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n1.py"), "def gg():\n    return 1\n")

    def test_a_rename_scoped_to_the_old_name_is_offered_the_moved_path(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        answer = self.sync("\n".join([self.move(), directive("RENAME", SCOPE=N, TARGET="g", REPLACE_WITH="gg")]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], N1)

    def test_a_json_patch_under_a_moved_away_header_is_offered_the_moved_path(self):
        self.put("alpha/c.json", '{"a": 1}\n')
        text = "\n".join([self.move("vfs://alpha/c.json", "vfs://alpha/d.json"),
                          "<<<<<<< FILE: vfs://alpha/c.json", '<<<<<<< JSON_PATCH', '{"a": 2}', ">>>>>>> REPLACE"])
        answer = self.sync(text, dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], "vfs://alpha/d.json")

    def test_the_offer_follows_the_file_a_move_took_away_in_patch_order(self):
        n3 = "vfs://alpha/n3.py"
        answer = self.sync("\n".join([self.move(), self.move(N1, N2), file_patch(N1, "", "OTHER = 1\n"), self.move(N1, n3),
                                      directive("DELETE_FILE", FILE=N)]), dry_run=True)
        cand = self.offer_of(answer["patches"][4])
        self.assertEqual(cand["chain"], [N, N1, N2], "n's file is at n2; n3 holds the file made at n1")

    def test_no_offer_names_a_file_the_patch_deleted(self):
        answer = self.sync("\n".join([self.move(), directive("DELETE_FILE", FILE=N1), file_patch(N, "LEVEL = 1", "LEVEL = 2")]),
                           dry_run=True, resolutions={"cell_1": {"approved_gate": "DESTRUCTIVE_DELETE"}})
        self.assertEqual(answer["patches"][1]["status"], "resolved", answer)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)

    def test_a_header_offer_names_its_path(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "LEVEL = 1", "LEVEL = 2")]), dry_run=True)
        self.assertEqual(answer["patches"][1].get("resolved_file"), N)

    def reuse(self, search, replace="LEVEL = 9"):
        return "\n".join([self.move(), file_patch(N, "", "FRESH = 1\n"), file_patch(N, search, replace)])

    def test_a_reused_names_offer_says_the_name_holds_another_file_and_blocks_the_commit(self):
        answer = self.sync(self.reuse("LEVEL = 1"))
        patch = answer["patches"][2]
        self.offer_of(patch)
        self.assertNotIn("isn't there", patch["error_message"])
        self.assertIn("another file", patch["error_message"])
        self.assertFalse(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n.py"), BODY, "nothing committed")

    def test_a_reused_name_is_never_rebased_on_the_moved_away_files_text(self):
        self.put("alpha/n.py", "LEVEL = 9\n")
        answer = self.sync(self.reuse("LEVEL = 1"))
        self.assertNotEqual(answer["patches"][2]["status"], "auto_skipped", answer)
        self.assertFalse(answer["can_commit"], answer)

    def test_an_edit_already_applied_at_the_moved_path_gets_no_offer(self):
        self.put("alpha/n.py", "LEVEL = 9\n")
        answer = self.sync(self.reuse("LEVEL = 1"), dry_run=True)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)

    def test_with_deep_search_on_a_reused_name_whose_search_matches_only_at_the_moved_path_is_offered_it(self):
        answer = self.sync(self.reuse("LEVEL = 1"), dry_run=True, allow_deep_search=True)
        self.assertEqual(self.offer_of(answer["patches"][2])["filepath"], N1)

    def test_a_move_there_and_back_and_on_is_walked_in_full(self):
        answer = self.sync("\n".join([self.move(), self.move(N1, N), self.move(N, N2), file_patch(N, "LEVEL = 1", "LEVEL = 2")]),
                           dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][3])["chain"], [N, N1, N, N2])


class TestRoundF1c(MovedCase):
    """The f1b check's finds: the offer names the moved file only while it is still that file (not one deleted and
    replaced); a RENAME takes in only files the workspace listing would list and
    that a move brought into its scope; the deep-search offer is guarded; the tier-2 cache can't bring back a rebase on
    a moved-away file."""

    def deleted(self, cell):
        return {cell: {"approved_gate": "DESTRUCTIVE_DELETE"}}

    def test_no_offer_when_the_moved_file_was_deleted_and_the_name_refilled(self):
        answer = self.sync("\n".join([self.move(), directive("DELETE_FILE", FILE=N1), file_patch(N1, "", "NEW = 1\n"),
                                      directive("DELETE_FILE", FILE=N)]), dry_run=True, resolutions=self.deleted("cell_1"))
        self.assertEqual(answer["patches"][1]["status"], "resolved", answer)
        self.assertNotEqual(answer["patches"][3].get("resolution_type"), "moved_path", answer)

    def test_no_offer_through_a_refilled_name_further_down_the_chain(self):
        answer = self.sync("\n".join([self.move(), directive("DELETE_FILE", FILE=N1), file_patch(N1, "", "NEW = 1\n"),
                                      self.move(N1, N2), file_patch(N, "LEVEL = 1", "LEVEL = 2")]),
                           dry_run=True, resolutions=self.deleted("cell_1"))
        self.assertNotEqual(answer["patches"][4].get("resolution_type"), "moved_path", answer)

    def test_no_offer_when_the_start_was_refilled_before_it_moved(self):
        answer = self.sync("\n".join([directive("DELETE_FILE", FILE=N), file_patch(N, "", "NEW = 1\n"), self.move(),
                                      file_patch(N, "LEVEL = 1", "LEVEL = 2")]), dry_run=True, resolutions=self.deleted("cell_0"))
        self.assertNotEqual(answer["patches"][3].get("resolution_type"), "moved_path", answer)

    def test_an_edit_under_a_header_archived_earlier_is_offered_the_archived_path(self):
        answer = self.sync("\n".join([directive("ARCHIVE_FILE", FILE=N), file_patch(N, "LEVEL = 1", "LEVEL = 2")]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], answer["patches"][0]["target_uri"])

    def test_a_rename_takes_in_no_file_the_listing_leaves_out(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("alpha/w.js", "function g() { }\n")
        answer = self.sync("\n".join([file_patch("vfs://alpha/w.js", "function g() { }", "function g() {  }"),
                                      file_patch("vfs://alpha/made.log", "", "g\n"),
                                      directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n.py"), "def gg():\n    return 1\n")
        self.assertEqual(self.text("alpha/w.js"), "function g() {  }\n", "not a listed file: as before the change")
        self.assertEqual(self.text("alpha/made.log"), "g\n")

    def test_a_scoped_rename_takes_in_no_other_file_the_patch_touched(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("alpha/m.py", "def g():\n    return 2\n")
        self.sync("\n".join([file_patch("vfs://alpha/n.py", "    return 1", "    return 3"),
                             directive("RENAME", SCOPE="vfs://alpha/m.py", TARGET="g", REPLACE_WITH="gg")]))
        self.assertEqual(self.text("alpha/n.py"), "def g():\n    return 3\n")
        self.assertEqual(self.text("alpha/m.py"), "def gg():\n    return 2\n")

    def test_a_rename_scoped_to_a_reused_name_renames_the_fresh_file(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        answer = self.sync("\n".join([self.move(), file_patch(N, "", "def g():\n    return 5\n"),
                                      directive("RENAME", SCOPE=N, TARGET="g", REPLACE_WITH="gg")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n.py"), "def gg():\n    return 5\n")

    def test_with_deep_search_on_a_block_that_applies_at_the_reused_name_gets_no_offer(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "", "LEVEL = 1\n"), file_patch(N, "LEVEL = 1", "LEVEL = 9")]),
                           dry_run=True, allow_deep_search=True)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)

    def test_with_deep_search_on_a_search_matching_nowhere_gets_no_offer(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "", "FRESH = 1\n"), file_patch(N, "NOWHERE = 0", "X = 1")]),
                           dry_run=True, allow_deep_search=True)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)

    def test_the_cache_brings_back_no_rebase_on_a_moved_away_file(self):
        self.put("alpha/n.py", "LEVEL = 9\n")
        self.sync("\n".join([file_patch(N, "LEVEL = 9", "OTHER = 0"), file_patch(N, "LEVEL = 1", "LEVEL = 9")]), dry_run=True)
        answer = self.sync("\n".join([self.move(), file_patch(N, "", "OTHER = 0\n"), file_patch(N, "LEVEL = 1", "LEVEL = 9")]))
        self.assertNotEqual(answer["patches"][2]["status"], "auto_skipped", answer)
        self.assertFalse(answer["can_commit"], answer)

    def test_a_rename_takes_in_no_unlisted_file_moved_into_its_scope(self):
        self.put("alpha/w.js", "function g() { }\n")
        self.put("alpha/n.py", "def g():\n    return 1\n")
        answer = self.sync("\n".join([self.move("vfs://alpha/w.js", "vfs://alpha/w2.js"),
                                      directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/w2.js"), "function g() { }\n")

    def test_a_rename_reaches_a_file_moved_into_its_scope_and_not_one_moved_out(self):
        self.put("alpha/sub/n.py", "def g():\n    return 1\n")
        self.put("alpha/sub/m.py", "def h():\n    return 1\n")
        self.put("alpha/other/keep.py", "K = 1\n")
        self.sync("\n".join([self.move("vfs://alpha/sub/n.py", "vfs://alpha/other/n.py"),
                             directive("RENAME", SCOPE="vfs://alpha/sub/", TARGET="g", REPLACE_WITH="gg")]))
        self.assertEqual(self.text("alpha/other/n.py"), "def g():\n    return 1\n", "moved out of the scope as written")
        self.sync("\n".join([self.move("vfs://alpha/sub/m.py", "vfs://alpha/other/m.py"),
                             directive("RENAME", SCOPE="vfs://alpha/other/", TARGET="h", REPLACE_WITH="hh")]))
        self.assertEqual(self.text("alpha/other/m.py"), "def hh():\n    return 1\n")


class TestRoundF1d(MovedCase):
    """The f1c check's finds: a new-file block over the moved file ends the offer; a moved path is rewritten, never recorded as a choice; a listed file moved twice into a scope is renamed;
    the offer stands when the end name was emptied before the file arrived; a RENAME taking its scope from the header
    gets the offer."""

    def test_no_offer_when_a_new_file_block_replaced_the_moved_file(self):
        answer = self.sync("\n".join([self.move(), file_patch(N1, "", "NEW = 1\n"), directive("DELETE_FILE", FILE=N)]),
                           dry_run=True, resolutions={"cell_1": {"approved_gate": "*"}})
        self.assertEqual(answer["patches"][1]["status"], "resolved", answer)
        self.assertNotEqual(answer["patches"][2].get("resolution_type"), "moved_path", answer)

    def test_the_offer_stands_when_the_end_was_emptied_before_the_file_arrived(self):
        self.put("alpha/m.py", "M = 1\n")
        answer = self.sync("\n".join([self.move("vfs://alpha/m.py", N2), self.move(N, "vfs://alpha/m.py"),
                                      directive("DELETE_FILE", FILE=N)]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][2])["filepath"], "vfs://alpha/m.py")

    def test_a_moved_path_is_rewritten_never_recorded_as_a_choice(self):
        answer = self.sync("\n".join([self.move(), file_patch(N, "LEVEL = 1", "LEVEL = 2")]), dry_run=True,
                           resolutions={"cell_1": {"selected_uri": N1}})
        patch = answer["patches"][1]
        self.offer_of(patch)
        self.assertNotIn("confirm_candidate", patch["available_actions"])

    def test_a_listed_file_moved_twice_into_a_scope_is_renamed(self):
        self.put("alpha/a/n.py", "def g():\n    return 1\n")
        self.put("alpha/c/keep.py", "K = 1\n")
        self.sync("\n".join([self.move("vfs://alpha/a/n.py", "vfs://alpha/b/n.py"), self.move("vfs://alpha/b/n.py", "vfs://alpha/c/n.py"),
                             directive("RENAME", SCOPE="vfs://alpha/c/", TARGET="g", REPLACE_WITH="gg")]))
        self.assertEqual(self.text("alpha/c/n.py"), "def gg():\n    return 1\n")

    def test_a_rename_taking_its_scope_from_a_moved_away_header_is_offered(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        text = "\n".join([self.move(), f"<<<<<<< FILE: {N}", "<<<<<<< RENAME", "TARGET: g", "REPLACE_WITH: gg", ">>>>>>> EXECUTE"])
        answer = self.sync(text, dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][1])["filepath"], N1)


class TestRoundF1e(MovedCase):
    """The f1d check's finds: the offer's "same file" test (no removal, no replacement) stays in the offer's walk, so a
    patch with no moves still rebases after a new-file block; a name only the patch's own move ever filled keeps its
    offer; a name that held two files (its own, then another moved or written over it) gets none; no moved-path offer
    advertises a recorded choice."""

    def test_a_patch_with_no_moves_still_rebases_after_a_new_file_block(self):
        disk = "def a():\n    return 1\n\ndef b():\n    return 2\n"
        self.put("alpha/n.py", disk)
        text = "\n".join([file_patch(N, "", "def a():\n    return 11\n\ndef b():\n    return 2\n"),
                          file_patch(N, "def a():\n    return 1\n\ndef b():", "def a():\n    return 1\n\ndef bb():")])
        answer = self.sync(text, resolutions={"cell_0": {"approved_gate": "*"}})
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual(self.text("alpha/n.py"), "def a():\n    return 11\n\ndef bb():\n    return 2\n")

    def test_a_name_only_the_patchs_own_move_filled_keeps_its_offer(self):
        answer = self.sync("\n".join([self.move(), self.move(N1, N2), directive("DELETE_FILE", FILE=N1)]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][2])["filepath"], N2)
        answer = self.sync("\n".join([self.move(), self.move(N1, N), directive("DELETE_FILE", FILE=N1)]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][2])["filepath"], N)

    def test_a_file_moved_onto_a_fresh_start_and_on_is_offered(self):
        self.put("alpha/m.py", "M = 1\n")
        answer = self.sync("\n".join([self.move("vfs://alpha/m.py", "vfs://alpha/f.py"), self.move("vfs://alpha/f.py", N1),
                                      directive("DELETE_FILE", FILE="vfs://alpha/f.py")]), dry_run=True)
        self.assertEqual(self.offer_of(answer["patches"][2])["filepath"], N1)

    def test_no_moved_path_offer_advertises_a_recorded_choice(self):
        answer = self.sync("\n".join([self.move(), directive("DELETE_FILE", FILE=N),
                                      file_patch(N, "", "FRESH = 1\n"), file_patch(N, "LEVEL = 1", "LEVEL = 9")]), dry_run=True)
        for patch in (answer["patches"][1], answer["patches"][3]):
            self.offer_of(patch)
            self.assertNotIn("confirm_candidate", patch["available_actions"])


class TestRoundF1eFollowUp(MovedCase):
    """The f1e check's last find: only the offered path is ignored as a choice, so a new file at a middle name can still
    be chosen."""

    def test_only_the_offered_path_is_ignored_as_a_choice(self):
        t = "vfs://alpha/t.py"
        text = "\n".join([self.move(N, t), self.move(t, N1), file_patch(t, "", "T = 1\nLEVEL = 1\n"),
                          file_patch(N, "LEVEL = 1", "LEVEL = 2")])
        answer = self.sync(text, dry_run=True, resolutions={"cell_3": {"selected_uri": t}})
        self.assertEqual(answer["patches"][3]["status"], "resolved", answer)
        answer = self.sync(text, dry_run=True, resolutions={"cell_3": {"selected_uri": N1}})
        self.offer_of(answer["patches"][3])


class TestAFileOnlyMovesToAFreePath(BridgeCase):
    def test_a_file_that_is_there_is_never_replaced(self):
        for rel, text in (("n.py", BODY), ("n1.py", ""), ("archived/n.py", "OLD = 1\n")):
            self.put(f"alpha/{rel}", text)
        self.put("alpha/a.py", "def go():\n    return 1\n")
        received = directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="go", TO=N2)
        for steps in ((directive("MOVE_FILE", FROM=N, TO=N1),), (directive("ARCHIVE_FILE", FILE=N),), (received, directive("MOVE_FILE", FROM=N, TO=N2))):
            with self.subTest(steps=steps):
                last = self.sync("\n\n".join(steps))["patches"][-1]
                self.assertEqual((last["status"], last["flags"]), ("failed", ["already_there"]), last)
                self.assertIn("already exists", last["error_message"])
                self.assertEqual([self.text(f"alpha/{r}") for r in ("n.py", "n1.py", "archived/n.py", "n2.py")], [BODY, "", "OLD = 1\n", None])

    def test_a_file_is_replaced_by_deleting_it_first(self):
        self.put("alpha/n.py", BODY)
        self.put("alpha/n1.py", "OLD = 1\n")
        answer = self.sync(directive("DELETE_FILE", FILE=N1) + "\n\n" + directive("MOVE_FILE", FROM=N, TO=N1))
        self.assertEqual((answer["status"], self.text("alpha/n.py"), self.text("alpha/n1.py")), ("committed", None, BODY), answer)

    def test_a_move_waits_for_the_delete_above_it_to_be_confirmed(self):
        self.put("alpha/n.py", BODY)
        self.put("alpha/n1.py", "OLD = 1\n")
        for move in (directive("MOVE_FILE", FROM=N, TO=N1), directive("RELOCATE", FROM=N, SYMBOL="LEVEL", TO=N1)):
            with self.subTest(move=move):
                if "RELOCATE" in move:
                    self.put("alpha/n1.py", "LEVEL = 0\n")
                text = "\n\n".join([directive("DELETE_FILE", FILE=N1), move, file_patch(N1, "LEVEL = 1", "LEVEL = 2"),
                                    directive("RELOCATE", FROM=N1, SYMBOL="LEVEL", TO=N2)])
                patches = self.sync(text, dry_run=True)["patches"]
                self.assertEqual([(p["status"], p["new_text_helps"]) for p in patches], [("needs_confirmation", False)] * 4, patches)
                self.assertIn("delete above", patches[1]["error_message"])
                live = self.sync(text)  # a person's own commit confirms it
                self.assertEqual((live["status"], self.text("alpha/n2.py")), ("committed", "LEVEL = 2\n"), live)
                self.path("alpha/n2.py").unlink()
                self.put("alpha/n.py", BODY)
        self.put("alpha/n1.py", "OLD = 1\n")
        self.put("alpha/m.py", BODY)
        other = self.sync("\n\n".join([directive("DELETE_FILE", FILE=N), directive("MOVE_FILE", FROM="vfs://alpha/m.py", TO=N1)]), dry_run=True)
        self.assertEqual(other["patches"][1]["flags"], ["already_there"], "the delete of another file changes nothing")

    def test_a_file_that_is_not_text_is_never_written_over(self):
        """The bridge can't read it, so it looked like a free path, and the ledger had no copy for an undo."""
        self.put("alpha/n.py", BODY)
        for text in (directive("MOVE_FILE", FROM=N, TO=N1), directive("RELOCATE", FROM=N, SYMBOL="LEVEL", TO=N1), file_patch(N1, "", "X = 1")):
            with self.subTest(text=text):
                self.path("alpha/n1.py").write_bytes(b"caf\xe9")
                [p] = self.sync(text)["patches"]
                self.assertEqual((p["status"], self.path("alpha/n1.py").read_bytes()), ("failed", b"caf\xe9"), p)
                self.assertIn("isn't text", p["error_message"])


class TestADeleteAsksWhenTextWouldBeLost(BridgeCase):
    def test_a_file_the_patch_wrote_itself_goes_without_a_question(self):
        made, delete = file_patch(N, "", "X = 1"), directive("DELETE_FILE", FILE=N)
        [_, deleted] = self.sync(made + "\n\n" + delete, dry_run=True)["patches"]
        self.assertEqual(deleted["status"], "resolved", deleted)

    def test_a_new_file_that_text_was_moved_into_is_asked_about(self):
        self.put("alpha/n1.py", BODY)
        self.put("alpha/a.py", "def go():\n    return 1\n")
        for moved in (directive("MOVE_FILE", FROM=N1, TO=N), directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="go", TO=N)):
            with self.subTest(moved=moved):
                deleted = self.sync(moved + "\n\n" + directive("DELETE_FILE", FILE=N), dry_run=True)["patches"][-1]
                self.assertEqual(deleted["gate"]["code"], "DESTRUCTIVE_DELETE", deleted)
