"""Tests the clean-ups around pasted patch text: what is left when blocks are lifted out, and the protocol's examples."""
import unittest
from pathlib import Path

from insetu.core.agent.plan_ledger import evaluate_ingested_reply_directives
from insetu.core.agent.schemas.task_manage import extract_task_manage_directives
from insetu.core.bridge.parser import (
    EXAMPLES_BEGIN_MARKER as BEGIN,
    EXAMPLES_END_MARKER as END,
    blank_example_regions,
    parse_blocks,
)
from insetu.core.bridge.pasted_text import strip_yomama_blocks_keep_prose

PROTOCOL = Path(__file__).resolve().parents[2] / "insetu" / "core" / "bridge" / "prompts" / "yomama_patch_protocol.md"
M7 = "<" * 7
E7 = "=" * 7
G7 = ">" * 7


def _patch(path="vfs://a/b.js"):
    return f"{M7} FILE: {path}\n{M7} SEARCH\nx\n{E7}\ny\n{G7} REPLACE"


class TestStripPatchesKeepProse(unittest.TestCase):
    """A chat message keeps its prose and loses every fence that held only patches, with no stray backticks."""

    def test_fence_with_a_blank_line_before_its_close(self):
        self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n\n```text\n{_patch()}\n\n```\n\nBye"), "Hi\n\nBye")

    def test_fence_in_another_language_or_length(self):
        self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n```diff\n{_patch()}\n```\nBye"), "Hi\n\nBye")
        self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n````text\n{_patch()}\n````\nBye"), "Hi\n\nBye")

    def test_fence_with_trailing_spaces(self):
        self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n```text \n{_patch()}\n``` \nBye"), "Hi\n\nBye")

    def test_ordinary_code_fences_are_kept(self):
        text = f"Look:\n```python\nprint(1)\n```\nThen\n```text\n{_patch()}\n```"
        self.assertEqual(strip_yomama_blocks_keep_prose(text), "Look:\n```python\nprint(1)\n```\nThen")

    def test_tilde_fence_is_stripped(self):
        self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n~~~text\n{_patch()}\n~~~\nBye"), "Hi\n\nBye")

    def test_a_pasted_reply_loses_only_the_fence_that_held_a_block(self):
        """Everything else stays as written: samples side by side, blank lines inside one, and other text in the block's fence."""
        samples = "I used QUERY_CONTEXT.\n```py\na = 1\n\n\nb = 2\n```\n```js\nb\n```"
        spaced = "< " * 7
        query = f"{spaced}QUERY_CONTEXT\u00a0\nvfs://a/b.js\n> > > EXECUTE"
        for name, extra, left in (
            ("no block at all", "", ""),
            ("a query", f"\n\n```text\n{query}\n```", ""),
            ("a search", f"\n\n```text\n{spaced}TEXT_SEARCH\nterm\n> > > EXECUTE\n```", ""),
            ("an escaped query", "\n\n```text\n{{ymm:<x7}} QUERY_CONTEXT\nvfs://a/b.js\n{{ymm:>x7}} EXECUTE\n```", ""),
            ("a query in a tilde fence", f"\n\n~~~\n{query}\n~~~", ""),
            ("a query in a longer fence", f"\n\n````text\n{query}\n````", ""),
            ("a query with no fence", f"\n\n{query}", ""),
            ("other text in the fence", f"\n\n```text\nsee\n{query}\n```", "\n\n```text\nsee\n\n```"),
            ("other text and a sample in a longer fence", f"\n\n````text\n```\nsee\n```\n{query}\n````", "\n\n````text\n```\nsee\n```\n\n````"),
        ):
            with self.subTest(name):
                self.assertEqual(evaluate_ingested_reply_directives(samples + extra, active_plan=None, working_set=[])[3], samples + left)
        with self.subTest("Windows line ends"):
            got = evaluate_ingested_reply_directives(f"Hi\n```text\n{query}\n```".replace("\n", "\r\n"), active_plan=None, working_set=[])[3]
            self.assertEqual(got.strip(), "Hi")


    def test_a_lifted_block_leaves_the_code_samples_around_it_as_written(self):
        """A fence goes only with the block it held: samples beside or around a block keep their fences and their blank lines."""
        a, b = "```\na = 1\n\n\n\nb = 2\n```", "```\nc\n```"
        search = f"{M7} TEXT_SEARCH\na_term\n{G7} EXECUTE"
        for name, block in (("bare", _patch()), ("fenced", f"```text\n{_patch()}\n```"), ("fenced alike", f"```\n{_patch()}\n```"),
                            ("two in a fence", f"```text\n{_patch()}\n\n{_patch('vfs://a/c.js')}\n```"), ("a search", search),
                            ("spaced chevrons", _patch().replace("<", "< ").replace(G7, "> > >") + "\n>\n>"), ("never closed", f"```text\n{_patch()}")):
            with self.subTest(name):
                after = "" if name == "never closed" else f"\n\n{b}"
                self.assertEqual(strip_yomama_blocks_keep_prose(f"{a}\n\n{block}{after}"), a + after)
        for sample in (f"{a}\n\n{b}", "```\n```", "```x``` is it"):  # the last opens no fence, so it can't run on into the block
            self.assertEqual(strip_yomama_blocks_keep_prose(f"{sample}\n\n{_patch()}"), sample)
        self.assertEqual(strip_yomama_blocks_keep_prose(f"```text\nsee\n{_patch()}\n```\nBye"), "```text\nsee\n\n```\nBye")
        self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n{M7} FILE: vfs://a/b.js\nBye".replace("\n", "\r\n")), "Hi\r\n\r\nBye")

    def test_only_a_bare_fence_as_long_as_the_opening_one_closes_a_sample(self):
        self.assertEqual(strip_yomama_blocks_keep_prose(f"```py\na\n\n~~~\n{_patch()}\n~~~"), "```py\na")
        for sample in ("````\n```\na\n````", "```\n```py\na\n```", "~~~\n```\na\n~~~", "\u00a0```\na\n\u00a0```"):
            with self.subTest(sample):
                self.assertEqual(strip_yomama_blocks_keep_prose(f"Hi\n{sample}\n\n```\n{_patch()}\n```\n\nBye"), f"Hi\n{sample}\n\nBye")


class TestTaskBlocksAreLiftedOutOfPatchText(unittest.TestCase):
    """What is left after the task blocks are taken out is the patch that gets applied, so no other character may change."""

    TASK = f"{M7} TASK_MANAGE\nCOMPLETE: T1\n{G7} EXECUTE"
    TICK = f"{M7} FILE: vfs://a/plan.md\n{M7} SEARCH\n- [ ] [T1] One\n{E7}\n- [x] [T1] One\n{G7} REPLACE"
    SAMPLES = f"{M7} FILE: vfs://a/doc.md\n{M7} SEARCH\n```\n```\n{E7}\n```\na\n```\n\n\n\n```\nb\n```\n\n```text\n```\n{G7} REPLACE"

    def _left(self, text, done=("T1",)):
        actions, left = extract_task_manage_directives(text)
        self.assertEqual([a["task_id"] for a in actions], list(done))
        return left

    def test_a_patch_with_no_task_block_is_passed_on_as_written(self):
        for text in (self.SAMPLES, f"Hi\n\n```text\n{self.SAMPLES}\n```\n\n\n```\n```\nBye"):
            self.assertEqual(self._left(text, done=()), text)
        cleaned = evaluate_ingested_reply_directives(self.SAMPLES, active_plan=None, working_set=[])[2]
        self.assertEqual(cleaned, self.SAMPLES)

    def test_a_task_block_goes_with_its_own_fence_and_leaves_the_patch(self):
        for block in (self.TASK, self.TICK):
            for fenced in (block, f"```text\n{block}\n```", f"```\n\n{block}\n\n```", f"~~~\n{block}\n~~~"):
                with self.subTest(fenced):
                    self.assertEqual(self._left(f"{self.SAMPLES}\n\n{fenced}"), self.SAMPLES)
                    self.assertEqual(self._left(f"```text\n{self.SAMPLES}\n```\n\n{fenced}\n\nBye"), f"```text\n{self.SAMPLES}\n```\n\nBye")
                    self.assertEqual(self._left(f"{fenced}\n\n```text\n{self.SAMPLES}\n```"), f"```text\n{self.SAMPLES}\n```")

    def _blocks(self, text):
        return {f: [(b["type"], b["replace"] or b["raw_directive"]) for b in blocks] for f, blocks in parse_blocks(text).items()}

    def test_every_kind_of_patch_block_beside_a_task_block_is_left_as_it_was(self):
        """The head of a task block is its own: it never starts in the patch before it, and the patch after it keeps its file."""
        head, close = f"{M7} FILE: vfs://a/b.md\n{M7} COMMENT\nWhy.\n", f"\n{G7} EXECUTE"
        others = {
            "an edit": f"{head}{M7} SEARCH\nx\n{E7}\ny\n{G7} REPLACE",
            "a new file": f"{head}{M7} SEARCH\n{E7}\ny\n{G7} REPLACE",
            "spaced chevrons": f"{head}{'< ' * 7}SEARCH\nx\n{'= ' * 7}\ny\n> > > REPLACE",
            "a textedit": f"{head}{M7} TEXTEDIT\none{{{{+ two}}}}\n{G7} REPLACE",
            "a data edit closed with EXECUTE": f"{head}{M7} JSON_PATCH\n{{}}{close}",
            "a move with no FILE line": f"{M7} RELOCATE\nSYMBOL: f\nFROM: vfs://a/s.py\nTO: vfs://a/t.py{close}",
            "a rename with no FILE line": f"{M7} RENAME\nTARGET: a\nREPLACE_WITH: b\nSCOPE: vfs://a/lib/{close}",
            "a delete with no FILE line": f"{M7} DELETE_FILE\nFILE: vfs://a/s.py{close}",
        }
        own = f"{M7} FILE: vfs://a/plan.md\n{M7} COMMENT\nDone.\n{M7} ID: c1\n"
        for name, other in others.items():
            for task in (own + self.TASK, own + self.TICK.partition("\n")[2]):
                with self.subTest(name, task=task):
                    self.assertEqual(self._left(f"{other}\n\n{task}"), other)
                    self.assertEqual(self._left(f"{task}\n\n{other}"), other)
                    self.assertEqual(self._blocks(self._left(f"{other}\n\n{task}\n\n{_patch()}")), self._blocks(f"{other}\n\n{_patch()}"))
        later = f"{own}{self.TASK}\n\n{M7} SEARCH\nold\n{E7}\nnew\n{G7} REPLACE"
        self.assertEqual(self._blocks(self._left(f"{_patch()}\n\n{later}")), {"vfs://a/b.js": [("exact", "y")], "vfs://a/plan.md": [("exact", "new")]})

    def test_a_task_block_is_read_however_a_web_chat_spelled_it(self):
        plain = f"{M7} FILE: vfs://a/plan.md\n{self.TASK}"
        cite = "[" + "cite_start]"  # in two parts, because the bridge takes a whole tag out of any patch text
        for name, task in {
            "one word": plain.replace("TASK_MANAGE", "TASKMANAGE"), "lower case": plain.replace("TASK_MANAGE", "task_manage"),
            "a citation tag before FILE": f"{cite}{plain}", "a citation tag before the block": plain.replace(f"\n{M7}", f"\n{cite}{M7}"),
            "a full stop after the end": f"{plain}.", "a broken end marker": plain.replace(G7, "> > >") + "\n>\n>",
            "no-break spaces": plain.replace(f"{M7} TASK", f"{M7}\u00a0TASK"), "a blank line under FILE": plain.replace(f"\n{M7}", f"\n\n{M7}"),
            "an ID line first": f"{M7} FILE: vfs://a/plan.md\n{M7} ID: c9\n{self.TASK}",
        }.items():
            for line_end in ("\n", "\r\n"):
                with self.subTest(name, line_end=line_end):
                    reply = f"Hi\n\n{task}\n\n{_patch()}".replace("\n", line_end)
                    actions, left = extract_task_manage_directives(reply)
                    self.assertEqual([(a["task_id"], a["file"]) for a in actions], [("T1", "vfs://a/plan.md")])
                    self.assertEqual(left, f"Hi\n\n{_patch()}".replace("\n", line_end))

    def test_a_block_that_only_looks_like_a_tick_stays_a_patch(self):
        for tick in (self.TICK.replace("plan.md", "plan.py"), self.TICK.replace("SEARCH", "SEARCH REGEX"),
                     self.TICK.replace(f"{E7}\n", f"{E7}\n- [x] [T1] One\n{E7}\n"), self.TICK.replace("[x] [T1] One", "[x] [T1] Two")):
            self.assertEqual(self._left(tick, done=()), tick)
        self.assertEqual(extract_task_manage_directives(self.TICK, allow_checkbox_search_replace=False), ([], self.TICK))

    def test_an_underlined_title_is_not_a_patch(self):
        self.assertEqual(self._left(f"Title\n{E7}\n\n{self.TASK}".replace("EXECUTE", "REPLACE")), f"Title\n{E7}")

    def test_prose_between_a_loose_marker_and_a_task_block_is_kept(self):
        for loose in (f"{M7} FILE: vfs://a/plan.md", f"{M7} ID: c1"):
            self.assertEqual(self._left(f"{loose}\nKeep this.\n{self.TASK}\nBye"), f"{loose}\nKeep this.\n\nBye")
        header, _, tick = self.TICK.partition("\n")
        self.assertEqual(self._left(f"{header}\nKeep this.\n{tick}\nBye"), "Keep this.\n\nBye")

    def test_actions_name_their_plan_and_come_in_the_order_written(self):
        actions, left = extract_task_manage_directives(
            f"{self.TICK}\n\n{M7} FILE: vfs://a/plan.md\n{self.TASK.replace('T1', 'T2')}\n\n{_patch()}\n\n{M7} ID: c9\n{self.TASK.replace('T1', 'T3')}")
        self.assertEqual([(a["task_id"], a["file"]) for a in actions], [("T1", "vfs://a/plan.md"), ("T2", "vfs://a/plan.md"), ("T3", "")])
        self.assertEqual(left, _patch())

    def test_a_task_block_written_inside_a_patch_is_that_patchs_text(self):
        for opened in (f"{M7} SEARCH\nold\n{E7}", f"{M7} SEARCH REGEX\nold\n{E7}", f"{M7} TEXTEDIT", E7):
            text = f"{M7} FILE: vfs://a/doc.py\n{opened}\nWrite:\n{self.TASK}\n{G7} REPLACE"
            self.assertEqual(self._left(text, done=()), text)

    def test_a_block_cut_off_before_its_end_hides_no_task_block(self):
        for cut_off in (f"{M7} SEARCH\nx", f"{M7} SEARCH\nx\n{E7}\ny", f"{E7}\ny", f"{M7} DELETE_FILE\nFILE: vfs://a/b.py"):
            for after in ("", f"\n\n{_patch()}", f"\n\n{M7} SEARCH\nold\n{E7}\nnew\n{G7} REPLACE"):
                with self.subTest(cut_off, after=after):
                    text = f"{M7} FILE: vfs://a/b.py\n{cut_off}"
                    self.assertEqual(self._left(f"{text}\n\n{self.TASK}{after}"), f"{text}{after}")

    def test_a_fence_shared_with_a_patch_stays_whole(self):
        self.assertEqual(self._left(f"```text\n{self.TASK}\n\n{self.SAMPLES}\n```"), f"```text\n\n{self.SAMPLES}\n```")
        self.assertEqual(self._left(f"```text\n{self.TASK}\n{self.TICK}\n```\nBye", done=("T1", "T1")), "Bye")


class TestProtocolExamplesAreNotStaged(unittest.TestCase):
    """Pasting a context pack that carries the patch protocol stages none of the protocol's own examples."""

    def test_the_protocol_alone_holds_no_patch_and_no_task_action(self):
        protocol = PROTOCOL.read_text(encoding="utf-8")
        self.assertIn("TASK_MANAGE", protocol)
        self.assertEqual((parse_blocks(protocol), extract_task_manage_directives(protocol)), ({}, ([], protocol)))

    def test_a_real_patch_after_the_protocol_still_parses(self):
        pack = PROTOCOL.read_text(encoding="utf-8") + "\n\n```text\n" + _patch("vfs://beats/src/beat.js") + "\n```\n"
        self.assertEqual(list(parse_blocks(pack).keys()), ["vfs://beats/src/beat.js"])

    def test_blanking_keeps_line_numbers(self):
        text = "a\n<!-- yomama:examples -->\nb\nc\n<!-- /yomama:examples -->\nd"
        blanked = blank_example_regions(text)
        self.assertEqual(blanked.count("\n"), text.count("\n"))
        self.assertEqual(blanked.split("\n")[-1], "d")
        self.assertNotIn("b", blanked.split("\n")[2])

    def test_unclosed_examples_marker_blanks_to_eof(self):
        text = f"{_patch('vfs://a/first.js')}\n{BEGIN}\n{_patch('vfs://a/example.js')}"
        blanked = blank_example_regions(text)
        self.assertEqual(blanked.count("\n"), text.count("\n"))
        self.assertEqual(list(parse_blocks(text).keys()), ["vfs://a/first.js"])

    def test_multiple_example_regions_keep_interleaved_patches(self):
        text = (
            f"{BEGIN}\n{_patch('vfs://a/ex1.js')}\n{END}\n"
            f"{_patch('vfs://a/real.js')}\n"
            f"{BEGIN}\n{_patch('vfs://a/ex2.js')}\n{END}"
        )
        self.assertEqual(list(parse_blocks(text).keys()), ["vfs://a/real.js"])

    def test_a_search_block_beside_a_patch_changes_nothing_about_the_patch(self):
        search = f"{M7} TEXT_SEARCH\na_term\n{G7} EXECUTE"
        both, alone = ([(f, b["type"], b["search"], b["replace"]) for f, blocks in parse_blocks(text).items() for b in blocks]
                       for text in (f"{_patch()}\n\n{search}", _patch()))
        self.assertEqual(both, alone)

    def test_a_marker_quoted_inside_a_line_is_ordinary_text(self):
        # A patch that edits code holding the marker (a string constant, a test) must still parse.
        text = f"{M7} FILE: vfs://a/m.py\n{M7} SEARCH\nX = 1\n{E7}\nX = '{BEGIN}'\nY = '{END}'\n{G7} REPLACE"
        self.assertEqual(blank_example_regions(text), text)
        self.assertEqual(list(parse_blocks(text).keys()), ["vfs://a/m.py"])


if __name__ == "__main__":
    unittest.main()
