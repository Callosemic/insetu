"""A secret is scrubbed whole, also where an answer holds only a part of the text it stands in, or holds it in another form."""

import base64
import json
import subprocess
import time
from unittest.mock import patch

import pytest

from akasa.settings import SettingsManager

from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.bridge.bridge_cache import clear_bridge_eval_cache
from insetu.core.bridge.engine_bridge import bridge_bp
from insetu.core.gather.context_assemble import project_resource_lens, resolve_query_context
from insetu.core.gather.engine_gather import gather_bp
from insetu.core.gather.query_pack import compile_query_quickpack
from insetu.core.mcp.engine_mcp import handle_mcp_jsonrpc, mcp_bp
from insetu.core.sdk import execution_frame, sync_vfs_barrier
from insetu.core.system.security_io import scrub_outbound_secrets, scrub_part
from insetu.core.testing.run_ledger import insert_run_record
from insetu.core.testing.runner import read_tail_via_gate
from insetu.core.topology.engine_topology import force_topology_scan
from insetu.extensions.git import diff_compile
from insetu.extensions.git.engine_git import git_bp
from tests.unit.bridge_harness import MARK, file_patch
from tests.unit.test_scrub_before_cut import _ROUTINE, _SECRET_SCHEMA, _add_file, _testing_ctx, SECRET, piece_in, workspace  # noqa: F401 (the fixture)
from tests.unit.workspace_fixtures import make_sse_response

MARKER = "[REDACTED_WORKSPACE_SECRET]"
LINES = "----- made-up key -----\nfQ7mXw2LpR9sKd4v\nTz8nYc3HbG6jWe5u\n----- end -----"
QUOTED = 'aX9"kq\\Lw7=zR2'
KEY_FILE = f"-----BEGIN MADE-UP KEY-----\nMIIfake{SECRET}ab1\nQwErfake7788{SECRET[::-1]}\nshortend==\n-----END MADE-UP KEY-----"


def _store(value: str) -> None:
    settings = SettingsManager("dev", "default", schema=_SECRET_SCHEMA)
    settings.set("api_key", value)
    settings._sync_vfs_barrier()


def _mcp(tool: str, **arguments) -> str:
    """What an MCP client is told: a tool's answer, or why there is none."""
    reply = handle_mcp_jsonrpc(mcp_bp.get_context("default"), {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
    return reply["result"]["content"][0]["text"] if "result" in reply else reply["error"]["message"]


# --- The scrub itself ---

@pytest.mark.parametrize("secrets, text, scrubbed", [
    (["abcdefgh12", "gh12zzzzzz"], "a abcdefgh12zzzzzz b", f"a {MARKER} b"),
    (["abcdefgh", "abcdefgh12"], "a abcdefgh12 abcdefgh b", f"a {MARKER} {MARKER} b"),
    (["abcdefgh", "ijklmnop"], "abcdefghijklmnop", MARKER * 2),
    ([LINES], f"1\n{LINES}\n6", f"1\n{MARKER}\n\n\n\n6"),
    (["abcdXYZabcd"], "a abcdXYZabcdXYZabcd b", f"a {MARKER} b"),
])
def test_what_a_scrub_leaves(secrets, text, scrubbed):
    """Two secrets that overlap leave no end of either, and the lines after a secret of several lines keep their numbers."""
    assert scrub_outbound_secrets(text, secrets) == scrubbed


def test_the_parts_of_a_text_add_up_to_the_scrubbed_whole():
    text = f"one {SECRET} two {SECRET}{SECRET}, v1:{'A' * 40} three\n{LINES}\nend"
    for size in (1, 3, 7, 31, 200):
        parts = [scrub_part(text[:at], text[at:at + size], text[at + size:], [SECRET, LINES]) for at in range(0, len(text), size)]
        assert "".join(parts) == scrub_outbound_secrets(text, [SECRET, LINES]), size


# --- A log, read from an offset ---

def _log(text: str) -> str:
    ctx = _testing_ctx()
    ctx.vfs.save("ctx://test_runs/r_1/output.log", text, data={"ignore_ledger": True})
    sync_vfs_barrier("default")
    insert_run_record(ctx, {"run_id": "r_1", "repo": "alpha", "status": "failed", "log_path": "ctx://test_runs/r_1/output.log", "finished_at": time.time()})
    ctx.db.commit()
    return text


@pytest.mark.parametrize("size", [1, 8, 20, 5000])
def test_reading_a_log_in_small_parts_shows_no_secret(workspace, size):  # noqa: F811
    log = _log(f"é token {SECRET} é end\n")
    text, offset = "", 0
    while offset < len(log.encode("utf-8")):
        page = json.loads(_mcp("testing.run.log", run_id="r_1", offset=offset, max_bytes=size))
        assert page["next_offset"] > offset and page["total_size"] == len(log.encode("utf-8"))
        text, offset = text + page["text"], page["next_offset"]
    assert text == log.replace(SECRET, MARKER)


@pytest.mark.parametrize("secret", [SECRET, "pä" + SECRET, "x" * 5000 + SECRET, "éü" * 2500], ids=["plain", "two-byte letter", "long", "long in bytes"])
def test_a_read_that_starts_anywhere_in_a_secret_shows_none_of_it(workspace, secret):  # noqa: F811
    _store(secret)
    _log(f"some words before the token {secret} and some after it\n")
    at = len("some words before the token ")
    for offset in {at, at + 1, at + 2, at + 3, at + len(secret.encode("utf-8")) // 2, at + len(secret.encode("utf-8")) - 6}:
        assert json.loads(_mcp("testing.run.log", run_id="r_1", offset=offset, max_bytes=65536))["text"].replace(MARKER, "") == " and some after it\n"


def test_a_read_that_starts_in_the_session_token_shows_none_of_it(workspace, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AKASA_BOOT_TOKEN", "made-up-session-token-1234567890")
    _log("some words before made-up-session-token-1234567890 and after\n")
    assert json.loads(_mcp("testing.run.log", run_id="r_1", offset=25, max_bytes=65536))["text"] == " and after\n"


def test_a_log_with_carriage_returns_shows_no_line_of_a_secret(workspace):  # noqa: F811
    _store(LINES)
    _log(f"start\n{LINES}\nend\n".replace("\n", "\r\n"))
    assert json.loads(_mcp("testing.run.log", run_id="r_1"))["text"].split() == ["start", MARKER, "end"]


# --- A secret of several lines ---

def test_no_line_of_a_secret_of_several_lines_is_shown(workspace):  # noqa: F811
    _store(LINES)
    uri = _add_file(workspace, "keys.py", f'"""Keys."""\nKEY = """{LINES}"""\nAFTER = 1\n')
    found = {r["term"]: r["hits"] for r in json.loads(_mcp("gather.text_search", terms=["fQ7mXw2", "Tz8nYc3HbG6jWe5u", "KEY", "AFTER"], repos=["alpha"]))["results"]}
    assert found["fQ7mXw2"] == found["Tz8nYc3HbG6jWe5u"] == []
    assert [(hit["line"], hit["text"]) for hit in found["KEY"] + found["AFTER"]] == [(2, f'KEY = """{MARKER}'), (6, "AFTER = 1")]
    ctx = gather_bp.get_context("default")
    slices = [resolve_query_context(ctx, json.dumps({"type": "file_slice", "filepath": uri, "start_line": n, "end_line": n}))["content"] for n in range(1, 7)]
    assert slices == ['"""Keys."""', f'KEY = """{MARKER}', "", "", '"""', "AFTER = 1"]


def test_an_excerpt_shows_no_long_line_of_a_key_file(workspace):  # noqa: F811
    """A diff puts a character before each line and holds a few of them; a settings file indents them."""
    _store(KEY_FILE)
    indented = KEY_FILE.replace("\n", "\n    ")
    uri = _add_file(workspace, "keys.py", f'KEY = """\n{KEY_FILE}\n"""\nOTHER = """\n    {indented}\n"""\nuser = "service"\n')
    with execution_frame(workspace_id="default", origin="ui"):
        assert bridge_bp.get_context("default").call("bridge.sync", text=file_patch(uri, 'user = "service"', 'user = "other"'), active_files=[uri], dry_run=False, wait=True)["can_commit"]
    sync_vfs_barrier("default")
    for told in (_mcp("bridge.turn_diff"), _mcp("gather.context.query", query=uri)):
        assert "BEGIN MADE-UP KEY" in told and MARKER in told
        assert SECRET[:8] not in told and SECRET[::-1][:8] not in told


def test_only_the_long_pieces_with_letters_and_digits_count_by_themselves(workspace):  # noqa: F811
    """A service account's key stands on one line of its file, after a name and a space; an address, a ruler or a word is no secret."""
    kept = ["-" * 40, "w" * 40, "2026-12-27 " + "=" * 40, "1234567890" * 4, '"type": "account",', "x" * 24 + "1234567", "https://example.com/oauth2/v1/certs/of/this/account-1234"]
    account = json.dumps({"type": "account", "key": KEY_FILE, "31": kept[5], "32": "y" + kept[5], "url": kept[6]}, indent=2) + "\n" + "\n".join(kept[:4])
    _store(account)
    scrub = gather_bp.get_context("default").scrub_secrets
    assert scrub(account) == MARKER + "\n" * account.count("\n")
    excerpt = scrub("+ " + account.replace("\n", "\n+ ").split("\n", 1)[1])
    assert not any(part in excerpt for part in (SECRET[:8], SECRET[::-1][:8], "y" + kept[5]))
    assert [part for part in kept if part not in excerpt] == []
    body = KEY_FILE.split("\n")[1]
    assert scrub(f"KEY={body}, and '{body}'") == f"KEY={MARKER}, and '{MARKER}'"
    _store(json.dumps({"key": KEY_FILE}))  # on one line
    assert SECRET[:8] not in scrub(KEY_FILE.replace("\n", "\n+ "))


def test_a_diff_shows_no_line_of_a_secret(workspace):  # noqa: F811
    _store(LINES)
    uri = _add_file(workspace, "keys.py", f'KEY = """{LINES}"""\nuser = "service"\n')
    with execution_frame(workspace_id="default", origin="ui"):
        assert bridge_bp.get_context("default").call("bridge.sync", text=file_patch(uri, 'user = "service"', 'user = "other"'), active_files=[uri], dry_run=False, wait=True)["can_commit"]
    sync_vfs_barrier("default")
    told = _mcp("bridge.turn_diff")
    assert 'user = \\"other' in told and MARKER in told and not any(line in told for line in LINES.split("\n"))
    lens = project_resource_lens(gather_bp.get_context("default"), uri, lens="diff", base_text=f'KEY = """{LINES}"""\nuser = "service"\n')
    assert 'user = "other' in lens["content"] and not any(line in lens["content"] for line in LINES.split("\n"))


def test_a_git_diff_shows_no_line_of_a_secret(workspace, tmp_path):  # noqa: F811
    _store(LINES)
    uri, repo = _add_file(workspace, "keys.py", f'KEY = """{LINES}"""\nuser = "service"\n'), workspace["repo"]
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    (repo / "keys.py").write_text(f'KEY = """{LINES}"""\nuser = "other"\n', encoding="utf-8")
    with execution_frame(workspace_id="default", origin="ui"):
        ctx = git_bp.get_context("default")
        with patch.object(type(ctx), "paths", {**ctx.paths, "diffs_dir": str(tmp_path / "diffs")}):
            diff_compile.compile_diff_context(ctx)
        sync_vfs_barrier("default")
        told = ctx.vfs.read("ctx://diffs/alpha_diffs.txt", is_absolute_artifact=True) or ""
    assert 'user = "other' in told and MARKER in told and not any(line in told for line in LINES.split("\n"))


def test_the_end_of_a_log_shows_no_last_line_of_a_secret(workspace):  # noqa: F811
    _store(LINES)
    scrub, end = gather_bp.get_context("default").scrub_secrets, "FAILED one\n\n"
    for before in ("start\n", "start\n" * 2000):
        log = _add_file(workspace, "out.txt", f"{before}{LINES}\n{end}")
        for more in range(1, len(LINES) + 1):
            tail = read_tail_via_gate(log, "default", scrub, tail_bytes=len(end) + more)
            assert tail.endswith(end) and tail.strip() == "FAILED one"


def test_the_end_of_a_log_shows_no_last_line_of_a_long_secret(workspace):  # noqa: F811
    _store("\n".join(f"line{n}: made-up" for n in range(1000)))
    log = _add_file(workspace, "out.txt", "start\n" + "\n".join(f"line{n}: made-up" for n in range(1000)) + "\nFAILED one\n")
    assert read_tail_via_gate(log, "default", gather_bp.get_context("default").scrub_secrets, tail_bytes=8000).strip() == "FAILED one"


def test_a_long_document_is_shortened_after_the_scrub(workspace):  # noqa: F811
    _store("first_part_of_it_9\n# a line like a heading\nlast_part_of_it_7")
    uri = _add_file(workspace, "long.md", "# Guide\n\nfirst_part_of_it_9\n# a line like a heading\nlast_part_of_it_7\n" + "word " * 12000)
    told = _mcp("gather.context.query", query=uri)
    assert "# Guide" in told and "like a heading" not in told


def test_a_pack_says_so_when_only_a_heading_was_scrubbed(workspace):  # noqa: F811
    _store(SECRET)
    _add_file(workspace, "guide.md", f"# Token {SECRET}\n\nafterword\n" + "word word\n" * 12000)
    ctx = gather_bp.get_context("default")
    pack = compile_query_quickpack(ctx, f"{MARK} TEXT_SEARCH\nafterword\n>>>>>>> EXECUTE")
    sync_vfs_barrier("default")
    told = ctx.vfs.read(pack["chunks"][0], is_absolute_artifact=True)
    assert f"#Token {MARKER}" in told and "Scrubbed secrets from: TEXT_SEARCH" in told and "word word" not in told


@pytest.mark.parametrize("name", ["guide.md", "guide.markdown", "GUIDE.MD"])
@pytest.mark.parametrize("secret", [LINES, "first_part_of_it_9\n# a line like a heading\nlast_part_of_it_7"], ids=["at the end", "with a heading in it"])
def test_a_section_that_ends_with_a_secret_shows_no_line_of_it(workspace, name, secret):  # noqa: F811
    _store(secret)
    uri = _add_file(workspace, name, f"# Guide\n\n## Key\n\nafterword {secret}\n\n## Next\n\nMore.\n")
    ctx = gather_bp.get_context("default")
    asks = () if name.endswith(".markdown") else (f"{MARK} QUERY_CONTEXT\n{uri}#Key\n>>>>>>> EXECUTE", f"{MARK} TEXT_SEARCH\nafterword\n>>>>>>> EXECUTE", f"{MARK} QUERY_CONTEXT\n{uri}#nowhere\n{uri}#Next\n>>>>>>> EXECUTE")
    for asked in asks:  # a pack finds no .markdown file
        pack = compile_query_quickpack(ctx, asked)
        sync_vfs_barrier("default")
        told = ctx.vfs.read(pack["chunks"][0], is_absolute_artifact=True)
        assert not any(line.lstrip("# ") in told for line in secret.split("\n")), told
        assert ("Scrubbed secrets from:" in told) == ("nowhere" not in asked), told
    assert not any(line in _mcp("cartographer.extract", filepath=uri, symbol="Key") for line in secret.split("\n"))


# --- A secret as JSON or Python writes it ---

@pytest.mark.parametrize("secret, stored", [(LINES, LINES), (LINES, LINES.replace("\n", "\r\n")), (QUOTED, QUOTED), ("aé9kqLw7zR2x", "aé9kqLw7zR2x"), ('aé9"kqLw7zR2x', 'aé9"kqLw7zR2x')],
                         ids=["lines", "lines stored with a carriage return", "quote and backslash", "accent", "accent and quote"])
def test_a_secret_is_found_as_json_writes_it(workspace, secret, stored):  # noqa: F811
    _store(stored)
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "keys.md", f"The key: {secret}\n")
    answer = resolve_query_context(ctx, uri)
    assert secret in answer["content"]
    for dumped in (json.dumps(answer), json.dumps(answer, ensure_ascii=False, indent=2)):
        assert json.loads(ctx.scrub_secrets(dumped))["content"].split() == ["The", "key:", MARKER]


def test_a_value_in_python_source_is_found(workspace):  # noqa: F811
    _store(QUOTED)
    scrub = gather_bp.get_context("default").scrub_secrets
    assert scrub(f"KEY = {QUOTED!r}") == f"KEY = '{MARKER}'"
    log = json.dumps({"key": QUOTED})
    assert scrub(f"assert {log!r} == ''") == f"""assert '{{"key": "{MARKER}"}}' == ''"""
    _store("aé9kqLw7zR2x")
    assert scrub(ascii("aé9kqLw7zR2x")) == f"'{MARKER}'"
    _store("José")  # too short to be scrubbed, also when written longer
    assert scrub(json.dumps("José")) == json.dumps("José")
    _store("ab'cdEF9kLm2x")
    assert scrub(repr("""it said "x" ab'cdEF9kLm2x""")) == f"""'it said "x" {MARKER}'"""


def test_a_read_that_a_model_asked_for_is_scrubbed_before_it_is_dumped(workspace, seed_api_llm_profile):  # noqa: F811
    """A .json file writes the line breaks of a key as \\n, and the dump of what was read writes those once more."""
    _store(LINES)
    seed_api_llm_profile("default", driver="anthropic")
    uri = _add_file(workspace, "account.yaml", json.dumps({"type": "account", "key": LINES}))
    agent_ctx = agent_bp.get_context("default")
    agent_ctx.vfs.save("ctx://routines/scrub_probe.md", _ROUTINE.replace("    map_over: '%s'\n", ""))
    sync_vfs_barrier("default")
    sent = []

    def answer(url, *, headers, data, timeout):
        sent.append(data.decode("utf-8"))
        return make_sse_response("anthropic", "finished", text="ok" if len(sent) > 1 else f"{MARK} QUERY_CONTEXT\n{uri}\n>>>>>>> EXECUTE")

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=answer):
        execute_declarative_routine(agent_ctx, routine_id="scrub_probe", mode="explain", user_prompt="Look")
    assert "SYSTEM CONTEXT EXPANSION" in sent[1] and "account" in sent[1]
    assert "fQ7mXw2" not in sent[1] and "Tz8nYc3" not in sent[1]


# --- A guess at a part of a secret ---

def test_a_heading_is_not_found_by_a_part_of_a_secret_in_it(workspace):  # noqa: F811
    uri = _add_file(workspace, "guide.md", f"# Guide\n\n## Token {SECRET} of today\n\nUse it.\n")
    ctx = gather_bp.get_context("default")

    def packed(part: str) -> str:
        """The pack that a pasted QUERY_CONTEXT block is answered with."""
        pack = compile_query_quickpack(ctx, f"<<<<<<< QUERY_CONTEXT\n{uri}#{part}\n>>>>>>> EXECUTE")
        sync_vfs_barrier("default")
        return ctx.vfs.read(pack["chunks"][0], is_absolute_artifact=True)

    for find in (lambda part: _mcp("cartographer.extract", filepath=uri, symbol=part), lambda part: _mcp("gather.context.query", query=f"{uri}#{part}"), packed):
        assert "Use it." in find("of today")
        for guess in (SECRET[:6].lower(), SECRET[-3:], SECRET[:5].lower() + "!"):
            assert "Use it." not in find(guess), guess
    assert f"Scrubbed secrets from: {uri}#Token {MARKER} of today" in packed("of today")
    told = json.loads(_mcp("cartographer.extract", filepath=uri, symbol="of today"))
    assert told["symbol"] == f"Token {MARKER} of today" and told["source"].startswith(f"## Token {MARKER} of today\n")
    for word in ("workspace", "redacted"):
        assert "Use it." not in _mcp("cartographer.extract", filepath=uri, symbol=word), word  # the marker's own words


def test_code_is_found_by_a_name_that_is_a_stored_value_too(workspace):  # noqa: F811
    _store("sign_in_user")
    uri = _add_file(workspace, "conf.py", "def sign_in_user():\n    return 1\n")
    assert _mcp("cartographer.extract", filepath=uri, symbol="sign_in_user").count("return 1") == 1


def test_a_text_search_counts_nothing_inside_a_marker(workspace):  # noqa: F811
    """"T" and "R" stand in the secret and in the marker's own words."""
    _add_file(workspace, "conf.py", f'key = "{SECRET}"\n{" " * 200}far = "{"." * 300} {SECRET} RETRY_ {"." * 300}"\n')
    found = {r["term"]: r["hits"] for r in json.loads(_mcp("gather.text_search", terms=["T", "R", "9L", "key"], repos=["alpha"]))["results"]}
    assert [(term, [hit["line"] for hit in hits]) for term, hits in found.items()] == [("T", [2]), ("R", [2]), ("9L", []), ("key", [1])]
    _add_file(workspace, "marks.py", f'shown = "{MARKER}"\n')
    assert [r["total_count"] for r in json.loads(_mcp("gather.text_search", terms=["WORKSPACE_SECRET"], repos=["alpha"]))["results"]] == [1]  # written there itself
    assert "RETRY_" in found["R"][0]["text"] and found["R"][0]["text"].index("RETRY_") in range(110, 130)


# --- A failed patch ---

@pytest.mark.parametrize("first, second", [("llm", "ui"), ("ui", "llm")])
def test_a_failed_patch_quotes_the_file_to_a_person_only(workspace, first, second):  # noqa: F811
    """What a block came closest to is encoded, so a later scrub would find nothing in it. A person's app needs it, to fit the block to the file."""
    clear_bridge_eval_cache()
    uri = _add_file(workspace, "conf.py", f'def sign_in():\n    user = "service"\n    key = "{SECRET}"\n    return connect(user, key)\n')
    for origin in (first, second):
        with execution_frame(workspace_id="default", origin=origin):
            patches = [patch for text in (
                file_patch(uri, 'def sign_in():\n    user = "service"\n    key = load()\n    return connect(user, key)', "def sign_in():\n    pass"),
                file_patch(uri, '    user = "service"', "    user = (")) for patch in bridge_bp.get_context("default").call(
                    "bridge.sync", text=text, active_files=[uri], dry_run=True, repair_mode="off", wait=True)["patches"]]
        if origin == "llm":  # its patch to a file with a secret isn't tried at all (test_key_files_wait.py)
            assert [patch["status"] for patch in patches] == ["resolved"] * 2
        else:
            assert [patch["status"] for patch in patches] == ["needs_confirmation", "syntax_error"] and all(patch["error_message"] for patch in patches)
        quoted = [base64.b64decode(patch[field]).decode("utf-8") for patch in patches for field in ("syntax_error", "actual_anchor") if patch.get(field)]
        assert [SECRET in text for text in quoted] == ([True] * 3 if origin == "ui" else [])
