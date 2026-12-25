"""What a patch says must be what happened: every patch is judged by the files it changed (never the one it is reported
on), a protected change the handler refuses is a failure and never waits for anyone, and a cached result is the same
result. Found by the plan trial of 2026-12-23 and 12-24."""
import inspect
import json
import os
import threading
from unittest.mock import MagicMock, patch

from akasa import vfs as akasa_vfs
import insetu.core.protected_changes as protected_changes
from insetu.core.agent import plan_ledger
from insetu.core.bridge import bridge_check, bridge_commit
from insetu.core.bridge.bridge_ast import apply_ast_relocate_in_memory
from insetu.core.bridge.bridge_check import PROTECTED_CONFIRMATION_FLAG as WAITS
from insetu.core.bridge.bridge_transaction import BridgeTransaction
from insetu.core.bridge.engine_bridge import _background_bridge_sync, bridge_bp
from insetu.core.bridge.parser import scope_matcher
from insetu.core.sdk import execution_frame
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit.bridge_harness import END, MARK, BridgeCase, directive, file_patch

PLAIN, KEPT, KEPT2, CLI = ("vfs://alpha/b.py", "vfs://alpha/conftest.py", "vfs://alpha/tests/conftest.py",
                           "vfs://alpha/insetu/cli.py")
RENAME = directive("RENAME", SCOPE="vfs://alpha/", TARGET="old_fn", REPLACE_WITH="new_fn")


def full(room=0):
    """The store of waiting protected changes takes `room` more: the handler refuses the rest."""
    return patch.object(protected_changes, "MAX_PENDING", room)


def disk_full(name):
    real = akasa_vfs._execute_single_vfs_op

    def boom(ws, op, fp, *rest, **kw):
        if str(fp).endswith(name):
            raise OSError("disk full")
        return real(ws, op, fp, *rest, **kw)
    return patch.object(akasa_vfs, "_execute_single_vfs_op", boom)


def waiting(answer):
    return [c["filepath"] for c in answer.get("pending_protected_changes") or []]


def cell(uri, cid, search, replace):
    return "\n".join([f"{MARK} FILE: {uri}", f"{MARK} ID: {cid}", f"{MARK} SEARCH", search, "=" * 7, replace, f"{END} REPLACE"])


class TestARefusedProtectedChange(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/b.py", "x = old_fn()\n")
        self.put("alpha/conftest.py", "def old_fn():\n    return 1\n")

    def refused(self, answer, statuses=("failed",)):
        self.assertEqual((answer["status"], answer["can_commit"]), ("failed", False), answer.get("message"))
        self.assertEqual(tuple(p["status"] for p in answer["patches"]), statuses)
        self.assertEqual(answer["summary"]["failed"], statuses.count("failed"), answer["summary"])

    def test_1_it_fails_the_transaction_and_is_counted(self):
        with full():
            self.refused(self.sync(file_patch(KEPT, "return 1", "return 2")))

    def test_1_a_delete_of_a_recovery_file_fails_the_transaction(self):
        """The same with nothing patched: this is refused on every machine today."""
        self.put("alpha/insetu/cli.py", "z = 1\n")
        self.refused(self.sync(directive("DELETE_FILE", FILE=CLI)))

    def step_after(self, answer):
        """The agent's commit step, once the bridge has given it this answer."""
        states, envelope, ctx = {}, MagicMock(), MagicMock()
        envelope.get_node.return_value, envelope.active_plan, envelope.readonly_files = {}, None, []
        ctx.call.return_value = answer
        known = dict(ctx=ctx, node={"id": "commit", "args": {"text": file_patch(KEPT, "return 1", "return 2")}}, envelope=envelope,
                     context_lock=threading.RLock(), set_node_state_fn=lambda nid, st: states.__setitem__(nid, st),
                     turn_transaction_ids=[], committed_files=[], final_response_text="", user_prompt="", has_raw_patches=False,
                     routine={}, routine_id="r", history_messages=[], last_transaction_id=None, is_ai_assisted=False, strict_test_val=False, run_tests_val=False, cur_step=1,
                     total_nodes=1, primary_repo_name="alpha", active_profile_id=None, is_cancelled_fn=None)
        params = inspect.signature(plan_ledger.execute_bridge_sync_and_test_gate).parameters
        with patch.object(plan_ledger, "register_session_readonly_for"), \
                patch.object(plan_ledger, "_interpolate_all_syntax", side_effect=lambda text, _scope: text):
            plan_ledger.execute_bridge_sync_and_test_gate(**{k: v for k, v in known.items() if k in params})
        return states["commit"]

    def test_1_the_agents_step_is_not_completed(self):
        with full():
            step = self.step_after(self.sync(file_patch(KEPT, "return 1", "return 2")))
        self.assertEqual(step["status"], "failed", step)
        self.assertIn("nothing in this patch is written", step["error"])

    def test_1_guard_the_agents_step_fails_on_an_ordinary_miss_too(self):
        answer = self.sync(file_patch(PLAIN, "no such line", "y"))
        self.assertNotIn("message", answer)
        step = self.step_after(answer)
        self.assertEqual((step["status"], PLAIN in step["error"]), ("failed", True), step)

    def test_2_it_is_not_listed_as_waiting(self):
        with full():
            self.assertEqual(waiting(self.sync(file_patch(KEPT, "return 1", "return 2"))), [])

    def test_3_a_rename_over_it_fails_and_says_why(self):
        with full():
            answer = self.sync(RENAME)
        self.refused(answer)
        self.assertIn("already waiting", answer["patches"][0]["error_message"] or "")

    def test_3_nothing_of_the_patch_is_written(self):
        """Needs the owner's answer: under 'only report it' the plain half still lands."""
        with full():
            self.sync(RENAME)
        self.assertEqual(self.text("alpha/b.py"), "x = old_fn()\n")

    def test_3_a_relocate_never_loses_the_symbol(self):
        self.put("alpha/a.py", "def mv():\n    return 1\n\n\ndef stay():\n    return 2\n")
        with full():
            self.sync(directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="mv", TO=KEPT))
        self.assertIn("def mv", self.text("alpha/a.py") + self.text("alpha/conftest.py"))

    def test_3_a_waiting_relocate_never_leaves_the_symbol_in_neither_file(self):
        """Under choice A it is refused, as MOVE is, whoever protects the file: a prompt is protected from machines only."""
        source = "def mv():\n    return 1\n\n\ndef stay():\n    return 2\n"
        self.put("alpha/a.py", source)
        for origin, target in (("ui", KEPT), ("agent", "ctx://prompts/new.py")):
            with self.subTest(origin=origin):
                [p] = self.sync(directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="mv", TO=target), origin=origin, dry_run=True)["patches"]
                self.assertEqual(p["status"], "failed", p)

    def test_3_a_delete_that_is_always_refused_says_so_before_asking(self):
        self.put("alpha/insetu/cli.py", "z = 1\n")
        [p] = self.sync(directive("DELETE_FILE", FILE=CLI), dry_run=True)["patches"]
        self.assertEqual(p["status"], "failed", p["error_message"])

    def test_3_a_dry_run_says_so_and_nothing_waits(self):
        with full():
            answer = self.sync(RENAME, dry_run=True)
        self.refused(answer)
        self.assertNotIn(WAITS, answer["patches"][0]["flags"])
        self.assertIn("already waiting", answer["message"])

    def test_3_one_refused_change_stops_the_rest_of_the_patch(self):
        self.put("alpha/tests/conftest.py", "a = 1\n")
        with full(1):  # room for one of the two protected changes
            answer = self.sync("\n\n".join([file_patch(PLAIN, "x = old_fn()", "x = 2"), file_patch(KEPT, "return 1", "return 2"),
                                            file_patch(KEPT2, "a = 1", "a = 2")]))
        self.refused(answer, ("resolved", "resolved", "failed"))
        self.assertEqual((self.text("alpha/b.py"), waiting(answer)), ("x = old_fn()\n", []))
        self.assertEqual([WAITS in p["flags"] for p in answer["patches"]], [False] * 3)

    def test_3_a_change_already_waiting_needs_no_new_room(self):
        change = file_patch(KEPT, "return 1", "return 2")
        with full(1):
            self.assertEqual(waiting(self.sync(change)), [KEPT])
            self.assertEqual(waiting(self.sync(change)), [KEPT])

    def test_3_a_relocate_out_of_a_protected_file_is_refused_too(self):
        answer = self.sync(directive("RELOCATE", FROM=KEPT, SYMBOL="old_fn", TO=PLAIN))
        self.refused(answer)
        self.assertIn("two patches", answer["patches"][0]["error_message"])
        self.assertEqual(self.text("alpha/b.py"), "x = old_fn()\n")

    def test_3_a_relocate_already_done_stays_skipped(self):
        self.put("alpha/a.py", "def stay():\n    return 2\n")
        [p] = self.sync(directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="old_fn", TO=KEPT))["patches"]
        self.assertEqual(p["status"], "auto_skipped", p)

    def test_3_an_agent_never_moves_a_file_into_the_prompts(self):
        [p] = self.sync(directive("MOVE_FILE", FROM=PLAIN, TO="ctx://prompts/b.py"), origin="agent", dry_run=True)["patches"]
        self.assertEqual(p["status"], "failed", p)
        self.assertIn("cannot be moved", p["error_message"])

    def test_7_a_block_already_applied_stays_skipped(self):
        with full():
            answer = self.sync(file_patch(KEPT, "return 0", "return 1") + "\n\n" + file_patch(KEPT, "def old_fn", "def new_fn"))
        self.assertEqual([p["status"] for p in answer["patches"]], ["auto_skipped", "failed"])

    def test_8_one_waits_and_one_is_refused(self):
        """Refused is reported, and what does wait still says so."""
        self.put("alpha/tests/conftest.py", "def use():\n    return old_fn()\n")
        real = protected_changes.propose

        def second_refused(ws, filepath, *a, **k):
            return real(ws, filepath, *a, **k) if filepath == KEPT else ({"status": "error", "message": "no room"}, 429)

        with patch.object(protected_changes, "propose", second_refused):  # refused at the door itself, after any earlier check
            answer = self.sync(RENAME)
        self.refused(answer)
        self.assertIn("no room", answer["patches"][0]["error_message"] or "")
        self.assertEqual(waiting(answer), [KEPT])
        self.assertIn(WAITS, answer["patches"][0]["flags"])

    def test_10_a_refused_or_failed_write_is_marked_so_nothing_repairs_it(self):
        """The screens go by this flag: the patch's text isn't at fault."""
        self.put("alpha/insetu/cli.py", "z = 1\n")
        for text, dry_run, broken in ((file_patch(KEPT, "return 1", "return 2"), True, full()),
                                      (directive("DELETE_FILE", FILE=CLI), True, full(9)),
                                      (file_patch(PLAIN, "x = old_fn()", "x = 2"), False, disk_full("b.py"))):
            with self.subTest(text=text), broken:
                [p] = self.sync(text, dry_run=dry_run)["patches"]
                self.assertEqual((p["status"], "not_written" in p["flags"]), ("failed", True), p)

    def test_3_a_protected_file_made_and_deleted_again_is_no_change(self):
        text = file_patch(KEPT2, "", "n = 1") + "\n\n" + directive("DELETE_FILE", FILE=KEPT2)
        answer = self.sync(text)
        self.assertEqual((answer["status"], waiting(answer)), ("committed", []), answer.get("message"))

    def test_3_guard_only_code_and_only_a_dry_run_is_scratch(self):
        change = {"text": file_patch(KEPT, "return 1", "return 2"), "pinned_repos": ["alpha"]}
        for data, scratch, expected in (({"dry_run": True}, True, True), ({"dry_run": False}, True, False),
                                        ({"dry_run": True, "scratch": True}, False, False)):
            with self.subTest(data=data, scratch=scratch):
                tx = BridgeTransaction(None, "default", {**change, **data}, ["alpha"], None, None, scratch=scratch)
                self.assertEqual(tx.scratch, expected)

    def test_3_guard_an_earlier_refusal_keeps_its_own_reason(self):
        def refuse(tx):
            tx.telemetry.update({"can_commit": False, "status": "failed", "message": "read-only in this session"})
        with full(), patch.object(bridge_check, "session_rule", refuse):
            answer = self.sync(file_patch(KEPT, "return 1", "return 2"))
        self.assertEqual(answer["message"], "read-only in this session")


class TestTheFlagGoesByTheFilesAPatchChanged(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/b.py", "x = old_fn()\n")
        self.put("alpha/conftest.py", "def old_fn():\n    return 1\n")

    def test_4_a_rename_over_a_protected_file_says_it_waits(self):
        for dry in (True, False):
            with self.subTest(dry_run=dry):
                self.assertIn(WAITS, self.sync(RENAME, dry_run=dry)["patches"][0]["flags"])

    def test_4_guard_a_rename_over_plain_files_does_not(self):
        self.path("alpha/conftest.py").unlink()
        self.put("alpha/c.py", "y = old_fn()\n")
        self.assertNotIn(WAITS, self.sync(RENAME, dry_run=True)["patches"][0]["flags"])

    def test_2_nothing_waits_when_the_patch_stops_before_the_commit(self):
        answer = self.sync(file_patch(KEPT, "return 1", "return 2") + "\n\n" + file_patch(PLAIN, "no such line", "y"))
        self.assertNotEqual(answer["status"], "committed")
        self.assertEqual([WAITS in (p["flags"] or []) for p in answer["patches"]], [False, False])

    def test_6_edits_that_cancel_out_wait_for_nothing(self):
        text = file_patch(KEPT, "return 1", "return 5") + "\n\n" + file_patch(KEPT, "return 5", "return 1")
        for dry in (True, False):
            with self.subTest(dry_run=dry):
                self.assertEqual([f for p in self.sync(text, dry_run=dry)["patches"] for f in p["flags"] if f == WAITS], [])


class TestACachedResultIsTheSameResult(BridgeCase):
    """Tier 1 keeps a whole file's result. A dry run fills it; the live run of the same patch replays it."""

    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "x = 1\ny = 1\n")
        self.one = cell("vfs://alpha/a.py", "c1", "x = 1", "x = 2")

    def test_5_a_write_that_fails_fails_its_patch(self):
        self.sync(self.one, dry_run=True)
        with disk_full("a.py"):
            [p] = self.sync(self.one)["patches"]
        self.assertEqual(p["status"], "failed")
        self.assertIn("disk full", p["error_message"] or "")

    def test_5_a_write_not_confirmed_is_flagged(self):
        self.sync(self.one, dry_run=True)
        with patch.object(bridge_commit, "sync_vfs_barrier", side_effect=TimeoutError("late")):
            [p] = self.sync(self.one)["patches"]
        self.assertIn("not_confirmed", p["flags"])

    def test_5_the_ledger_keeps_who_wrote_it(self):
        self.sync(self.one, dry_run=True)
        self.sync(self.one)
        [chunk] = json.loads(self.ledger()[0]["chunks_json"])
        self.assertEqual((chunk["author"], chunk["okayed"]), ("person", True))

    def _link(self):
        os.symlink(self.path("alpha/a.py"), self.path("alpha/link.py"))
        return cell("vfs://alpha/link.py", "c2", "y = 1", "y = 2")

    def test_13_a_patch_left_out_is_not_written(self):
        """Two headers, one file (a link): the second's cached result held the first's change."""
        other = self._link()
        self.sync(self.one + "\n\n" + other, dry_run=True)
        self.sync(other)
        self.assertEqual(self.text("alpha/a.py"), "x = 1\ny = 2\n")

    def test_13_a_patch_added_is_not_lost(self):
        other = self._link()
        self.sync(other, dry_run=True)
        self.sync(self.one + "\n\n" + other)
        self.assertEqual(self.text("alpha/a.py"), "x = 2\ny = 2\n")

    def test_13_two_picks_under_one_header_are_both_written(self):
        self.put("alpha/b.py", "z = 1\n")
        text = cell("vfs://alpha/nofile.py", "c1", "x = 1", "x = 2") + "\n" + "\n".join(cell("", "c2", "z = 1", "z = 2").split("\n")[1:])
        picks = {"c1": {"selected_uri": "vfs://alpha/a.py"}, "c2": {"selected_uri": "vfs://alpha/b.py"}}
        self.sync(text, dry_run=True, resolutions=picks)
        self.sync(text, resolutions=picks)
        self.assertEqual((self.text("alpha/a.py"), self.text("alpha/b.py")), ("x = 2\ny = 1\n", "z = 2\n"))

    def test_13_a_pick_that_only_checked_a_file_counts_too(self):
        """The first pick's block is already applied, so only the second file changes; it must still be written."""
        self.put("alpha/b.py", "z = 1\n")
        text = cell("vfs://alpha/nofile.py", "c1", "x = 0", "x = 1") + "\n" + "\n".join(cell("", "c2", "z = 1", "z = 2").split("\n")[1:])
        picks = {"c1": {"selected_uri": "vfs://alpha/a.py"}, "c2": {"selected_uri": "vfs://alpha/b.py"}}
        self.sync(text, dry_run=True, resolutions=picks)
        self.sync(text, resolutions=picks)
        self.assertEqual(self.text("alpha/b.py"), "z = 2\n")

    def test_13_the_ledger_keeps_the_order_of_this_batch(self):
        """Undo replays the ledger's blocks in order: a cached block's place is the one it has now."""
        for rel in ("p", "q", "r"):
            self.put(f"alpha/{rel}.py", "k = 1\n")
        others = [cell(f"vfs://alpha/{rel}.py", f"o_{rel}", "k = 1", "k = 2") for rel in ("p", "q", "r")]
        self.sync("\n\n".join([*others, self.one]), dry_run=True)
        self.sync(self.one + "\n\n" + self._link().replace("y = 1", "x = 2").replace("y = 2", "x = 3"))
        chunks = json.loads(self.ledger("vfs://alpha/a.py")[0]["chunks_json"])
        self.assertEqual([c["replace"] for c in chunks], ["x = 2", "x = 3"])

    def test_13_the_ledger_keeps_this_batchs_comment(self):
        self.sync(file_patch("vfs://alpha/a.py", "x = 1", "x = 2", comment="First words."), dry_run=True)
        self.sync(file_patch("vfs://alpha/a.py", "x = 1", "x = 2", comment="Second words."))
        [chunk] = json.loads(self.ledger()[0]["chunks_json"])
        self.assertIn("Second words.", chunk["comment"])

    def test_13_patch_numbers_dont_depend_on_what_was_cached(self):
        """Three blocks, two files, a's around b's: a replayed file's patches keep their places in the batch."""
        self.put("alpha/b.py", "z = 1\n")
        text = "\n\n".join([self.one, cell("vfs://alpha/b.py", "c2", "z = 1", "z = 2"), cell("vfs://alpha/a.py", "c3", "y = 1", "y = 2")])
        fresh, replayed = [[(p["cell_id"], p["patch_index"]) for p in self.sync(text, dry_run=True)["patches"]] for _ in range(2)]
        self.assertEqual((fresh, replayed), ([("c1", 0), ("c2", 1), ("c3", 2)],) * 2)

    def test_13_a_block_looking_for_its_file_looks_again(self):
        text = file_patch("vfs://alpha/sub/new.py", "hello_there = 1", "hello_there = 2")
        self.sync(text, dry_run=True)
        self.put("alpha/new.py", "hello_there = 1\n")
        force_topology_scan("default")
        [p] = self.sync(text, dry_run=True)["patches"]
        self.assertEqual([c["filepath"] for c in p["candidates"]], ["vfs://alpha/new.py"])


class TestDirectivesReachWhatTheyName(BridgeCase):
    def test_9_a_double_star_scope_covers_the_folder_itself(self):
        for rel in ("alpha/pkg/top.py", "alpha/pkg/in/deep.py", "alpha/other/no.py"):
            self.put(rel, "old_fn = 1\n")
        self.sync(directive("RENAME", SCOPE="vfs://alpha/pkg/**/*.py", TARGET="old_fn", REPLACE_WITH="new_fn"))
        self.assertEqual([self.text(r) for r in ("alpha/pkg/top.py", "alpha/pkg/in/deep.py", "alpha/other/no.py")],
                         ["new_fn = 1\n", "new_fn = 1\n", "old_fn = 1\n"])

    def test_9_the_read_only_gate_covers_the_same_files(self):
        readonly = {"vfs://alpha/pkg/top.py", "vfs://alpha/pkg/in/deep.py", "vfs://alpha/other/no.py"}
        self.assertEqual(plan_ledger._rename_scope_hits("vfs://alpha/pkg/**/*.py", readonly), readonly - {"vfs://alpha/other/no.py"})

    def test_9_guard_a_double_star_is_still_a_folder(self):
        for scope, uri, covered in (("vfs://alpha/**/conftest.py", KEPT, True), ("**/conftest.py", KEPT, True),
                                    ("vfs://alpha/**/tests/**/*.py", KEPT2, True), ("vfs://alpha/**/fig.py", "vfs://alpha/config.py", False),
                                    ("vfs://alpha/x**/b.py", "vfs://alpha/xb.py", False),
                                    ("vfs://alpha/v+1/**/*.test.js", "vfs://alpha/v+1/a.test.js", True),
                                    ("vfs://alpha/v+1/**/*.test.js", "vfs://alpha/v+1/aXtestXjs", False)):
            with self.subTest(scope=scope):
                self.assertEqual(scope_matcher(scope)(uri), covered)

    def test_12_a_section_never_replaces_another_heading(self):
        self.put("alpha/s.md", "# Doc\n\n## Rules\n\nmine\n")
        self.put("alpha/t.md", "# T\n\n## House Rules\n\nhouse\n")
        self.sync(directive("RELOCATE", FROM="vfs://alpha/s.md", SYMBOL="Rules", TO="vfs://alpha/t.md"))
        text = self.text("alpha/t.md")
        self.assertTrue("house" in text and "mine" in text, text)

    def test_12_a_section_that_only_contains_the_name_is_not_cut(self):
        self.put("alpha/s.md", "# Doc\n\n## House Rules\n\nhouse\n")
        self.put("alpha/t.md", "# T\n")
        [p] = self.sync(directive("RELOCATE", FROM="vfs://alpha/s.md", SYMBOL="Rules", TO="vfs://alpha/t.md"))["patches"]
        self.assertIn("house", self.text("alpha/s.md"))
        self.assertIn("Did you mean 'House Rules'", p["error_message"])
        why = apply_ast_relocate_in_memory("## House Rules\n", "", "vfs://alpha/s.md", "vfs://alpha/t.md", "House_Rules")[3]
        self.assertIn("Did you mean 'House Rules'", why)

    def test_12_a_section_found_nowhere_is_not_already_there(self):
        self.put("alpha/s.md", "# Doc\n\n## Other\n\no\n")
        self.put("alpha/t.md", "# T\n\n## House Rules\n\nhouse\n")
        [p] = self.sync(directive("RELOCATE", FROM="vfs://alpha/s.md", SYMBOL="Rules", TO="vfs://alpha/t.md"))["patches"]
        self.assertEqual(p["status"], "failed", p["error_message"])

    def test_12_a_heading_that_shares_a_slug_is_another_heading(self):
        for ours, theirs in (("Má", "Mạ"), ("C++", "C#")):
            source, target = f"# D\n\n## {ours}\n\nmine\n", f"# T\n\n## {theirs}\n\nhouse\n"
            for symbol, cut in ((ours, True), (theirs, False)):  # the second is already there, so nothing is cut
                with self.subTest(symbol=symbol, ours=ours):
                    ok, left, moved, _ = apply_ast_relocate_in_memory(source, target, "vfs://alpha/s.md", "vfs://alpha/t.md", symbol)
                    self.assertEqual((ok, "mine" in left), (True, not cut))
                    self.assertIn("house", moved)
        for ours, theirs, symbol, replaced in (
                ("Má", "Mạ", "ma", False), ("Má", "Má", "ma", True), ("Ma\u0301", "Má", "Má", True), ("c", "C++", "c", False),
                ("#1 Rule", "#1 Rule", "#1 Rule", True), ("#1 Rule", "#1 Rule", "1_rule", True),
                ("# of items", "of items", "# of items", False), ("Rules, and more", "Rules", "## Rules, and more", False),
                ("Rules, and more", "Rules, and more", "Rules, and more", True),
                ("[T1] New", "[T1] Old", "T1", False), ("Setup", "[Setup] Windows notes", "Setup", False)):
            with self.subTest(symbol=symbol, theirs=theirs):
                ok, _, moved, why = apply_ast_relocate_in_memory(f"# D\n\n## {ours}\n\nmine\n", f"# T\n\n## {theirs}\n\nhouse\n",
                                                                 "vfs://alpha/s.md", "vfs://alpha/t.md", symbol)
                self.assertEqual((ok, "mine" in moved, "house" in moved), (True, True, not replaced), why)

    def test_12_guard_a_section_is_found_by_heading_slug_or_id(self):
        text = "# Doc\n\n## [T10] Later rules\n\nlater\n\n## [T1] House Rules\n\nhouse\n"
        for symbol in ("[T1] House Rules", "## [t1] house rules", "t1_house_rules", "T1", "[T1]"):
            with self.subTest(symbol=symbol):
                ok, source, target, why = apply_ast_relocate_in_memory(text, "", "vfs://alpha/s.md", "vfs://alpha/t.md", symbol)
                self.assertTrue(ok, why)
                self.assertEqual((target, "later" in source), ("## [T1] House Rules\n\nhouse\n", True))

    def test_12_guard_several_sections_still_move_together(self):
        text = "# D\n\n## Rules\n\nrules\n\n## Limits\n\nlimits\n\n## Rules, and more\n\nmore\n"
        ok, source, target, why = apply_ast_relocate_in_memory(text, "", "vfs://alpha/s.md", "vfs://alpha/t.md", "Rules, Limits")
        self.assertTrue(ok, why)
        self.assertEqual((source, target), ("# D\n\n## Rules, and more\n\nmore\n", "## Rules\n\nrules\n\n\n## Limits\n\nlimits\n"))
        again = apply_ast_relocate_in_memory("# D\n", "## Rules, and more\n\nmore\n", "vfs://alpha/s.md", "vfs://alpha/t.md", "Rules, and more")
        self.assertEqual((again[0], again[3]), (True, "idempotent"))
        ok, source, target, why = apply_ast_relocate_in_memory(text.replace("## Rules, and more\n\nmore\n", ""), "## Rules, Limits\n\nboth\n",
                                                               "vfs://alpha/s.md", "vfs://alpha/t.md", "Rules, Limits")
        self.assertEqual((ok, source), (True, "# D\n"), why)
        self.assertTrue(all(line in target for line in ("both", "rules", "limits")), target)


class TestAMoveKeepsWhatWasJustMovedIn(BridgeCase):
    """A RELOCATE that would delete what an earlier one of the same patch moved in, or that would put code in a section's
    place or a section in code's, is refused, and nothing is written."""
    S, T, PY = "vfs://alpha/s.md", "vfs://alpha/t.md", "vfs://alpha/m.py"

    def moves(self, source, target, *symbols, start=None, end=None):
        """Sends each symbol as its own block of one patch; returns the answer and both files' text after it."""
        start, end = start or self.S, end or self.T
        for uri, text in ((start, source), (end, target)):
            self.put(uri.removeprefix("vfs://"), text)
        answer = self.sync("\n\n".join(directive("RELOCATE", FROM=start, SYMBOL=s, TO=end) for s in symbols))
        return answer, self.text(start.removeprefix("vfs://")), self.text(end.removeprefix("vfs://"))

    def refused(self, source, target, *symbols, says, **ends):
        answer, left, there = self.moves(source, target, *symbols, **ends)
        failed = [p for p in answer["patches"] if p["status"] == "failed"]
        self.assertEqual((len(failed), left, there), (1, source, target), answer)
        for word in says:
            self.assertIn(word, failed[0]["error_message"])

    def test_14_the_next_move_never_deletes_what_was_just_moved_in(self):
        apart = "# D\n\n## Zeta\n\nnew\n\n## Parent\n\n### Rules\n\nRULES\n"
        inside = "# D\n\n## Parent\n\n### Rules\n\nRULES\n\n## Zeta\n\nnew\n\n### Rules\n\nother\n"  # the same heading, another text
        house = "# D\n\n## House Rules\n\nnew\n\n## P\n\n### Rules\n\nMINE\n"
        twice = "# D\n\n## A\n\n### Notes\n\nfirst\n\n## B\n\n### Notes\n\nsecond\n"
        longer = twice.replace("first", "Ship on 1").replace("second", "Ship on 15 May")  # the second starts like the first
        for source, target, first, then in ((apart, "# T\n\n## Zeta\n\nold\n", "Rules", "Zeta"), (inside, "# T\n\n## Zeta\n\nold\n", "Rules", "Zeta"),
                                            (house, "# T\n\n## House Rules\n\nold\n", "Rules", "House Rules"), (twice, "# T\n", "Notes", "Notes"), (longer, "# T\n", "Notes", "Notes")):
            for symbols in ((f"{first}, {then}",), (first, then)):
                with self.subTest(source=source, symbols=symbols):
                    self.refused(source, target, *symbols, says=(first, then, "earlier move"))

    def test_14_the_other_order_moves_both(self):
        source = "# D\n\n## Zeta\n\nnew\n\n## Parent\n\n### Rules\n\nRULES\n"
        for symbols in (("Zeta, Rules",), ("Zeta", "Rules")):
            with self.subTest(symbols=symbols):
                answer, _, there = self.moves(source, "# T\n\n## Zeta\n\nold\n", *symbols)
                self.assertEqual((answer["status"], there), ("committed", "# T\n\n## Zeta\n\nnew\n\n\n### Rules\n\nRULES\n"), answer)

    def test_14_a_code_block_just_moved_in_is_kept_too(self):
        self.put("alpha/m.py", "def foo():\n    return 1\n")
        self.put("alpha/s.md", "# D\n\n## Zeta\n\nnew\n")
        self.put("alpha/t.md", "# T\n\n## Zeta\n\nold\n")
        self.sync("\n\n".join(directive("RELOCATE", FROM=uri, SYMBOL=s, TO=self.T) for uri, s in ((self.PY, "foo"), (self.S, "Zeta"))))
        self.assertIn("def foo", self.text("alpha/m.py") + self.text("alpha/t.md"))

    def test_14_guard_the_same_section_still_replaces(self):
        for source, target, expected in (
                ("## Zeta\n\nnew\n", "# T\n\n## Zeta\n\nold\n", "# T\n\n## Zeta\n\nnew\n"),
                ("## Zeta\n\nnew\n\n### Sub\n\ns2\n\n### More\n\nm\n", "## Zeta\n\nold\n\n### sub\n\ns1\n", "## Zeta\n\nnew\n\n### Sub\n\ns2\n\n### More\n\nm\n")):
            with self.subTest(source=source):
                answer, _, there = self.moves(source, target, "Zeta")
                self.assertEqual((answer["status"], there), ("committed", expected), answer)

    def test_14_guard_a_stub_in_code_is_still_replaced(self):
        answer, _, there = self.moves("def foo():\n    return 1\n\n\ndef bar():\n    return 2\n", "def foo():\n    raise NotImplementedError\n",
                                      "foo", "bar", start=self.PY, end=PLAIN)
        self.assertEqual((answer["status"], there), ("committed", "def foo():\n    return 1\n\n\ndef bar():\n    return 2\n"), answer)

    def test_15_code_never_replaces_a_section_nor_a_section_code(self):
        self.refused("def foo():\n    return 1\n", "# T\n\n## foo\n\nprose\n", "foo", start=self.PY, says=("foo", "Markdown"))
        self.refused("# D\n\n## Rules\n\nmine\n", "class Rules:\n    x = 1\n", "Rules", end=self.PY, says=("Rules", "Markdown"))

    def test_15_guard_code_still_goes_into_a_document_beside_the_rest(self):
        answer, _, there = self.moves("def foo():\n    return 1\n", "# T\n\n## Foo and more\n\nprose\n", "foo", start=self.PY)
        self.assertEqual((answer["status"], "prose" in there, "def foo" in there), ("committed", True, True), answer)

    def test_14_a_refusal_is_never_handed_to_ai_repair(self):
        """The healer is told to do a failed RELOCATE another way, which could delete what was just refused. The answer
        still carries the files as the patch leaves them, for Copy Repair Prompt."""
        source, target = "# D\n\n### X\n\nx\n\n## Zeta\n\nnew\n", "# T\n\n## Zeta\n\nold\n"
        self.put("alpha/s.md", source)
        self.put("alpha/t.md", target)
        force_topology_scan("default")
        for symbol, asked, flags in (("Zeta", 0, ["would_delete"]), ("Nowhere", 1, [])):
            text = "\n\n".join(directive("RELOCATE", FROM=self.S, SYMBOL=s, TO=self.T) for s in ("X", symbol))
            with self.subTest(symbol=symbol), execution_frame(origin="ui"), \
                    patch("insetu.core.bridge.engine_bridge.log_bridge_heal_audit") as asked_healer:  # called for each block it gets
                answer = _background_bridge_sync(bridge_bp.get_context("default"), text=text, dry_run=True, auto_heal=True)["artifact"]
                self.assertEqual((asked_healer.call_count, answer["patches"][1]["status"], answer["patches"][1]["flags"]), (asked, "failed", flags))
                self.assertEqual(answer["post_valid_buffers"][self.S], "# D\n\n## Zeta\n\nnew\n")

    def test_14_guard_a_copy_in_another_file_was_not_moved_there(self):
        stub = "def foo():\n    raise NotImplementedError\n"
        for rel, text in (("alpha/a.py", stub), ("alpha/c.py", stub), ("alpha/m.py", "def foo():\n    return 1\n")):
            self.put(rel, text)
        answer = self.sync("\n\n".join(directive("RELOCATE", FROM=f"vfs://alpha/{a}.py", SYMBOL="foo", TO=f"vfs://alpha/{b}.py")
                                       for a, b in (("a", "common"), ("m", "c"))))
        self.assertEqual((answer["status"], self.text("alpha/c.py")), ("committed", "def foo():\n    return 1\n"), answer)

    def test_14_it_holds_when_the_file_moves_or_other_text_leaves_it(self):
        """Between the two moves the target gets a new name, or loses another function and with it some blank lines."""
        one, two = "def foo():\n    x = 1\n\n\n\n    return x\n", "def foo():\n    return 2\n"
        between = (directive("MOVE_FILE", FROM=PLAIN, TO="vfs://alpha/new.py"), directive("RELOCATE", FROM=PLAIN, SYMBOL="other", TO="vfs://alpha/o.py"))
        for end, step in zip(("vfs://alpha/new.py", PLAIN), between):
            with self.subTest(step=step):
                self.put("alpha/a.py", one)
                self.put("alpha/m.py", two)
                self.put("alpha/b.py", "def other():\n    return 3\n")
                answer = self.sync("\n\n".join((directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="foo", TO=PLAIN), step,
                                                directive("RELOCATE", FROM=self.PY, SYMBOL="foo", TO=end))))
                self.assertEqual((answer["status"], self.text("alpha/a.py")), ("failed", one), answer)
                self.assertIn("earlier move", [p for p in answer["patches"] if p["status"] == "failed"][0]["error_message"])

    def test_14_it_holds_when_a_name_is_used_again(self):
        """A file moved or archived away leaves its name free: what is moved in next belongs to the new file of that name."""
        first, then = "def foo():\n    return 1\n", "def foo():\n    return 2\n"
        new = "vfs://alpha/new.py"
        one, two = (lambda to: directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="foo", TO=to)), directive("RELOCATE", FROM=self.PY, SYMBOL="foo", TO=PLAIN)
        away, back = directive("MOVE_FILE", FROM=PLAIN, TO=new), directive("MOVE_FILE", FROM=new, TO=PLAIN)
        for steps in ((away, one(PLAIN), two), (directive("ARCHIVE_FILE", FILE=PLAIN), one(PLAIN), two), (away, one(new), back, two)):
            with self.subTest(steps=steps):
                for rel, text in (("alpha/a.py", first), ("alpha/m.py", then), ("alpha/b.py", "X = 1\n")):
                    self.put(rel, text)
                answer = self.sync("\n\n".join(steps))
                self.assertEqual((answer["status"], self.text("alpha/a.py"), self.text("alpha/b.py")), ("failed", first, "X = 1\n"), answer)
                self.assertIn("earlier move", answer["patches"][-1]["error_message"])

    def test_14_guard_a_copy_in_the_file_that_left_was_not_moved_there(self):
        stub = "def foo():\n    raise NotImplementedError\n"
        for rel, text in (("alpha/a.py", stub), ("alpha/b.py", stub), ("alpha/m.py", "def foo():\n    return 1\n")):
            self.put(rel, text)
        answer = self.sync("\n\n".join((directive("MOVE_FILE", FROM=PLAIN, TO="vfs://alpha/new.py"),
                                        directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="foo", TO=PLAIN),
                                        directive("RELOCATE", FROM=self.PY, SYMBOL="foo", TO="vfs://alpha/new.py"))))
        self.assertEqual((answer["status"], self.text("alpha/new.py"), self.text("alpha/b.py")), ("committed", "def foo():\n    return 1\n", stub), answer)

    def test_14_a_list_half_there_is_not_already_done(self):
        for source, target, symbol, start in (("# D\n\n## Rules\n\nr\n", "# T\n\n## Rules, Limits\n\nboth\n", "Rules, Limits", self.S),
                                              ("def foo():\n    return 1\n", "# T\n\n## foo, bar\n\nboth\n", "foo, bar", self.PY),
                                              ("def other():\n    return 1\n", "# T\n\n## foo, bar\n\nboth\n", "foo, bar", self.PY)):
            with self.subTest(symbol=symbol):
                self.refused(source, target, symbol, says=("not found",), start=start)

    def test_14_guard_a_refusal_is_never_already_done(self):
        """The target also has the whole list as one heading, which says "already moved" when a part isn't found."""
        source = "# D\n\n## Zeta\n\nnew\n\n## Parent\n\n### Rules\n\nRULES\n"
        self.refused(source, "# T\n\n## Rules, Zeta\n\nboth\n\n## Zeta\n\nold\n", "Rules, Zeta", says=("Zeta",))
