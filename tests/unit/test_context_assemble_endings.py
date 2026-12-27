"""Unit tests verifying assemble_context_payload (llm_scout) fails on a cut-off LLM reply."""

import json
from unittest.mock import patch

import pytest

from insetu.core.gather.blueprint import gather_bp
from insetu.core.gather.context_assemble import assemble_context_payload
from insetu.core.llm.llm_telemetry import select_session_llm_calls
from insetu.core.topology.engine_topology import force_topology_scan

from .workspace_fixtures import make_sse_response


def test_assemble_context_payload_fails_on_cutoff_in_llm_scout(agent_workspace, seed_api_llm_profile):
    """assemble_context_payload (strategy='llm_scout') fails on a cut-off reply just as it does on an HTTP error."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default", driver="anthropic")
    gather_ctx = gather_bp.get_context("default")

    cutoff_payload = json.dumps({
        "reference_targets": [{"filepath": "vfs://alpha/helper.py", "symbols": ["h"]}]
    })
    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response("anthropic", "cut_off", text=cutoff_payload)):
        with pytest.raises(Exception) as exc_info:
            assemble_context_payload(
                gather_ctx,
                edit_targets=["vfs://alpha/mod_a.py"],
                user_message="Update mod_a",
                strategy="llm_scout",
            )
    assert "cut off" in str(exc_info.value).lower(), f"Expected cut-off failure message, got: {exc_info.value!r}"
    rows = select_session_llm_calls(gather_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["attempts"] == 1 and row["status"] == "cut_off" and row["ended"] == "cut_off"
