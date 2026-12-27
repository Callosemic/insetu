"""Shortened text is scrubbed while it is whole: a secret at the edge of the cut leaves no piece of itself behind."""

import json
import sys
import time
from unittest.mock import patch

from flask import Flask
import pytest

from akasa.db import apply_declarative_schema
from akasa.settings import SettingsManager

from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.agent.prompt_entry import entry_snapshot, read_prompt
from insetu.core.agent.session_ledger import append_session_message, mark_messages_superseded
from insetu.core.agent.session_views import compact_session_history
from insetu.core.agent import working_set
from insetu.core.gather.context_assemble import project_resource_lens
from insetu.core.gather import engine_gather
from insetu.core.gather.engine_gather import gather_bp
from insetu.core.gather.rag_proximity import expand_scouted_working_set_targets, ingest_scout_inspect_files
from insetu.core.sdk import execution_frame, sync_vfs_barrier
from insetu.core.testing import engine_testing
from insetu.core.testing.run_ledger import TESTING_SCHEMA, get_run_record, insert_run_record
from insetu.core.testing.runner import read_tail_via_gate
from insetu.core.topology.engine_topology import force_topology_scan, topology_bp
from insetu.extensions.dev import engine_dev
from insetu.extensions.dev.engine_dev import dev_bp
from tests.unit.person_entry import as_person
from tests.unit.workspace_fixtures import build_test_workspace, make_sse_response

SECRET = "zq7Rk2Vx9LmT4wPb8NcJ5hYd3GsF6aQe"
_SECRET_SCHEMA = [{"id": "api_key", "type": "password", "scope": "workspace", "secure": True, "default": ""}]


def piece_in(text) -> str:
    """The longest piece of SECRET that stands in `text`, from four characters up."""
    text = text if isinstance(text, str) else json.dumps(text)
    pieces = (SECRET[i:i + n] for n in range(len(SECRET), 3, -1) for i in range(len(SECRET) - n + 1))
    return next((piece for piece in pieces if piece in text), "")


def straddling(limit: int, before: str = "") -> str:
    """One line in which the first `limit` characters end halfway through SECRET."""
    return before + "." * (limit - len(before) - len(SECRET) // 2 - 1) + " " + SECRET + " end"


@pytest.fixture
def workspace(tmp_path):
    """One repo ('alpha') and SECRET in the workspace's vault, as a person."""
    ws, teardown = build_test_workspace(tmp_path, [{"repo_dir": "alpha", "title": "Alpha", "exts": [".py", ".md", ".js", ".txt", ".yaml"]}])
    try:
        with execution_frame(workspace_id="default", origin="cli"):
            settings = SettingsManager("dev", "default", schema=_SECRET_SCHEMA)
            settings.set("api_key", SECRET)
            settings._sync_vfs_barrier()
            yield ws
    finally:
        teardown()


def _add_file(workspace, name: str, text: str) -> str:
    (workspace["repo"] / name).write_text(text, encoding="utf-8")
    force_topology_scan("default")
    return f"vfs://alpha/{name}"


def _seed_session(agent_ctx, sid: str, title: str = "Scrub test") -> None:
    agent_ctx.db.execute("INSERT INTO chat_sessions (session_id, title, updated_at) VALUES (?, ?, ?)", (sid, title, time.time()))
    agent_ctx.db.commit()


# --- Chat messages ---

@pytest.mark.parametrize("stored", ["receipt", "no_receipt"])
def test_message_previews_hold_no_piece_of_a_secret(workspace, stored):
    """The session's outline and overview (rewound turns included) and a message's slice, for a message with its receipt and an older one without."""
    agent_ctx = agent_bp.get_context("default")
    _seed_session(agent_ctx, "ses_prev")
    limits = [180] if stored == "receipt" else [120, 160, 180, 200]
    ids = [append_session_message(agent_ctx, "ses_prev", "user", straddling(n, f"Turn {n}"), transaction_id="tx_1")["message_id"] for n in limits * 2]
    mark_messages_superseded(agent_ctx, "ses_prev", "evt_1", ids[len(limits):])
    if stored == "no_receipt":
        agent_ctx.db.execute("UPDATE chat_messages SET receipt=''")
    agent_ctx.db.commit()

    texts = [project_resource_lens(agent_ctx, "msg://ses_prev", lens=lens)["content"] for lens in ("outline", "slice")]
    texts += [project_resource_lens(agent_ctx, f"msg://{mid}", lens="slice")["content"] for mid in ids]
    for text in texts:
        assert "Turn " in text.replace("[Turn ", "") and (stored == "no_receipt" or "[tx: tx_1]" in text)
        assert piece_in(text) == ""


@pytest.mark.parametrize("message,receipt", [
    ({"content": f"Use {SECRET}", "receipt": f"Use {SECRET} [files: a.py]"}, "Use # [files: a.py]"),
    ({"content": "Done", "receipt": f"Done [files: {SECRET}.py]"}, "Done [files: #.py]"),
    ({"content": "Edited since", "receipt": f"Before {SECRET}"}, "Before #"),
    ({"content": "a" * 176 + "two words", "receipt": "a" * 176 + "two"}, "a" * 176 + "#"),
    ({"content": "", "receipt": None}, ""),
])
def test_receipt_of_a_message(message, receipt):
    """Whatever a stored receipt holds beside the message's first line stays, scrubbed; one that isn't the message's own is only scrubbed."""
    assert working_set.scrubbed_message_receipt(message, lambda text: text.replace(SECRET, "#").replace("two words", "#")) == receipt


def test_history_sent_to_a_model_holds_no_piece_of_a_secret(workspace):
    """Older turns go along as receipts: the last eight as they are, those before in a summary, which a model may write."""
    agent_ctx = agent_bp.get_context("default")
    agent_ctx.settings.set("helper_mode", "ai_assisted")
    _seed_session(agent_ctx, "ses_hist")
    for i in range(14):
        append_session_message(agent_ctx, "ses_hist", "user", straddling(180, f"Turn {i}") if i < 10 else f"Turn {i}")
    rows = [dict(r) for r in agent_ctx.db.execute("SELECT * FROM chat_messages ORDER BY seq").fetchall()]
    asked = []
    with patch.object(type(agent_ctx), "call", lambda self, name, **kw: asked.append(kw["messages"]) or {}):
        history, summary, view = compact_session_history(agent_ctx, "ses_hist", rows)
    assert "Turn 0" in json.dumps(asked) and "Turn 1" in summary and "Turn 9" in history[0]["content"]
    for sent in (asked, history, summary, view):
        assert piece_in(sent) == ""


def test_a_stored_summary_is_scrubbed_before_its_start_is_cut_off(workspace):
    """Only the summary's last 6000 characters go along."""
    agent_ctx = agent_bp.get_context("default")
    rows = [{"message_id": f"m{i}", "seq": i, "role": "user", "content": f"Turn {i}"} for i in range(1, 6)]
    kept_end = "k" * (6000 - len(SECRET) // 2)
    view = {"compacted_up_to_seq": 1, "blocks": [{"summary_id": "s", "seq_range": [1, 1], "message_ids": ["m1"], "summary_text": f"Older {SECRET}{kept_end}"}]}
    history, summary, _ = compact_session_history(agent_ctx, "ses_sum", rows, compacted_view=view)
    assert "kkk" in summary
    assert piece_in(summary) == "" and piece_in(history) == ""


def test_titles_made_from_a_prompt_hold_no_piece_of_a_secret(workspace):
    """A new conversation's title and a scouted plan's title are the prompt's first characters."""
    agent_ctx = agent_bp.get_context("default")
    _seed_session(agent_ctx, "ses_title", title="New Conversation")
    data = {"session_id": "ses_title", "prompt": straddling(51, "Deploy it")}
    _, title = entry_snapshot(agent_ctx, read_prompt(agent_ctx, data), data)
    assert title.startswith("Deploy it")
    assert piece_in(title) == ""

    env = RoutineEnvelope(session_id="ses_title", pinned_repos=["alpha"], scouted_tasks=[{"id": "T1", "kind": "verify", "description": "Run tests", "targets": []}])
    found = expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt=straddling(48, "Deploy it"), all_sister_repos=["alpha"], primary_repo_name="alpha",
        is_prose_fn=lambda uri: False, discover_const_fn=lambda *a, **k: [],
    )
    assert "Plan: Deploy it" in json.dumps(found, default=str)
    assert piece_in(json.dumps(found, default=str)) == ""


# --- Files ---

def test_file_excerpts_hold_no_piece_of_a_secret(workspace):
    """A file no language provider knows is cut by length: at 2000 characters as a slice, at 600 beside a new file, at 6000 for a scout."""
    ctx = gather_bp.get_context("default")
    notes = {limit: _add_file(workspace, f"n{limit}.yaml", straddling(limit, "Notes")) for limit in (2000, 6000)}

    slice_ = project_resource_lens(ctx, notes[2000], lens="slice")
    assert slice_["content"].startswith("Notes") and slice_["truncated"]
    assert piece_in(slice_["content"]) == ""

    (workspace["repo"] / "sub").mkdir()
    sibling = _add_file(workspace, "sub/n.txt", straddling(600, "Notes"))
    new_file = project_resource_lens(ctx, "vfs://alpha/sub/new.txt", lens="full")["content"]
    assert sibling in new_file and "Notes" in new_file
    assert piece_in(new_file) == ""

    env = RoutineEnvelope(session_id="ses_scout", pinned_repos=["alpha"])
    read = ingest_scout_inspect_files(ctx, env, {"inspect_files": [notes[6000]]}, user_prompt="", all_sister_repos=["alpha"], is_prose_fn=lambda uri: False)
    assert read == [notes[6000]] and "Notes" in env.attached_docs_content
    assert piece_in(env.attached_docs_content) == ""
    assert len(env.attached_docs_content.partition(" ===\n")[2]) == 6000


def test_long_interface_for_a_scout_holds_no_piece_of_a_secret(workspace):
    """A sliced interface is cut at 12000 characters."""
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "long.js", "// " + straddling(12000 - 3, "Interface") + "\n")
    env = RoutineEnvelope(session_id="ses_scout", pinned_repos=["alpha"])
    ingest_scout_inspect_files(ctx, env, {"inspect_files": [uri]}, user_prompt="", all_sister_repos=["alpha"], is_prose_fn=lambda uri: False)
    assert "Interface" in env.attached_docs_content
    assert piece_in(env.attached_docs_content) == ""
    assert len(env.attached_docs_content.partition(" ===\n")[2]) == 12000


def test_document_without_headings_holds_no_piece_of_a_secret(workspace):
    """A scout gets the first 24000 characters of a long document that has no outline."""
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "plain.md", straddling(24000, "Plain"))
    env = RoutineEnvelope(session_id="ses_scout", pinned_repos=["alpha"])
    ingest_scout_inspect_files(ctx, env, {"inspect_files": [uri]}, user_prompt="", all_sister_repos=["alpha"], is_prose_fn=lambda uri: True)
    assert "Plain" in env.attached_docs_content
    assert piece_in(env.attached_docs_content) == ""


def test_outline_of_one_long_line_holds_no_piece_of_a_secret(workspace):
    """A Markdown outline is cut at 48000 characters, inside a line when that is its first."""
    text = project_resource_lens(gather_bp.get_context("default"), _add_file(workspace, "line.md", "# " + straddling(48000 - 2, "Line")), lens="slice")["content"]
    assert text.startswith("# Line") and "truncated" in text
    assert piece_in(text) == ""


def test_code_index_excerpt_holds_no_piece_of_a_secret(workspace):
    """The part of CODE_INDEX.md around a file is cut at a number of characters."""
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "mod_a.py", "A = 1\n")
    (workspace["repo"] / "CODE_INDEX.md").write_text(straddling(4000, "├── mod_a.py # Entry") + "\n", encoding="utf-8")
    force_topology_scan("default")
    text = project_resource_lens(ctx, uri, lens="outline")["content"]
    assert "Entry" in text and "truncated]" in text
    assert piece_in(text) == ""


def test_search_snippets_hold_no_piece_of_a_secret(workspace):
    """A snippet runs from 30 characters before the first hit to 70 after it."""
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "guide.md", f"key {SECRET} then more words, deploy it with care and patience, it takes a while {SECRET}\n")
    with patch.object(type(ctx), "expand_selection", lambda self, items: [uri]):
        hits = ctx.emit_merge_list("vfs_search", query="deploy")
    assert any("deploy it" in hit["snippet"] for hit in hits)
    assert piece_in(hits) == ""


@pytest.mark.parametrize("query", [SECRET.lower(), SECRET[:3].lower(), f"key={SECRET[:6].lower()}", "rk", "redacted_workspace_secret"])
def test_a_search_counts_only_what_is_left_after_the_scrub(workspace, query):
    """A term that stands only inside a secret, only in the marker put in its place, or only in both ("rk"), is no hit in the text."""
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "guide.md", f"Deploy it with key={SECRET} on Mondays.\n")
    with patch.object(type(ctx), "expand_selection", lambda self, items: [uri]):
        assert ctx.emit_merge_list("vfs_search", query=query) == []
        both = ctx.emit_merge_list("vfs_search", query=f"{query} mondays guide")
    assert [(hit["path"], hit["score"]) for hit in both] == [(uri, 3)]  # 2 for the name, 1 for "mondays"
    assert "Mondays" in both[0]["snippet"]


def test_a_search_counts_every_term_and_shows_the_first_hit(workspace):
    """The marker holds the word "secret" too, but the snippet stands around the one in the text."""
    ctx = gather_bp.get_context("default")
    text = f"key={SECRET} and then, a good way behind it, the secret of Mondays, which is kept with care by all who know of it, and by a few who do not."
    uri = _add_file(workspace, "guide-notes.md", text)
    with patch.object(type(ctx), "expand_selection", lambda self, items: [uri]):
        hits = ctx.emit_merge_list("vfs_search", query="secret care care rk guide notes notes")
    at = text.index("secret of")
    assert hits == [{"path": uri, "score": 3 * 2 + 3, "snippet": text[at - 30:at + 70].strip()}]


def test_a_search_finds_a_marker_that_a_document_writes_out_itself(workspace):
    ctx = gather_bp.get_context("default")
    uri = _add_file(workspace, "guide.md", "A key reads [REDACTED_WORKSPACE_SECRET] there.\n")
    with patch.object(type(ctx), "expand_selection", lambda self, items: [uri]):
        assert [hit["score"] for hit in ctx.emit_merge_list("vfs_search", query="redacted_workspace_secret")] == [1]


def test_a_search_scrubs_only_files_with_a_hit_in_their_text(workspace):
    """Every search reads every document, and scrubbing one takes longer than looking through it."""
    ctx = gather_bp.get_context("default")
    uris = [_add_file(workspace, name, text) for name, text in (("hit.md", "deploy\n"), ("miss.md", "nothing\n"), ("deploy.md", "only its name\n"))]
    with patch.object(type(ctx), "expand_selection", lambda self, items: uris), \
            patch.object(engine_gather, "scrub_outbound_secrets", wraps=engine_gather.scrub_outbound_secrets) as scrub:
        hits = ctx.emit_merge_list("vfs_search", query="deploy")
    assert {hit["path"]: (hit["score"], hit["snippet"]) for hit in hits} == {uris[0]: (1, "deploy"), uris[2]: (2, "")}
    assert [call.args[0] for call in scrub.call_args_list] == ["deploy\n"]


def test_symbol_source_in_the_upkeep_audit_holds_no_piece_of_a_secret(workspace):
    """The source of a symbol with an outdated comment is cut at 1500 characters."""
    head = 'def deploy():\n    """Deploys it."""\n    note = "'
    uri = _add_file(workspace, "svc.py", head + straddling(1500 - len(head)) + '"\n    return note\n')
    ctx = topology_bp.get_context("default")
    cart_db = ctx.get_db("cartographer")
    cart_db.execute(
        "INSERT INTO symbol_ledger (filepath, repo, symbol_name, signature, status) VALUES (?, 'alpha', 'deploy', 'def deploy()', 'stale')", (uri,))
    cart_db.commit()
    stale = ctx.call("topology.audit_upkeep", repo="alpha", scope="docs")["docs_drift"]["stale_comments"]
    assert [s["source_slice"][:12] for s in stale] == ["def deploy()"]
    assert piece_in(stale) == ""


# --- Prompts and traces of a routine ---

_ROUTINE = """---
id: scrub_probe
title: Scrub Probe
default_epistemic_mode: explain
nodes:
  - id: ask
    type: llm
    tier: fast
    carries_step_mode: false
    parents: []
    map_over: '%s'
---
## ask
{{ attached_docs_content }}
"""


def test_attached_documents_and_shard_names_hold_no_piece_of_a_secret(workspace, seed_api_llm_profile):
    """An attached document is cut at 24000 characters for the prompt, a shard's item at 48 for the trace."""
    seed_api_llm_profile("default", driver="anthropic")
    agent_ctx = agent_bp.get_context("default")
    heading = "# A heading that stays in the outline\n"
    head = heading * 700
    limit = 24000
    text = head[:limit - 200].rsplit("\n", 1)[0] + "\n"
    doc = _add_file(workspace, "guide.md", text + "# " + straddling(limit - len(text) - 2) + "\n" + heading * 20)
    agent_ctx.vfs.save("ctx://routines/scrub_probe.md", _ROUTINE % json.dumps([straddling(48, "Shard")]))
    sync_vfs_barrier("default")
    sent = []

    def answer(url, *, headers, data, timeout):
        sent.append(data.decode("utf-8"))
        return make_sse_response("anthropic", "finished", text="ok")

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=answer):
        res = execute_declarative_routine(agent_ctx, routine_id="scrub_probe", mode="explain", user_prompt="Look", attached_files=[doc])
    assert "ATTACHED DOCUMENT" in sent[0]
    assert piece_in(sent) == ""
    trace = json.dumps(res["envelope"].execution_trace, default=str)
    assert "Shard 1: Shard" in trace
    assert piece_in(trace) == ""


# --- Test runs ---

def _testing_ctx():
    apply_declarative_schema("testing", TESTING_SCHEMA, "default")
    return engine_testing.testing_bp.get_context("default")


def _stored_run(message: str):
    ctx = _testing_ctx()
    result = {"status": "failed", "failed_count": 1, "failures": [{"test_id": "t::one", "message": message}]}
    insert_run_record(ctx, {"run_id": "r_1", "repo": "alpha", "status": "failed", "result_json": json.dumps(result), "finished_at": time.time()})
    return ctx


def test_trimmed_failure_message_holds_no_piece_of_a_secret(workspace):
    """The summary of a run that goes to a model keeps 2000 characters of a message."""
    text = _stored_run(straddling(2000, "Boom")).call("testing.run.text", run_id="r_1")["text"]
    assert "Boom" in text and "message trimmed" in text
    assert piece_in(text) == ""


def test_run_read_from_its_log_holds_no_piece_of_a_secret(workspace):
    """Without a JUnit file, a failure's name is a log line's first 80 characters and its traceback the first 1000 of the end."""
    ctx = _stored_run("")
    print_log = "\n".join([straddling(1000, "Log"), straddling(80, "FAILED one"), "z" * 6000])
    (workspace["repo"] / "fail.py").write_text(f"print({print_log!r})\nraise SystemExit(1)\n", encoding="utf-8")
    run_dir = workspace["control"] / "cache" / "test_runs" / "r_1"
    engine_testing._background_test_run(
        ctx, run_id="r_1", repo="alpha", template=f"{sys.executable} fail.py",
        log_path=(run_dir / "output.log").as_posix(), xml_path=(run_dir / "junit.xml").as_posix(),
    )
    result = get_run_record(ctx, "r_1")["result_json"]
    failure = json.loads(result)["failures"][0]
    assert failure["test_id"].startswith("FAILED one") and failure["traceback"].startswith("Log")
    assert piece_in(result) == ""


def test_log_tail_starts_at_a_whole_line(workspace):
    """The end of a log begins after the first line break, so its first line isn't the rest of a secret, and is scrubbed."""
    scrub = _testing_ctx().scrub_secrets
    end = f"FAILED {SECRET}\n" * 20
    log = _add_file(workspace, "out.txt", f"start\nkey {SECRET}\n{end}")
    for more, tail in ((0, end), (10, end), (8000, f"start\nkey {SECRET}\n{end}")):
        assert read_tail_via_gate(log, "default", scrub, tail_bytes=len(end) + more) == tail.replace(SECRET, "[REDACTED_WORKSPACE_SECRET]")


@pytest.mark.parametrize("letter,last", [("x", ""), ("x", "\n"), ("x", "\n\n"), ("é", "\n")])
def test_log_tail_of_one_line_holds_no_piece_of_a_secret(workspace, letter, last):
    """One line that fills the end of a log loses its beginning; the secret stands around each place where that cuts."""
    scrub = _testing_ctx().scrub_secrets
    log = _add_file(workspace, "line.txt", "")
    size = len(letter.encode("utf-8"))
    for cut in (8000, 8000 - 4096):
        for after in range(cut - len(SECRET) - 8, cut + 8, 3):
            line = "y" * 9000 + SECRET + letter * ((after - 8 - len(last)) // size) + " the end" + last
            (workspace["repo"] / "line.txt").write_text(line, encoding="utf-8")
            tail = read_tail_via_gate(log, "default", scrub, tail_bytes=8000)
            assert tail.endswith(f"{letter} the end{last}") and 3800 < len(tail.encode("utf-8")) <= 8000 - 4096 + 8
            assert piece_in(tail) == "", after


# --- Browser errors ---

def test_browser_errors_are_stored_without_a_piece_of_a_secret(workspace):
    """Each field has its own limit; a report with only a message gets the usual source and type."""
    dev_ctx = dev_bp.get_context("default")
    app = as_person(Flask(__name__))
    app.register_blueprint(dev_bp.bp)
    limits = {"source": 120, "error_type": 120, "message": 4000, "traceback": 8000, "payload": 4000}
    body = {field: straddling(limit, "Browser:it") for field, limit in limits.items()}
    with patch("akasa.extension.is_extension_enabled", return_value=True), patch.object(engine_dev, "_DEV_ENABLED_AT_BOOT", {"default"}):
        for sent in (body, {"message": "  Only this "}):
            assert app.test_client().post("/api/default/dev/client_error", json=sent).get_json() == {"status": "success"}
    row, short = (dict(r) for r in dev_ctx.db.execute("SELECT source, error_type, message, traceback, payload FROM system_errors ORDER BY id").fetchall())
    for field, limit in limits.items():
        assert row[field].startswith("Browser:it") and len(row[field]) <= limit
        assert piece_in(row[field]) == "", field
    assert short == {"source": "Browser:JS", "error_type": "JSError", "message": "Only this", "traceback": "", "payload": ""}
