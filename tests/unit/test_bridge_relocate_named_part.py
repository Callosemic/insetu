"""RELOCATE moves the part that SYMBOL names, or nothing. The bridge's other AST tests are in test_cartographer_and_bridge_ast.py, which is full."""

import pytest

from insetu.core.bridge.bridge_ast import apply_ast_relocate_in_memory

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
    ok, left, moved, status = apply_ast_relocate_in_memory(source, target, "vfs://alpha/p.py", "vfs://alpha/q.py", "go")
    assert (ok, status, left) == (True, "success", "") and "'OTHER'" in moved and "'TOP'" in moved
    ok, *_, why = apply_ast_relocate_in_memory("", target, "vfs://alpha/p.py", "vfs://alpha/q.py", "go")
    assert not ok and "not found" in why
