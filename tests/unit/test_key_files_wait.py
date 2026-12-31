"""A machine's change to a file that holds one of insetu's stored secrets waits for a person like a protected one, and
the machine gets one answer whatever its patch says; the person who opens it sees what the patch does."""
import copy
import inspect
import json
import os
import re
import threading
from unittest.mock import MagicMock, patch

import insetu.core.protected_changes as protected_changes
from akasa.settings import SettingsManager
from insetu.core import session_writes
from insetu.core.agent import plan_ledger
from insetu.core.bridge import engine_bridge
from insetu.core.bridge.bridge_cache import bridge_cache_stats, clear_bridge_eval_cache
from insetu.core.bridge.bridge_check import PROTECTED_CONFIRMATION_FLAG as WAITS
from insetu.core.bridge.engine_bridge import bridge_bp
from insetu.core.bridge.parser import parse_blocks, serialize_blocks_to_yomama
from insetu.core.sdk import execution_frame, sync_vfs_barrier
from insetu.core.system.engine_system import system_bp
from insetu.core.testing.runner import apply_patch_to_scratch
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit.bridge_harness import END, MARK, BridgeCase, bridge_cache, directive, file_patch, full
from tests.unit.test_bridge_protected_outcomes import disk_full
from tests.unit.test_scrub_before_cut import _SECRET_SCHEMA, SECRET

URI, PLAIN = "vfs://alpha/keys.py", "vfs://alpha/plain.py"
TEXT = f'KEY = "{SECRET}"\nuser = "service"\n\n\ndef load_key():\n    return KEY\n'
MARKER = "[REDACTED_WORKSPACE_SECRET]"


def textedit(uri, body):
    return f"{MARK} FILE: {uri}\n{MARK} TEXTEDIT\n{body}\n{END} REPLACE"


def json_patch(uri, body):
    return f"{MARK} FILE: {uri}\n{MARK} JSON_PATCH\n{body}\n{END} REPLACE"


def told(answer):
    """An answer without what is new in every transaction, or that names the patch itself."""
    answer = copy.deepcopy(answer)
    text = json.dumps(answer, sort_keys=True)
    return re.sub(r"tx_[0-9a-f]{8}|pc_[0-9a-f]{12}", "id", text)


class KeyFileCase(BridgeCase):
    def setUp(self):
        super().setUp()
        with execution_frame(workspace_id="default", origin="cli"):
            settings = SettingsManager("dev", "default", schema=_SECRET_SCHEMA)
            settings.set("api_key", SECRET)
            settings._sync_vfs_barrier()
        self.put("alpha/keys.py", TEXT)
        self.put("alpha/plain.py", "x = load_key()\n")
        force_topology_scan("default")

    def sync(self, text, origin="ui", **data):
        """A machine writes inside the session a person's turn opened."""
        if origin == "ui":
            return super().sync(text, **data)
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"):
            session_writes.register_session_readonly("default", "s1", [])
            return super().sync(text, origin=origin, **data)

    def person(self, call, *args):
        with execution_frame(workspace_id="default", origin="ui"):
            answer = call(*args)
        sync_vfs_barrier("default")
        return answer

    def pending(self):
        return self.person(protected_changes.list_pending)


class TestTheMachinesAnswer(KeyFileCase):
    PATCHES = {
        "fits": file_patch(URI, 'user = "service"', 'user = "other"'),
        "doesn't fit": file_patch(URI, 'user = "nobody"', 'user = "other"'),
        "a right guess": file_patch(URI, SECRET[:9], "y"),
        "a wrong guess": file_patch(URI, "zq7Rk2Vx0", "y"),
        "nothing to do": file_patch(URI, 'user = "nobody"', 'user = "service"'),
        "breaks the syntax": file_patch(URI, "    return KEY", "    return KEY)"),
        "matches twice": file_patch(URI, "KEY", "TOKEN"),
        "a whole new file": file_patch(URI, "", "x = 1"),
    }

    def test_it_is_the_same_whatever_the_patch_says(self):
        for origin in ("llm", "mcp", "routine"):
            for dry_run in (True, False):
                answers = {}
                for name, text in self.PATCHES.items():
                    answers[name] = told(self.sync(text, origin=origin, dry_run=dry_run))
                self.assertEqual(len(set(answers.values())), 1, answers)
                answer = json.loads(answers["fits"])
                self.assertTrue(answer["can_commit"])
                self.assertEqual([(p["status"], p["flags"].count(WAITS), p["changed_files"]) for p in answer["patches"]], [("resolved", 1, [URI])])
                self.assertIn("waits for a person", answer["warning"])
                self.assertEqual([c["filepath"] for c in answer.get("pending_protected_changes") or []], [] if dry_run else [URI])
        self.assertEqual(self.text("alpha/keys.py"), TEXT)
        self.assertEqual(self.ledger(), [])

    def test_it_is_the_same_for_every_kind_of_edit(self):
        self.put("alpha/keys.json", json.dumps({"key": SECRET, "user": "service"}))
        other = "vfs://alpha/keys.json"
        for fits, not_ in ((textedit(URI, 'user = "{{-service}}{{+other}}"'), textedit(URI, 'user = "{{-nobody}}{{+other}}"')),
                           (json_patch(other, '{"user": "a"}'), json_patch(other, '{"user": "service"}')),
                           (json_patch(other, '{"user": "a"}'), json_patch(other, "{not json"))):
            for dry_run in (True, False):
                self.assertEqual(told(self.sync(fits, origin="llm", dry_run=dry_run)), told(self.sync(not_, origin="llm", dry_run=dry_run)))

    def test_a_patch_that_reads_like_the_file_waits_as_any_other(self):
        """A waiting patch's text is kept as it is and never compared with the file's."""
        same, other = file_patch(URI, f'KEY = "{SECRET}"', "KEY = 1"), file_patch(URI, f'KEY = "{SECRET}"', "KEY = 2")
        self.put("alpha/keys.py", serialize_blocks_to_yomama({URI: [{k: v for k, v in b.items() if k != "id"} for b in parse_blocks(same)[URI]]}))
        for dry_run in (True, False):
            with full(0):  # room is counted before anything is handed over
                self.assertEqual(told(self.sync(same, origin="llm", dry_run=dry_run)), told(self.sync(other, origin="llm", dry_run=dry_run)))
            self.assertEqual(told(self.sync(same, origin="llm", dry_run=dry_run)), told(self.sync(other, origin="llm", dry_run=dry_run)))
        self.assertEqual(len(self.pending()), 2)

    def test_nothing_is_tried_or_noted_down_for_it(self):
        ctx_type = type(bridge_bp.get_context("default"))
        with patch.object(ctx_type, "emit_background") as noted, patch("insetu.core.bridge.bridge_apply.apply_block_in_memory") as tried:
            self.sync(self.PATCHES["doesn't fit"], origin="llm")
        self.assertEqual((noted.call_count, tried.call_count), (0, 0))

    def test_no_repair_is_asked_of_a_model(self):
        ctx = bridge_bp.get_context("default")
        for text in (self.PATCHES["doesn't fit"], self.PATCHES["breaks the syntax"], f"{MARK} FILE: {URI}\n{MARK} SEARCH\nKEY"):
            with execution_frame(workspace_id="default", origin="llm"), patch.object(type(ctx), "call") as call:
                engine_bridge._background_bridge_sync(ctx, text=text, dry_run=True, repair_mode="ai_assisted", auto_heal=True)
            self.assertEqual([c.args[0] for c in call.call_args_list if c.args[:1] == ("llm.complete",)], [])

    def test_a_repair_of_another_file_learns_nothing_of_this_one(self):
        """A model asked to repair a block for a plain file can answer with one for the file with the key."""
        ctx, answers = bridge_bp.get_context("default"), set()
        for search in ('user = "service"', 'user = "nobody"', f'KEY = "{SECRET}"', 'KEY = "a wrong guess"'):
            with execution_frame(workspace_id="default", origin="llm"), \
                    patch.object(type(ctx), "call", return_value={"text": file_patch(URI, search, "y"), "model": "m"}) as call:
                answer = engine_bridge._background_bridge_sync(ctx, text=file_patch(PLAIN, "no such line", "x = 2"), dry_run=True, repair_mode="ai_assisted", auto_heal=True)
            self.assertIn("llm.complete", [c.args[0] for c in call.call_args_list])
            answers.add(told(answer).replace(search, "it"))
        self.assertEqual(len(answers), 1, answers)

    def test_no_repair_is_asked_for_a_header_that_waits_either(self):
        """An unfinished block under a header that isn't the file's exact URI goes the usual way, but never to a model."""
        ctx = bridge_bp.get_context("default")
        with execution_frame(workspace_id="default", origin="llm"), patch.object(type(ctx), "call") as call:
            engine_bridge._background_bridge_sync(ctx, text=f"{MARK} FILE: alpha/keys.py\n{MARK} SEARCH\nKEY", dry_run=True, repair_mode="ai_assisted", auto_heal=True)
        self.assertEqual([c.args[0] for c in call.call_args_list if c.args[:1] == ("llm.complete",)], [])

    def test_a_machine_that_lists_what_waits_sees_only_its_patch(self):
        for name in ("fits", "doesn't fit"):
            self.sync(self.PATCHES[name], origin="llm")
        self.sync(directive("DELETE_FILE", FILE=URI), origin="llm")
        with execution_frame(workspace_id="default", origin="mcp"):
            listed = system_bp.get_context("default").call("system.protected.pending", wait=True)["changes"]
        self.assertEqual([c["action"] for c in listed], ["save", "save", "delete"])
        self.assertEqual(len({told({k: v for k, v in c.items() if k not in ("patch", "result_hash", "created_at", "proposed_by")}) for c in listed[:2]}), 1)
        self.assertEqual({k for c in listed for k in c} & {"current_content", "current_hash", "base_hash", "stale", "problem", "note"}, set())
        self.assertNotIn(SECRET, json.dumps(listed))

    def test_a_look_by_the_person_leaves_nothing_a_machine_can_read(self):
        """A machine can read the bridge's error log and how much its caches hold (dev.telemetry, system.memory)."""
        left = []
        for name in ("fits", "doesn't fit", "breaks the syntax"):
            clear_bridge_eval_cache()
            self.sync(self.PATCHES[name], origin="llm")
            with patch.object(type(bridge_bp.get_context("default")), "emit_background") as noted:
                [change] = self.pending()
            left.append((noted.call_count, len(bridge_cache("bridge_file_eval")), len(bridge_cache("bridge_patch_eval")), bridge_cache_stats()))
            self.person(protected_changes.discard, change["id"])
        self.assertEqual([x[:3] for x in left], [(0, 0, 0)] * 3)
        self.assertEqual(left[0], left[1])

    def test_a_patch_written_with_the_marker_is_sent_back(self):
        """A model sees the marker where the key is, so such a patch never fits: it says so at once, for any file text."""
        answer = self.sync(file_patch(URI, f'KEY = "{MARKER}"\nuser = "service"', 'user = "x"'), origin="llm")
        self.assertFalse(answer["can_commit"])
        self.assertIn(MARKER, answer["patches"][0]["error_message"])
        self.assertEqual(self.pending(), [])

    def test_a_full_store_refuses_it_the_same_way(self):
        with full():
            answers = {told(self.sync(self.PATCHES[n], origin="llm", dry_run=d)).replace('"dry_run"', '"live"') for n in ("fits", "doesn't fit") for d in (True, False)}
        self.assertEqual(len(answers), 1)
        self.assertIn("already waiting", answers.pop())

    def test_a_session_that_may_not_write_the_file_is_refused(self):
        with patch("insetu.core.bridge.bridge_check.refuse_session_writes", side_effect=lambda _t, _w, written, _d: f"read-only {written}"):
            answer = self.sync(self.PATCHES["doesn't fit"], origin="llm")
        self.assertIn(URI, answer["message"])
        self.assertEqual(self.pending(), [])


class TestOtherFilesInThePatch(KeyFileCase):
    def test_the_plain_half_is_written_and_the_other_waits(self):
        for key_half in ('user = "service"', "no such line"):
            self.put("alpha/plain.py", "x = load_key()\n")
            answer = self.sync(file_patch(PLAIN, "x = load_key()", "x = 2") + "\n" + file_patch(URI, key_half, "y = 1"), origin="llm")
            self.assertEqual((answer["status"], answer["summary"]["resolved"]), ("committed", 2))
            self.assertEqual([c["filepath"] for c in answer["pending_protected_changes"]], [URI])
            self.assertEqual((self.text("alpha/plain.py"), self.text("alpha/keys.py")), ("x = 2\n", TEXT))
        self.assertEqual({r["filepath"] for r in self.ledger()}, {PLAIN})

    def test_a_plain_write_that_does_not_land_takes_the_other_half_with_it(self):
        with disk_full("plain.py"):
            answer = self.sync(file_patch(PLAIN, "x = load_key()", "x = 2") + "\n" + file_patch(URI, 'user = "service"', "y = 1"), origin="llm")
        self.assertEqual([p["status"] for p in answer["patches"]], ["failed", "failed"], answer)
        self.assertIn("did not land", answer["patches"][1]["error_message"])
        self.assertEqual(self.pending(), [])

    def test_a_store_that_fails_is_told_and_what_was_written_is_recorded(self):
        for text in (file_patch(URI, 'user = "service"', "y = 1"), directive("DELETE_FILE", FILE=URI)):
            self.put("alpha/plain.py", "x = load_key()\n")
            with patch.object(protected_changes, "_write_control_file", side_effect=OSError("disk full")):
                answer = self.sync(file_patch(PLAIN, "x = load_key()", "x = 2") + "\n" + text, origin="llm")
            self.assertEqual((answer["status"], answer["can_commit"], [p["status"] for p in answer["patches"]]), ("failed", False, ["resolved", "failed"]), answer)
            self.assertIn("couldn't be kept", answer["message"])
            self.assertNotIn("warning", answer)
            self.assertEqual(self.text("alpha/plain.py"), "x = 2\n")
        self.assertEqual([r["filepath"] for r in self.ledger()], [PLAIN, PLAIN])

    def test_a_file_deleted_and_made_again_is_refused(self):
        """The two halves would be answered apart, and an equal text would be no change at all."""
        answers = {told(self.sync(directive("DELETE_FILE", FILE=URI) + "\n" + file_patch(URI, "", text), origin="llm", force=True, dry_run=True))
                   for text in (TEXT.rstrip("\n"), TEXT, "x = 1")}
        self.assertEqual(len(answers), 1)
        self.assertIn("one new-file block", answers.pop())

    def test_nothing_waits_when_the_plain_half_fails(self):
        answers = {told(self.sync(file_patch(PLAIN, "no such line", "x = 2") + "\n" + file_patch(URI, key_half, "y = 1"), origin="llm"))
                   for key_half in ('user = "service"', "no such line")}
        self.assertEqual(len(answers), 1)
        self.assertFalse(json.loads(answers.pop())["can_commit"])
        self.assertEqual(self.pending(), [])

    def test_a_relocate_is_refused_before_its_symbol_is_looked_up(self):
        for ends in (dict(FROM=URI, TO=PLAIN), dict(FROM=PLAIN, TO=URI)):
            answers = {told(self.sync(directive("RELOCATE", SYMBOL=name, **ends), origin="llm")).replace(name, "it") for name in ("load_key", "no_such_name")}
            self.assertEqual(len(answers), 1, answers)
            self.assertIn("two patches", answers.pop())

    def test_a_rename_leaves_the_file_out_and_says_so(self):
        for scope in ("vfs://alpha/", URI, "vfs://alpha/*.py"):
            for name in ("load_key", "no_such_name", SECRET[:9]):
                answer = self.sync(directive("RENAME", SCOPE=scope, TARGET=name, REPLACE_WITH="other_name"), origin="llm", dry_run=True)
                self.assertEqual(answer["patches"][0]["skipped_held"], [URI], answer)
                self.assertEqual(answer["patches"][0].get("renamed_count", 0), int(name == "load_key" and scope != URI))
        answer = self.sync(directive("RENAME", SCOPE="vfs://", TARGET="load_key", REPLACE_WITH="other_name"), origin="llm", dry_run=True, pinned_repos=["beta"])
        self.assertEqual(answer["patches"][0].get("skipped_unpinned"), [PLAIN])

    def test_a_guessed_path_never_leads_to_the_file(self):
        """A header that names no file is matched against the files it could mean, by its SEARCH text."""
        for guess in ('user = "service"\n\n\ndef load_key():', "zq7Rk2Vx9LmT"):
            for more in ({}, {"allow_deep_search": True}):
                answer = self.sync(file_patch("vfs://alpha/sub/keys.py", guess, "y = 1"), origin="llm", dry_run=True, **more)
                self.assertEqual([c for p in answer["patches"] for c in p["candidates"]], [])

    def test_a_persons_search_is_not_replayed_to_a_machine(self):
        text = file_patch("vfs://alpha/sub/keys.py", 'user = "service"\n\n\ndef load_key():', "y = 1")
        seen = self.sync(text, dry_run=True, allow_deep_search=True)
        self.assertEqual([c["filepath"] for p in seen["patches"] for c in p["candidates"]], [URI])
        answer = self.sync(text, origin="llm", dry_run=True, allow_deep_search=True)
        self.assertEqual([c for p in answer["patches"] for c in p["candidates"]], [])

    def test_a_delete_waits_and_a_move_is_refused(self):
        answer = self.sync(directive("DELETE_FILE", FILE=URI), origin="llm")
        self.assertEqual([c["filepath"] for c in answer["pending_protected_changes"]], [URI])
        self.assertEqual((self.pending()[0]["action"], self.text("alpha/keys.py"), self.ledger()), ("delete", TEXT, []))
        moved = self.sync(directive("MOVE_FILE", FROM=URI, TO="vfs://alpha/k2.py"), origin="llm")
        self.assertIn("cannot be moved", moved["patches"][0]["error_message"])

    def test_a_test_run_of_the_patch_is_refused_the_same_way(self):
        ctx = bridge_bp.get_context("default")
        with execution_frame(workspace_id="default", origin="llm"):
            answers = {apply_patch_to_scratch(ctx, TestTheMachinesAnswer.PATCHES[n], ["alpha"], (self.control_dir / "cache" / "runs" / "r1").as_posix())[:2] for n in ("fits", "doesn't fit")}
        self.assertEqual(len(answers), 1)
        ok, why = answers.pop()
        self.assertFalse(ok)
        self.assertIn("test run", why)


class TestWhatThePersonSees(KeyFileCase):
    def confirm(self, change, result_hash=None):
        return self.person(protected_changes.confirm, change["id"], result_hash or change["result_hash"])

    def test_a_patch_that_fits_is_shown_and_written(self):
        self.sync(file_patch(URI, 'user = "service"', 'user = "other"'), origin="llm")
        [change] = self.pending()
        after = TEXT.replace("service", "other")
        self.assertEqual((change["current_content"], change["content"], change["problem"], change["stale"]), (TEXT, after, "", False))
        self.assertIn("still there", change["note"])
        self.assertEqual(change["result_hash"], protected_changes.content_hash(after))
        self.assertEqual(self.confirm(change)[1], 200)
        self.assertEqual((self.text("alpha/keys.py"), self.pending()), (after, []))

    def test_a_patch_that_cuts_the_key_says_so(self):
        for search, replace in ((SECRET[:9], "y"), (f'KEY = "{SECRET}"\n', ""), ('"\nuser', '"\n#')):
            self.sync(file_patch(URI, search, replace), origin="llm")
            change = self.pending()[-1]
            if change["problem"]:
                continue
            self.assertEqual("changes or removes" in change["note"], SECRET not in change["content"], change["content"])
        self.sync(textedit(URI, 'KEY = "' + SECRET[:9] + "{{-" + SECRET[9:] + '}}"'), origin="llm")
        self.sync(file_patch(URI, f'KEY = "{SECRET}"', f'KEY = "{SECRET[:9]}"'), origin="llm")
        self.assertTrue(any("changes or removes" in (c["note"] or "") for c in self.pending()))
        self.put("alpha/keys.py", TEXT + f'SPARE = "{SECRET}"\n')  # one of two is enough
        self.sync(file_patch(URI, f'SPARE = "{SECRET}"', 'SPARE = ""'), origin="llm")
        self.assertIn("changes or removes", self.pending()[-1]["note"])

    def test_a_patch_that_does_not_fit_says_why_and_cannot_be_confirmed(self):
        for name, says in (("doesn't fit", "failed to match"), ("breaks the syntax", ""), ("nothing to do", "")):
            text = TestTheMachinesAnswer.PATCHES[name]
            self.sync(text, origin="llm")
            [change] = self.pending()
            self.assertTrue(change["problem"], name)
            self.assertIn(says, change["problem"])
            self.assertIn(URI, change["patch"])
            self.assertEqual(change["content"], TEXT)
            body, status = self.confirm(change)
            self.assertEqual((status, self.text("alpha/keys.py")), (409, TEXT), body)
            self.assertEqual(self.person(protected_changes.discard, change["id"])[1], 200)

    def test_what_the_bridge_would_ask_about_is_not_asked_here(self):
        """A new text for the whole file, and a block whose result is in the file already: the person sees what comes of it."""
        self.sync(file_patch(URI, "", "x = 1"), origin="llm")
        [change] = self.pending()
        self.assertEqual((change["problem"], self.confirm(change)[1], self.text("alpha/keys.py")), ("", 200, "x = 1\n"))
        self.put("alpha/keys.py", TEXT)
        self.sync(file_patch(URI, 'user = "service"', 'user = "service"\n\n\ndef load_key():'), origin="llm")
        [change] = self.pending()
        self.assertIn("changes nothing", change["problem"])

    def test_a_file_that_went_or_lost_its_key_meanwhile(self):
        self.sync(file_patch(URI, 'user = "service"', 'user = "other"'), origin="llm")
        self.put("alpha/keys.py", 'user = "service"\n')
        [change] = self.pending()
        self.assertEqual((change["problem"], change["note"], change["content"]), ("", "", 'user = "other"\n'))
        self.path("alpha/keys.py").unlink()
        [change] = self.pending()
        self.assertIn("isn't there any more", change["problem"])
        self.assertEqual(self.confirm(change)[1], 409)

    def test_a_file_with_the_session_token_waits_too(self):
        with patch.dict(os.environ, {"AKASA_BOOT_TOKEN": "made-up-session-token-1234567890"}):
            self.put("alpha/token.py", 'T = "made-up-session-token-1234567890"\n')
            answers = {told(self.sync(file_patch("vfs://alpha/token.py", f'T = "made-up-{x}', "y"), origin="llm", dry_run=True)) for x in ("s", "t")}
        self.assertEqual(len(answers), 1)

    def test_a_patch_that_cannot_be_read_leaves_the_others_in_reach(self):
        self.sync(file_patch(URI, 'user = "service"', 'user = "other"'), origin="llm")
        self.sync(directive("DELETE_FILE", FILE=URI), origin="llm")
        with patch.object(protected_changes, "_READ_PATCH", side_effect=RecursionError):
            first, second = self.pending()
            self.assertEqual(self.confirm(first)[1], 409)
        self.assertIn("can't be read", first["problem"])
        self.assertEqual((second["action"], second["current_content"]), ("delete", TEXT))

    def test_it_is_read_against_the_file_as_it_is_now(self):
        self.sync(file_patch(URI, 'user = "service"', 'user = "other"'), origin="llm")
        self.sync(file_patch(URI, "    return KEY", "    return KEY.strip()"), origin="llm")
        first, second = self.pending()
        self.assertEqual(self.confirm(first)[1], 200)
        self.assertEqual(self.confirm(second)[1], 409)  # it would write more than what was shown
        [second] = self.pending()
        self.assertEqual((second["problem"], second["stale"]), ("", False))
        self.assertEqual(self.confirm(second)[1], 200)
        self.assertEqual(self.text("alpha/keys.py"), TEXT.replace("service", "other").replace("return KEY", "return KEY.strip()"))

    def test_a_machine_cannot_confirm_it(self):
        self.sync(file_patch(URI, 'user = "service"', 'user = "other"'), origin="llm")
        [change] = self.pending()
        with execution_frame(workspace_id="default", origin="llm"):
            self.assertEqual(protected_changes.confirm(change["id"], change["result_hash"])[1], 403)

    def test_every_kind_of_edit_arrives_as_it_was_sent(self):
        text = "\n".join([file_patch(URI, 'user = "service"', 'user = "other"', comment="Why it changes"), f"{MARK} SEARCH REGEX", r"return\s+KEY", "=" * 7, "return KEY  # it", f"{END} REPLACE",
                          f"{MARK} TEXTEDIT", "def load_{{-key}}{{+it}}():", f"{END} REPLACE"])
        self.sync(text, origin="llm")
        [change] = self.pending()
        with execution_frame(workspace_id="default", origin="ui"):
            alone = self.sync(text, dry_run=True)
        sent, kept = ([{k: v for k, v in b.items() if k not in ("id", "order", "_orig_patch_index")} for b in parse_blocks(t)[URI]] for t in (text, change["patch"]))
        self.assertEqual(kept, sent)
        self.assertEqual(bool(change["problem"]), not alone["can_commit"], change["problem"])

    def test_undo_still_gives_back_the_right_text(self):
        """An older change by the person is undone as before, with an agent's patch waiting and after it was confirmed."""
        self.sync(file_patch(URI, 'user = "service"', 'user = "mine"'))
        [row] = self.ledger(URI)
        self.sync(file_patch(URI, "    return KEY", "    return 1"), origin="llm")
        undo = dict(transaction_id=row["transaction_id"], target_state="initial", wait=True)
        self.person(lambda: bridge_bp.get_context("default").call("bridge.revert", **undo))
        self.assertEqual(self.text("alpha/keys.py"), TEXT)
        [change] = self.pending()
        self.assertEqual(self.confirm(change)[1], 200)
        self.assertEqual(self.text("alpha/keys.py"), TEXT.replace("return KEY", "return 1"))


class TestEveryoneElse(KeyFileCase):
    def test_a_persons_patch_is_tried_and_written_as_before(self):
        self.assertEqual(self.sync(file_patch(URI, 'user = "nobody"', "y"), dry_run=True)["patches"][0]["resolution_type"], "anchor_failed")
        self.assertEqual(self.sync(file_patch(URI, 'user = "service"', 'user = "x"'))["status"], "committed")
        self.assertEqual((self.text("alpha/keys.py"), len(self.ledger(URI)), self.pending()), (TEXT.replace("service", "x"), 1, []))

    def test_a_machines_patch_to_a_file_without_a_key_is_too(self):
        self.assertEqual(self.sync(file_patch(PLAIN, "no such line", "y"), origin="llm", dry_run=True)["patches"][0]["resolution_type"], "anchor_failed")
        answer = self.sync(file_patch(PLAIN, "x = load_key()", "x = 1"), origin="llm")
        self.assertEqual((answer["status"], "warning" in answer, self.text("alpha/plain.py")), ("committed", False, "x = 1\n"))

    def test_the_agents_step_says_what_waits(self):
        answer = self.sync(file_patch(PLAIN, "x = load_key()", "x = 2") + "\n" + file_patch(URI, "no such line", "y = 1"), origin="llm")
        states, committed, envelope, ctx = {}, [], MagicMock(), MagicMock()
        envelope.get_node.return_value, envelope.active_plan, envelope.readonly_files = {}, None, []
        envelope.user_prompt = file_patch(PLAIN, "x = load_key()", "x = 2") + "\n" + file_patch(URI, "no such line", "y = 1")
        ctx.call.return_value = answer
        text = file_patch(PLAIN, "x = load_key()", "x = 2") + "\n" + file_patch(URI, "no such line", "y = 1")
        known = dict(ctx=ctx, node={"id": "commit", "args": {"text": text}}, envelope=envelope, context_lock=threading.RLock(),
                     set_node_state_fn=lambda nid, st: states.__setitem__(nid, st), turn_transaction_ids=[], committed_files=committed,
                     final_response_text="", user_prompt=text, has_raw_patches=True, routine={"filepath": plan_ledger.SENT_PATCH_ROUTINE}, routine_id="yomama", history_messages=[],
                     last_transaction_id=None, is_ai_assisted=False, strict_test_val=False, run_tests_val=False, cur_step=1, total_nodes=1,
                     primary_repo_name="alpha", active_profile_id=None, is_cancelled_fn=None)
        params = inspect.signature(plan_ledger.execute_bridge_sync_and_test_gate).parameters
        with patch.object(plan_ledger, "register_session_readonly_for"), patch.object(plan_ledger, "_interpolate_all_syntax", side_effect=lambda t, _s: t):
            said, _tx = plan_ledger.execute_bridge_sync_and_test_gate(**{k: v for k, v in known.items() if k in params})
        self.assertEqual((committed, states["commit"]["committed_files"]), ([PLAIN], [PLAIN]))
        self.assertIn("Applied 1 patch(es)", said)
        self.assertIn(f"wait for your confirmation: {URI}", said)
