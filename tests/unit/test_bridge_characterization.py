"""What the bridge does today, pinned before its cut into stages (the bridge cut, phase 1).

Each test runs whole transactions through execute_bridge_sync on a real kernel (tests/unit/bridge_harness.py), so it
holds whichever module does the work. Where today's behaviour is a known bug, the test says so and which phase of the
cut changes it.
"""
import json
import unittest
import zlib

from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit.bridge_harness import MARK, BridgeCase, bridge_cache, directive, file_patch


def _header(uri):
    return f"{MARK} FILE: {uri}\n"


def _ledger_rows(case, uri):
    return [(r["is_snapshot"], zlib.decompress(r["compressed_state"]).decode() if r["compressed_state"] else None)
            for r in case.ledger(uri)]


def _cache_entry(name):
    """The only entry of a bridge cache, as (key, value)."""
    cache = bridge_cache(name)
    [key] = list(cache._store.keys())
    return cache, key, cache.get(key)


class TestDirectivesThroughTheTransaction(BridgeCase):
    def test_archive_moves_the_file_into_an_archived_folder_beside_it(self):
        self.put("alpha/pkg/old.py", "x = 1\n")
        answer = self.sync(_header("vfs://alpha/pkg/old.py") + directive("ARCHIVE_FILE", FILE="vfs://alpha/pkg/old.py"))
        self.assertEqual(answer["status"], "committed", answer)
        [patch] = answer["patches"]
        self.assertEqual((patch["resolution_type"], patch["target_uri"]), ("archive_file", "vfs://alpha/pkg/archived/old.py"))
        self.assertIsNone(self.text("alpha/pkg/old.py"))
        self.assertEqual(self.text("alpha/pkg/archived/old.py"), "x = 1\n")
        self.assertEqual([(r["filepath"], r["is_snapshot"]) for r in self.ledger()],
                         [("vfs://alpha/pkg/old.py", 1), ("vfs://alpha/pkg/archived/old.py", 1)])

    def test_delete_from_a_persons_live_patch_removes_the_file_and_snapshots_it(self):
        self.put("alpha/d.py", "x = 1\n")
        answer = self.sync(_header("vfs://alpha/d.py") + directive("DELETE_FILE", FILE="vfs://alpha/d.py"))
        self.assertEqual(answer["status"], "committed", answer)
        self.assertIsNone(self.text("alpha/d.py"))
        self.assertEqual(_ledger_rows(self, "vfs://alpha/d.py"), [(1, "x = 1\n")])

    def test_an_unattended_delete_waits_for_the_destructive_delete_gate(self):
        self.put("alpha/d.py", "x = 1\n")
        text = _header("vfs://alpha/d.py") + directive("DELETE_FILE", FILE="vfs://alpha/d.py")
        answer = self.sync(text, unattended=True)
        [patch] = answer["patches"]
        self.assertEqual((answer["status"], patch["status"], patch["gate"]["code"]),
                         ("action_required", "needs_confirmation", "DESTRUCTIVE_DELETE"))
        self.assertEqual(self.text("alpha/d.py"), "x = 1\n")
        answer = self.sync(text, unattended=True, resolutions={"cell_0": {"approved_gate": "DESTRUCTIVE_DELETE"}})
        self.assertEqual(answer["status"], "committed", answer)
        self.assertIsNone(self.text("alpha/d.py"))

    def test_json_patch_and_textedit_commit_with_their_own_ledger_chunk_types(self):
        self.put("alpha/s.json", '{"a": 1, "b": {"c": 2}}\n')
        self.put("alpha/t.txt", "hello old world\n")
        text = (_header("vfs://alpha/s.json") + f'{MARK} JSON_PATCH\n{{"b": {{"c": 3}}}}\n>>>>>>> REPLACE\n'
                + _header("vfs://alpha/t.txt") + f"{MARK} TEXTEDIT\nhello {{{{-old}}}}{{{{+new}}}} world\n>>>>>>> REPLACE")
        answer = self.sync(text)
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual([p["resolution_type"] for p in answer["patches"]], ["json_patch", "direct_match"])
        self.assertEqual(json.loads(self.text("alpha/s.json")), {"a": 1, "b": {"c": 3}})
        self.assertEqual(self.text("alpha/t.txt"), "hello new world\n")
        self.assertEqual([(r["filepath"], json.loads(r["chunks_json"])[0]["type"]) for r in self.ledger()],
                         [("vfs://alpha/s.json", "json_patch"), ("vfs://alpha/t.txt", "textedit")])


class TestWhichFileAHeaderMeans(BridgeCase):
    SEARCH = "def unique_function_name_here():\n    return 'original value'"
    REPLACE = "def unique_function_name_here():\n    return 'new'"

    def setUp(self):
        super().setUp()
        self.put("alpha/pkg/real.py", self.SEARCH + "\n")
        force_topology_scan(workspace_id="default")

    def test_a_missing_header_offers_deep_search_and_deep_search_finds_candidates_for_a_person(self):
        text = file_patch("vfs://alpha/nowhere.py", self.SEARCH, self.REPLACE)
        [patch] = self.sync(text, dry_run=True)["patches"]
        self.assertEqual((patch["status"], patch["available_actions"]), ("offer_deep_search", ["offer_deep_search", "deselect_patch"]))
        answer = self.sync(text, dry_run=True, allow_deep_search=True)
        [patch] = answer["patches"]
        self.assertEqual((patch["status"], patch["resolution_type"]), ("needs_confirmation", "deep_search"))
        self.assertEqual([c["filepath"] for c in patch["candidates"]], ["vfs://alpha/pkg/real.py"])
        self.assertFalse(answer["can_commit"])

    def test_a_persons_confirmed_candidate_is_written_and_a_machines_is_refused(self):
        text = file_patch("vfs://alpha/other.py", self.SEARCH, self.REPLACE)
        pick = {"vfs://alpha/other.py": "vfs://alpha/pkg/real.py"}
        refused = self.sync(text, origin="agent", confirmed_candidates=pick)
        self.assertEqual(refused["status"], "failed")
        self.assertIn("only a person may confirm", refused["message"])
        self.assertEqual(self.text("alpha/pkg/real.py"), self.SEARCH + "\n")
        answer = self.sync(text, confirmed_candidates=pick)
        self.assertEqual(answer["status"], "committed", answer)
        [patch] = answer["patches"]
        self.assertEqual((patch["resolution_type"], patch["resolved_file"]), ("confirmed_candidate", "vfs://alpha/pkg/real.py"))
        self.assertEqual(self.text("alpha/pkg/real.py"), self.REPLACE + "\n")


class TestTheLedger(BridgeCase):
    def test_every_fifth_plain_patch_is_a_keyframe(self):
        """The first entry is a snapshot (no earlier record); then, once the last four entries hold none, the next is one."""
        self.put("alpha/k.py", "v = 0\n")
        for i in range(6):
            answer = self.sync(file_patch("vfs://alpha/k.py", f"v = {i}", f"v = {i + 1}"))
            self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual([r["is_snapshot"] for r in self.ledger("vfs://alpha/k.py")], [1, 0, 0, 0, 0, 1])

    def test_a_persons_edit_between_patches_makes_the_next_entry_a_snapshot_of_their_edit(self):
        self.put("alpha/h.py", "v = 0\n")
        self.sync(file_patch("vfs://alpha/h.py", "v = 0", "v = 1"))
        self.sync(file_patch("vfs://alpha/h.py", "v = 1", "v = 2"))
        self.put("alpha/h.py", "v = 2\nw = 9\n")
        answer = self.sync(file_patch("vfs://alpha/h.py", "v = 2", "v = 3"))
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual(_ledger_rows(self, "vfs://alpha/h.py"), [(1, "v = 0\n"), (0, None), (1, "v = 2\nw = 9\n")])


class TestTheCaches(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/c.py", "v = 0\n")
        self.text_ = file_patch("vfs://alpha/c.py", "v = 0", "v = 1")

    def test_a_dry_run_fills_one_entry_in_each_tier(self):
        self.sync(self.text_, dry_run=True)
        self.assertEqual((len(bridge_cache("bridge_file_eval")), len(bridge_cache("bridge_patch_eval"))), (1, 1))

    def test_a_live_run_after_a_dry_run_commits_the_tier_one_result(self):
        self.sync(self.text_, dry_run=True)
        cache, key, bundle = _cache_entry("bridge_file_eval")
        bundle["final_buffer"] = "v = 'tier one'\n"
        cache.put(key, bundle)
        self.assertEqual(self.sync(self.text_)["status"], "committed")
        self.assertEqual(self.text("alpha/c.py"), "v = 'tier one'\n")

    def test_tier_one_is_skipped_once_the_file_changed_on_disk(self):
        self.sync(self.text_, dry_run=True)
        cache, key, bundle = _cache_entry("bridge_file_eval")
        bundle["final_buffer"] = "v = 'stale'\n"
        cache.put(key, bundle)
        self.put("alpha/c.py", "v = 0\n\n")
        self.assertEqual(self.sync(self.text_)["status"], "committed")
        self.assertEqual(self.text("alpha/c.py"), "v = 1\n\n")

    def test_without_tier_one_the_tier_two_chunk_result_is_used(self):
        self.sync(self.text_, dry_run=True)
        bridge_cache("bridge_file_eval").clear()
        cache, key, chunk = _cache_entry("bridge_patch_eval")
        chunk["new_content"] = "v = 'tier two'\n"
        cache.put(key, chunk)
        self.assertEqual(self.sync(self.text_)["status"], "committed")
        self.assertEqual(self.text("alpha/c.py"), "v = 'tier two'\n")


class TestMovesToAnUnmountedRepository(BridgeCase):
    """#154. 'vfs://core/a.py' names a repository 'core', which isn't mounted. Flipped by the cut's phase 3 (one
    resolve stage on akasa identities): every directive end is resolved to its identity before anything is applied,
    so the move is refused in the dry run and live alike, nothing is recorded and the file stays where it is. (Before
    phase 3 a dry run reported it resolved and live ended in a system fault after the ledger had recorded the move;
    before akasa 0.16 the file itself was lost.)"""

    def _check_bug(self, text, source_rel, source_text):
        dry = self.sync(text, dry_run=True)
        self.assertEqual((dry["status"], dry["patches"][0]["status"], dry["patches"][0]["flags"]),
                         ("failed", "failed", ["unresolvable"]))
        live = self.sync(text)
        self.assertEqual((live["status"], live["patches"][0]["status"]), ("failed", "failed"))
        self.assertIn("does not resolve", live["patches"][0]["error_message"])
        self.assertEqual(self.text(source_rel), source_text)
        self.assertEqual(self.ledger(), [])

    def test_a_move_to_an_unmounted_repository(self):
        self.put("alpha/a.py", "x = 1\n")
        self._check_bug(directive("MOVE_FILE", FROM="vfs://alpha/a.py", TO="vfs://core/a.py"), "alpha/a.py", "x = 1\n")

    def test_a_relocate_to_an_unmounted_repository(self):
        source = "def f():\n    return 1\n\n\ndef g():\n    return 2\n"
        self.put("alpha/a.py", source)
        self._check_bug(directive("RELOCATE", SYMBOL="g", FROM="vfs://alpha/a.py", TO="vfs://core/b.py"), "alpha/a.py", source)


if __name__ == "__main__":
    unittest.main()
