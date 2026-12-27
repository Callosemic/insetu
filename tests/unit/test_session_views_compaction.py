"""Unit tests for session_views.compact_session_history error and cut-off fallback behavior."""

from unittest.mock import patch

from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.session_views import compact_session_history
from insetu.core.llm.llm_telemetry import select_session_llm_calls

from .workspace_fixtures import make_sse_response


def test_compact_session_history_falls_back_on_cutoff(agent_workspace, seed_api_llm_profile):
    """History compaction falls back to the deterministic receipt digest when its llm.complete call is cut off."""
    seed_api_llm_profile("default", driver="anthropic")
    agent_ctx = agent_bp.get_context("default")
    agent_ctx.settings.set("helper_mode", "ai_assisted")

    rows = [
        {
            "message_id": f"msg_{i:04d}",
            "seq": i,
            "role": "user" if i % 2 == 1 else "assistant",
            "content": f"Turn {i} message body.",
            "receipt": f"Receipt for turn {i}",
        }
        for i in range(1, 15)
    ]

    call_count = 0

    def fake_urlopen(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return make_sse_response("anthropic", "cut_off", text="partial summary")

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=fake_urlopen):
        _, summary_text, c_view = compact_session_history(agent_ctx, "ses_compact", rows)

    assert call_count == 1, f"Expected compact_session_history to call the model once, got {call_count}"
    assert c_view["blocks"], "Expected a compacted block for cold turns"
    block_text = c_view["blocks"][0]["summary_text"]
    assert "partial summary" not in block_text, f"Cut-off summary must not be saved: {block_text!r}"
    assert "Receipt for turn 1" in block_text
    assert "partial summary" not in summary_text
    llm_rows = select_session_llm_calls(agent_ctx, None, limit=1, newest_first=True)
    assert llm_rows, "Expected an llm_telemetry row for compact_session_history"
    row = dict(llm_rows[0])
    assert row["caller_tag"] == "agent.compact_history"
    assert row["attempts"] == 1
    assert row["status"] == "cut_off"
    assert row["ended"] == "cut_off"
