"""Saving the record of a model call: no part of a secret is kept, and a failure is reported, never breaks the call, and
doesn't stop later records."""

from contextlib import suppress
import io
import threading
import time
import urllib.error
from unittest.mock import patch

from akasa.db import get_connection
from akasa.hooks import hooks as kernel_hooks
import pytest

from insetu.core.llm.engine_llm import llm_bp
from insetu.core.llm.llm_drivers import InferenceText
from insetu.core.llm.llm_telemetry import record_llm_call_telemetry, select_session_llm_calls

LOGGER = "insetu.core.llm.llm_telemetry"


def _record(ctx, tag="test.record", **changes):
    record_llm_call_telemetry(ctx, **{
        "t_start": time.time(), "caller_tag": tag, "tier": "fast", "endpoint_id": "ep", "provider": "test", "model": "m",
        "output_schema": None, "prompt_joined": "the prompt text", "system_prompt": "", "status_str": "ok",
        "attempts_used": 1, "resp_str": "the reply text", **changes})


def _tags(ctx):
    return [row["caller_tag"] for row in select_session_llm_calls(ctx, None)]


@pytest.fixture
def other_connection(agent_workspace):
    """Another thread's connection to the workspace's llm.db."""
    opened = []
    thread = threading.Thread(target=lambda: opened.append(get_connection("llm", "default")))
    thread.start()
    thread.join()
    yield opened[0]
    opened[0].close()


def test_an_unsaved_record_is_reported_and_the_call_still_answers(agent_workspace, seed_api_llm_profile, caplog):
    """A warning in the log and one system error, both without the prompt or the reply."""
    ctx = seed_api_llm_profile("default", driver="anthropic")
    ctx.get_db("llm").execute("DROP TABLE llm_telemetry")
    with patch.object(kernel_hooks, "emit_system_error") as reported, caplog.at_level("INFO", logger=LOGGER), \
            patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(InferenceText("the reply text", ended="complete"), None)):
        reply = ctx.call("llm.complete", wait=True, tier="fast", caller_tag="test.record",
                         messages=[{"role": "user", "content": "the prompt text"}])
    assert reply["text"] == "the reply text"
    assert [r.levelname for r in caplog.records if r.name == LOGGER] == ["WARNING"]
    assert reported.call_count == 1
    said = reported.call_args.kwargs
    assert (said["source"], said["error_type"], said["workspace_id"]) == ("LLM:Telemetry", "OperationalError", "default")
    for text in (caplog.text, str(said)):
        assert "test.record" in text and "couldn't be saved" in text
        assert "the prompt text" not in text and "the reply text" not in text


@pytest.mark.parametrize("field, limit, column", [
    ("prompt_joined", 4000, "prompt_excerpt"), ("resp_str", 4000, "response_excerpt"), ("err_str", 1000, "error_message")])
def test_an_excerpt_keeps_no_part_of_a_secret(agent_workspace, field, limit, column):
    """Wherever the excerpt ends: before, inside or right after the secret."""
    ctx, secret = llm_bp.get_context("default"), "kept-out-0123456789"
    with patch("insetu.core.gather.context_assemble.collect_workspace_secrets", return_value=[secret]):
        for inside in (0, 1, len(secret) - 1, len(secret)):
            _record(ctx, f"test.{inside}", **{field: "." * (limit - inside) + secret + "." * 50})
    for row in select_session_llm_calls(ctx, None):
        kept = row[column]
        assert len(kept) == limit and kept.startswith("." * (limit - len(secret)))
        assert "k" not in kept, row["caller_tag"]


def test_a_providers_error_isnt_cut_before_it_is_scrubbed(agent_workspace, seed_api_llm_profile):
    """A provider's answer may repeat a secret anywhere in the part that the record keeps."""
    ctx, secret = seed_api_llm_profile("default", driver="gemini"), "kept-out-0123456789"
    refusal = urllib.error.HTTPError("https://a.example", 400, "Bad Request", {}, io.BytesIO(b"." * 290 + secret.encode()))
    with patch("insetu.core.gather.context_assemble.collect_workspace_secrets", return_value=[secret]), \
            patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=refusal), suppress(Exception):
        ctx.call("llm.complete", wait=True, tier="fast", caller_tag="test.record", messages=[{"role": "user", "content": "hi"}])
    said = select_session_llm_calls(ctx, None)[0]["error_message"]
    assert "HTTP 400" in said and "." * 290 in said
    assert "kept-out" not in said


def test_a_failing_report_doesnt_break_the_call(agent_workspace):
    """Guard: whatever goes wrong with the report itself, the caller keeps its reply."""
    ctx = llm_bp.get_context("default")
    ctx.get_db("llm").execute("DROP TABLE llm_telemetry")
    with patch.object(kernel_hooks, "emit_system_error", side_effect=RuntimeError("no event bus")):
        _record(ctx)


def test_later_records_are_saved_after_one_that_failed(agent_workspace, other_connection):
    """A save that met a lock leaves nothing open on its connection, so reads and other writers can't block the next one."""
    ctx = llm_bp.get_context("default")
    ctx.get_db("llm").execute("PRAGMA busy_timeout=50")
    other_connection.execute("BEGIN IMMEDIATE")
    _record(ctx, "test.locked_out")
    other_connection.rollback()
    assert _tags(ctx) == []
    other_connection.execute("INSERT INTO llm_telemetry (call_id, caller_tag, timestamp) VALUES ('x', 'test.other', 1)")
    other_connection.commit()
    _record(ctx, "test.next")
    assert _tags(ctx) == ["test.other", "test.next"]


def test_a_failed_clean_up_keeps_the_record_and_says_so(agent_workspace, caplog):
    """The record is saved before old ones are cleared: a clean-up that fails isn't reported as a lost record."""
    ctx = llm_bp.get_context("default")
    ctx.get_db("llm").execute("CREATE TRIGGER keep_all BEFORE DELETE ON llm_telemetry BEGIN SELECT RAISE(ABORT, 'kept for the test'); END")
    ctx.get_db("llm").execute("INSERT INTO llm_telemetry (call_id, caller_tag, timestamp) "
                              "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2000) SELECT 'old' || i, 'test.old', i FROM n")
    ctx.get_db("llm").commit()
    with patch.object(kernel_hooks, "emit_system_error") as reported, caplog.at_level("INFO", logger=LOGGER):
        _record(ctx, "test.saved")
    assert [row["caller_tag"] for row in select_session_llm_calls(ctx, None, limit=1, newest_first=True)] == ["test.saved"]
    assert not ctx.get_db("llm").in_transaction
    assert reported.call_count == 1
    assert "couldn't be cleared" in reported.call_args.kwargs["message"] and "kept for the test" in caplog.text
    assert "couldn't be saved" not in caplog.text
