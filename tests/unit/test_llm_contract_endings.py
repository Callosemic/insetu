"""Unit tests verifying all five llm.complete call sites in llm_contract.py fail on cut-off replies under /code and /auto, and web_chat records empty ended."""

import threading
from unittest.mock import patch

import pytest

from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.llm.llm_telemetry import select_session_llm_calls
from insetu.core.sdk import sync_vfs_barrier
from insetu.core.topology.engine_topology import force_topology_scan

from .workspace_fixtures import make_sse_response


_MAP_OVER_ROUTINE = """---
id: test_map_cutoff
title: Test Map Cutoff
default_epistemic_mode: explain
nodes:
  - id: shard_step
    type: llm
    tier: fast
    carries_step_mode: false
    parents: []
    map_over: '["one", "two"]'
---
## shard_step
Process {{ item }}.
"""

_REPEAT_ROUTINE = """---
id: test_repeat_cutoff
title: Test Repeat Cutoff
default_epistemic_mode: explain
nodes:
  - id: repeat_step
    type: llm
    tier: fast
    carries_step_mode: false
    parents: []
    repeat: 2
---
## repeat_step
Analyze the file.
"""


@pytest.mark.parametrize(
    "mode,call_site",
    [
        ("code", "main"),
        ("auto", "main"),
        ("code", "map_over"),
        ("code", "repeat"),
        ("code", "query_hop"),
        ("code", "kind_retry"),
    ],
)
def test_llm_contract_fails_on_cutoff_under_code_and_auto(
    agent_workspace, seed_api_llm_profile, mode, call_site
):
    """All five llm.complete call sites in llm_contract.py (main, map_over, repeat, query_hop, kind_retry) fail on a cut-off reply under /code and /auto."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("H = 2\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default", driver="anthropic")
    agent_ctx = agent_bp.get_context("default")

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    routine_id = "code" if mode == "code" else "workspace_turn"

    if call_site == "map_over":
        agent_ctx.vfs.save("ctx://routines/test_map_cutoff.md", _MAP_OVER_ROUTINE)
        sync_vfs_barrier("default")
        routine_id = "test_map_cutoff"
        responses = [
            make_sse_response("anthropic", "cut_off", text="partial shard 1"),
            make_sse_response("anthropic", "cut_off", text="partial shard 2"),
        ]
    elif call_site == "repeat":
        agent_ctx.vfs.save("ctx://routines/test_repeat_cutoff.md", _REPEAT_ROUTINE)
        sync_vfs_barrier("default")
        routine_id = "test_repeat_cutoff"
        responses = [
            make_sse_response("anthropic", "cut_off", text="partial repeat 1"),
            make_sse_response("anthropic", "cut_off", text="partial repeat 2"),
        ]
    elif call_site == "query_hop":
        first_reply = f"{c_open} QUERY_CONTEXT\nvfs://alpha/helper.py\n{c_exe}"
        responses = [
            make_sse_response("anthropic", "finished", text=first_reply),
            make_sse_response("anthropic", "cut_off", text="partial after query hop"),
        ]
    elif call_site == "kind_retry":
        first_reply = f"{c_open} TASK_MANAGE\nADD: T2 | kind: bogus_kind | Bad\n{c_exe}"
        responses = [
            make_sse_response("anthropic", "finished", text=first_reply),
            make_sse_response("anthropic", "cut_off", text="partial after kind retry"),
        ]
    elif mode == "auto":
        responses = [
            make_sse_response("anthropic", "finished", text='{"intent": "EDIT_CODE", "epistemic_mode": "edit", "scope_mode": "turn"}'),
            make_sse_response("anthropic", "cut_off", text="partial auto edit"),
        ]
    else:
        responses = [
            make_sse_response("anthropic", "cut_off", text="partial code edit"),
        ]

    idx = 0
    idx_lock = threading.Lock()

    def fake_urlopen(*args, **kwargs):
        nonlocal idx
        with idx_lock:
            call_num = idx
            idx += 1
        if call_num >= len(responses):
            raise AssertionError(
                f"Unexpected extra urlopen call #{call_num + 1} for {mode}/{call_site} (expected at most {len(responses)})"
            )
        return responses[call_num]

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=fake_urlopen):
        with pytest.raises(Exception) as exc_info:
            execute_declarative_routine(
                agent_ctx,
                routine_id=routine_id,
                mode=mode,
                user_prompt="Update mod_a.py",
                attached_files=["vfs://alpha/mod_a.py"],
            )
    assert "cut off" in str(exc_info.value).lower(), f"Expected cut-off failure message, got: {exc_info.value!r}"
    if call_site in ("map_over", "repeat"):
        assert 1 <= idx <= len(responses), f"Expected 1..{len(responses)} requests for {call_site}, got {idx}"
    else:
        assert idx == len(responses), f"Expected exactly {len(responses)} request(s) for {mode}/{call_site}, got {idx}"
    rows = select_session_llm_calls(agent_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["attempts"] == 1 and row["status"] == "cut_off" and row["ended"] == "cut_off"


def test_web_chat_handoff_records_empty_ended(agent_workspace):
    """Guard: a resumed web_chat handoff writes its llm_telemetry row with ended='' rather than 'complete'."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    paused = execute_declarative_routine(
        agent_ctx,
        routine_id="code",
        mode="code",
        user_prompt="Update mod_a.py",
        attached_files=["vfs://alpha/mod_a.py"],
        inputs={"transport": "manual"},
    )
    assert paused["status"] == "paused_for_user"

    res = execute_declarative_routine(
        agent_ctx,
        routine_id="code",
        mode="code",
        user_prompt="Update mod_a.py",
        envelope=RoutineEnvelope.from_checkpoint(paused["checkpoint"]),
        inputs={"transport": "manual", "handoff_responses": {"generate_patch": "Looks good, no changes needed."}},
    )
    assert res["status"] == "completed"
    rows = select_session_llm_calls(agent_ctx, None, limit=1, newest_first=True)
    assert rows
    row = dict(rows[0])
    assert row["provider"] == "web_chat"
    assert row["status"] == "ok"
    assert row["ended"] == ""
