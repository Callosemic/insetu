"""RELOCATE moves the one part that SYMBOL names, or nothing: it only adds to the target, never replaces what is there,
and asks when two parts fit. The bridge's older AST tests are in test_cartographer_and_bridge_ast.py, which is full."""

import pytest

from insetu.core.bridge.bridge_ast import apply_ast_relocate_in_memory
from tests.unit.bridge_harness import BridgeCase, directive, file_patch

SOURCE = """import { helper } from './h.js';

class Left {
    render() {
        return 'LEFT';
    }
}

class Right {
    render() {
        return 'RIGHT';
    }
    draw() {
        const inner = () => {
            return 'INNER';
        };
        return inner();
    }
}

function draw() {
    return 'TOP';
}

helper(1);
"""
TARGET = """class Other {
    render() {
        return 'OTHER';
    }
}
"""


def _relocate(symbol, target=TARGET):
    return apply_ast_relocate_in_memory(SOURCE, target, "vfs://alpha/p.js", "vfs://alpha/q.js", symbol)


def _move(source, target, symbol, ext="md"):
    return apply_ast_relocate_in_memory(source, target, f"vfs://alpha/s.{ext}", f"vfs://alpha/t.{ext}", symbol)


def test_relocate_moves_the_member_of_the_class_that_was_named():
    ok, source, target, _ = _relocate("Right.render")
    assert ok and "'LEFT'" in source and "'RIGHT'" not in source
    assert "'RIGHT'" in target and "'OTHER'" in target, "another class's member of that name in the target stays"


@pytest.mark.parametrize("symbol", ["helper", "Rihgt.render", "inner"], ids=["only called", "no such class", "inside a method"])
def test_relocate_refuses_a_name_the_file_does_not_define(symbol):
    ok, source, target, _ = _relocate(symbol)
    assert (ok, source, target) == (False, SOURCE, TARGET)


def test_relocate_asks_which_one_when_a_name_fits_several():
    ok, source, target, why = _relocate("render")
    assert (ok, source, target) == (False, SOURCE, TARGET)
    assert "Left.render" in why and "Right.render" in why


@pytest.mark.parametrize("symbol, moved", [("draw", "'TOP'"), ("Right.draw", "'INNER'")], ids=["the function's", "the method's"])
def test_relocate_takes_the_part_whose_full_name_was_written(symbol, moved):
    """A top-level function has no longer name, so its own name has to be enough while a method shares it."""
    ok, source, target, _ = _relocate(symbol)
    assert ok and moved in target and moved not in source and {"'TOP'", "'INNER'"} - {moved} <= {w for w in ("'TOP'", "'INNER'") if w in source}


def test_relocate_leaves_a_method_that_only_shares_the_name():
    """The target's Other.go is not the go that arrives, and its being there doesn't mean the move is done."""
    source, target = "def go():\n    return 'TOP'\n", "class Other:\n    def go(self):\n        return 'OTHER'\n"
    ok, left, moved, status = _move(source, target, "go", "py")
    assert (ok, status, left) == (True, "success", "") and "'OTHER'" in moved and "'TOP'" in moved
    ok, *_, why = _move("", target, "go", "py")
    assert not ok and "not found" in why


@pytest.mark.parametrize("ours, theirs, symbol", [
    ("Rules", "House Rules", "Rules"), ("Má", "Mạ", "ma"), ("c", "C++", "c"), ("# of items", "of items", "# of items"),
    ("Rules, and more", "Rules", "## Rules, and more"), ("[Draft] Notes", "[Draft] Plans", "[Draft] Notes"), ("Setup", "[Setup] Windows", "Setup"),
], ids=["part of a heading", "same slug", "same slug, signs", "a # in the heading", "before a comma", "a shared tag", "a tag, not an ID"])
def test_relocate_adds_a_section_beside_one_with_a_like_heading(ours, theirs, symbol):
    ok, left, moved, why = _move(f"# D\n\n## {ours}\n\nmine\n", f"# T\n\n## {theirs}\n\nhouse\n", symbol)
    assert (ok, "mine" in left, "mine" in moved, "house" in moved) == (True, False, True, True), why


@pytest.mark.parametrize("symbol", ["[T1] House Rules", "## [t1] house rules", "t1_house_rules", "T1", "[T1]"])
def test_relocate_finds_a_section_by_heading_slug_or_id(symbol):
    text = "# Doc\n\n## [T10] Later rules\n\nlater\n\n## [T1] House Rules\n\nhouse\n"
    assert _move(text, "", symbol) == (True, "# Doc\n\n## [T10] Later rules\n\nlater\n", "## [T1] House Rules\n\nhouse\n", "success")


@pytest.mark.parametrize("symbol", ["Rules", "House_Rules"], ids=["part of it", "its slug, other case"])
def test_relocate_names_the_heading_that_was_probably_meant(symbol):
    ok, *_, why = _move("## House Rules\n", "", symbol)
    assert not ok and "Did you mean 'House Rules'" in why


def test_in_markdown_one_move_takes_one_heading_commas_included():
    source, rest = "# D\n\n## Rules, Limits\n\nboth\n\n## Rules\n\nr\n\n## Limits\n\nl\n", "# D\n\n## Rules\n\nr\n\n## Limits\n\nl\n"
    assert _move(source, "", "Rules, Limits") == (True, rest, "## Rules, Limits\n\nboth\n", "success")
    for again in ("Rules, Limits", "## Rules, Limits"):  # sent twice: done already, and the separate sections stay
        assert _move(rest, "## Rules, Limits\n\nboth\n", again) == (True, rest, "## Rules, Limits\n\nboth\n", "idempotent")
    ok, left, moved, why = _move(rest, "# T\n", "Rules, Limits")
    assert (ok, left, moved) == (False, rest, "# T\n") and "one heading" in why


def test_in_code_a_list_moves_together_or_not_at_all():
    source = "def foo():\n    return 1\n\n\ndef bar():\n    return 2\n"
    assert _move(source, "", "foo, bar", "py") == (True, "", "def foo():\n    return 1\n\n\ndef bar():\n    return 2\n", "success")
    assert _move(source, "X = 1\n", "foo, nope", "py")[:3] == (False, source, "X = 1\n")


@pytest.mark.parametrize("target, symbol", [("## [T1] unrelated\n", "T1"), ("## Mạ\n", "ma"), ("## House Rules\n", "Rules")], ids=["an ID", "a slug", "part of a heading"])
def test_a_move_is_already_done_only_when_the_target_has_the_whole_name(target, symbol):
    ok, *_, why = _move("# D\n\n## Other\n", target, symbol)
    assert not ok and "not found" in why


def test_relocate_asks_when_two_sections_have_the_heading():
    source = "# D\n\n## A\n\n### Notes\n\nfirst\n\n## B\n\n### Notes\n\nsecond\n"
    ok, left, moved, why = _move(source, "# T\n", "Notes")
    assert (ok, left, moved) == (False, source, "# T\n") and "5-7" in why and "11-13" in why
    nested = "# D\n\n## Setup\n\nall\n\n### Setup\n\nsteps\n"
    assert not _move(nested, "", "Setup")[0]
    assert _move(nested, "", "### Setup") == (True, "# D\n\n## Setup\n\nall\n", "### Setup\n\nsteps\n", "success"), "its #s say which"


@pytest.mark.parametrize("source, symbol, ext, left", [
    ("# D\n\n```\na\n\n\n\nb\n```\n\n## Move\n\nm\n\n## Stay\n\ns\n", "Move", "md", "# D\n\n```\na\n\n\n\nb\n```\n\n## Stay\n\ns\n"),
    ("import os\n\n\ndef a():\n    return 1\n\n\ndef go():\n    return 2\n\n\ndef b():\n    return 3\n", "go", "py",
     "import os\n\n\ndef a():\n    return 1\n\n\ndef b():\n    return 3\n"),
    ("def go():\n    return 2\n\n\ndef b():\n    return 3", "go", "py", "def b():\n    return 3"),
    ("X = 1\n\n\ndef go():\n    return 2\n\n\n", "go", "py", "X = 1\n"),
], ids=["blank lines in a sample", "between two functions", "first, no last line end", "last"])
def test_relocate_leaves_every_other_line_as_it_was(source, symbol, ext, left):
    assert _move(source, "", symbol, ext)[:2] == (True, left)


@pytest.mark.parametrize("odd", ["one\r\r\n", "one\r\n", "one\x0ctwo\n", "one\u2028two\n"], ids=["doubled return", "CRLF", "form feed", "line separator"])
def test_relocate_cuts_the_right_lines_whatever_the_line_ends(odd):
    ok, left, moved, _ = _move(f"# D\n\n## Stay\n\n{odd}\n## Move\n\nm1\nm2\n", "", "Move")
    assert (ok, left, moved) == (True, "# D\n\n## Stay\n\n" + odd.replace("\r", "") , "## Move\n\nm1\nm2\n")
    ok, left, moved, _ = _move(f"X = 1  # {odd}def go():\n    return 1\n\n\ndef b():\n    return 2\n", "", "go", "py")
    assert (ok, "def b" in left, moved) == (True, True, "def go():\n    return 1\n")


def test_a_function_is_put_above_the_decorator_that_uses_it():
    target = "import os\n\n\n@go\n@go\ndef f():\n    return 1\n"
    moved = _move("def go(fn):\n    return fn\n", target, "go", "py")[2]
    assert moved == "import os\n\n\ndef go(fn):\n    return fn\n\n\n@go\n@go\ndef f():\n    return 1\n"


@pytest.mark.parametrize("above, below", [
    ("", "@go\ndef f():\n    return 1\n"), ("X = 1   \n\n\n", "# Runs at night.\n# Twice.\n@go\ndef f():\n    return 1   \n"),
    ("X = 1   \n", ""),
], ids=["on the first line", "with its comment", "nowhere"])
def test_a_function_goes_between_the_lines_of_its_target_and_changes_none(above, below):
    go = "def go(fn):\n    return fn\n"
    lead = above.rstrip("\n") + "\n\n\n" if above else ""
    assert _move(go, above + below, "go", "py")[2] == lead + go + ("\n\n" + below if below else "")


@pytest.mark.parametrize("above", [
    'S = """\n# not a comment"""\n', "def a():\n    x = 1\n    # the end of a\n", "# About this file.\n",
], ids=["the end of a string", "a comment of the function above", "the comment that opens the file"])
def test_what_belongs_to_the_text_above_stays_there(above):
    assert _move("def go(x):\n    return x\n", above + "y = go(1)\n", "go", "py")[2] == above + "\n\ndef go(x):\n    return x\n\n\ny = go(1)\n"


def test_a_constant_goes_above_the_use_of_any_name_its_statement_brings():
    assert _move("LOW, HIGH = 1, 2\n", "print(HIGH)\n", "LOW", "py")[2] == "LOW, HIGH = 1, 2\n\n\nprint(HIGH)\n"


def test_a_move_says_which_other_names_its_statement_took_along():
    assert _move("LOW, HIGH = 1, 2\n", "", "LOW", "py")[3] == "success (with HIGH)"
    assert _move("LOW, HIGH = 1, 2\n", "", "LOW, HIGH", "py")[3] == "success"
    for source in ("MAP = {k: v for k, v in ()}\n", "MAP = OLD[k] = {}\n"):  # k is a loop's own name, or only read
        assert _move(source, "k = 5\n", "MAP", "py")[3] == "success"


class TestAMoveOnlyAdds(BridgeCase):
    """RELOCATE into a target that already has the section or symbol is refused, and nothing is written."""

    def move(self, source, target, symbol, start="s.md", end="t.md", before=()):
        self.put(f"alpha/{start}", source)
        self.put(f"alpha/{end}", target)
        answer = self.sync("\n\n".join([*before, directive("RELOCATE", FROM=f"vfs://alpha/{start}", SYMBOL=symbol, TO=f"vfs://alpha/{end}")]))
        return answer, self.text(f"alpha/{start}"), self.text(f"alpha/{end}")

    def test_what_the_target_has_is_never_replaced(self):
        foo = "def foo():\n    return 1\n"
        for source, target, symbol, start, end in (
                ("# D\n\n## Zeta\n\nnew\n", "# T\n\n## zeta\n\nold\n\n### Rules\n\nr\n", "Zeta", "s.md", "t.md"),
                ("# D\n\n## [T1] New\n\nnew\n", "# T\n\n## [T1] Old\n\nold\n", "T1", "s.md", "t.md"),
                (foo, "def foo():\n    raise NotImplementedError\n", "foo", "s.py", "t.py"),
                ("LOW, HIGH = 1, 2\n", "LOW, OTHER = 7, 8\n", "LOW", "s.py", "t.py"),
                ("LOW, HIGH = 1, 2\n", "HIGH = 9\n", "LOW", "s.py", "t.py"),
                ("class A:\n    def go(self):\n        return 1\n\n    x = 1\n", "class A:\n    def go(self):\n        return 2\n", "A.go", "s.py", "t.py"),
                ("class A:\n    def go(self):\n        return 1\n\n    x = 1\n", "def go():\n    return 2\n", "A.go", "s.py", "t.py"),
                ("fn new() -> i32 {\n    1\n}\n", "impl B {\n    fn new() -> i32 {\n        2\n    }\n}\n", "new", "s.rs", "t.rs"),
                (foo, "# T\n\n## foo\n\nprose\n", "foo", "s.py", "t.md"),
                ("# D\n\n## Rules\n\nmine\n", "class Rules:\n    x = 1\n", "Rules", "s.md", "t.py")):
            with self.subTest(symbol=symbol, target=target):
                answer, left, there = self.move(source, target, symbol, start, end)
                [p] = answer["patches"]
                self.assertEqual((p["status"], p["flags"], left, there), ("failed", ["already_there"], source, target), p)
                self.assertIn("already has", p["error_message"])

    def test_a_move_by_id_that_was_done_before_says_where_the_section_is(self):
        answer, *_ = self.move("# D\n", "# T\n\n## [T1] Rules\n\nr\n", "T1")
        [p] = answer["patches"]
        self.assertEqual((p["status"], p["new_text_helps"], "'[T1] Rules'" in p["error_message"]), ("failed", True, True), p)

    def test_from_and_to_must_be_two_files(self):
        self.put("alpha/s.py", "def go():\n    return 1\n")
        [p] = self.sync(directive("RELOCATE", FROM="vfs://alpha/s.py", SYMBOL="go", TO="vfs://alpha/s.py"))["patches"]
        self.assertEqual((p["status"], "same file" in p["error_message"], "elete" in p["error_message"]), ("failed", True, False), p)

    def test_the_card_names_what_came_along(self):
        answer, *_ = self.move("LOW, HIGH = 1, 2\n", "", "LOW", "s.py", "t.py")
        self.assertEqual(answer["patches"][0]["symbol"], "LOW (with HIGH)")

    def test_two_moves_of_one_name_never_lose_the_first(self):
        """Whatever happens to the target in between: another part leaves it, or a delete and a new file take its place."""
        self.put("alpha/a.py", "def foo():\n    return 1\n")
        away = directive("RELOCATE", FROM="vfs://alpha/t.py", SYMBOL="other", TO="vfs://alpha/o.py")
        first = directive("RELOCATE", FROM="vfs://alpha/a.py", SYMBOL="foo", TO="vfs://alpha/t.py")
        for before in ((first,), (first, away)):
            with self.subTest(before=before):
                answer, left, there = self.move("def foo():\n    return 2\n", "def other():\n    return 3\n", "foo", "s.py", "t.py", before)
                self.assertEqual((answer["status"], left, there), ("failed", "def foo():\n    return 2\n", "def other():\n    return 3\n"), answer)

    def test_an_older_copy_is_replaced_by_deleting_it_first(self):
        stub = "def foo():\n    raise NotImplementedError\n"
        for before in ((file_patch("vfs://alpha/t.py", stub.rstrip(), "X = 1"),),
                       (directive("DELETE_FILE", FILE="vfs://alpha/t.py"), file_patch("vfs://alpha/t.py", "", "X = 1"))):
            with self.subTest(before=before):
                answer, left, there = self.move("def foo():\n    return 1\n", stub, "foo", "s.py", "t.py", before)
                self.assertEqual((answer["status"], left, there), ("committed", "", "X = 1\n\n\ndef foo():\n    return 1\n"), answer)

    def test_code_goes_into_a_document_beside_what_is_there(self):
        answer, _, there = self.move("def foo():\n    return 1\n", "# T\n\n## Foo and more\n\nprose\n", "foo", "s.py")
        self.assertEqual((answer["status"], "prose" in there, "def foo" in there), ("committed", True, True), answer)
