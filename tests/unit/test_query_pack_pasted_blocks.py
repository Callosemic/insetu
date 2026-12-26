"""A web chat's pasted QUERY_CONTEXT and TEXT_SEARCH blocks bring back what was asked for, and only that."""

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from insetu.core.gather.context_assemble import heal_missing_ephemeral_quickpack
from insetu.core.gather.engine_gather import gather_bp
from tests.unit.pasted_blocks import SHOP, add, ask, hits, notes, pack, query, search, sent, text_of

SECRET = "sk-topsecret-999"


# --- #name brings the named part only ---

@pytest.mark.parametrize("asked, wanted, unwanted", [
    ("shop.py#first", ["def first(x):", "BODY_FIRST"], ["BODY_INNER", "BODY_TILL_OPEN", "max_price"]),
    ("shop.py#second", ["@staticmethod", "BODY_INNER"], ["BODY_FIRST", "BODY_TILL_OPEN"]),
    ("shop.py#Till.close", ["BODY_TILL_CLOSE"], ["BODY_TILL_OPEN", "CLASS_BODY", "BODY_FIRST"]),
    ("shop.py#Till", ["CLASS_BODY", "BODY_TILL_OPEN", "BODY_TILL_CLOSE"], ["BODY_FIRST"]),
    ("shop.py#LIMIT", ["# Highest price we accept.", '"max_price": 10,', "}"], ["BODY_FIRST"]),
    ("docs/guide.md#9.4 Files and the Recovery Path", ["TEXT_NINE_FOUR"], ["TEXT_RULES", "TEXT_LAST"]),
], ids=["function", "decorated", "method", "class", "constant", "heading_with_spaces"])
def test_a_named_part_comes_without_the_rest_of_its_file(shop, asked, wanted, unwanted):
    qp, text = pack(query(f"vfs://alpha/{asked}"))
    assert [w for w in wanted if w not in text] == []
    assert [u for u in unwanted if u in text] == [], "more of the file came than was asked for"
    assert qp["files"] == [f"vfs://alpha/{asked.split('#')[0]}"], "files stay plain file URIs, which the pack's card reads"
    assert sent(text) == [asked], "the pack must say which part this is"


def test_several_parts_of_one_file_each_come_once(shop):
    _, text = pack(query("vfs://alpha/shop.py#first", "vfs://alpha/shop.py#Till.open", "vfs://alpha/shop.py#first"))
    assert (text.count("BODY_FIRST"), text.count("BODY_TILL_OPEN"), text.count("BODY_TILL_CLOSE")) == (1, 1, 0)


def test_a_plain_file_line_still_brings_the_whole_file_once(shop):
    qp, text = pack(query("vfs://alpha/shop.py", "vfs://alpha/shop.py#first"))
    assert SHOP.strip() in text and text.count("BODY_FIRST") == 1
    assert qp["files"] == ["vfs://alpha/shop.py"]


def test_a_context_file_saved_in_parts_comes_whole_by_its_plain_name(shop):
    ctx, uri = gather_bp.get_context("default"), "ctx://contexts/long_context.txt"
    entry = ctx.compile_context(base_uri=uri, header_block="HEAD\n", text_blocks=["PART_A " + "a " * 200000, "PART_B " + "b " * 200000],
                                files=[], meta={"type": "gather"}, is_ephemeral=True)
    ctx.sync_vfs_barrier()
    ctx.save_manifest({uri: entry}, is_full_compile=False)
    assert len(entry["chunks"]) > 1, "the file must come in parts for this test to mean anything"
    _, text = pack(query(uri))
    assert "PART_A" in text and "PART_B" in text, notes(text)


def test_packs_made_in_the_same_second_keep_their_own_names(shop):
    with patch("time.time", return_value=1_800_000_000.0):
        first, second = pack(query("vfs://alpha/shop.py#first"))[0], pack(query("vfs://alpha/shop.py#second"))[0]
    assert first["base_filename"] != second["base_filename"]
    assert "BODY_FIRST" in text_of(first)


@pytest.mark.parametrize("pinned", ["alpha", 5, {"alpha": 1}, ["alpha", 5]], ids=["a name", "a number", "an object", "a list with a number"])
def test_pinned_repositories_that_are_not_a_list_of_names_are_refused(shop, pinned):
    """A bare name used to search every repository."""
    resp = ask(search("shared_key"), pinned_repos=pinned)
    assert resp.status_code == 400 and "pinned_repos" in resp.get_json()["error"]


# --- a line asked for is answered, with its content or with why not ---

BIG = "class Big:\n" + "".join(f"    def m{i:02d}(self):\n        return {i}\n\n" for i in range(60))


@pytest.mark.parametrize("asked, said, brought, not_brought", [
    ("vfs://alpha/shop.py#frist", ["frist", "first", "Till.close"], [], ["BODY_FIRST"]),
    ("vfs://alpha/big.py#Big.nope", ["Big.nope", "Big.m00", "Big.m59"], [], ["return 7"]),
    ("vfs://alpha/a.rs#()", ["a.rs"], [], ["fn go"]),
    ("vfs://alpha/gone.py", ["gone.py"], [], []),
    ("ctx://contexts/gone_context.txt", ["gone_context.txt"], [], ["GENESIS"]),
    ("vfs://alpha/old/shop.py#first", ["vfs://alpha/old/shop.py", "vfs://alpha/shop.py"], [], []),
    ("vfs://beta/shop.py#first", ["vfs://beta/shop.py", "vfs://alpha/shop.py"], [], []),
    ("vfs://alpha/prices.yaml#pear", ["prices.yaml#pear", "whole"], ["apple: 1", "pear: 2"], []),
    ("vfs://alpha/broken.py#ok", ["broken.py#ok"], [], ["def bad"]),
    ("vfs://alpha/empty.py", ["empty.py", "empty"], [], []),
    ("- vfs://alpha/prices.yaml", ["prices.yaml"], [], ["apple: 1"]),
    ("msg://msg_a1b2c3d4e5f6", ["msg_a1b2c3d4e5f6"], [], []),
    ('{"kind": "symbol_def", "name": "first"}', ["symbol_def"], [], []),
], ids=["no such name", "every name the file has", "no name in it", "no such file", "no such context file", "like-named file",
        "like-named file in another repository", "cannot be cut", "does not parse", "empty", "dropped", "message", "json"])
def test_what_does_not_come_as_asked_gets_a_note(shop, asked, said, brought, not_brought):
    """The rest of the pack still comes, and one line of the notes at the top holds all of `said`."""
    add(shop, {"broken.py": "def ok():\n    return 1\n\ndef bad(:\n", "empty.py": "", "big.py": BIG, "a.rs": "fn go() {\n}\n"})
    _, text = pack(query(asked, "vfs://alpha/shop.py#second"))
    assert any(all(w.lower() in ln.lower() for w in said) for ln in notes(text)), notes(text)
    assert [w for w in brought if w not in text] == [] and [w for w in not_brought if w in text] == []
    assert "BODY_INNER" in text


@pytest.mark.parametrize("line, parts", [
    ("1. vfs://alpha/shop.py#first", ["shop.py#first"]),
    ("File: vfs://alpha/shop.py#first", ["shop.py#first"]),
    ("add: vfs://alpha/shop.py#first", ["shop.py#first"]),
    ("vfs://alpha/shop.py#first, vfs://alpha/shop.py#second", ["shop.py#first", "shop.py#second"]),
    ("`vfs://alpha/shop.py#first`, `vfs://alpha/shop.py#second`", ["shop.py#first", "shop.py#second"]),
    ("`vfs://alpha/shop.py#first` and `vfs://alpha/shop.py#second`", ["shop.py#first", "shop.py#second"]),
    ("vfs://alpha/shop.py#first,", ["shop.py#first"]),
    ("'vfs://alpha/shop.py#first'", ["shop.py#first"]),
    ("vfs://alpha/shop.py # the shop module", ["shop.py"]),
    ("vfs://alpha/marks.md#`>>>`", ["marks.md#`>>>`"]),
    ("`vfs://alpha/marks.md#`>>>``", ["marks.md#`>>>`"]),
    ("vfs://alpha/marks.md#The 'end'", ["marks.md#The 'end'"]),
    ("vfs://alpha/marks.md#The `vfs://` form", ["marks.md#The `vfs://` form"]),
    ("`vfs://alpha/marks.md#The `vfs://` form`, vfs://alpha/shop.py#first", ["marks.md#The `vfs://` form", "shop.py#first"]),
], ids=["numbered", "after a word", "add", "two with a comma", "two in backticks", "two in backticks with a word between", "a comma after it", "in quotes", "a remark is not a name",
        "a heading that ends in a backtick", "that heading in backticks", "a heading that ends in a quote",
        "a heading with a path in it", "that heading in backticks, and another path"])
def test_a_path_and_name_are_read_as_written_wherever_they_stand_on_the_line(shop, line, parts):
    add(shop, {"marks.md": "# M\n\n## `>>> REPLACE`\n\nONE\n\n## `>>>`\n\nTWO\n\n## The 'end' of it\n\nTHREE\n\n## The 'end'\n\nFOUR\n\n## The `vfs://` form\n\nFIVE\n"})
    assert sent(pack(query(line))[1]) == parts


def test_the_code_index_comes_as_a_tree_of_file_names(shop):
    _, text = pack(query("vfs://alpha/CODE_INDEX.md"))
    assert "shop.py" in text and "INDEX_LINE" not in text


# --- a name the file has more than once ---

def _class(name, method, lines):
    return f"class {name}:\n    def {method}(self):\n" + f"        x = '{name}'\n" * lines + "\n\n"


@pytest.mark.parametrize("asked, brought", [
    ("twice.md#Tests", ["twice.md#Tests", "twice.md#Tests"]),
    ("twice.rs#new", ["twice.rs#new", "twice.rs#new"]),
    ("twice.py#A.x", ["twice.py#A.x", "twice.py#A.x"]),
    ("twice.py#go", ["twice.py#go", "twice.py#A.go", "twice.py#B.go"]),
    ("twice.js#go", ["twice.js#go", "twice.js#A.go", "twice.js#store.go"]),
], ids=["headings", "two impl blocks", "getter and setter", "a function and two methods", "a function, a method and a store action"])
def test_every_part_with_the_name_comes_under_its_full_name(shop, asked, brought):
    add(shop, {
        "twice.md": "# T\n\n## Tests\n\nONE\n\n## Other\n\n## Tests\n\nTWO\n",
        "twice.rs": "impl A {\n    fn new() {\n        1\n    }\n}\n\nimpl B {\n    fn new() {\n        2\n    }\n}\n",
        "twice.py": "class A:\n    @property\n    def x(self):\n        return 1\n\n    @x.setter\n    def x(self, v):\n        self.v = v\n\n"
                    "    def go(self):\n        return 2\n\n\n" + _class("B", "go", 1) + "def go():\n    return 3\n",
        "twice.js": "class A {\n    go() {\n        a();\n    }\n}\n\nconst store = make({\n    go: () => {\n        b();\n    },\n});\n\nfunction go() {\n    c();\n}\n",
    })
    _, text = pack(query(f"vfs://alpha/{asked}"))
    assert sorted(sent(text)) == sorted(brought)
    assert any(asked in ln and str(len(brought)) in ln.replace(asked, "") for ln in notes(text)), "a note says how many there are"


@pytest.mark.parametrize("asked, brought", [("many.py#go", []), ("many.py#run", ["many.py#run"]), ("many.py#A.go", ["many.py#A.go"]),
                                            ("many.py#D.x", ["many.py#D.x", "many.py#D.x"])],
                         ids=["only methods", "a function that has no longer name", "asked by its full name", "two parts with one full name"])
def test_parts_with_one_name_that_come_to_over_300_lines_are_listed_instead(shop, asked, brought):
    add(shop, {"many.py": _class("A", "go", 160) + _class("B", "go", 160) + _class("C", "run", 160) + "def run():\n" + "    y = 1\n" * 160
              + "\n\n" + _class("D", "x", 160) * 2})
    _, text = pack(query(f"vfs://alpha/{asked}"))
    assert sent(text) == brought
    if asked in ("many.py#go", "many.py#run"):
        names = ["A.go", "B.go"] if asked.endswith("go") else ["C.run", "run (lines 493-653)"]
        assert any(all(n in ln for n in names) for ln in notes(text)), notes(text)


def test_a_block_of_dashes_is_a_list_and_one_dash_is_a_drop(shop):
    assert sent(pack(query("- vfs://alpha/shop.py#first", "- vfs://alpha/shop.py#second"))[1]) == ["shop.py#first", "shop.py#second"]
    assert ask(query("- vfs://alpha/prices.yaml")).status_code == 404, "nothing was asked for"


@pytest.mark.parametrize("asked, term, brought", [
    (["shop.py#Till.close", "shop.py#Till"], "BODY_TILL_OPEN", ["shop.py#Till"]),
    (["shop.py#second"], "BODY_INNER", ["shop.py#second"]),
    (["store.js#store.go"], "OTHER", ["store.js#store"]),
], ids=["both asked for", "the search finds the same part", "the search adds the part around it"])
def test_a_part_inside_another_part_is_not_sent_twice(shop, asked, term, brought):
    add(shop, {"store.js": "const store = make({\n    go: () => {\n        GO();\n    },\n    other: OTHER,\n});\n"})
    _, text = pack(query(*[f"vfs://alpha/{a}" for a in asked]) + search(term), pinned_repos=["alpha"])
    assert sent(text) == brought


@pytest.mark.parametrize("text, changed", [
    (query("vfs://alpha/keys.py#login", "vfs://alpha/whole.py"), ["vfs://alpha/keys.py#login", "vfs://alpha/whole.py"]),
    (search("find_me"), ["vfs://alpha/keys.py#login"]),
    (query("vfs://alpha/keys.md#Token"), []),
    (search("find_heading"), []),
    (query(f"vfs://alpha/{SECRET}.md"), []),
], ids=["query", "search", "in a heading that was asked for", "in a heading that a search prints", "in a file name"])
def test_no_secret_reaches_the_pack_and_the_changed_parts_are_named(shop, text, changed):
    """A changed part no longer matches its file, so whoever patches from it has to know."""
    add(shop, {
        "keys.py": f"def login():\n    key = '{SECRET}'\n    return find_me(key)\n",
        "whole.py": f"key = '{SECRET}'\n",
        "keys.md": f"# Keys\n\n## Token {SECRET}\n\nfind_heading\n",
        f"{SECRET}.md": "# Named\n\nplain\n",
    })
    with patch("insetu.core.system.security_io.collect_workspace_secrets", return_value=[SECRET]):
        _, got = pack(text)
    assert SECRET not in got and len(sent(got)) >= 1
    assert not changed or any("crub" in ln and all(c in ln for c in changed) for ln in notes(got))


def test_only_fifty_lines_and_fifty_terms_are_read_and_the_rest_are_named(shop):
    add(shop, {f"f{i:02d}.py": f"def fn_{i:02d}():\n    return 'BODY_{i:02d}'\n" for i in range(52)})
    _, text = pack(query(*[f"vfs://alpha/f{i:02d}.py#fn_{i:02d}" for i in range(52)]))
    assert [i for i in range(50) if f"BODY_{i:02d}" not in text] == []
    assert [i for i in (50, 51) if f"f{i}.py#fn_{i}" not in text or f"BODY_{i}" in text] == []
    _, text = pack(search(*[f"BODY_{i:02d}" for i in range(52)]))
    assert "BODY_49: 1" in text and "BODY_50: " not in text and any("BODY_50" in ln and "BODY_51" in ln for ln in text.splitlines())


# --- TEXT_SEARCH from a paste ---

def test_a_pasted_text_search_lists_every_line_under_the_part_it_sits_in(shop):
    _, text = pack(search("shared_key", "first", "no_such_term_zz"), pinned_repos=["alpha"])
    assert {k for k, v in hits(text).items() if any("shared_key" in x for x in v)} == {
        "vfs://alpha/shop.py#second", "vfs://alpha/shop.py#Till", "vfs://alpha/shop.py#Till.close",
        "vfs://alpha/docs/guide.md#Guide", "vfs://alpha/docs/guide.md#9.4 Files and the Recovery Path",
    }
    assert re.search(r"no_such_term_zz\W+0 lines", text), "a term with no hits still gets its line"


@pytest.mark.parametrize("line, found", [
    ("* `term_x`", "term_x = 1"), ("-\u00a0term_x", "term_x = 1"), ("--term-y", "'--term-y'"), ("_term_z", "_term_z = 3"),
], ids=["bullet and backticks", "dash and a hard space", "two dashes belong to it", "underscore belongs to it"])
def test_a_term_is_read_without_its_bullet_and_with_its_own_marks(shop, line, found):
    add(shop, {"t.py": "term_x = 1\nY = '--term-y'\nZ = '-term-y'\n_term_z = 3\nmyterm_z = 4\n"})
    listed = [ln.split(": ", 1)[1] for lines in hits(pack(search(line), pinned_repos=["alpha"])[1]).values() for ln in lines]
    assert len(listed) == 1 and found in listed[0]


@pytest.mark.parametrize("file, code, defined", [
    ("d.py", "def term_x():\n    return 1\n", [1]),
    ("d.py", "@deco\ndef term_x():\n    \"\"\"term_x says hi.\"\"\"\n    return 1\n", [2]),
    ("d.py", "def term_x():\n    return term_x()\n", [1]),
    ("d.py", "term_x = 1\n", [1]),
    ("d.py", "term_x == 1\n", []),
    ("d.py", "# term_x is made below\n# def term_x(): old\nY = 1\n\n\ndef f():\n    # term_x is read here\n    raise ValueError('no def term_x here')\n", []),
    ("d.yaml", "# term_x is set below\nterm_x: 1\n", []),
    ("d.js", "class A {\n    /** Shuts. */\n    term_x() {\n        return this.term_x();\n    }\n}\n", [3]),
    ("d.md", "# How term_x works\n\nterm_x is good.\n", []),
], ids=["function", "decorated, named in its docstring", "called on its first line", "constant", "comparison", "comments and a string",
        "yaml comment", "javascript method under a comment", "heading that mentions it"])
def test_defined_marks_the_line_that_defines_the_term_and_no_other(shop, file, code, defined):
    add(shop, {file: code})
    lines = [ln for found in hits(pack(search("term_x"), pinned_repos=["alpha"])[1]).values() for ln in found]
    assert len(lines) == sum("term_x" in ln for ln in code.splitlines())
    assert [int(ln.split()[0]) for ln in lines if " DEFINED: " in ln] == defined


def test_defined_matches_a_name_the_way_the_search_does(shop):
    """`.`, `/` and `_` are the same to a search, so `term.x` finds term_x and marks where it is defined."""
    add(shop, {"d.py": "def term_x():\n    return 1\n"})
    assert hits(pack(search("term.x"), pinned_repos=["alpha"])[1]) == {"vfs://alpha/d.py#term_x": ["1 DEFINED: def term_x():"]}


def test_a_search_carries_the_whole_function_around_each_hit(shop):
    """The hit is in a function inside `second`; `second` comes whole, once. A class isn't carried
    for a hit in its body, and a heading brings its own text, not its subsections."""
    _, text = pack(search("shared_key", "BODY_INNER"), pinned_repos=["alpha"])
    assert sorted(sent(text)) == ["docs/guide.md#9.4 Files and the Recovery Path", "docs/guide.md#Guide", "shop.py#Till.close", "shop.py#second"]
    assert "@staticmethod" in text and "return inner()" in text and "TEXT_HOUSE" not in text


def test_every_name_a_search_prints_brings_its_lines_back(shop):
    """Each printed name, asked for alone, has to bring the lines that were listed under it."""
    add(shop, {
        "panels.js": "class Left {\n    render() {\n        return 1;\n    }\n}\n\nclass Right {\n    render() {\n        return shared_key;\n    }\n}\n",
        "twice.md": "# T\n\n## Tests\n\nplain\n\n## Tests\n\nTEXT_TWO shared_key\n\n## Kernel `vfs://alpha/x` layer\n\nTEXT_LINK shared_key\n"
                    "\n## `=== x`\n\nplain\n\n## `===`\n\nTEXT_MARK shared_key\n",
        "two.rs": "impl A {\n    fn top() -> i32 {\n        2\n    }\n}\n\nfn top() -> i32 {\n    shared_key()\n}\n\n#[cfg(unix)]\nfn os() {\n    1\n}\n#[cfg(windows)]\nfn os() {\n    shared_key()\n}\n",
        "same.py": "class A:\n    def go(self):\n        return 1\n\n    @property\n    def x(self):\n        return 1\n\n    @x.setter\n"
                   "    def x(self, v):\n        self.v = 'SETTER shared_key'\n\n    @mark('shared_key')\n    def marked(self):\n        return 1\n\n\ndef go():\n    return 'TOP shared_key'\n",
    })
    printed = {k: v for k, v in hits(pack(search("shared_key"), pinned_repos=["alpha"])[1]).items() if "#" in k}
    assert {f"vfs://alpha/{name}" for name in (
        "panels.js#Right.render", "twice.md#Tests", "twice.md#Kernel `vfs://alpha/x` layer", "twice.md#`===`",
        "same.py#A.x", "same.py#go", "same.py#A.marked", "two.rs#top", "two.rs#os")} <= set(printed)
    for name, lines in printed.items():
        back = pack(query(name))[1]
        assert [ln for ln in lines if ln.split(": ", 1)[1] not in back] == [], name


def test_a_vendored_hit_brings_its_line_and_nothing_to_ask_for(shop):
    """Vendored files aren't in the topology, so a name in one couldn't be asked back."""
    add(shop, {"static/vendor/lib.js": "function lib() {\n    return 'vendored_word';\n}\n"})
    _, text = pack(search("vendored_word"), pinned_repos=["alpha"])
    assert list(hits(text)) == ["vfs://alpha/static/vendor/lib.js"] and "function lib" not in text
    assert re.search(r"vendor/lib\.js \(.*vendored.*\)", text), "the line says why the file can't be asked for"


def test_functions_go_in_smallest_first_and_are_never_cut(shop):
    """200,000 tokens is the assumed window, so sources may take 20,000 tokens, about 80 KB."""
    def body(name, kb):
        return f"def {name}():\n    needle_word = 1\n" + "    pad = 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'\n" * (kb * 1024 // 60) + f"    return 'END_{name}'\n"
    add(shop, {
        "sizes.py": "\n\n".join([body("huge", 90), body("wide", 60), body("large", 45), body("medium", 30), body("small", 1)]),
        "flood.yaml": "flood_word: 1\n" * 3000,
    })
    with patch("insetu.core.gather.text_search._resolve_default_token_budget", return_value=100000):  # insetu's own model, not the web chat's
        _, text = pack(search("needle_word"), pinned_repos=["alpha"])
        lines = hits(pack(search("flood_word"), pinned_repos=["alpha"])[1])["vfs://alpha/flood.yaml"]
    assert 500 < len(lines) < 1500, "the lines keep to 10,000 tokens"
    assert sent(text) == ["sizes.py#small", "sizes.py#medium", "sizes.py#large"]
    assert [n for n in ("small", "medium", "large", "wide", "huge") if f"END_{n}" in text] == ["small", "medium", "large"], "none is cut to fit"
    assert re.search(r"\b2\b[^\n]*(?:left out|not included|too big)", text), "the answer says how many didn't fit"
    assert "vfs://alpha/sizes.py#huge" in hits(text), "a function too big to carry is still listed by name"


@pytest.mark.parametrize("pinned, far", [
    ({"pinned_repos": ["alpha"]}, False), ({"pinned_repos": ["ALL"]}, True), ({"pinned_repos": ["ALL", "alpha"]}, True),
    ({"pinned_repos": ["not_mounted"]}, True), ({}, True),
], ids=["one", "all", "all and one", "one the workspace lacks", "none"])
def test_a_search_covers_the_pinned_repositories_or_all_of_them(shop, pinned, far):
    assert ("BODY_FAR" in pack(search("shared_key"), **pinned)[1]) == far


def test_a_pasted_search_leaves_out_the_code_index_and_the_capability_does_not(shop):
    """gather.text_search itself keeps the index and its answer's shape."""
    assert "INDEX_LINE" not in pack(search("shared_key"))[1]
    res = gather_bp.get_context("default").call("gather.text_search", terms=["shared_key"], repos=["alpha"])
    assert set(res) == {"status", "token_budget", "repos", "results"}
    assert set(res["results"][0]) == {"term", "total_count", "returned_count", "remaining_count", "offset", "truncated", "hits"}
    assert {tuple(sorted(h)) for h in res["results"][0]["hits"]} == {("line", "path", "text", "vendored")}
    assert "vfs://alpha/CODE_INDEX.md" in {h["path"] for h in res["results"][0]["hits"]}


def test_both_blocks_in_one_reply_make_one_pack(shop):
    qp, text = pack("Let me look.\n\n```text\n" + query("vfs://alpha/shop.py#second") + "```\n\n```text\n" + search("BODY_INNER") + "```\n", pinned_repos=["alpha"])
    assert "vfs://alpha/shop.py#second" in hits(text)
    assert (qp["files"], qp["file_count"]) == (["vfs://alpha/shop.py"], 2), "the part and the search are a block each"


# --- an expired pack ---

@pytest.mark.parametrize("text", [query("vfs://alpha/shop.py#first"), search("BODY_FIRST")], ids=["query", "search"])
def test_an_expired_pack_comes_back_as_it_was(shop, text):
    """It is made again from what was asked, not from the list of files, which would bring whole files."""
    qp, before = pack(text, pinned_repos=["alpha"])
    ctx = gather_bp.get_context("default")
    row = ctx.get_db("vfs_index").execute("SELECT entry_json FROM manifest_ledger WHERE filepath=?", (qp["base_filename"],)).fetchone()
    for chunk in qp["chunks"]:
        Path(ctx.resolve_path(chunk)).unlink()
    assert heal_missing_ephemeral_quickpack(ctx, qp["base_filename"], json.loads(row["entry_json"])) is True

    def undated(pack_text):
        return re.sub(r"^Generated: .*$", "", pack_text, flags=re.MULTILINE)
    assert undated(text_of(qp)) == undated(before)
