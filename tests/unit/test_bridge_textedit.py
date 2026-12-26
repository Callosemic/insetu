"""TEXTEDIT finds the one place its text stands, keeps that line's own indentation, and asks when several places fit."""
import pytest

from insetu.core.bridge.bridge_textedit import apply_textedit_in_memory
from tests.unit.bridge_harness import MARK, BridgeCase


def edit(content, search, replace):
    return apply_textedit_in_memory(content, {"type": "textedit", "search": search, "replace": replace}, silent=True)


@pytest.mark.parametrize("spaces", ["", "  ", "        "], ids=["none", "too few", "too many"])
def test_other_leading_spaces_leave_the_lines_own(spaces):
    content = "def f():\n    x = 1  # old\n    return x\n"
    assert edit(content, f"{spaces}x = 1  # old", f"{spaces}x = 1  # new")[:2] == (True, content.replace("old", "new"))


@pytest.mark.parametrize("search, replace", [
    ("a: 1\nb: old\nc: 3", "a: 1\nb: new\nc: 3"), ("  a: 1\n    b: old", "  a: 1\n    b: new"), ("a: 1\nb:  old", "a: 1\nb:  new"),
], ids=["no indentation", "less indentation", "other spaces inside"])
@pytest.mark.parametrize("unit", ["    ", "\t"], ids=["spaces", "tabs"])
def test_every_line_of_a_longer_edit_keeps_its_own_indentation(search, replace, unit):
    content = f"web:\n{unit}a: 1\n{unit}{unit}b: old\n{unit}c: 3\nd: 4\n"
    assert edit(content, search, replace)[:2] == (True, content.replace("old", "new"))


YAML = "web:\n    a: 1\n        b: 2\n    c: 3\nd: 4\n"


@pytest.mark.parametrize("search, replace, new", [
    ("a: 1\nb: 2", "b: 2", YAML.replace("    a: 1\n", "")),
    ("    b: 2\nc: 3", "c: 3", YAML.replace("        b: 2\n", "")),
    ("a: 1\nb: 2\nc: 3", "a: 1\nc: 3", YAML.replace("        b: 2\n", "")),
    ("  c: 3", "  c: 3\n  x: 0", YAML.replace("    c: 3\n", "    c: 3\n    x: 0\n")),
    ("  c: 3", "  x: 0\n  c: 3", YAML.replace("    c: 3\n", "    x: 0\n    c: 3\n")),
    ("a: 1\n    b: 2", "a: 1\n    x: 0\n    b: 2", YAML.replace("        b: 2\n", "        x: 0\n        b: 2\n")),
    ("c: 3\n", "c: 3\nx: 0\n", YAML.replace("    c: 3\n", "    c: 3\n    x: 0\n")),
    ("c: 3", "c: 3\n", YAML.replace("    c: 3\n", "    c: 3\n\n")),
    ("a: 1\n        b: 2", "a: 1\n        x: 0\n        b: 2", YAML.replace("        b: 2\n", "        x: 0\n        b: 2\n")),
    ("1\n        b: 2", "1\n      x: 0\n        b: 2", YAML.replace("        b: 2\n", "      x: 0\n        b: 2\n")),
    ("4", "4\n  x: 0", YAML.replace("d: 4\n", "d: 4\n  x: 0\n")),
    ("    c: 3\nd: 4", "    c: 3\n      e: 5\n\nf: 6\nd: 4", YAML.replace("d: 4", "      e: 5\n\nf: 6\nd: 4")),
], ids=["first line out", "deeper first line out", "middle line out", "a line below", "a line above", "a line at a depth shown below", "a line with its line end", "an empty line",
        "a depth the file has too, under a flat first line", "begun inside a line, the next one as the file", "begun inside a line at the margin",
        "any depth when indented as the file"])
def test_lines_put_in_and_taken_out_leave_the_others_where_they_are(search, replace, new):
    assert edit(YAML, search, replace)[:2] == (True, new)


@pytest.mark.parametrize("content, search, replace", [
    (YAML, "c: 3", "c: 3\n  x: 0"), (YAML, "a: 1\nb: 2", "a: 1\nb: 2\nx: 0"),
    ("def f():\n    return a\n", "return a", "return a\n\n\nLIMIT = 5"),
    ("class A:\n    def f(self):\n        return 1\n", "def f(self):\n    return 1", "def f(self):\n    return 1\n\ndef g(self):\n    return 2"),
    (YAML, "b: 2\n    c: 3", "b: 2\n    c: 3\ne: 5"), ("top:\n    a: 1\n    b: 2\n", "a: 1\n    b: 2", "a: 1\n    b: 2\ny: 0"),
    ("- one\n  - nested item\n- two\n", "nested item", "nested item\n- third"),
    ("def f(r):\n    for i in r:\n        x = go(i)\n    return x\n", "go(i)\nreturn x", "go(i)\nlog(i)\nreturn x"),
], ids=["a depth the edit doesn't show", "two depths written as one", "a constant or a statement", "a method or a function",
        "only the first line without its indentation", "the same, at one depth", "begun inside a line",
        "begun inside a line, the next one flat"])
def test_a_new_line_is_never_put_at_a_guessed_depth(content, search, replace):
    assert edit(content, search, replace) == (False, content, "unclear_indentation")


def test_a_longer_edit_that_fits_two_places_asks():
    content = "x:\n  a: 1\n  b: old\ny:\n  a: 1\n  b: old\n"
    ok, left, status = edit(content, "a: 1\nb: old", "a: 1\nb: new")
    assert (ok, left, status.partition(":")[0]) == (False, content, "ambiguous")


def test_spaces_around_the_edit_that_the_file_has_not_are_no_part_of_it():
    assert edit("say hello there\n", "  hello there  ", "  hi there  ")[:2] == (True, "say hi there\n")


def test_an_edit_of_the_indentation_itself_is_kept():
    assert edit("- a\n  - b\n", "  - b", "    - b")[:2] == (True, "- a\n    - b\n")


@pytest.mark.parametrize("search", ["The old way works well.", "The\nold way works\nwell.", "The old\nway\nworks well."],
                         ids=["on one line", "with as many line ends", "with other line ends"])
def test_a_wrapped_sentence_is_found_and_keeps_its_line_ends(search):
    content = "The old\nway works\nwell.\n"
    assert edit(content, search, search.replace("old", "new"))[:2] == (True, content.replace("old", "new"))


def test_two_places_are_never_settled_by_taking_the_first():
    content = "- alpha: 1\n- beta: 2\n- alpha: 1\n"
    assert edit(content, "- alpha: 1", "- alpha: 3") == (False, content, "ambiguous:1, 3")
    wrapped = "one\ntwo\n\none  two\n"
    assert edit(wrapped, "one two", "one three") == (False, wrapped, "ambiguous:1, 4")


def test_a_whole_line_counts_before_a_part_of_a_longer_one():
    assert edit("- item two\n- item\n", "- item", "- thing")[:2] == (True, "- item two\n- thing\n")


class TestInAPatch(BridgeCase):
    def test_two_places_ask_and_name_their_lines(self):
        self.put("alpha/t.md", "same\n\nsame\n")
        answer = self.sync(f"{MARK} FILE: vfs://alpha/t.md\n{MARK} TEXTEDIT\n{{{{-same}}}}{{{{+other}}}}\n{'>' * 7} REPLACE")
        [p] = answer["patches"]
        self.assertEqual((p["status"], p["resolution_type"], p["ambiguous_lines"]), ("needs_confirmation", "ambiguous_anchor", [1, 3]), p)
        self.assertEqual(self.text("alpha/t.md"), "same\n\nsame\n")

    def test_an_edit_whose_new_line_has_no_clear_place_asks_for_the_files_own_indentation(self):
        self.put("alpha/t.md", YAML)
        answer = self.sync(f"{MARK} FILE: vfs://alpha/t.md\n{MARK} TEXTEDIT\nc: 3{{{{+\n  x: 0}}}}\n{'>' * 7} REPLACE")
        [p] = answer["patches"]
        self.assertEqual((p["status"], p["new_text_helps"], "own indentation" in p["error_message"]), ("needs_confirmation", True, True), p)
        self.assertNotIn("heal_anchor", p["available_actions"], "a new SEARCH alone wouldn't place it")
        self.assertEqual(self.text("alpha/t.md"), YAML)
