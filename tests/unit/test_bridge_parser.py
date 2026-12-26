"""Which lines of a pasted patch are its markers and which are text, in the parser, in the clean-up of the chat text around
a patch, and in the browser's own splitter."""
import json

import pytest

from insetu.core.bridge.parser import parse_blocks
from insetu.core.bridge.pasted_text import find_blocks
from tests.unit.bridge_harness import END, MARK
from tests.unit.bridge_screen import node

FILE = f"{MARK} FILE: vfs://alpha/a.md"
SEP = "=" * 7
TASK = f"{MARK} TASK_MANAGE\nCOMPLETE: T1\n{END} %s"
EDIT = f"{MARK} SEARCH\nold\n{SEP}\nnew\n{END} REPLACE"


def edits(text):
    return [(b["search"], b["replace"]) for blocks in parse_blocks(text).values() for b in blocks if not b.get("malformed")]


def broken(text):
    return [b["error"] for blocks in parse_blocks(text).values() for b in blocks if b.get("malformed")]


def cells_of(text):
    """The cells the browser makes of a pasted patch."""
    return node("BridgeStore.getState().parseAndAppendCells(" + json.dumps(text) + ");\nconsole.log(JSON.stringify(BridgeStore.getState().cells.map(c => c.content)));")


def test_an_execute_line_inside_an_edit_is_text_of_the_edit():
    """A raw task or query example in the text that is edited; only REPLACE ends an edit."""
    task = TASK % "EXECUTE"
    text = f"{FILE}\n{MARK} SEARCH\nold\n{SEP}\n{task}\nnew\n{END} REPLACE\n{EDIT}"
    assert edits(text) == [("old", f"{task}\nnew"), ("old", "new")]
    assert [b["kind"] for b in find_blocks(text)] == ["SEARCH", "SEARCH"]
    assert cells_of(text) == [text.split("\n", 1)[1].rsplit(f"\n{EDIT}", 1)[0], EDIT]


def test_an_edit_closed_by_execute_is_reported_not_dropped():
    assert "Unclosed" in broken(f"{FILE}\n{EDIT}\n{MARK} SEARCH\nold\n{SEP}\nnew\n{END} EXECUTE")[0]


@pytest.mark.parametrize("closer", ["EXECUTE", "REPLACE"])
def test_an_underlined_title_after_a_patch_is_prose(closer):
    text = f"{FILE}\n{EDIT}\n\nSummary\n{SEP}\nIt works.\n\n" + TASK % closer
    assert (edits(text), broken(text)) == ([("old", "new")], [])
    assert [b["kind"] for b in find_blocks(text)] == ["SEARCH", "TASK_MANAGE"]


def test_an_underlined_title_in_a_comment_is_part_of_the_comment():
    text = f"{FILE}\n{MARK} COMMENT\nWhy\n{SEP}\nbecause.\n{EDIT}"
    assert (edits(text), broken(text)) == ([("old", "new")], [])


def test_every_edit_that_lost_its_search_line_gets_a_cell_too():
    text = f"{FILE}\n{SEP}\nnew1\n{END} REPLACE\n{EDIT}\n\nSummary\n{SEP}\nIt works.\n{EDIT}\n{SEP}\nnew2\n> > > REPLACE"
    assert edits(text) == [("", "new1"), ("old", "new"), ("old", "new"), ("", "new2")]
    assert cells_of(text) == [f"{SEP}\nnew1\n{END} REPLACE", EDIT, EDIT, f"{SEP}\nnew2\n{END} REPLACE"]


@pytest.mark.parametrize("before", ["", f"{MARK} COMMENT\nWhy.\n", "old\n"], ids=["under its header", "under its comment", "with its old text"])
def test_an_edit_that_lost_its_search_line_is_still_read(before):
    text = f"{FILE}\n{before}{SEP}\nnew\n{END} REPLACE"
    assert edits(text) == [("", "new")]
    assert [b["kind"] for b in find_blocks(text)] == ["SEARCH"]


def test_a_new_file_cut_off_before_its_end_is_reported():
    assert "Unclosed" in broken(f"{FILE}\n{SEP}\nnew")[0]
