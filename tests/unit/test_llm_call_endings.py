"""Unit tests for LLM driver call-ending detection, llm.complete failure handling, and llm_telemetry ending records."""

import io
import json
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
import pytest

from insetu.core.llm.engine_llm import llm_bp
from insetu.core.llm.llm_drivers import (
    run_single_inference,
    stream_anthropic,
    stream_gemini,
    stream_openai_compatible,
)
from insetu.core.llm.llm_telemetry import select_session_llm_calls

from .person_entry import as_person
from .workspace_fixtures import FakeSSEResponse, make_sse_response


def _call_llm_capture(llm_ctx, capability="llm.complete", **kwargs):
    """Invokes an LLM capability and returns (result_or_none, error_message_str)."""
    try:
        res = llm_ctx.call(capability, wait=True, **kwargs)
    except Exception as exc:
        return None, str(exc)
    if isinstance(res, dict) and res.get("error"):
        return res, str(res["error"])
    return res, ""


@pytest.mark.parametrize(
    "driver,scenario,expect_ok,expected_ended,expected_word,expect_partial",
    [
        # Anthropic
        ("anthropic", "finished", True, "complete", "", False),
        ("anthropic", "finished_stop_sequence", True, "complete", "", False),
        ("anthropic", "finished_no_blank_between_chunks", True, "complete", "", False),
        ("anthropic", "finished_no_blank_lines", True, "complete", "", False),
        ("anthropic", "cut_off", False, "cut_off", "max_tokens", True),
        ("anthropic", "cut_off_context_window", False, "cut_off", "model_context_window_exceeded", True),
        ("anthropic", "refused", False, "refused", "refusal", True),
        ("anthropic", "dropped_eof", False, "dropped", "", True),
        ("anthropic", "dropped_incomplete_read", False, "dropped", "", True),
        ("anthropic", "dropped_incomplete_read_no_blank_lines", False, "dropped", "", True),
        ("anthropic", "unknown", False, "dropped", "future_stop_reason", True),
        # Gemini
        ("gemini", "finished", True, "complete", "", False),
        ("gemini", "finished_no_trailing_blank", True, "complete", "", False),
        ("gemini", "finished_no_blank_between_chunks", True, "complete", "", False),
        ("gemini", "finished_no_blank_lines", True, "complete", "", False),
        ("gemini", "finished_error_null", True, "complete", "", False),
        ("gemini", "finished_error_empty_str", True, "complete", "", False),
        ("gemini", "finished_error_false", True, "complete", "", False),
        ("gemini", "finished_error_empty_list", True, "complete", "", False),
        ("gemini", "cut_off", False, "cut_off", "MAX_TOKENS", True),
        ("gemini", "cut_off_continuation", False, "cut_off", "CONTINUATION", True),
        ("gemini", "refused", False, "refused", "SAFETY", True),
        ("gemini", "refused_prompt_block", False, "refused", "PROHIBITED_CONTENT", False),
        ("gemini", "dropped_eof", False, "dropped", "", True),
        ("gemini", "dropped_incomplete_read", False, "dropped", "", True),
        ("gemini", "dropped_incomplete_read_no_blank_lines", False, "dropped", "", True),
        ("gemini", "unknown", False, "dropped", "OTHER", True),
        # OpenAI-compatible
        ("openai_compatible", "finished", True, "complete", "", False),
        ("openai_compatible", "finished_no_blank_between_chunks", True, "complete", "", False),
        ("openai_compatible", "finished_no_blank_lines", True, "complete", "", False),
        ("openai_compatible", "finished_space_blank_line", True, "complete", "", False),
        ("openai_compatible", "finished_indented_data_lines", True, "complete", "", False),
        ("openai_compatible", "finished_done_no_blank_open_conn", True, "complete", "", False),
        ("openai_compatible", "finished_error_null", True, "complete", "", False),
        ("openai_compatible", "finished_error_empty_str", True, "complete", "", False),
        ("openai_compatible", "finished_error_false", True, "complete", "", False),
        ("openai_compatible", "finished_error_empty_list", True, "complete", "", False),
        ("openai_compatible", "cut_off", False, "cut_off", "length", True),
        ("openai_compatible", "refused", False, "refused", "content_filter", True),
        ("openai_compatible", "dropped_eof", False, "dropped", "", True),
        ("openai_compatible", "dropped_incomplete_read", False, "dropped", "", True),
        ("openai_compatible", "dropped_incomplete_read_no_blank_lines", False, "dropped", "", True),
        ("openai_compatible", "unknown", False, "dropped", "tool_calls", True),
        ("openai_compatible", "unstated", True, "unstated", "", False),
        # Non-stream / pre-stream calls leave ended empty
        ("decisions", "decision_ok", True, "", "", False),
        ("anthropic", "pre_stream_http_error", False, "", "", False),
    ],
)
def test_driver_endings_classified_and_recorded(
    agent_workspace,
    seed_api_llm_profile,
    driver,
    scenario,
    expect_ok,
    expected_ended,
    expected_word,
    expect_partial,
):
    """Each API driver maps finished (including lenient SSE framing and falsy error fields), cut-off, refused, dropped, unknown, and unstated endings to the right outcome, text, and telemetry row; non-stream calls leave ended empty."""
    llm_ctx = seed_api_llm_profile("default", driver=driver)

    if scenario == "decision_ok":
        fake_resp = SimpleNamespace(json=lambda: {"answers": {"relevant": {"noul": 0.9}}})
        with patch("insetu.core.llm.llm_drivers.fetch_url", return_value=fake_resp):
            res, err_msg = _call_llm_capture(
                llm_ctx,
                messages=[{"role": "user", "content": "hi"}],
                tier="decision",
                caller_tag="test.ending_matrix",
            )
    elif scenario == "pre_stream_http_error":
        http_err = urllib.error.HTTPError(
            "https://api.anthropic.com/v1/messages", 503, "Service Unavailable", {}, io.BytesIO(b"unavailable")
        )
        with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=http_err):
            res, err_msg = _call_llm_capture(
                llm_ctx,
                messages=[{"role": "user", "content": "hi"}],
                tier="fast",
                caller_tag="test.ending_matrix",
            )
    else:
        reply_txt = "complete answer" if expect_ok else "partial answer"
        with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response(driver, scenario, text=reply_txt)):
            res, err_msg = _call_llm_capture(
                llm_ctx,
                messages=[{"role": "user", "content": "hi"}],
                tier="fast",
                caller_tag="test.ending_matrix",
            )

    rows = select_session_llm_calls(llm_ctx, None, limit=1, newest_first=True)
    assert rows, f"Expected an llm_telemetry row for {driver}/{scenario}"
    row = dict(rows[0])

    if expect_ok:
        assert not err_msg, f"Expected {driver}/{scenario} to succeed, got error: {err_msg}"
        if scenario != "decision_ok":
            assert isinstance(res, dict) and res.get("text") == "complete answer"
        assert row["status"] == "ok"
        assert row["ended"] == expected_ended
    else:
        assert err_msg, f"Expected {driver}/{scenario} to fail, but succeeded with: {res!r}"
        if expected_word:
            assert expected_word in err_msg, f"Expected provider word {expected_word!r} in error: {err_msg}"
        assert row["status"] != "ok"
        assert row["ended"] == expected_ended
        if expect_partial:
            assert "partial answer" in (row.get("response_excerpt") or ""), (
                f"Expected partial text in telemetry response_excerpt for {driver}/{scenario}, got {row.get('response_excerpt')!r}"
            )


@pytest.mark.parametrize(
    "driver,scenario,expected_msg,expect_partial",
    [
        ("openai_compatible", "stream_error", "Provider disconnected unexpectedly", True),
        ("openai_compatible", "stream_error_no_reason", "Upstream stream aborted", True),
        ("openai_compatible", "stream_error_event_only_done", "overloaded", True),
        ("openai_compatible", "stream_error_event_only_eof", "overloaded", True),
        ("openai_compatible", "stream_error_empty_obj", "{}", True),
        ("openai_compatible", "stream_error_event_plain_text", "upstream timed out", True),
        ("openai_compatible", "stream_error_event_json_string", "overloaded", True),
        ("openai_compatible", "stream_error_event_multiline_json", "overloaded", True),
        ("openai_compatible", "stream_error_data_before_event", "overloaded", True),
        ("openai_compatible", "stream_error_event_code_only", '"code": 500', True),
        ("openai_compatible", "stream_error_adjacent_done", "overloaded", True),
        ("openai_compatible", "stream_error_event_no_data", "OpenAI-compatible stream error", True),
        ("openai_compatible", "stream_error_string_val", "model crashed", True),
        ("openai_compatible", "stream_error_event_then_done_no_blank", "overloaded", True),
        ("openai_compatible", "stream_error_event_plain_then_done_no_blank", "upstream timed out", True),
        ("openai_compatible", "stream_error_event_nodata_then_done_no_blank", "OpenAI-compatible stream error", True),
        ("openai_compatible", "stream_error_event_then_finish_stop_no_blank", "overloaded", True),
        ("openai_compatible", "stream_error_event_then_finish_length_no_blank", "overloaded", True),
        ("openai_compatible", "stream_error_after_text_no_blank", "overloaded", True),
        ("openai_compatible", "stream_error_event_adjacent_done_open_conn", "overloaded", True),
        ("openai_compatible", "stream_error_empty_obj_with_finish", "{}", False),
        ("anthropic", "stream_error", "Overloaded", True),
        ("anthropic", "stream_error_event_then_end_turn_no_blank", "overloaded", True),
        ("anthropic", "stream_error_after_text_no_blank", "Overloaded", True),
        ("gemini", "stream_error", "Internal Gemini stream error", True),
        ("gemini", "stream_error_empty_obj", "{}", True),
        ("gemini", "stream_error_empty_obj_with_finish", "{}", False),
    ],
)
def test_in_stream_error_after_partial_text_fails(
    agent_workspace, seed_api_llm_profile, driver, scenario, expected_msg, expect_partial
):
    """An in-stream error event fails llm.complete on all three providers as dropped, preserving the provider's error message without internal metadata or duplicated prefix and recording the expected partial text excerpt."""
    llm_ctx = seed_api_llm_profile("default", driver=driver)
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response(driver, scenario, text="partial answer")):
        res, err_msg = _call_llm_capture(
            llm_ctx,
            messages=[{"role": "user", "content": "hi"}],
            tier="fast",
            caller_tag="test.stream_error",
        )

    assert err_msg, f"Expected in-stream error on {driver}/{scenario} to fail, got: {res!r}"
    assert expected_msg in err_msg, f"Expected provider error message {expected_msg!r} in {err_msg!r}"
    assert "_sse_" not in err_msg, f"Internal SSE metadata leaked into error message: {err_msg!r}"
    assert "partial answer" not in err_msg, f"Prior text chunk leaked into error message: {err_msg!r}"
    provider_label = {"openai_compatible": "OpenAI-compatible", "anthropic": "Anthropic", "gemini": "Gemini"}[driver]
    dup_prefix = f"{provider_label} stream error: {provider_label} stream error"
    assert dup_prefix not in err_msg, f"Duplicated stream error prefix in error message: {err_msg!r}"
    rows = select_session_llm_calls(llm_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["status"] == "dropped"
    assert row["ended"] == "dropped"
    excerpt = row.get("response_excerpt") or ""
    if expect_partial:
        assert "partial answer" in excerpt
    else:
        assert excerpt == "", f"Expected empty response_excerpt when error arrived on first chunk, got {excerpt!r}"


def test_cutoff_with_output_schema_makes_one_request(agent_workspace, seed_api_llm_profile):
    """A cut-off reply on a call with an output_schema fails immediately after one provider request instead of retrying for a better format."""
    llm_ctx = seed_api_llm_profile("default", driver="anthropic")
    call_count = 0

    def fake_urlopen(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return make_sse_response("anthropic", "cut_off", text='{"incomplete":')

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=fake_urlopen):
        res, err_msg = _call_llm_capture(
            llm_ctx,
            messages=[{"role": "user", "content": "return json"}],
            tier="fast",
            output_schema="json",
            max_retries=3,
            caller_tag="test.schema_no_retry",
        )

    assert err_msg, f"Expected cut-off call with output_schema to fail, got: {res!r}"
    assert call_count == 1, f"Cut-off reply must not retry schema formatting; made {call_count} request(s)"
    rows = select_session_llm_calls(llm_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["attempts"] == 1
    assert row["status"] != "ok"
    assert row["ended"] == "cut_off"


@pytest.mark.parametrize(
    "second_attempt_mode,expected_status,expected_ended",
    [
        ("cutoff_empty", "cut_off", "cut_off"),
        ("http_503", "http_error", ""),
    ],
)
def test_schema_retry_empty_failure_does_not_bleed_prior_response(
    agent_workspace, seed_api_llm_profile, second_attempt_mode, expected_status, expected_ended
):
    """A schema-retry attempt that fails with empty text records an empty response_excerpt rather than leaking attempt 1's text."""
    llm_ctx = seed_api_llm_profile("default", driver="anthropic")
    call_count = 0

    def fake_urlopen(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return make_sse_response("anthropic", "finished", text="not json")
        if second_attempt_mode == "cutoff_empty":
            return make_sse_response("anthropic", "cut_off", text="")
        raise urllib.error.HTTPError(
            "https://api.anthropic.com/v1/messages", 503, "Service Unavailable", {}, io.BytesIO(b"unavailable")
        )

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=fake_urlopen):
        res, err_msg = _call_llm_capture(
            llm_ctx,
            messages=[{"role": "user", "content": "return json"}],
            tier="fast",
            output_schema="json",
            max_retries=2,
            caller_tag="test.schema_retry_empty_failure",
        )

    assert err_msg, f"Expected second-attempt failure ({second_attempt_mode}) to fail, got: {res!r}"
    assert call_count == 2
    rows = select_session_llm_calls(llm_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["attempts"] == 2
    assert row["status"] == expected_status
    assert row["ended"] == expected_ended
    assert (row.get("response_excerpt") or "") == "", (
        f"Expected empty response_excerpt on empty-text retry failure, got {row.get('response_excerpt')!r}"
    )


@pytest.mark.parametrize(
    "scenario,expected_ending",
    [
        ("cut_off", "cut_off"),
        ("refused", "refused"),
        ("dropped_eof", "dropped"),
    ],
)
def test_run_single_inference_returns_two_tuple_with_ending_and_partial(scenario, expected_ending):
    """_run_single_inference still returns a 2-tuple where an unfinished reply gives empty text and an error string carrying .ending and .partial_text."""
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response("anthropic", scenario, text="partial answer")):
        result = run_single_inference("anthropic", "sk-test", "claude-test", [{"role": "user", "content": "hi"}], "")

    assert isinstance(result, tuple) and len(result) == 2
    text, err = result
    assert text == "", f"Expected empty text on unfinished reply, got {text!r}"
    assert isinstance(err, str) and err, f"Expected non-empty error string, got {err!r}"
    assert getattr(err, "ending", None) == expected_ending
    assert getattr(err, "partial_text", None) == "partial answer"


@pytest.mark.parametrize(
    "driver,scenario,expect_ok",
    [
        ("anthropic", "cut_off", False),
        ("gemini", "refused", False),
        ("openai_compatible", "dropped_eof", False),
        ("anthropic", "finished", True),
        ("gemini", "finished", True),
        ("openai_compatible", "finished", True),
        ("openai_compatible", "unstated", True),
    ],
)
def test_chat_completions_stream_wire_contract(
    agent_workspace, seed_api_llm_profile, driver, scenario, expect_ok
):
    """POST llm/chat/completions streams text and [DONE] without internal ended/ending keys, appending an error event only on unfinished streams and preserving literal JSON text."""
    seed_api_llm_profile("default", driver=driver)
    app = Flask(__name__)
    as_person(app)
    app.register_blueprint(llm_bp.bp)
    client = app.test_client()
    reply_text = 'complete answer {"ended": "x"}' if expect_ok else "partial answer"

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response(driver, scenario, text=reply_text)):
        resp = client.post(
            "/api/default/llm/chat/completions",
            json={
                "messages": [{"role": "user", "content": "hi"}],
                "tier": "fast",
                "caller_tag": "test.chat_stream_contract",
            },
        )
        body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    events = []
    saw_done = False
    for line in body.splitlines():
        if line.startswith("data: "):
            payload = line[6:].strip()
            if payload == "[DONE]":
                saw_done = True
            else:
                events.append(json.loads(payload))
    assert saw_done, f"Expected terminal [DONE] frame for {driver}/{scenario}, got body: {body!r}"
    assert all("ended" not in ev and "ending" not in ev for ev in events), (
        f"Expected no internal ended/ending keys on public SSE stream, got events: {events!r}"
    )
    assert "".join(ev.get("text", "") for ev in events) == reply_text
    error_events = [ev for ev in events if "error" in ev]
    if expect_ok:
        assert not error_events, f"Expected no SSE error event on finished stream for {driver}/{scenario}, got events: {events!r}"
    else:
        assert error_events, f"Expected an SSE error event for {driver}/{scenario}, got events: {events!r}"


@pytest.mark.parametrize("driver", ["anthropic", "gemini", "openai_compatible"])
def test_stream_yields_chunks_incrementally_without_blank_lines(driver):
    """Each streaming driver yields text deltas as they arrive even when the server omits blank lines between SSE events."""
    fake_resp = make_sse_response(driver, "finished_no_blank_lines", text="complete answer")
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=fake_resp):
        if driver == "anthropic":
            gen = stream_anthropic("sk-test", "claude-test", [{"role": "user", "content": "hi"}], "")
        elif driver == "gemini":
            gen = stream_gemini("sk-test", "gemini-test", [{"role": "user", "content": "hi"}], "")
        else:
            gen = stream_openai_compatible("http://127.0.0.1:11434/v1", "sk-test", "model-test", [{"role": "user", "content": "hi"}], "")

        first_text = ""
        lines_at_first_text = 0
        for sse_line in gen:
            if sse_line.startswith("data: "):
                obj = json.loads(sse_line[6:].strip())
                if "text" in obj:
                    first_text = obj["text"]
                    lines_at_first_text = fake_resp.lines_yielded
                    break

    assert first_text == "compl", f"Expected first text piece on {driver}, got {first_text!r}"
    assert lines_at_first_text < fake_resp.total_lines, (
        f"Expected driver {driver} to yield first text chunk before reading the entire stream "
        f"(read {lines_at_first_text}/{fake_resp.total_lines} lines)"
    )


@pytest.mark.parametrize(
    "last_lines,then_breaks,expected_error",
    [
        (b"event: error\ndata: upstream timed out\n", False, "stream error: upstream timed out"),
        (b"event: error\n", False, "stream error"),
        (b"event: error\ndata: upstream timed out\ndata: [DONE]\n", False, "stream error: upstream timed out"),
        (b'event: error\ndata: {"message": "overloaded"}\n', True, "stream error: overloaded"),
    ],
)
def test_error_without_closing_blank_line_is_reported(last_lines, then_breaks, expected_error):
    """An error with no blank line after it ends the stream with the provider's message, also at the end of the stream, above [DONE], or when the connection breaks."""
    text = b'data: {"choices": [{"delta": {"content": "half"}}]}\n\n'
    response = FakeSSEResponse([text, last_lines], raise_after=ConnectionResetError("reset") if then_breaks else None)
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=response):
        frames = list(stream_openai_compatible("http://127.0.0.1:11434/v1", "sk-test", "model-test", [{"role": "user", "content": "hi"}], ""))
    assert [json.loads(frame[6:]) for frame in frames] == [
        {"text": "half"},
        {"error": f"OpenAI-compatible {expected_error}", "ending": "dropped"},
    ]


@pytest.mark.parametrize("second_reply,expected_status", [('{"a": 1}', "ok_after_retry"), ("still not json", "schema_failed")])
def test_schema_retry_records_how_the_last_reply_ended(agent_workspace, seed_api_llm_profile, second_reply, expected_status):
    """A retry for the format records how its own reply ended, not how the first one did."""
    llm_ctx = seed_api_llm_profile("default", driver="openai_compatible")
    replies = [
        make_sse_response("openai_compatible", "unstated", text="not json"),
        make_sse_response("openai_compatible", "finished", text=second_reply),
    ]
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=replies):
        _call_llm_capture(
            llm_ctx,
            messages=[{"role": "user", "content": "return json"}],
            tier="fast",
            output_schema="json",
            max_retries=2,
            caller_tag="test.schema_retry_ended",
        )
    row = dict(select_session_llm_calls(llm_ctx, None, limit=1, newest_first=True)[0])
    assert (row["status"], row["ended"], row["attempts"]) == (expected_status, "complete", 2)


def test_llm_decide_fails_on_cutoff_reply(agent_workspace, seed_api_llm_profile):
    """llm.decide treats a cut-off reply from llm.complete as a failure rather than returning partial decision JSON."""
    llm_ctx = seed_api_llm_profile("default", driver="anthropic")
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response("anthropic", "cut_off", text='{"selected": "a"}')):
        res, err_msg = _call_llm_capture(
            llm_ctx,
            "llm.decide",
            context="Pick a or b",
            questions={"a": "Option A", "b": "Option B"},
            caller_tag="test.decide_cutoff",
        )

    assert err_msg, f"Expected llm.decide to fail on cut-off reply, but got: {res!r}"
    rows = select_session_llm_calls(llm_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["attempts"] == 1 and row["ended"] == "cut_off"
