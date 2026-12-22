"""Gate-fix round 4: the last patch's leftovers (the g2 and g3 checks).

- A transaction whose writes akasa didn't confirm in time has its own status, `not_confirmed`, in place of `failed`
  (the owner's call 12-22 04:42 ET), and the agent's step reports it as not confirmed, not as a failed verification.
- A protected change that was never sent (the plain writes failed or weren't confirmed) doesn't say it waits for the
  person's confirmation.
- A person's index routes and a committed bridge sync don't fail when the queue is slow: each waited for its own
  writes, so no whole-queue barrier follows.
"""
import json
import time
import unittest
from unittest.mock import patch

import akasa.extension as akasa_extension
import akasa.vfs as akasa_vfs
import insetu.core.bridge.bridge_commit as bridge_commit
import insetu.core.cartographer.cartographer as cartographer
import insetu.core.cartographer.cartographer_enrich as cartographer_enrich
import insetu.core.protected_changes as protected_changes
import insetu.core.session_writes as session_writes
from types import SimpleNamespace

from insetu.core.bridge.bridge_check import PROTECTED_CONFIRMATION_FLAG, record_authorship
from insetu.core.bridge.bridge_sandwich import heal_keeps_sandwich, hold_machine_heals, middle_likeness
import insetu.core.bridge.engine_bridge as engine_bridge_mod
from insetu.core.bridge.engine_bridge import _background_bridge_sync, bridge_bp
from insetu.core.cartographer.cartographer import cartographer_bp
from akasa.db import get_connection
from akasa.hooks import hooks as akasa_hooks
from insetu.core.sdk import execution_frame, get_registered_capabilities
from insetu.core.topology.engine_topology import resolve_topology_buffer
from tests.unit.bridge_harness import BridgeCase, file_patch


def _late(*_a, **_k):
    raise TimeoutError("barrier timeout")


class TestNotConfirmed(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "a = 1\n")
        self.put("alpha/pyproject.toml", "[project]\nname = 'a'\n")

    def text_both(self):
        return file_patch("vfs://alpha/a.py", "a = 1", "a = 2") + "\n" + file_patch("vfs://alpha/pyproject.toml", "name = 'a'", "name = 'b'")

    def test_the_transaction_status_is_not_confirmed(self):
        with patch.object(bridge_commit, "sync_vfs_barrier", _late):
            answer = self.sync(file_patch("vfs://alpha/a.py", "a = 1", "a = 3"))
        self.assertEqual(answer["status"], "not_confirmed", answer)
        self.assertFalse(answer["can_commit"])

    def test_an_unsent_protected_change_does_not_say_it_waits_after_a_timeout(self):
        with patch.object(bridge_commit, "sync_vfs_barrier", _late):
            answer = self.sync(self.text_both())
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertNotIn(PROTECTED_CONFIRMATION_FLAG, by_file["vfs://alpha/pyproject.toml"].get("flags") or [], by_file)
        self.assertEqual(protected_changes.count_pending(), 0)

    def test_an_unsent_protected_change_does_not_say_it_waits_after_a_plain_failure(self):
        real = akasa_vfs._execute_single_vfs_op

        def boom(workspace_id, op_type, filepath, *rest, **kw):
            if str(filepath).endswith("a.py"):
                raise OSError("disk full")
            return real(workspace_id, op_type, filepath, *rest, **kw)

        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom):
            answer = self.sync(self.text_both())
        self.assertEqual(answer["status"], "failed", answer)
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertNotIn(PROTECTED_CONFIRMATION_FLAG, by_file["vfs://alpha/pyproject.toml"].get("flags") or [], by_file)

    def test_a_sent_protected_change_still_says_it_waits(self):
        answer = self.sync(self.text_both())
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertIn(PROTECTED_CONFIRMATION_FLAG, by_file["vfs://alpha/pyproject.toml"].get("flags") or [], by_file)
        self.assertEqual(protected_changes.count_pending(), 1)


class TestAuthorshipIsRecordedPerBlock(BridgeCase):
    """Authorship §1 (round 4): who wrote each block's content, and whether a person okayed it, is on the transaction
    and on its ledger entry, so an audit can tell the person's content from a machine's."""

    def chunks(self):
        return [chunk for row in self.ledger() for chunk in json.loads(row["chunks_json"])]

    def test_a_persons_patch_is_theirs(self):
        self.put("alpha/a.py", "a = 1\n")
        answer = self.sync(file_patch("vfs://alpha/a.py", "a = 1", "a = 2"))
        self.assertEqual(answer.get("author"), "person")
        self.assertEqual([(p["author"], p["okayed"]) for p in answer["patches"]], [("person", True)])
        self.assertEqual([(c["author"], c["okayed"]) for c in self.chunks()], [("person", True)])

    def test_an_agents_patch_is_the_machines_and_nobody_okayed_it(self):
        self.put("alpha/a.py", "a = 1\n")
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        session_writes.register_session_readonly("default", "s1", [])
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"):
            answer = self.sync(file_patch("vfs://alpha/a.py", "a = 1", "a = 2"), origin="agent")
        self.assertTrue(answer["can_commit"], answer)
        self.assertEqual([(c["author"], c["okayed"]) for c in self.chunks()], [("machine", False)])


class TestRecordAuthorship(unittest.TestCase):
    def test_a_pick_okays_the_file_not_the_healers_content(self):
        """The r4 checks: a machine-healed block on a candidate the person picked was labelled okayed."""
        tx = SimpleNamespace(author="person", healed_by_machine={"cell_2"})
        picked_person = {"cell_id": "cell_1", "resolution_type": "confirmed_candidate"}
        picked_healed = {"cell_id": "cell_2", "resolution_type": "confirmed_candidate"}
        for patch_tel in (picked_person, picked_healed):
            record_authorship(tx, patch_tel)
        self.assertEqual((picked_person["author"], picked_person["okayed"]), ("person", True))
        self.assertEqual((picked_healed["author"], picked_healed["okayed"]), ("machine", False))


class TestTheSandwichTest(unittest.TestCase):
    ORIGINAL = {"type": "exact", "search": "def f():\n    x = 100\n    return x", "replace": "def f():\n    return 2"}

    def keeps(self, *healed, filepath="vfs://alpha/a.py"):
        return heal_keeps_sandwich(self.ORIGINAL, list(healed), filepath)

    def block(self, search, replace=None):
        return {"type": "exact", "search": search, "replace": self.ORIGINAL["replace"] if replace is None else replace}

    def test_only_the_lines_between_the_edges_differ_a_little(self):
        """The owner's call 12-22: the middle keeps its line count and stays at least 85% alike."""
        self.assertTrue(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    x = 10\n    return x"))))
        self.assertTrue(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    x = 100\n    return x"))))

    def test_a_middle_that_grew_shrank_or_was_rewritten_is_the_healers(self):
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    return x"))), "one line fewer")
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    x = 100\n    y = 2\n    return x"))), "one more")
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    os.remove(p)\n    return x"))), "rewritten")
        long = {"type": "exact", "search": "def f():\n    x = compute(alpha, beta, gamma, delta)\n    return x", "replace": "y"}
        split = {"type": "exact", "search": "def f():\n    x = compute(alpha, beta,\n        gamma, delta)\n    return x", "replace": "y"}
        self.assertFalse(heal_keeps_sandwich(long, [("vfs://alpha/a.py", split)], "vfs://alpha/a.py"), "alike, but one more line")

    def test_a_long_middle_is_scored_truly_and_fast(self):
        """The fifth check: a whole-text score was either seconds per heal (exact) or held long middles the rule keeps
        (difflib's junk heuristic: 0.69 here). Line by line it is exact enough and fast."""
        body = [f"    value_{i} = compute_something(alpha_{i}, beta_{i}, gamma={i})" for i in range(400)]
        moved = [line.replace("    ", "\t", 1) if i % 3 == 0 else line for i, line in enumerate(body)]
        original = {"type": "exact", "search": "\n".join(["def f():", *body, "    return 1"]), "replace": "y"}
        healed = {"type": "exact", "search": "\n".join(["def f():", *moved, "    return 1"]), "replace": "y"}
        started = time.monotonic()
        self.assertTrue(heal_keeps_sandwich(original, [("vfs://alpha/a.py", healed)], "vfs://alpha/a.py"))
        self.assertLess(time.monotonic() - started, 1.0)
        rewritten = {"type": "exact", "search": "\n".join(["def f():", *(b[:12] + "x" * (len(b) - 12) for b in body), "    return 1"]), "replace": "y"}
        self.assertFalse(heal_keeps_sandwich(original, [("vfs://alpha/a.py", rewritten)], "vfs://alpha/a.py"))

    def test_the_owners_score_does_its_job(self):
        """The owner's design (12-22): trim each middle line, count what's alike from the front and back, then score what's
        left. Re-indented or lightly reworded middles pass; a very different one, however deeply indented, is held; a
        middle of blank lines is alike."""
        code = [f"        total_{i} = ledger.sum(account_{i}, period, currency, include_pending=False)" for i in range(6)]
        def keeps(old, new):
            return heal_keeps_sandwich({"type": "exact", "search": "\n".join(["def f():", *old, "    return 1"]), "replace": "y"},
                                       [("vfs://alpha/a.py", {"type": "exact", "search": "\n".join(["def f():", *new, "    return 1"]),
                                                              "replace": "y"})], "vfs://alpha/a.py")
        self.assertGreater(len("".join(code)), 200)
        self.assertTrue(keeps(code, ["\t" + line.strip() for line in code]), "re-indented")
        self.assertTrue(keeps(code, code[:3] + [code[3].replace("period", "the_period")] + code[4:]), "lightly reworded")
        unrelated = [" " * 24 + f"os.system(commands[{i}]); shutil.rmtree(paths[{i}])" for i in range(6)]
        self.assertFalse(keeps(code, unrelated), "very different, deeply indented")
        self.assertTrue(keeps(["", "   "], ["\t", ""]), "blank lines")

    def test_a_mid_size_middle_changed_lightly_on_every_line_passes(self):
        """The seventh review (Opus): past the exact score's cut, only identical lines counted, so a light change on every
        line of a 10 to 25 line middle was held. Lines are now paired and each pair scored."""
        lines = [f"        total_{i} = ledger.sum(account_{i}, period, currency)" for i in range(20)]
        self.assertGreater(len("".join(lines)) ** 2, 100_000)
        self.assertGreaterEqual(middle_likeness(lines, [line.replace(" = ", "=") for line in lines]), 0.85)
        self.assertLess(middle_likeness(lines, [f"        os.system(commands[{i}])" for i in range(20)]), 0.85)

    def test_odd_repetitive_middles_stay_fast(self):
        """The sixth check (Fable): repetitive text just under the exact score's cut took ~15 s."""
        for old, new in ((["x" + "ab" * 499 + "y"], ["z" + "a" * 998 + "w"]), (["a"] * 1000, ["a", "b"] * 500),
                         (["x" + "ab" * 149 + "y"], ["z" + "a" * 298 + "w"]), (["a"] * 316, ["a", "b"] * 158),
                         (["x" + "ab" * 150 + "y"] * 400, ["z" + "a" * 300 + "w"] * 400),
                         (["q", "a" * 547, "q"], ["r", "ab" * 273 + "a", "r"])):  # one pair that could take the whole budget
            started = time.monotonic()
            middle_likeness(old, new)
            self.assertLess(time.monotonic() - started, 2.0)

    def test_the_floor_is_85_percent_of_the_middle(self):
        """The fifth check (Opus): pin the floor from below and that the middle alone is scored."""
        edges = "def compute_the_totals_for_every_account_in_the_ledger():\n{}\n    return totals_for_every_account_in_the_ledger"
        original = {"type": "exact", "search": edges.format("    a = alpha_value_one"), "replace": "y"}
        under = {"type": "exact", "search": edges.format("    a = beta_value_one"), "replace": "y"}  # 0.844 alike
        over = {"type": "exact", "search": edges.format("    a = alpha_value_on"), "replace": "y"}   # 0.97 alike
        self.assertFalse(heal_keeps_sandwich(original, [("vfs://alpha/a.py", under)], "vfs://alpha/a.py"))
        self.assertTrue(heal_keeps_sandwich(original, [("vfs://alpha/a.py", over)], "vfs://alpha/a.py"))

    def test_anything_else_is_the_healers(self):
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("    x = 1\n    return x"))), "a changed edge")
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    x = 1\n    return x", "y"))), "new replacement")
        self.assertFalse(self.keeps(("vfs://alpha/b.py", self.block("def f():\n    x = 1\n    return x"))), "another file")
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("def f():\n    return x")),
                                    ("vfs://alpha/a.py", self.block("def g():\n    return x"))), "an extra block")
        self.assertFalse(self.keeps(("vfs://alpha/a.py", self.block("def f():"))), "no lines between edges to fix")


class TestACommittedSyncUnderASlowQueue(BridgeCase):
    def test_the_sync_job_reports_its_commit_without_a_whole_queue_wait(self):
        """The commit waited for its own writes (their tickets). A second, whole-queue wait that times out made the job
        fall into its error path, which ran the live transaction again and reported a commit as failed."""
        self.put("alpha/a.py", "a = 1\n")
        with patch.object(akasa_extension.ExtensionContext, "sync_vfs_barrier", _late), execution_frame(origin="ui"):
            answer = _background_bridge_sync(bridge_bp.get_context("default"), text=file_patch("vfs://alpha/a.py", "a = 1", "a = 2"))
        self.assertEqual(answer["artifact"]["status"], "committed", answer)
        self.assertNotIn("worker_error", answer["artifact"])
        self.assertEqual(len({row["transaction_id"] for row in self.ledger()}), 1)
        self.assertEqual(self.text("alpha/a.py"), "a = 2\n")


class TestTheSyncJobsErrorPath(BridgeCase):
    def test_a_job_that_fails_reports_without_writing(self):
        """The job's error path evaluates the patch again to describe it. It must not write: a live re-run could commit
        what the failed run didn't, and report a crash over a commit (round 4)."""
        self.put("alpha/a.py", "a = 1\n")
        real = engine_bridge_mod.process_sync_transaction
        calls = []

        def fails_once(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("boom")
            return real(*a, **k)

        with patch.object(engine_bridge_mod, "process_sync_transaction", fails_once), execution_frame(origin="ui"):
            answer = _background_bridge_sync(bridge_bp.get_context("default"), text=file_patch("vfs://alpha/a.py", "a = 1", "a = 2"))
        self.assertIn("boom", answer["artifact"].get("worker_error", ""), answer)
        self.assertEqual(self.text("alpha/a.py"), "a = 1\n", "the error path wrote the patch")
        self.assertEqual(self.ledger(), [])
        # An error, not a step-down: it doesn't read as a dry run or as held for review (the step-down rule, 12-22).
        self.assertEqual((answer["artifact"]["status"], answer["artifact"]["can_commit"]), ("failed", False), answer)
        self.assertIn("boom", answer["artifact"]["message"])
        self.assertIn("may have written part of the patch", answer["artifact"]["message"])  # it can't know it didn't


class TestAHeldLiveCall(unittest.TestCase):
    """The step-down rule (the owner, 12-22): a person's live call whose repair went beyond a match fix steps down to a
    dry run, whole, and says so with its own status, the reason and the blocks waiting on them."""

    def test_the_held_call_has_its_own_status(self):
        data = {"status": "dry_run_evaluated", "can_commit": True, "mode": "dry_run"}
        hold_machine_heals(data, {"c2", "c1"}, persons_live_call=True)
        self.assertEqual((data["status"], data["held_for_review"]), ("held_for_review", ["c1", "c2"]))
        self.assertIn("nothing was written", data["message"])

    def test_a_call_that_also_could_not_commit_says_both(self):
        """The recheck (12-22): the rule says a stepped-down call always says so; what else stops it follows."""
        data = {"status": "action_required", "can_commit": False, "mode": "dry_run", "message": "Confirm the file."}
        hold_machine_heals(data, {"c1"}, persons_live_call=True)
        self.assertEqual((data["status"], data["can_commit"], data["held_for_review"]), ("held_for_review", False, ["c1"]))
        self.assertIn("nothing was written", data["message"])
        self.assertTrue(data["message"].endswith("Also: Confirm the file."))

    def test_no_hold_without_a_persons_live_call_or_a_machines_block(self):
        for cells, live in (({"c1"}, False), (set(), True)):
            data = {"status": "dry_run_evaluated", "can_commit": True}
            hold_machine_heals(data, cells, persons_live_call=live)
            self.assertEqual(data, {"status": "dry_run_evaluated", "can_commit": True})


class TestTopologyNamesAPersonsBuckets(BridgeCase):
    def test_only_a_persons_write_puts_its_bucket_in_person_buckets(self):
        """Hooks narrow a bucket rule to person_buckets (the r4 check's mixed drain), so the topology must name exactly
        the buckets of a person's writes."""
        seen = []

        @akasa_hooks.on("topology_resolved")
        def _r4_person_buckets(workspace_id=None, person_buckets=None, dirty_buckets=None, **_kw):
            seen.append((sorted(person_buckets or []), sorted(dirty_buckets or [])))

        conn = get_connection("topology", "default")
        for writer, name in (("human", "p.py"), ("machine", "s.py")):
            self.put(f"alpha/{name}", "x = 1\n")
            conn.execute("INSERT INTO topology_event_buffer (filepath, mutation_type, timestamp, origin_class) VALUES (?, ?, ?, ?)",
                         (f"vfs://alpha/{name}", "save", 1.0, writer))
            conn.commit()
            resolve_topology_buffer("default")
        drains = [entry for entry in seen if entry[1]]
        self.assertEqual([bool(person) for person, _dirty in drains], [True, False], seen)


class TestTheIndexRoutesUnderASlowQueue(BridgeCase):
    def _route(self, name):
        [route] = [cap for cap_name, cap in get_registered_capabilities().items() if cap_name == name]
        return route["handler"]

    def test_claim_and_verify_answer_without_a_whole_queue_barrier(self):
        """The map waits for its own index write (upkeep_write's ticket); when that timed out it is recorded stale, and
        the route reports it instead of failing on a second, whole-queue wait."""
        pending = ["vfs://alpha/CODE_INDEX.md"]
        with patch.object(cartographer, "map_repositories", return_value=pending), \
                patch.object(akasa_extension.ExtensionContext, "sync_vfs_barrier", _late), \
                execution_frame(origin="ui", workspace_id="default"):
            claimed = self._route("cartographer.claim_index")(cartographer_bp.get_context("default", payload={"repo": "alpha"}))
            verified = self._route("cartographer.verify_symbols")(cartographer_bp.get_context("default", payload={"repo": "alpha"}))
        for answer in (claimed, verified):
            body = answer[0] if isinstance(answer, tuple) else answer
            self.assertEqual(body.get("status"), "success", body)
            self.assertEqual(body.get("index_pending"), pending, body)

    def test_enrich_reads_the_index_without_a_whole_queue_barrier(self):
        maps = []
        with patch.object(akasa_extension.ExtensionContext, "sync_vfs_barrier", _late), \
                execution_frame(origin="ui", workspace_id="default"):
            answer = cartographer_enrich.execute_cartographer_enrich(
                cartographer_bp.get_context("default"), [{"repo_dir": "alpha"}], lambda *_a, **_k: {},
                lambda *a, **k: maps.append((a, k)) or ["vfs://alpha/CODE_INDEX.md"], {})
        self.assertEqual(len(maps), 1, "the map ran once, and waited for its own write")
        self.assertIn("Described 0", answer["message"])


if __name__ == "__main__":
    unittest.main()
