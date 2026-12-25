"""Finding a named part of a file: the lookup that query packs, cartographer.extract and RELOCATE share."""

from unittest.mock import patch

import pytest

from insetu.core.languages import SUPPORTED_SYMBOL_EXTENSIONS, extract_symbol_source_slice, get_language_provider

JS = """class Left {
    render() {
        return 'LEFT';
    }
}

export class Right {
    static get title() { return 'T'; }

    /** Draws. */
    async render() {
        const t = `${this.a ? `<b>${this.b}</b>` : ''}`;
        return 'RIGHT' + t;
    }
}

export const store = make((set) => ({
    load() {
        set({ a: 1 });
    },
    save: async (text, options = {}) => {
        set({ text, ...options });
    },
}));

function load() {
    return helper(1);
}

helper(2);
"""
HARD_BODY = """class Count {
    size(n) {
        const s = n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`;
        return s;
    }
}
"""
ONE_LINE = "export class One { go() { return 1; } }\n\nclass Half { go() {\n        return 1;\n    }\n}\n"
NESTED = """export const store = make({
    first: () => {
        const local = {
            a: 1,
        };
        return {
            render() {
                draw(local);
            },
            onDone: () => {
                stop();
            },
        };
    },
    any: (items) => items.some(Boolean),
    render() {
        return 'STORE';
    },
    last: (items) => items.at(-1),
});

export class Box {
    first() {
        return {
            render() {
                draw();
            },
        };
    }
    render() {
        return 'BOX';
    }
}
"""
TSX = """class Foo {
    render() {
        return 'FOO';
    }
}

export class Bar extends React.Component<Props> {
    draw(): string {
        return 'BAR';
    }
    close = (now: boolean): void => {
        shut(now);
    };
}
"""
TS = """export class Api {
    private fetch(id: string): User {
        return get(id as Key);
    }
}
"""
ENDS = """export class Api {
    load(id: string): { ok: boolean } {
        return { ok: has(id as Key) };
    }
}

export const store = make({
    none: (wide) => wide ? { size: 1 } : null,
    pick: (wide) => wide ? { size: 1 } : {
        size: 2,
    },
});
"""
PY = """class A:
    def go(self):
        return 'METHOD'

    def only(self):
        return 'ONLY'


# How far.
REACH = 3
LOW, HIGH = 1, 2
TABLE = {}
TABLE[REACH] = LOW


def go():
    return 'TOP'
"""
RUST = """impl A {
    fn run() -> i32 {
        1
    }
    fn only() -> i32 {
        3
    }
}

fn run() -> i32 {
    2
}
"""
MD = "# G\n\n## 1. House rules first\n\nHOUSE\n\n## Rules\n\nRULES\n\n### 9.4 Files and more\n\nFILES\n"
FILES = {"p.js": JS, "nested.js": NESTED, "hard.js": HARD_BODY, "one.js": ONE_LINE, "p.tsx": TSX, "api.ts": TS, "ends.ts": ENDS, "a.py": PY, "a.rs": RUST, "g.md": MD}


def _span(file, name):
    """(first line, last line) of the part with that name, or None."""
    got = extract_symbol_source_slice(f"vfs://alpha/{file}", FILES[file], name)
    if got is None:
        return None
    assert got["source"] == "\n".join(FILES[file].splitlines()[got["start_line"] - 1:got["end_line"]]), "the text is those lines"
    return got["start_line"], got["end_line"]


@pytest.fixture(params=["with the JavaScript parser", "without it"])
def either_way(request):
    """tree-sitter is an optional install, so what holds with it has to hold without it."""
    if request.param == "without it":
        with patch("insetu.core.languages.javascript._get_js_ts_parser", return_value=None):
            yield
    else:
        pytest.importorskip("tree_sitter_javascript")
        yield


@pytest.mark.parametrize("file, name, lines", [
    ("p.js", "Right.render", (10, 14)),
    ("p.js", "Right.title", (8, 8)),
    ("p.js", "store.load", (18, 20)),
    ("p.js", "store.save", (21, 23)),
    ("p.tsx", "Bar.draw", (8, 10)),
    ("p.tsx", "Bar.close", (11, 13)),
    ("api.ts", "Api.fetch", (2, 4)),
    ("ends.ts", "Api.load", (2, 4)),
    ("ends.ts", "store.none", (8, 8)),
    ("ends.ts", "store.pick", (9, 11)),
    ("nested.js", "store.any", (15, 15)),
    ("nested.js", "store.render", (16, 18)),
    ("nested.js", "store.last", (19, 19)),
    ("nested.js", "Box.render", (30, 32)),
])
def test_a_javascript_member_comes_from_the_owner_that_was_named(either_way, file, name, lines):
    """Another class's member of the same name never comes instead."""
    assert _span(file, name) == lines


def test_a_javascript_member_ends_where_the_parser_says():
    """The text rule stops too early in a body like this one, so the parser decides when there is one."""
    pytest.importorskip("tree_sitter_javascript")
    assert _span("hard.js", "Count.size") == (2, 5)


@pytest.mark.parametrize("file, name", [
    ("p.js", "Rihgt.render"),
    ("p.js", "Right.nope"),
    ("p.js", "helper"),
    ("p.js", "store.set"),
    ("one.js", "One.go"),
    ("one.js", "Half.go"),
    ("nested.js", "store.onDone"),
    ("nested.js", "local"),
    ("p.js", "Right."),
    ("a.py", "A."),
    ("a.rs", "()"),
], ids=["no such owner", "no such member", "only called", "only called inside the owner", "shares its line with the class", "starts on the class's line",
        "inside another member", "inside a function", "no member named", "no member named, python", "no name, rust"])
def test_a_part_that_cannot_be_cut_out_is_not_found(either_way, file, name):
    """A wrong or empty answer here makes RELOCATE cut other code, or report a move it didn't make."""
    assert _span(file, name) is None


def _parts(file, name):
    uri = f"vfs://alpha/{file}"
    return [(part["symbol"], part["start_line"], part["end_line"]) for part in get_language_provider(uri).extract_symbol_slices(uri, FILES[file], name)]


@pytest.mark.parametrize("file, name, parts", [
    ("a.py", "go", [("go", 16, 17), ("A.go", 2, 3)]),
    ("a.py", "REACH", [("REACH", 9, 10)]),
    ("a.py", "HIGH", [("HIGH", 11, 11)]),
    ("a.py", "only", [("A.only", 5, 6)]),
    ("a.rs", "run", [("run", 10, 12), ("run", 2, 4)]),
    ("p.js", "load", [("load", 26, 28), ("store.load", 18, 20)]),
    ("p.js", "render", [("Left.render", 2, 4), ("Right.render", 10, 14)]),
    ("p.js", "save", [("store.save", 21, 23)]),
    ("g.md", "files", [("9.4 Files and more", 11, 13)]),
    ("g.md", "ules", [("1. House rules first", 3, 5), ("Rules", 7, 13)]),
], ids=["python", "python constant", "python constant beside another", "python method", "rust", "javascript", "javascript methods",
        "javascript store action", "part of a heading", "part of two headings"])
def test_a_bare_name_is_every_part_with_that_name_top_level_first(either_way, file, name, parts):
    assert _parts(file, name) == parts


@pytest.mark.parametrize("file, name", [("a.py", "go"), ("a.rs", "run"), ("p.js", "load"), ("g.md", "Rules")])
def test_a_single_answer_is_the_first_of_all_the_parts(file, name):
    """cartographer.extract and the stale-comment check take one answer, so the order decides which."""
    assert _span(file, name) == _parts(file, name)[0][1:]


@pytest.mark.parametrize("ext", sorted({*SUPPORTED_SYMBOL_EXTENSIONS, ".md"}))
def test_every_language_answers_both_ways(ext):
    """A name nobody has: an empty list and None, from the same contract, with nothing to check for first."""
    provider = get_language_provider(f"vfs://alpha/x{ext}")
    assert (provider.extract_symbol_slices("x", "x", "nope"), provider.extract_symbol_slice("x", "x", "nope")) == ([], None)


@pytest.mark.parametrize("name, lines", [("Rules", (7, 13)), ("9_4_files_and_more", (11, 13)), ("house", (3, 6))], ids=["exact", "slug", "part of a title"])
def test_a_heading_is_matched_by_its_text_then_its_slug_then_a_part_of_it(name, lines):
    got = extract_symbol_source_slice("vfs://alpha/g.md", MD, name)
    assert got and got["source"].split("\n")[0] == MD.splitlines()[lines[0] - 1]
    assert ("RULES" in got["source"], "HOUSE" in got["source"]) == (name == "Rules", name == "house")


@pytest.mark.parametrize("file", FILES)
def test_the_lookup_takes_every_name_that_scope_boundaries_lists(file):
    """A search prints these names, so each has to bring its own lines back."""
    listed = get_language_provider(f"vfs://alpha/{file}").scope_boundaries(f"vfs://alpha/{file}", FILES[file])
    assert listed
    for part in listed:
        first, last = _span(file, part["name"])
        assert first <= part["start_line"] <= part["end_line"] <= last, part["name"]
