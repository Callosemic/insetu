"""Sprint A2.8 Part 1 tests: step kinds, targets vs reads, run pins, mode prompts, tier floors, and delta keying."""

import ast
import json
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch

import akasa
import akasa.utils as akasa_utils
from flask import Flask
import pytest
from akasa.db import apply_declarative_schema, provision_workspace_schemas
from akasa.utils import load_config
from akasa.vfs import sync_vfs_barrier
import insetu.core.agent as agent_pkg
from insetu.core.agent import routine_loader as routine_loader_mod
from insetu.core.agent.engine_agent import AGENT_SCHEMA, _execute_agent_turn, agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.handoff_contract import build_web_chat_handoff_branch
from insetu.core.agent.llm_contract import prepare_llm_prompt_and_system
from insetu.core.agent.orchestrator import execute_declarative_routine
import insetu.core.agent.orchestrator as orchestrator_mod
from insetu.core.agent.plan_ledger import (
    apply_gather_plan_discoveries,
    apply_task_manage_to_plan,
    check_patch_against_step_scope,
    execute_bridge_sync_and_test_gate,
    partition_turn_task_directives,
    record_query_context_reads,
    record_step_read,
)
from insetu.core.agent.routine_check import check_routine
from insetu.core.agent.routine_grammar import (
    is_prose_document_uri,
    parse_routine_content,
    validate_routine_definition,
)
from insetu.core.agent.routine_loader import (
    list_available_routines,
    load_routine_definition,
    resolve_raw_node_prompt,
)
from insetu.core.agent import step_state as step_state_mod
from insetu.core.agent.schemas import plan as plan_schema_mod
from insetu.core.agent.schemas.plan import (
    PlanDocument,
    PlanTask,
    format_active_plan_meta_projection,
    get_plan_schema_directive,
    normalize_active_plan_dict,
    parse_plan_markdown,
    reduce_plan_actions,
    serialize_plan_markdown,
)
from insetu.core.agent.schemas.task_manage import extract_task_manage_directives
from insetu.core.agent.step_state import (
    EPISTEMIC_MODES,
    MODE_FLOOR_TIER,
    TIER_RANK,
    node_carries_step_mode,
    resolve_and_check_node_tier,
    resolve_step_state,
)
from insetu.core.agent.turn_settlement import (
    settle_completed_turn,
    settle_forward_rewind,
    settle_ingested_reply,
    settle_paused_turn,
    settle_plan_task_action,
)
from insetu.core.agent.working_set import reconcile_working_set_ttl
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA
from insetu.core.cartographer.cartographer import CARTOGRAPHER_SCHEMA
from insetu.core.gather.context_assemble import (
    discover_constitution_files,
    pack_envelope_working_set,
    resolve_envelope_query_directives,
)
from insetu.core.gather.engine_gather import VFS_INDEX_SCHEMA
from insetu.core.gather import rag_scout as rag_scout_mod
from insetu.core.gather.rag_proximity import expand_scouted_working_set_targets
from insetu.core.llm import engine_llm as engine_llm_mod
from insetu.core.llm import llm_catalog as llm_catalog_mod
from insetu.core.llm import llm_pool as llm_pool_mod
from insetu.core.llm.engine_llm import LLM_SCHEMA, llm_bp
from insetu.core.llm.llm_catalog import validate_tier_name
from insetu.core.llm.llm_pool import resolve_tier_execution_target
from insetu.core.sdk import execution_frame
from tests.unit.person_entry import as_person
from insetu.core.system.engine_system import system_bp
from insetu.core.topology.engine_topology import (
    TOPOLOGY_SCHEMA,
    force_topology_scan,
    mount_topology_volumes_dynamically,
)


@pytest.fixture
def workspace(agent_workspace):
    """Reuses the shared isolated single-repo ('alpha') workspace fixture."""
    return agent_workspace


def _seed_api_llm_profile():
    """Configures an API-backed compute pool via the shared workspace_fixtures helper."""
    from tests.unit.workspace_fixtures import seed_api_llm_profile_for_workspace as _seed_llm
    return _seed_llm()


# --- 1. Kinds, Scope Modes, Pills, and Refused-Kind Feedback (Item 1) ---

@pytest.mark.parametrize("kind", EPISTEMIC_MODES)
def test_all_six_plan_task_kinds_accepted(kind):
    """Each of the six epistemic kinds is preserved by normalize_active_plan_dict and TASK_MANAGE ADD/UPDATE."""
    plan = normalize_active_plan_dict([{"id": "T1", "kind": kind, "description": f"Run {kind} step"}])
    assert plan is not None
    assert plan["tasks"][0]["kind"] == kind

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    tm_text = (
        f"{c_open} TASK_MANAGE\n"
        f"ADD: T2 | kind: {kind} | Add {kind}\n"
        f"UPDATE: T1 | kind: {kind} | Update {kind}\n"
        f"{c_exe}"
    )
    acts, _ = extract_task_manage_directives(tm_text)
    assert len(acts) == 2
    assert acts[0].get("kind") == kind
    assert acts[1].get("kind") == kind


@pytest.mark.parametrize("bad_kind", ["test", "", "editt"])
def test_invalid_kind_refused_with_same_hop_note_api(workspace, bad_kind):
    """An invalid TASK_MANAGE kind is refused with a same-hop note back to the model over API (never coerced to edit)."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_reply = (
        f"Planning next step.\n"
        f"{c_open} TASK_MANAGE\n"
        f"ADD: T2 | kind: {bad_kind} | Run tests\n"
        f"{c_exe}"
    )
    good_reply = (
        f"Corrected kind.\n"
        f"{c_open} TASK_MANAGE\n"
        f"ADD: T2 | kind: verify | Run tests\n"
        f"{c_exe}"
    )
    seen_prompts = []

    def fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        seen_prompts.append(messages[-1]["content"])
        return (bad_reply if len(seen_prompts) == 1 else good_reply), None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="code",
            mode="code",
            user_prompt="Add a verification step",
            attached_files=["vfs://alpha/mod_a.py"],
        )

    assert len(seen_prompts) == 2, f"Expected same-hop retry on invalid kind {bad_kind!r}, got {len(seen_prompts)} call(s)"
    assert "explore" in seen_prompts[1] and "verify" in seen_prompts[1]
    staged = res["envelope"].staged_task_actions
    assert any(a.get("task_id") == "T2" and a.get("kind") == "verify" for a in staged)
    assert not any(a.get("task_id") == "T2" and a.get("kind") == "edit" for a in staged)


@pytest.mark.parametrize("bad_kind", ["test", "", "editt"])
def test_invalid_kind_refused_in_web_chat_re_pauses_and_stages_nothing(workspace, bad_kind):
    """Over web chat, a reply with an invalid kind re-pauses the same node with a refusal note and stages nothing (patches included)."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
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

    c_open, c_sep, c_rep, c_exe = "<" * 7, "=" * 7, ">" * 7 + " REPLACE", ">" * 7 + " EXECUTE"
    bad_wc_reply = (
        f"Here is the plan update and patch.\n"
        f"{c_open} TASK_MANAGE\n"
        f"ADD: T2 | kind: {bad_kind} | Run tests\n"
        f"{c_exe}\n\n"
        f"{c_open} FILE: vfs://alpha/mod_a.py\n"
        f"{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}"
    )
    repaused = execute_declarative_routine(
        agent_ctx,
        routine_id="code",
        mode="code",
        user_prompt="Update mod_a.py",
        envelope=RoutineEnvelope.from_checkpoint(paused["checkpoint"]),
        inputs={"transport": "manual", "handoff_responses": {"generate_patch": bad_wc_reply}},
    )

    assert repaused["status"] == "paused_for_user"
    assert repaused["pending_handoff"]["node_id"] == "generate_patch"
    prompt_out = repaused["pending_handoff"]["compiled_prompt"] + "\n" + str(repaused["envelope"].recalled_messages_text or "")
    assert "verify" in prompt_out and "audit" in prompt_out
    assert not repaused.get("unapplied_patches"), "Patches from a reply with a refused kind must not be staged"
    assert not any(a.get("kind") == "edit" for a in (repaused["envelope"].staged_task_actions or []))


def test_task_manage_update_changes_kind_and_refuses_invalid():
    """TASK_MANAGE UPDATE changes a step's kind to any of the six modes and refuses an unknown kind."""
    plan = normalize_active_plan_dict([{"id": "T1", "kind": "edit", "description": "Initial"}])
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"

    for new_kind in ("verify", "plan", "audit", "explain"):
        acts, _ = extract_task_manage_directives(f"{c_open} TASK_MANAGE\nUPDATE: T1 | kind: {new_kind} | Now {new_kind}\n{c_exe}")
        plan, _, _, _ = apply_task_manage_to_plan(plan, acts)
        assert plan["tasks"][0]["kind"] == new_kind

    bad_acts, _ = extract_task_manage_directives(f"{c_open} TASK_MANAGE\nUPDATE: T1 | kind: bogus | Bad\n{c_exe}")
    assert any(a.get("invalid_kind") == "bogus" for a in bad_acts), f"Expected invalid_kind marker on UPDATE, got {bad_acts}"


@pytest.mark.parametrize(
    "case_name,kwargs,expected_mode,expected_scope",
    [
        ("slash_ask", {"mode": "ask", "routine_id": "ask"}, "explain", "turn"),
        ("slash_plan", {"mode": "plan", "routine_id": "plan"}, "plan", "turn"),
        ("slash_code", {"mode": "code", "routine_id": "code"}, "edit", "turn"),
        ("pill_review", {"inputs": {"pill": "review"}}, "audit", "plan"),
        ("pill_explain", {"inputs": {"pill": "explain"}}, "explain", "plan"),
        ("pill_whats_next", {"inputs": {"pill": "whats_next"}}, "explain", "backlog"),
        (
            "active_step_verify_auto",
            {"mode": "auto", "routine_id": "workspace_turn", "active_plan": {"active_task_id": "T2", "tasks": [{"id": "T1", "kind": "edit", "completed": True}, {"id": "T2", "kind": "verify", "completed": False}]}},
            "verify",
            "step",
        ),
        (
            "drafted_verify_step",
            {"mode": "code", "routine_id": "code", "inputs": {"epistemic_mode": "verify"}, "active_plan": {"active_task_id": "T2", "tasks": [{"id": "T2", "kind": "verify", "completed": False}]}},
            "verify",
            "step",
        ),
        (
            "completed_plan",
            {"mode": "auto", "routine_id": "workspace_turn", "active_plan": {"active_task_id": None, "tasks": [{"id": "T1", "kind": "edit", "completed": True}]}},
            "explain",
            "plan",
        ),
    ],
)
def test_step_state_settled_deterministically_from_commands_pills_and_plan(case_name, kwargs, expected_mode, expected_scope):
    """Commands, pills, active step kind, and completed plans settle (epistemic_mode, scope_mode) deterministically with zero LLM calls."""
    got_mode, got_scope = resolve_step_state(**kwargs)
    assert (got_mode, got_scope) == (expected_mode, expected_scope), f"Case {case_name}: got {(got_mode, got_scope)}"


# --- 2. Targets, Reads, Run Pins, and QUERY_CONTEXT Persistence (Items 2 & 3) ---

def test_description_and_test_contract_files_land_in_reads_not_targets(workspace):
    """Files named in a step's description or test_contract go to reads, never targets."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("def help_fn():\n    return 1\n", encoding="utf-8")
    (workspace["repo"] / "tests").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "tests" / "test_mod_a.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_reads",
        pinned_repos=["alpha"],
        scouted_tasks=[
            {
                "id": "T1",
                "kind": "edit",
                "description": "Update mod_a.py while reading helper.py",
                "targets": ["vfs://alpha/mod_a.py"],
                "test_contract": "vfs://alpha/tests/test_mod_a.py",
            },
            {
                "id": "T2",
                "kind": "verify",
                "description": "Run tests",
                "targets": [],
            },
        ],
    )
    disc = expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Update mod_a.py", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    apply_gather_plan_discoveries(env, disc)
    t1 = env.active_plan["tasks"][0]
    assert t1["targets"] == ["vfs://alpha/mod_a.py"]
    assert "vfs://alpha/helper.py" in (t1.get("reads") or [])
    assert "vfs://alpha/tests/test_mod_a.py" in (t1.get("reads") or [])


def test_step_reads_mount_full_and_marked_read_only(workspace):
    """Step reads build on readonly_files, mount at full lens, and appear under READ-ONLY REFERENCE FILES."""
    (workspace["repo"] / "src").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "other").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "src" / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "other" / "ref_mod.py").write_text("def help_fn():\n    unique_body_marker = 98765\n    return unique_body_marker\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_reads_full",
        pinned_repos=["alpha"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/src/mod_a.py"], "reads": ["vfs://alpha/other/ref_mod.py"], "completed": False},
                {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": [], "completed": False},
            ],
        },
    )
    expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Edit mod_a", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    _, packed = pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/other/ref_mod.py" in env.readonly_files
    assert "vfs://alpha/other/ref_mod.py" not in env.editable_files
    assert "READ-ONLY REFERENCE FILES" in packed
    assert "vfs://alpha/other/ref_mod.py" in packed.split("READ-ONLY REFERENCE FILES", 1)[1].split("====", 1)[0]
    assert "unique_body_marker = 98765" in packed, "Step reads must mount at full lens, not sliced"


@pytest.mark.parametrize("patch_kind", ["direct_edit_only", "mixed_target_and_read", "cross_file_relocate_from_read"])
def test_patch_to_step_read_refused_including_cross_file_op(workspace, patch_kind):
    """A patch touching a step's read (named in description, no import link to target) is refused visibly."""
    (workspace["repo"] / "src").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "other").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "src" / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "other" / "ref_mod.py").write_text("def help_fn():\n    return 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_refuse_read",
        pinned_repos=["alpha"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [
                {
                    "id": "T1",
                    "kind": "edit",
                    "description": "Edit vfs://alpha/src/mod_a.py while referencing vfs://alpha/other/ref_mod.py",
                    "targets": ["vfs://alpha/src/mod_a.py"],
                    "reads": ["vfs://alpha/other/ref_mod.py"],
                    "completed": False,
                },
                {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": [], "completed": False},
            ],
        },
    )
    expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Edit mod_a", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    c_open, c_sep, c_rep, c_exe = "<" * 7, "=" * 7, ">" * 7 + " REPLACE", ">" * 7 + " EXECUTE"
    if patch_kind == "direct_edit_only":
        patch_txt = f"{c_open} FILE: vfs://alpha/other/ref_mod.py\n{c_open} SEARCH\n    return 1\n{c_sep}\n    return 2\n{c_rep}"
    elif patch_kind == "mixed_target_and_read":
        patch_txt = (
            f"{c_open} FILE: vfs://alpha/src/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}\n\n"
            f"{c_open} FILE: vfs://alpha/other/ref_mod.py\n{c_open} SEARCH\n    return 1\n{c_sep}\n    return 2\n{c_rep}"
        )
    else:
        patch_txt = (
            f"{c_open} RELOCATE\n"
            f"SYMBOL: help_fn\nFROM: vfs://alpha/other/ref_mod.py\nTO: vfs://alpha/src/mod_a.py\n{c_exe}"
        )

    env.set_node("generate_patch", {"status": "completed", "text": patch_txt})
    lock = threading.RLock()
    execute_bridge_sync_and_test_gate(
        agent_ctx, {"id": "apply_and_verify", "payload": {"dry_run": True}}, {"id": "code"}, "code", env, lock,
        cur_step=1, total_nodes=1, user_prompt="Edit", has_raw_patches=False, is_ai_assisted=False,
        active_profile_id=None, primary_repo_name="alpha", run_tests_val=False, strict_test_val=False,
        history_messages=None, final_response_text=patch_txt, last_transaction_id=None,
        turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None,
        set_node_state_fn=env.set_node,
    )
    gate_node = env.get_node("apply_and_verify") or {}
    assert gate_node.get("can_commit") is False, f"Patch kind '{patch_kind}' touching read-only ref_mod.py must be refused"
    assert "ref_mod.py" in str(gate_node.get("error") or "") or "read-only" in str(gate_node.get("error") or "").lower()


def test_patch_outside_targets_and_reads_staged_with_warning(workspace):
    """A patch to a file outside both targets and reads is still staged, with a warning."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("H = 1\n", encoding="utf-8")
    (workspace["repo"] / "unlisted.py").write_text("U = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_warn_outside",
        pinned_repos=["alpha"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
            ],
        },
    )
    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    patch_txt = f"{c_open} FILE: vfs://alpha/unlisted.py\n{c_open} SEARCH\nU = 1\n{c_sep}\nU = 2\n{c_rep}"
    env.set_node("generate_patch", {"status": "completed", "text": patch_txt})
    lock = threading.RLock()
    execute_bridge_sync_and_test_gate(
        agent_ctx, {"id": "apply_and_verify", "payload": {"dry_run": True}}, {"id": "code"}, "code", env, lock,
        cur_step=1, total_nodes=1, user_prompt="Edit", has_raw_patches=False, is_ai_assisted=False,
        active_profile_id=None, primary_repo_name="alpha", run_tests_val=False, strict_test_val=False,
        history_messages=None, final_response_text=patch_txt, last_transaction_id=None,
        turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None,
        set_node_state_fn=env.set_node,
    )
    gate_node = env.get_node("apply_and_verify") or {}
    assert gate_node.get("can_commit") is True
    warnings = gate_node.get("out_of_target_warnings") or []
    assert any("unlisted.py" in str(w) for w in warnings), f"Expected out-of-target warning for unlisted.py, got {warnings}"


def test_task_manage_update_promoting_read_to_target_staged_for_approval():
    """TASK_MANAGE UPDATE moving a file from reads into targets is staged for approval (never auto-applied)."""
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    raw_tm = f"{c_open} TASK_MANAGE\nUPDATE: T1 | targets: vfs://alpha/mod_a.py vfs://alpha/helper.py | Promote helper.py\n{c_exe}"
    ops_now, staged_ui, _ = partition_turn_task_directives(raw_tm, auto_complete=False, active_plan=plan)
    assert not any(a.get("op") == "update" and "vfs://alpha/helper.py" in (a.get("targets") or []) for a in ops_now), (
        "Read-to-target promotion must wait for human approval, not auto-apply"
    )
    assert any("vfs://alpha/helper.py" in (a.get("promote_reads") or []) for a in staged_ui)
    updated, _, _, _ = apply_task_manage_to_plan(plan, staged_ui)
    assert "vfs://alpha/helper.py" in updated["tasks"][0]["targets"]
    assert "vfs://alpha/helper.py" not in (updated["tasks"][0].get("reads") or [])


@pytest.mark.parametrize("brief_kind", ["plan_source_brief", "pinned_non_plan_brief"])
def test_run_pins_survive_step_rotation(workspace, brief_kind):
    """I-5, I-57: Both a plan-source brief (even when not user_pinned) and a run-pinned non-plan brief survive rotation, while ordinary user_pinned files demote."""
    (workspace["repo"] / "brief.md").write_text("# Brief\nSprint details.\n", encoding="utf-8")
    (workspace["repo"] / "step1.py").write_text("S1 = 1\n", encoding="utf-8")
    (workspace["repo"] / "step2.py").write_text("S2 = 1\n", encoding="utf-8")
    (workspace["repo"] / "other_pin.py").write_text("O = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_rot_{brief_kind}"
    plan = {
        "title": "Rotation Plan",
        "source_uri": "vfs://alpha/brief.md" if brief_kind == "plan_source_brief" else "",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Step 1", "targets": ["vfs://alpha/step1.py"], "reads": [], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Step 2", "targets": ["vfs://alpha/step2.py"], "reads": [], "completed": False},
        ],
    }
    init_ws = [
        {
            "filepath": "vfs://alpha/brief.md",
            "tier": "pinned",
            "idle_turns": 0,
            "user_pinned": (brief_kind == "pinned_non_plan_brief"),
            "run_pin": (brief_kind == "pinned_non_plan_brief"),
        },
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False},
        {"filepath": "vfs://alpha/other_pin.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Rotation", time.time(), json.dumps(init_ws), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    settle_plan_task_action(agent_ctx, session_id=sid, action="complete_and_advance", task_id="T1")
    row = agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
    ws_after = json.loads(row["working_set_json"] or "[]")
    brief_entry = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/brief.md"), None)
    assert brief_entry is not None
    assert brief_entry["tier"] == "pinned", f"{brief_kind}: brief.md must stay pinned at full lens across rotation"
    assert brief_entry.get("run_pin") is True
    step1_entry = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/step1.py"), None)
    assert step1_entry is not None
    assert step1_entry["tier"] == "reference", "Non-pinned prior target step1.py must demote on rotation"
    other_entry = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/other_pin.py"), None)
    assert other_entry is not None
    assert other_entry["tier"] == "pinned" and other_entry["user_pinned"] is True and other_entry.get("run_pin") is False


def test_query_context_file_recorded_in_step_reads_and_survives_turn(workspace):
    """A file fetched via QUERY_CONTEXT is recorded in the active step's reads and survives the next turn's scoping."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "extra.py").write_text("EXTRA = 42\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_qc_reads",
        pinned_repos=["alpha"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False},
                {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": [], "completed": False},
            ],
        },
    )
    added, _, qc_disc = resolve_envelope_query_directives(agent_ctx, env, ["vfs://alpha/extra.py"])
    record_query_context_reads(env, qc_disc)
    assert added == ["vfs://alpha/extra.py"]
    assert "vfs://alpha/extra.py" in (env.active_plan["tasks"][0].get("reads") or [])

    expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Continue T1", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    assert "vfs://alpha/extra.py" in env.readonly_files
    assert env.artifacts["vfs://alpha/extra.py"].lens == "full"


# --- 3. Mode-Driven Prompt Sections (Item 4) ---

def _compile_mode_prompt(agent_ctx, routine_id: str, node_id: str, mode_name: str) -> str:
    routine = load_routine_definition(agent_ctx, routine_id)
    node = next(n for n in routine["nodes"] if n["id"] == node_id)
    env = RoutineEnvelope(session_id="ses_mode_p", routine_id=routine_id, user_prompt="Test report: 3 passed, 1 failed", mode=routine_id)
    setattr(env, "epistemic_mode", mode_name)
    branch = build_web_chat_handoff_branch(
        agent_ctx, node, routine, routine_id, 0, env, threading.RLock(),
        user_prompt=env.user_prompt, routine_includes=[], context_nonce="abcd1234",
        secret_values=[], extra_inputs={}, is_manual_transport=True,
        session_id="ses_mode_p", session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
    )
    return branch["compiled_prompt"]


@pytest.mark.parametrize(
    "mode_name,routine_id,node_id",
    [
        ("explore", "ask", "initial_answer"),
        ("plan", "ask", "initial_answer"),
        ("audit", "ask", "initial_answer"),
        ("explain", "ask", "initial_answer"),
        ("edit", "code", "generate_patch"),
        ("verify", "code", "generate_patch"),
    ],
)
def test_each_mode_reaches_its_prompt_section_and_only_edit_asks_for_patches(workspace, mode_name, routine_id, node_id):
    """Each of the 6 modes selects its own declared mode_prompts section; only edit asks for patches."""
    agent_ctx = agent_bp.get_context("default")
    routine = load_routine_definition(agent_ctx, routine_id)
    node = next(n for n in routine["nodes"] if n["id"] == node_id)
    mode_prompts = node.get("mode_prompts") or {}
    assert mode_name in mode_prompts and mode_prompts[mode_name].strip(), (
        f"{routine_id}.md node '{node_id}' must declare a '## {node_id}:{mode_name}' section"
    )
    compiled = _compile_mode_prompt(agent_ctx, routine_id, node_id, mode_name)
    first_line = next(ln.strip() for ln in mode_prompts[mode_name].splitlines() if ln.strip())
    assert first_line in compiled

    if mode_name == "edit":
        assert "<<<<<<< FILE:" in compiled or "Yomama" in compiled
    else:
        assert "Apply the user instruction" not in compiled
        assert "Yomama Patch Protocol" not in compiled
        assert "<<<<<<< FILE:" not in compiled


def test_four_ask_modes_and_two_code_modes_compile_to_distinct_prompts(workspace):
    """The four ask modes compile to four distinct prompts, and code's edit/verify modes compile to two distinct prompts."""
    agent_ctx = agent_bp.get_context("default")
    ask_prompts = {m: _compile_mode_prompt(agent_ctx, "ask", "initial_answer", m) for m in ("explore", "plan", "audit", "explain")}
    assert len(set(ask_prompts.values())) == 4, "Each of the 4 ask modes must compile to a distinct prompt"

    code_edit = _compile_mode_prompt(agent_ctx, "code", "generate_patch", "edit")
    code_verify = _compile_mode_prompt(agent_ctx, "code", "generate_patch", "verify")
    assert code_edit != code_verify, "code.md edit and verify modes must compile to distinct prompts"


# --- 4. Tier Roles, Mode Floors, Legacy Aliases & Workspace Routines (Item 5) ---

@pytest.mark.parametrize(
    "mode_name,bad_tier",
    [
        ("plan", "standard"),
        ("edit", "standard"),
        ("verify", "fast"),
        ("audit", "thinking"),
        ("explain", "fast"),
    ],
)
def test_node_below_mode_floor_refused(mode_name, bad_tier):
    """A mode-carrying node declaring a tier below its mode's floor is refused with ValueError."""
    node = {"id": "work_step", "type": "llm", "tier": bad_tier, "carries_step_mode": True}
    with pytest.raises(ValueError, match=f"(?i)floor|{mode_name}|{bad_tier}"):
        resolve_and_check_node_tier(node, {"id": "custom", "nodes": [node]}, mode_name)


def test_mode_carrying_node_omitting_tier_uses_mode_floor_and_raise_accepted():
    """Omitting tier on a mode-carrying node resolves to the mode's default/floor; raising above floor and support nodes are accepted."""
    node_no_tier = {"id": "work_step", "type": "llm", "carries_step_mode": True}
    assert resolve_and_check_node_tier(node_no_tier, {"id": "r", "nodes": [node_no_tier]}, "edit") == "thinking"
    assert resolve_and_check_node_tier(node_no_tier, {"id": "r", "nodes": [node_no_tier]}, "audit") == "frontier"
    assert resolve_and_check_node_tier(node_no_tier, {"id": "r", "nodes": [node_no_tier]}, "plan") == "thinking"
    assert resolve_and_check_node_tier(node_no_tier, {"id": "r", "nodes": [node_no_tier]}, "verify") == "standard"

    node_raised = {"id": "work_step", "type": "llm", "tier": "frontier", "carries_step_mode": True}
    assert resolve_and_check_node_tier(node_raised, {"id": "r", "nodes": [node_raised]}, "edit") == "frontier"

    support_node = {"id": "scout", "type": "llm", "tier": "fast", "carries_step_mode": False}
    assert resolve_and_check_node_tier(support_node, {"id": "r", "nodes": [support_node]}, "edit") == "fast"


def test_custom_routine_without_carries_step_mode_enforces_floor():
    """A custom routine with no carries_step_mode field enforces the mode floor on its top-level non-classifier LLM node."""
    node = {"id": "my_step", "type": "llm", "tier": "fast"}
    with pytest.raises(ValueError, match="(?i)floor|edit|fast"):
        resolve_and_check_node_tier(node, {"id": "my_custom", "nodes": [node]}, "edit")


@pytest.mark.parametrize(
    "bad_tier",
    ["decide", "router", "jev", "low", "lite", "medium", "high", "reasoning", "max", "ultra", "bogus"],
)
def test_all_legacy_tier_aliases_and_unknown_names_refused(workspace, bad_tier):
    """Every legacy tier alias and unknown tier name is refused by validate_tier_name, resolve_tier_execution_target, and validate_routine_definition."""
    llm_ctx = _seed_api_llm_profile()
    with pytest.raises(ValueError):
        validate_tier_name(bad_tier)
    with pytest.raises(ValueError):
        resolve_tier_execution_target(llm_ctx, bad_tier)
    ok, err, _ = validate_routine_definition({
        "id": "bad_tier_routine",
        "nodes": [{"id": "s1", "type": "llm", "tier": bad_tier, "parents": []}],
    })
    assert not ok
    assert bad_tier in err


def test_workspace_routine_with_old_tier_name_reported_and_refused(workspace):
    """A workspace routine on disk with an old tier name is reported as invalid_tier in Routine Studio and refused when executed."""
    agent_ctx = agent_bp.get_context("default")
    old_md = (
        "---\n"
        "id: legacy_old\n"
        "title: Legacy Old Routine\n"
        "nodes:\n"
        "  - id: answer_step\n"
        "    type: llm\n"
        "    tier: medium\n"
        "    parents: []\n"
        "---\n\n"
        "## answer_step\nAnswer: {{ inputs.user_message }}\n"
    )
    agent_ctx.vfs.save("ctx://routines/legacy_old.md", old_md)
    sync_vfs_barrier("default")

    loaded = load_routine_definition(agent_ctx, "legacy_old")
    findings = check_routine(agent_ctx, loaded)
    assert any(f.get("code") == "invalid_tier" and f.get("severity") == "error" for f in findings), (
        f"Expected invalid_tier error finding, got {findings}"
    )

    sys_ctx = system_bp.get_context("default")
    listed = sys_ctx.call("agent.routines")
    legacy_summary = next((r for r in listed["routines"] if r["id"] == "legacy_old"), None)
    assert legacy_summary is not None
    assert any(p.get("code") == "invalid_tier" for p in (legacy_summary.get("problems") or []))

    _seed_api_llm_profile()
    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("mocked", None)):
        with pytest.raises(ValueError, match="medium"):
            execute_declarative_routine(agent_ctx, routine_id="legacy_old", user_prompt="Hello")


# --- 5. Same-Window Web-Chat Delta, Pre-Change Hashes & Rewind (Item 6) ---

def test_delta_unchanged_file_at_lower_lens_stays_listed(workspace):
    """An unchanged file sent at full and later packed at slice stays in unchanged_uris and keeps 'full' as highest lens."""
    (workspace["repo"] / "mod_a.py").write_text("def alpha():\n    body_val = 123\n    return body_val\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env = RoutineEnvelope(session_id="ses_delta_lens", web_chat_window_mode="same_window", pinned_repos=["alpha"])
    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env, [])
    env.sent_hashes.update(env.staged_sent_hashes)

    env.artifacts["vfs://alpha/mod_a.py"].lens = "slice"
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["unchanged_uris"]
    assert "vfs://alpha/mod_a.py" not in env.web_chat_delta_meta["changed_uris"]
    assert env.staged_sent_hashes["vfs://alpha/mod_a.py"].startswith("full:")


def test_delta_promoted_lens_resends_and_upgrades_highest_lens(workspace):
    """Guard: an unchanged file sent at slice and promoted to full re-sends and upgrades highest lens to full."""
    (workspace["repo"] / "mod_a.py").write_text("def alpha():\n    body_val = 123\n    return body_val\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env = RoutineEnvelope(session_id="ses_delta_prom", web_chat_window_mode="same_window", pinned_repos=["alpha"])
    env.apply_working_set_delta(slice_uris=["vfs://alpha/mod_a.py"], source="auto")
    pack_envelope_working_set(agent_ctx, env, [])
    env.sent_hashes.update(env.staged_sent_hashes)

    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["changed_uris"]
    assert env.staged_sent_hashes["vfs://alpha/mod_a.py"].startswith("full:")


def test_delta_changed_source_file_resends(workspace):
    """Guard: a file modified on disk re-sends even when requested at a lower lens."""
    mod_p = workspace["repo"] / "mod_a.py"
    mod_p.write_text("def alpha():\n    return 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env = RoutineEnvelope(session_id="ses_delta_chg", web_chat_window_mode="same_window", pinned_repos=["alpha"])
    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env, [])
    env.sent_hashes.update(env.staged_sent_hashes)

    mod_p.write_text("def alpha():\n    return 999\n", encoding="utf-8")
    env.artifacts["vfs://alpha/mod_a.py"].lens = "slice"
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["changed_uris"]


def test_delta_query_context_forces_resend_of_unchanged_file(workspace):
    """An unchanged file named in the current QUERY_CONTEXT is always re-sent in full."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env = RoutineEnvelope(session_id="ses_delta_qc", web_chat_window_mode="same_window", pinned_repos=["alpha"])
    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env, [])
    env.sent_hashes.update(env.staged_sent_hashes)

    resolve_envelope_query_directives(agent_ctx, env, ["vfs://alpha/mod_a.py"])
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["changed_uris"]
    assert "vfs://alpha/mod_a.py" not in env.web_chat_delta_meta["unchanged_uris"]


def test_delta_pre_change_sent_hashes_entry_upgrades_cleanly(workspace):
    """A pre-change sent_hashes entry (old rendered hash or malformed entry) safely re-sends once and upgrades to source-hash keying."""
    (workspace["repo"] / "mod_a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("def help_fn():\n    return 2\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env = RoutineEnvelope(
        session_id="ses_delta_legacy",
        web_chat_window_mode="same_window",
        pinned_repos=["alpha"],
        sent_hashes={
            "vfs://alpha/mod_a.py": "full:0000000000000000",
            "vfs://alpha/helper.py": "legacy_no_colon",
        },
    )
    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py", "vfs://alpha/helper.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["changed_uris"]
    assert "vfs://alpha/helper.py" in env.web_chat_delta_meta["changed_uris"]

    env.sent_hashes.update(env.staged_sent_hashes)
    env.artifacts["vfs://alpha/mod_a.py"].lens = "slice"
    env.artifacts["vfs://alpha/helper.py"].lens = "slice"
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["unchanged_uris"]
    assert "vfs://alpha/helper.py" in env.web_chat_delta_meta["unchanged_uris"]


def test_delta_after_rewind_honours_restored_sent_hashes(workspace):
    """After forward rewind, files sent before the rewound turn stay listed at lower lenses while files first sent in the rewound turn re-send."""
    (workspace["repo"] / "mod_a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("def help_fn():\n    return 2\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env_t1 = RoutineEnvelope(session_id="ses_delta_rw", web_chat_window_mode="same_window", pinned_repos=["alpha"])
    env_t1.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env_t1, [])
    t1_hashes = dict(env_t1.staged_sent_hashes)

    env_t2 = RoutineEnvelope(session_id="ses_delta_rw", web_chat_window_mode="same_window", pinned_repos=["alpha"], sent_hashes=dict(t1_hashes))
    env_t2.apply_working_set_delta(add=["vfs://alpha/mod_a.py", "vfs://alpha/helper.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env_t2, [])
    t2_hashes = dict(env_t2.staged_sent_hashes)

    now = time.time()
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, web_chat_state_json, seq_counter) VALUES (?, ?, ?, ?, 2)",
        ("ses_delta_rw", "Rewind Delta", now, json.dumps({"window_mode": "same_window", "sent_hashes": t2_hashes})),
    )
    agent_ctx.db.execute(
        "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) VALUES (?, ?, 1, 'user', 'Turn 1', 'Turn 1', ?, ?)",
        ("msg_rw_1", "ses_delta_rw", now, json.dumps({"__envelope__": {"working_set": [], "active_plan": None, "sent_hashes": {}}})),
    )
    agent_ctx.db.execute(
        "INSERT INTO chat_messages (message_id, session_id, seq, role, content, raw_content, timestamp, context_hashes_json) VALUES (?, ?, 2, 'user', 'Turn 2', 'Turn 2', ?, ?)",
        ("msg_rw_2", "ses_delta_rw", now + 1, json.dumps({"__envelope__": {"working_set": [], "active_plan": None, "sent_hashes": t1_hashes}})),
    )
    agent_ctx.db.commit()

    settle_forward_rewind(agent_ctx, message_id="msg_rw_2", restore_composer=True)
    row = agent_ctx.db.execute("SELECT web_chat_state_json FROM chat_sessions WHERE session_id='ses_delta_rw'").fetchone()
    restored_hashes = json.loads(row["web_chat_state_json"])["sent_hashes"]

    env_retry = RoutineEnvelope(session_id="ses_delta_rw", web_chat_window_mode="same_window", pinned_repos=["alpha"], sent_hashes=restored_hashes)
    env_retry.apply_working_set_delta(slice_uris=["vfs://alpha/mod_a.py"], add=["vfs://alpha/helper.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env_retry, [])
    assert "vfs://alpha/mod_a.py" in env_retry.web_chat_delta_meta["unchanged_uris"]
    assert "vfs://alpha/helper.py" in env_retry.web_chat_delta_meta["changed_uris"]


# --- Round 1 / Cluster C Red Tests: Reads, Targets, Promotion & Refusal Enforcement ---

def test_orchestrator_refuses_readonly_patch_without_staging_and_names_whole_batch(workspace):
    """I-14, I-58: A mixed target+read patch refused by apply_and_verify is not staged in unapplied_patches, and the refusal explains the whole batch was refused."""
    (workspace["repo"] / "src").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "other").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "src" / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "other" / "ref_mod.py").write_text("def help_fn():\n    return 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    mixed_patch = (
        "Updating mod_a and ref_mod.\n\n"
        f"{c_open} FILE: vfs://alpha/src/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}\n\n"
        f"{c_open} FILE: vfs://alpha/other/ref_mod.py\n{c_open} SEARCH\n    return 1\n{c_sep}\n    return 2\n{c_rep}"
    )
    active_plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/src/mod_a.py"], "reads": ["vfs://alpha/other/ref_mod.py"], "completed": False},
        ],
    }
    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(mixed_patch, None)):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="code",
            mode="code",
            user_prompt="Update mod_a",
            attached_files=["vfs://alpha/src/mod_a.py"],
            inputs={"active_plan": active_plan},
        )
    assert res["unapplied_patches"] == "", "Refused read-only patch must not be staged for one-click apply"
    assert "ref_mod.py" in res["response"]
    assert "whole" in res["response"].lower() or "target" in res["response"].lower()


@pytest.mark.parametrize("case", ["read_patch", "outside_patch"])
def test_ingest_reply_refuses_patch_to_step_read_and_warns_out_of_target(workspace, case):
    """I-53: Pasted replies via settle_ingested_reply refuse patches to active step reads and warn on files outside both targets and reads."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("H = 1\n", encoding="utf-8")
    (workspace["repo"] / "unlisted.py").write_text("U = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_ingest_scope_{case}"
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, 0)",
        (sid, "Ingest Scope", time.time(), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    if case == "read_patch":
        raw = f"Editing helper.\n\n{c_open} FILE: vfs://alpha/helper.py\n{c_open} SEARCH\nH = 1\n{c_sep}\nH = 2\n{c_rep}"
        res = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=raw)
        assert res["unapplied_patches"] == "", "Pasted patch touching a step read must not be staged"
        assert "helper.py" in str(res.get("readonly_refusal") or res.get("content") or "")
    else:
        raw = f"Editing unlisted.\n\n{c_open} FILE: vfs://alpha/unlisted.py\n{c_open} SEARCH\nU = 1\n{c_sep}\nU = 2\n{c_rep}"
        res = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=raw)
        assert "U = 2" in res["unapplied_patches"]
        warnings = res.get("out_of_target_warnings") or []
        assert any("unlisted.py" in str(w) for w in warnings), f"Expected out-of-target warning, got {warnings}"


def test_bridge_gate_refuses_active_plan_read_even_without_reads_expansion(workspace):
    """I-28: The read-only gate checks active_plan reads directly even when envelope.readonly_files was not populated by expand_scouted_working_set_targets."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("H = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_no_expand",
        pinned_repos=["alpha"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
            ],
        },
    )
    assert env.readonly_files == []
    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    patch_txt = f"{c_open} FILE: vfs://alpha/helper.py\n{c_open} SEARCH\nH = 1\n{c_sep}\nH = 2\n{c_rep}"
    env.set_node("generate_patch", {"status": "completed", "text": patch_txt})
    execute_bridge_sync_and_test_gate(
        agent_ctx, {"id": "apply_and_verify", "payload": {"dry_run": True}}, {"id": "code"}, "code", env, threading.RLock(),
        cur_step=1, total_nodes=1, user_prompt="Edit", has_raw_patches=False, is_ai_assisted=False,
        active_profile_id=None, primary_repo_name="alpha", run_tests_val=False, strict_test_val=False,
        history_messages=None, final_response_text=patch_txt, last_transaction_id=None,
        turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None,
        set_node_state_fn=env.set_node,
    )
    gate = env.get_node("apply_and_verify") or {}
    assert gate.get("can_commit") is False
    assert "helper.py" in str(gate.get("error") or "")


@pytest.mark.parametrize("case", ["rename_scope_read", "relocate_to_unlisted"])
def test_bridge_gate_refuses_rename_covering_read_and_warns_cross_file_target(workspace, case):
    """I-34: RENAME whose scope covers a step read is refused; RELOCATE targeting an unlisted file emits an out_of_target warning."""
    (workspace["repo"] / "src").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "other").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "src" / "mod_a.py").write_text("def move_me():\n    return 1\n", encoding="utf-8")
    (workspace["repo"] / "other" / "ref_mod.py").write_text("OLD_SYM = 1\n", encoding="utf-8")
    (workspace["repo"] / "unlisted.py").write_text("U = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id=f"ses_i34_{case}",
        pinned_repos=["alpha"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [
                {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/src/mod_a.py"], "reads": ["vfs://alpha/other/ref_mod.py"], "completed": False},
            ],
        },
    )
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    if case == "rename_scope_read":
        patch_txt = f"{c_open} RENAME\nTARGET: OLD_SYM\nREPLACE_WITH: NEW_SYM\nSCOPE: vfs://alpha/other/\n{c_exe}"
    else:
        patch_txt = f"{c_open} RELOCATE\nSYMBOL: move_me\nFROM: vfs://alpha/src/mod_a.py\nTO: vfs://alpha/unlisted.py\n{c_exe}"

    env.set_node("generate_patch", {"status": "completed", "text": patch_txt})
    execute_bridge_sync_and_test_gate(
        agent_ctx, {"id": "apply_and_verify", "payload": {"dry_run": True}}, {"id": "code"}, "code", env, threading.RLock(),
        cur_step=1, total_nodes=1, user_prompt="Edit", has_raw_patches=False, is_ai_assisted=False,
        active_profile_id=None, primary_repo_name="alpha", run_tests_val=False, strict_test_val=False,
        history_messages=None, final_response_text=patch_txt, last_transaction_id=None,
        turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None,
        set_node_state_fn=env.set_node,
    )
    gate = env.get_node("apply_and_verify") or {}
    if case == "rename_scope_read":
        assert gate.get("can_commit") is False
        assert "ref_mod.py" in str(gate.get("error") or "")
    else:
        assert gate.get("can_commit") is True
        warnings = gate.get("out_of_target_warnings") or []
        assert any("unlisted.py" in str(w) for w in warnings), f"Expected out-of-target warning for unlisted.py, got {warnings}"


def test_orchestrator_surfaces_out_of_target_warnings_in_result(workspace):
    """I-13: out_of_target_warnings from apply_and_verify are surfaced in execute_declarative_routine's return dict and response."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("H = 1\n", encoding="utf-8")
    (workspace["repo"] / "unlisted.py").write_text("U = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    patch_txt = f"Updating unlisted.\n\n{c_open} FILE: vfs://alpha/unlisted.py\n{c_open} SEARCH\nU = 1\n{c_sep}\nU = 2\n{c_rep}"
    active_plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(patch_txt, None)):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="code",
            mode="code",
            user_prompt="Update mod_a",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": active_plan},
        )
    warnings = res.get("out_of_target_warnings") or []
    assert any("unlisted.py" in str(w) for w in warnings), f"Expected out_of_target_warnings on routine result, got {warnings}"
    assert "unlisted.py" in res["response"]


def test_task_manage_update_non_read_target_not_falsely_staged_as_promotion(workspace):
    """I-2: settle_ingested_reply passes active_plan to partition_turn_task_directives so UPDATE adding a non-read target auto-applies rather than staging as promote_reads."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_non_read_upd"
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, 0)",
        (sid, "Non Read Update", time.time(), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    raw = f"Refined targets.\n\n{c_open} TASK_MANAGE\nUPDATE: T1 | targets: vfs://alpha/mod_a.py vfs://alpha/mod_b.py | Also edit mod_b\n{c_exe}"
    res = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=raw)
    assert res["task_manage_actions"] == [], f"Non-read target update must not be falsely staged as promote_reads: {res['task_manage_actions']}"
    assert "vfs://alpha/mod_b.py" in res["active_plan"]["tasks"][0]["targets"]


@pytest.mark.parametrize("case", ["add_upsert", "uncanonical_uri"])
def test_task_manage_add_upsert_and_uncanonical_uri_cannot_bypass_read_promotion(case):
    """I-3, I-4: TASK_MANAGE ADD upserting an existing task and uncanonical URIs are caught by the read-promotion gate."""
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    if case == "add_upsert":
        raw_tm = f"{c_open} TASK_MANAGE\nADD: T1 | targets: vfs://alpha/mod_a.py vfs://alpha/helper.py | Upsert T1\n{c_exe}"
    else:
        raw_tm = f"{c_open} TASK_MANAGE\nUPDATE: T1 | targets: vfs://alpha/mod_a.py alpha/helper.py | Uncanonical helper\n{c_exe}"
    ops_now, staged_ui, _ = partition_turn_task_directives(raw_tm, auto_complete=False, active_plan=plan)
    assert ops_now == [], f"Case '{case}' must not auto-apply read promotion: {ops_now}"
    assert any(a.get("promote_reads") for a in staged_ui), f"Case '{case}' must stage promote_reads: {staged_ui}"


@pytest.mark.parametrize("case", ["drop_prunes_ref", "preserves_user_pinned"])
def test_envelope_drop_prunes_reference_targets_and_preserves_user_pinned_source(case):
    """I-20, I-21: Dropping a file prunes reference_targets; add_reference_target never overwrites user_pinned or constitution."""
    env = RoutineEnvelope(session_id="ses_ref_clean", pinned_repos=["alpha"])
    if case == "drop_prunes_ref":
        env.add_reference_target("vfs://alpha/helper.py", reason="step_read", lens="full", source="step_read")
        assert "vfs://alpha/helper.py" in env.readonly_files
        env.apply_working_set_delta(drop=["vfs://alpha/helper.py"], source="probe")
        env.apply_working_set_delta(add=["vfs://alpha/helper.py"], source="user_pinned")
        assert "vfs://alpha/helper.py" in env.editable_files
        assert "vfs://alpha/helper.py" not in env.readonly_files
    else:
        env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
        env.add_reference_target("vfs://alpha/mod_a.py", reason="step_read", lens="full", source="step_read")
        assert env.artifacts["vfs://alpha/mod_a.py"].source == "user_pinned"
        assert "vfs://alpha/mod_a.py" in env.readonly_files, "D4: a step read wins over a user pin"
        assert "vfs://alpha/mod_a.py" not in env.editable_files


def test_single_task_plan_with_reads_renders_meta_banner():
    """I-35: A 1-task edit plan with reads renders the active plan banner including its read-only files."""
    plan = {
        "title": "Single Step Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    banner = format_active_plan_meta_projection(plan)
    assert "CURRENT ACTIVE STEP [T1]" in banner
    assert "vfs://alpha/helper.py" in banner


def test_plan_source_uri_skips_constitution_doc(workspace):
    """I-54a: plan_source_uri skips governance constitution docs and selects the actual brief in meta/data."""
    (workspace["repo"] / "docs").mkdir(parents=True, exist_ok=True)
    (workspace["repo"] / "docs" / "01_engineering_standards.md").write_text("# Standards\n", encoding="utf-8")
    (workspace["repo"] / "docs" / "brief.md").write_text("# Brief\n1. Do step 1\n", encoding="utf-8")
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_i54a",
        pinned_repos=["alpha"],
        scouted_tasks=[
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": []},
            {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": []},
        ],
    )
    env.refresh_constitution(["vfs://alpha/docs/01_engineering_standards.md"], "alpha")
    env.apply_working_set_delta(add=["vfs://alpha/docs/brief.md"], source="user_pinned")
    disc = expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Do step 1", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    apply_gather_plan_discoveries(env, disc)
    assert env.active_plan["source_uri"] == "vfs://alpha/docs/brief.md"


def test_global_code_slices_excludes_step_reads(workspace):
    """I-54b: expand_scouted_working_set_targets excludes step_reads from global_code_slices passed as slice_uris."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_i54b",
        pinned_repos=["alpha"],
        scouted_global_files=["vfs://alpha/helper.py"],
        scouted_tasks=[
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"]},
            {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": []},
        ],
    )
    captured_slice_uris = []
    orig_apply = env.apply_working_set_delta

    def _spy_apply(**kwargs):
        captured_slice_uris.extend(kwargs.get("slice_uris") or [])
        return orig_apply(**kwargs)

    with patch.object(env, "apply_working_set_delta", side_effect=_spy_apply):
        expand_scouted_working_set_targets(
            agent_ctx, env, user_prompt="Do step 1", all_sister_repos=["alpha"],
            primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
        )
    assert "vfs://alpha/helper.py" not in captured_slice_uris, (
        f"Step read helper.py must not be passed in slice_uris from global_code_slices: {captured_slice_uris}"
    )


# --- Round 2 (Cluster C Carryovers + Cluster A Red Tests) ---

def test_out_of_target_warning_fires_when_active_step_has_empty_targets():
    """Carryover: a patch touching a file outside reads when the active step has targets=[] emits an out-of-target warning."""
    plan = {
        "title": "Plan",
        "active_task_id": "T2",
        "tasks": [
            {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    patch_txt = f"{c_open} FILE: vfs://alpha/unlisted.py\n{c_open} SEARCH\nU = 1\n{c_sep}\nU = 2\n{c_rep}"
    ro_hits, warnings, _, _inexact = check_patch_against_step_scope(patch_txt, active_plan=plan)
    assert ro_hits == []
    assert any("unlisted.py" in w for w in warnings), f"Expected out-of-target warning when targets=[], got {warnings}"


def test_promoted_target_stored_canonically_and_removed_from_reads():
    """Carryover: promoting an uncanonical URI (alpha/helper.py) stores canonical vfs://alpha/helper.py in targets and removes it from reads."""
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    raw_tm = f"{c_open} TASK_MANAGE\nUPDATE: T1 | targets: vfs://alpha/mod_a.py alpha/helper.py | Promote helper\n{c_exe}"
    _, staged_ui, _ = partition_turn_task_directives(raw_tm, auto_complete=False, active_plan=plan)
    assert staged_ui
    updated, _, _, _ = apply_task_manage_to_plan(plan, staged_ui)
    assert "vfs://alpha/helper.py" in updated["tasks"][0]["targets"]
    assert "alpha/helper.py" not in updated["tasks"][0]["targets"]
    assert "vfs://alpha/helper.py" not in (updated["tasks"][0].get("reads") or [])


@pytest.mark.parametrize(
    "case_name,mode,routine_id,active_plan,expected_mode,expected_scope",
    [
        (
            "ask_during_edit_step",
            "ask",
            "ask",
            {"active_task_id": "T1", "tasks": [{"id": "T1", "kind": "edit", "completed": False}]},
            "explain",
            "turn",
        ),
        (
            "code_during_plan_step",
            "code",
            "code",
            {"active_task_id": "T1", "tasks": [{"id": "T1", "kind": "plan", "completed": False}]},
            "edit",
            "turn",
        ),
        (
            "code_after_completed_plan",
            "code",
            "code",
            {"active_task_id": None, "tasks": [{"id": "T1", "kind": "edit", "completed": True}]},
            "edit",
            "turn",
        ),
        (
            "plan_during_audit_step",
            "plan",
            "plan",
            {"active_task_id": "T1", "tasks": [{"id": "T1", "kind": "audit", "completed": False}]},
            "plan",
            "turn",
        ),
    ],
)
def test_explicit_commands_override_active_plan_and_completed_plan(case_name, mode, routine_id, active_plan, expected_mode, expected_scope):
    """I-1 (D1): Explicit /ask, /code, and /plan commands set their own mode regardless of active or completed plan steps."""
    got = resolve_step_state(mode=mode, routine_id=routine_id, active_plan=active_plan)
    assert got == (expected_mode, expected_scope), f"{case_name}: got {got}"


def test_mode_section_coverage_validated_and_missing_section_raises(workspace):
    """I-1: A mode-sectioned routine missing a required mode section fails validation/check and raises at runtime (never falling back to edit or empty)."""
    agent_ctx = agent_bp.get_context("default")
    incomplete_routine = {
        "id": "incomplete_modes",
        "default_epistemic_mode": "explain",
        "nodes": [
            {
                "id": "step_one",
                "type": "llm",
                "carries_step_mode": True,
                "parents": [],
                "mode_prompts": {"edit": "Edit only prompt."},
            }
        ],
    }
    ok, err, _ = validate_routine_definition(incomplete_routine)
    assert not ok and "explain" in err
    findings = check_routine(agent_ctx, incomplete_routine)
    assert any(f.get("code") == "missing_mode_section" and f.get("severity") == "error" for f in findings), (
        f"Expected missing_mode_section error finding, got {findings}"
    )
    with pytest.raises(ValueError, match="(?i)explain|section"):
        resolve_raw_node_prompt(agent_ctx, incomplete_routine["nodes"][0], incomplete_routine, epistemic_mode="explain")


def test_default_epistemic_mode_settles_custom_routine_and_warns_on_undeclared_bridge_sync(workspace):
    """I-59 (D2): default_epistemic_mode settles custom routines; bridge.sync without default_epistemic_mode warns in check_routine; built-in patch routines declare edit."""
    agent_ctx = agent_bp.get_context("default")
    declared_edit = {
        "id": "custom_patcher",
        "default_epistemic_mode": "edit",
        "nodes": [{"id": "s1", "type": "llm", "tier": "thinking", "parents": []}],
    }
    assert resolve_step_state(mode="auto", routine_id="custom_patcher", routine=declared_edit) == ("edit", "turn")

    undeclared_sync = {
        "id": "custom_sync_no_mode",
        "nodes": [
            {"id": "s1", "type": "llm", "tier": "standard", "parents": [], "prompt": "Patch."},
            {"id": "s2", "type": "exec", "capability": "bridge.sync", "parents": ["s1"]},
        ],
    }
    assert resolve_step_state(mode="auto", routine_id="custom_sync_no_mode", routine=undeclared_sync) == ("explain", "turn")
    findings = check_routine(agent_ctx, undeclared_sync)
    assert any(f.get("code") == "missing_default_epistemic_mode" and f.get("severity") == "warning" for f in findings), (
        f"Expected missing_default_epistemic_mode warning, got {findings}"
    )

    for rid in ("code", "bugfix", "implement", "refactor"):
        rdef = load_routine_definition(agent_ctx, rid)
        assert rdef.get("default_epistemic_mode") == "edit", f"Built-in routine '{rid}' must declare default_epistemic_mode: edit"


def test_submit_prompt_forwards_pill_epistemic_mode_and_scope_mode(workspace):
    """I-47a: submit_prompt forwards pill, epistemic_mode, and scope_mode into extra_inputs for the agent worker."""
    agent_ctx = agent_bp.get_context("default")
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, seq_counter) VALUES ('ses_pill_fwd', 'Pill', ?, 0)",
        (time.time(),),
    )
    agent_ctx.db.commit()

    captured = {}

    def _fake_submit(job_mgr_self, task_name, **kwargs):
        captured.update(kwargs)
        return "job_pill_1"

    with patch.object(type(agent_ctx.jobs), "submit", _fake_submit):
        res = agent_ctx.call(
            "agent.prompt",
            wait=False,
            session_id="ses_pill_fwd",
            prompt="Review work",
            mode="ask",
            pill="review",
            epistemic_mode="audit",
            scope_mode="plan",
        )
    assert res.get("job_id") == "job_pill_1"
    extra = captured.get("extra_inputs") or {}
    assert extra.get("pill") == "review"
    assert extra.get("epistemic_mode") == "audit"
    assert extra.get("scope_mode") == "plan"


def test_fast_nodes_piggyback_epistemic_mode_and_scope_mode(workspace):
    """I-47b: classify_intent piggybacks epistemic_mode and scope_mode onto RoutineEnvelope without an extra LLM call."""
    _seed_api_llm_profile()
    agent_ctx = agent_bp.get_context("default")
    calls = []

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        calls.append(model)
        if len(calls) == 1:
            return json.dumps({"intent": "CHAT_ONLY", "epistemic_mode": "audit", "scope_mode": "plan"}), None
        return "Audit findings.", None

    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(agent_ctx, routine_id="workspace_turn", mode="auto", user_prompt="Review the plan")
    assert len(calls) == 2, f"Expected 2 LLM calls (classify_intent + ask), got {len(calls)}"
    assert res["envelope"].epistemic_mode == "audit"
    assert res["envelope"].scope_mode == "plan"
    assert calls[1] == "model-frontier", f"Audit mode must run ask.md at frontier floor, got {calls[1]}"

    # Active step kind outranks classify_intent's piggybacked guess in /auto
    calls.clear()
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    active_edit_plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }

    def _fake_infer_override(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        calls.append(model)
        if len(calls) == 1:
            return json.dumps({"intent": "EDIT_CODE", "epistemic_mode": "explain", "scope_mode": "turn"}), None
        return "Editing mod_a.", None

    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer_override):
        res_edit = execute_declarative_routine(
            agent_ctx,
            routine_id="workspace_turn",
            mode="auto",
            user_prompt="Continue T1",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": active_edit_plan},
        )
    assert res_edit["envelope"].epistemic_mode == "edit"
    assert res_edit["envelope"].scope_mode == "step"
    assert "epistemic_mode" not in (res_edit["envelope"].inputs or {})


def test_resolve_and_check_node_tier_refuses_unknown_mode():
    """I-61: resolve_and_check_node_tier refuses an unknown epistemic_mode instead of coercing to edit."""
    node = {"id": "s1", "type": "llm", "tier": "thinking", "carries_step_mode": True}
    with pytest.raises(ValueError, match="bogus_mode"):
        resolve_and_check_node_tier(node, {"id": "r", "nodes": [node]}, "bogus_mode")


def test_unset_active_task_id_falls_back_to_first_open_task_and_qc_refreshes_banner(workspace):
    """I-41: Unset active_task_id falls back to the first open task in resolve_step_state and resolve_envelope_query_directives, and QUERY_CONTEXT refreshes active_plan_prompt_block."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "extra.py").write_text("EXTRA = 1\n", encoding="utf-8")
    force_topology_scan("default")

    plan = {
        "title": "Fallback Plan",
        "active_task_id": None,
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Done step", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": True},
            {"id": "T2", "kind": "verify", "description": "Open verify step", "targets": [], "reads": [], "completed": False},
        ],
    }
    assert resolve_step_state(mode="auto", routine_id="workspace_turn", active_plan=plan) == ("verify", "step")

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_i41",
        pinned_repos=["alpha"],
        active_plan=plan,
        active_plan_prompt_block="STALE BANNER",
    )
    _, _, qc_disc = resolve_envelope_query_directives(agent_ctx, env, ["vfs://alpha/extra.py"])
    record_query_context_reads(env, qc_disc)
    assert "vfs://alpha/extra.py" in (env.active_plan["tasks"][1].get("reads") or [])
    assert "vfs://alpha/extra.py" in env.active_plan_prompt_block


# --- Round 3 / Cluster B Red Tests: Kinds, Unified Refusal & Plan Markdown Round-Trip ---

def test_plan_tasks_invalid_kind_refused_without_crashing_and_stages_nothing(workspace):
    """I-9: An invalid kind in plan_tasks JSON never crashes fetch_context; the node ends refused with a visible message and nothing staged."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        prompt = messages[-1]["content"]
        if "Fast File Scout" in prompt:
            return json.dumps({"inspect_files": [], "requested_files": ["vfs://alpha/mod_a.py"], "reason": "ok"}), None
        if "Fast Plan Synthesizer" in prompt:
            return json.dumps({
                "tasks": [{"id": "T1", "kind": "bogus_kind", "description": "Update mod_a", "targets": ["vfs://alpha/mod_a.py"]}],
                "inspect_files": [],
                "missing_context_notes": "",
                "status": "ready",
                "reason": "ok",
            }), None
        return "Should not patch after refused plan.", None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a.py")

    assert res["unapplied_patches"] == ""
    assert res["envelope"].staged_task_actions == []
    assert "bogus_kind" in res["response"]
    assert "verify" in res["response"] and "audit" in res["response"]


@pytest.mark.parametrize("transport", ["api", "web_chat"])
def test_second_consecutive_invalid_kind_refused_with_nothing_staged(workspace, transport):
    """I-10: A second consecutive reply with an invalid kind ends refused with a visible message and stages nothing (patches included)."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    c_open, c_sep, c_rep, c_exe = "<" * 7, "=" * 7, ">" * 7 + " REPLACE", ">" * 7 + " EXECUTE"
    bad_reply = (
        f"Applying edit and adding step.\n"
        f"{c_open} TASK_MANAGE\nADD: T2 | kind: badkind | Bad step\n{c_exe}\n\n"
        f"{c_open} FILE: vfs://alpha/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}"
    )

    if transport == "api":
        _seed_api_llm_profile()
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(bad_reply, None)):
            res = execute_declarative_routine(
                agent_ctx,
                routine_id="code",
                mode="code",
                user_prompt="Update mod_a",
                attached_files=["vfs://alpha/mod_a.py"],
            )
    else:
        paused1 = execute_declarative_routine(
            agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
            attached_files=["vfs://alpha/mod_a.py"], inputs={"transport": "manual"},
        )
        paused2 = execute_declarative_routine(
            agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
            envelope=RoutineEnvelope.from_checkpoint(paused1["checkpoint"]),
            inputs={"transport": "manual", "handoff_responses": {"generate_patch": bad_reply}},
        )
        assert paused2["status"] == "paused_for_user"
        res = execute_declarative_routine(
            agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
            envelope=RoutineEnvelope.from_checkpoint(paused2["checkpoint"]),
            inputs={"transport": "manual", "handoff_responses": {"generate_patch": bad_reply}},
        )

    assert res["status"] == "completed"
    assert res["unapplied_patches"] == "", f"{transport}: 2nd bad kind reply must not stage patches"
    assert res["envelope"].staged_task_actions == []
    assert (res["envelope"].get_node("generate_patch") or {}).get("status") == "refused"
    assert "badkind" in res["response"]


def test_web_chat_kind_retry_preserves_recalled_messages_and_clears_feedback(workspace):
    """I-11a: Web-chat kind retry preserves recalled_messages_text, shows feedback on re-pause, and clears feedback after the retry."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    paused = execute_declarative_routine(
        agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
        attached_files=["vfs://alpha/mod_a.py"], inputs={"transport": "manual"},
    )
    env_paused = RoutineEnvelope.from_checkpoint(paused["checkpoint"])
    env_paused.recalled_messages_text = "RECALLED_MSG_SENTINEL"

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_reply = f"{c_open} TASK_MANAGE\nADD: T2 | kind: nope | Bad\n{c_exe}"
    repaused = execute_declarative_routine(
        agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
        envelope=env_paused,
        inputs={"transport": "manual", "handoff_responses": {"generate_patch": bad_reply}},
    )
    assert repaused["status"] == "paused_for_user"
    assert repaused["envelope"].recalled_messages_text == "RECALLED_MSG_SENTINEL", (
        "Kind retry must not overwrite envelope.recalled_messages_text"
    )
    assert "INVALID TASK KIND FEEDBACK" in repaused["pending_handoff"]["compiled_prompt"]

    good_reply = f"Fixed.\n{c_open} TASK_MANAGE\nADD: T2 | kind: verify | Good\n{c_exe}"
    done = execute_declarative_routine(
        agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
        envelope=RoutineEnvelope.from_checkpoint(repaused["checkpoint"]),
        inputs={"transport": "manual", "handoff_responses": {"generate_patch": good_reply}},
    )
    assert done["status"] == "completed"
    routine = load_routine_definition(agent_ctx, "code")
    node = next(n for n in routine["nodes"] if n["id"] == "generate_patch")
    later_branch = build_web_chat_handoff_branch(
        agent_ctx, node, routine, "code", 0, done["envelope"], threading.RLock(),
        user_prompt="Next turn", routine_includes=[], context_nonce="abcd", secret_values=[],
        extra_inputs={}, is_manual_transport=True, session_id="default",
        session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
    )
    assert "INVALID TASK KIND FEEDBACK" not in later_branch["compiled_prompt"]
    assert done["envelope"].recalled_messages_text == "RECALLED_MSG_SENTINEL"


def test_api_kind_retry_preserves_query_context_expansion(workspace):
    """I-11b: On API, a kind retry after a QUERY_CONTEXT hop preserves the expanded file content in the retry messages."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "extra.py").write_text("EXTRA_SENTINEL = 777\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    qc_reply = f"{c_open} QUERY_CONTEXT\nvfs://alpha/extra.py\n{c_exe}"
    bad_kind_reply = f"{c_open} TASK_MANAGE\nADD: T2 | kind: bogus | Bad\n{c_exe}"
    good_reply = f"Done.\n{c_open} TASK_MANAGE\nADD: T2 | kind: verify | Good\n{c_exe}"

    call_messages = []

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        call_messages.append(list(messages))
        if len(call_messages) == 1:
            return qc_reply, None
        if len(call_messages) == 2:
            return bad_kind_reply, None
        return good_reply, None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a",
            attached_files=["vfs://alpha/mod_a.py"],
        )
    assert len(call_messages) == 3
    retry_joined = "\n".join(m.get("content", "") for m in call_messages[2])
    assert "EXTRA_SENTINEL = 777" in retry_joined, "API kind retry dropped QUERY_CONTEXT expansion from hop_msgs"
    assert "INVALID TASK KIND FEEDBACK" in retry_joined
    assert any(a.get("task_id") == "T2" and a.get("kind") == "verify" for a in res["envelope"].staged_task_actions)


@pytest.mark.parametrize(
    "case,action",
    [
        ("invalid_kind_marker", {"op": "add", "task_id": "T2", "invalid_kind": "bogus", "description": "Bad"}),
        ("raw_bad_kind", {"op": "update", "task_id": "T1", "kind": "bogus", "description": "Bad"}),
    ],
)
def test_reduce_plan_actions_raises_on_invalid_kind(case, action):
    """I-33: reduce_plan_actions raises ValueError on an invalid kind instead of silently skipping or coercing."""
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Step 1", "targets": [], "reads": [], "completed": False}],
    }
    with pytest.raises(ValueError, match="bogus"):
        reduce_plan_actions(plan, [action])


def test_plan_markdown_round_trips_kind_and_reads_and_task_manage_checklist():
    """I-19: serialize_plan_markdown -> parse_plan_markdown round-trips kind and reads; TASK_MANAGE checklist lines preserve kind and reads."""
    doc = PlanDocument(
        tier="sprint",
        title="Roundtrip Plan",
        tasks=[
            PlanTask(
                id="T1",
                description="Audit mod_a",
                kind="audit",
                targets=["vfs://alpha/mod_a.py"],
                reads=["vfs://alpha/helper.py"],
                test_contract="vfs://alpha/tests/test_mod_a.py",
            ),
        ],
    )
    md = serialize_plan_markdown(doc)
    ok, parsed, err = parse_plan_markdown(md)
    assert ok and parsed is not None, err
    assert parsed.tasks[0].kind == "audit"
    assert parsed.tasks[0].reads == ["vfs://alpha/helper.py"]
    assert parsed.tasks[0].targets == ["vfs://alpha/mod_a.py"]

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    chk_tm = (
        f"{c_open} TASK_MANAGE\n"
        f"- [ ] [T2] Verify outputs <!-- kind: verify, targets: vfs://alpha/mod_a.py, reads: vfs://alpha/helper.py -->\n"
        f"{c_exe}"
    )
    acts, _ = extract_task_manage_directives(chk_tm)
    assert len(acts) == 1
    assert acts[0].get("kind") == "verify"
    assert acts[0].get("reads") == ["vfs://alpha/helper.py"]


def test_plan_prompts_and_schema_directive_document_six_kinds_and_reads(workspace):
    """I-42: get_plan_schema_directive and code.md's plan_tasks prompt both document all six kinds and reads."""
    directive = get_plan_schema_directive()
    assert "reads" in directive.lower()
    for k in EPISTEMIC_MODES:
        assert k in directive, f"get_plan_schema_directive missing kind '{k}'"

    agent_ctx = agent_bp.get_context("default")
    code_def = load_routine_definition(agent_ctx, "code")
    loop_node = next(n for n in code_def["nodes"] if n["id"] == "scout_and_plan_loop")
    plan_node = next(b for b in loop_node["body"] if b["id"] == "plan_tasks")
    plan_prompt = plan_node.get("prompt") or ""
    assert "reads" in plan_prompt.lower()
    for k in EPISTEMIC_MODES:
        assert k in plan_prompt, f"code.md plan_tasks prompt missing kind '{k}'"


# --- Round 4 Red Tests: Sub-Routine Refusal Carryover & Cluster D (Run Pins & Rotation) ---

def test_auto_subroutine_refusal_surfaces_message_and_stages_nothing(workspace):
    """Carryover: /auto routing to code carries a child node refusal up with non-empty ⛔ message, refused=True, and nothing staged."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_sep, c_rep, c_exe = "<" * 7, "=" * 7, ">" * 7 + " REPLACE", ">" * 7 + " EXECUTE"
    bad_reply = (
        f"Editing and adding step.\n"
        f"{c_open} TASK_MANAGE\nADD: T2 | kind: badkind | Bad step\n{c_exe}\n\n"
        f"{c_open} FILE: vfs://alpha/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}"
    )

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": "EDIT_CODE"}), None
        return bad_reply, None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="workspace_turn",
            mode="auto",
            user_prompt="Update mod_a",
            attached_files=["vfs://alpha/mod_a.py"],
        )

    assert res.get("refused") is True, f"Expected refused=True from /auto sub-routine refusal, got {res.get('refused')!r}"
    assert res["unapplied_patches"] == ""
    assert res["envelope"].staged_task_actions == []
    assert "⛔" in res["response"] and "badkind" in res["response"]


def test_reconcile_working_set_inserts_missing_run_pin_and_persists_run_pin_flag(workspace):
    """I-6, I-7: reconcile_working_set_ttl inserts a missing run pin, and settle_completed_turn persists run_pin=True on working_set_json rows."""
    ws_out = reconcile_working_set_ttl(
        [{"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False}],
        active_plan_targets=["vfs://alpha/step2.py"],
        run_pins=["vfs://alpha/brief.md"],
        advance_turn_age=False,
    )
    brief_row = next((w for w in ws_out if w.get("filepath") == "vfs://alpha/brief.md"), None)
    assert brief_row is not None, "I-6: missing run_pin must be inserted into working set"
    assert brief_row["tier"] == "pinned" and brief_row.get("run_pin") is True

    agent_ctx = agent_bp.get_context("default")
    sid = "ses_persist_run_pin"
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, '[]', '{}', 0)",
        (sid, "Persist Run Pin", time.time()),
    )
    agent_ctx.db.commit()
    s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()
    env = RoutineEnvelope(
        session_id=sid,
        routine_id="code",
        active_plan={
            "title": "Persist Plan",
            "source_uri": "vfs://alpha/brief.md",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
        },
        run_pinned_files=["vfs://alpha/brief.md"],
    )
    env.apply_working_set_delta(add=["vfs://alpha/brief.md", "vfs://alpha/mod_a.py"], source="user_pinned")
    settle_completed_turn(
        agent_ctx,
        session_id=sid,
        s_row=s_row,
        user_prompt="Run step",
        mode="code",
        attached_files=["vfs://alpha/brief.md", "vfs://alpha/mod_a.py"],
        read_only_files=[],
        existing_ws_list=[],
        existing_web_chat_state={},
        updated_summary="",
        updated_compacted_view={},
        routine_result={"response": "Done.", "raw_response": "Done.", "mode": "code", "routine_id": "code", "envelope": env},
    )
    saved_ws = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    saved_brief = next((w for w in saved_ws if w.get("filepath") == "vfs://alpha/brief.md"), None)
    saved_mod = next((w for w in saved_ws if w.get("filepath") == "vfs://alpha/mod_a.py"), None)
    assert saved_brief is not None and saved_brief.get("run_pin") is True
    assert saved_mod is not None and saved_mod.get("run_pin") is False


@pytest.mark.parametrize("case", ["reads_only_next_step", "empty_next_step"])
def test_rotation_edge_cases_empty_targets_and_read_idle_turns_reset(workspace, case):
    """I-29: Advancing to a step with empty targets demotes prior targets (even if reads is also empty) and resets idle_turns on active reads."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_i29_{case}"
    t2_reads = ["vfs://alpha/helper.py"] if case == "reads_only_next_step" else []
    plan = {
        "title": "Edge Rotation",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Step 1", "targets": ["vfs://alpha/step1.py"], "reads": [], "completed": False},
            {"id": "T2", "kind": "verify", "description": "Step 2", "targets": [], "reads": t2_reads, "completed": False},
        ],
    }
    init_ws = [
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
        {"filepath": "vfs://alpha/helper.py", "tier": "reference", "idle_turns": 5, "user_pinned": False, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Edge Rot", time.time(), json.dumps(init_ws), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    settle_plan_task_action(agent_ctx, session_id=sid, action="complete_and_advance", task_id="T1")
    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    step1_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/step1.py"), None)
    assert step1_row is not None and step1_row["tier"] == "reference", f"{case}: prior target step1.py must demote when next step has targets=[]"
    if case == "reads_only_next_step":
        helper_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/helper.py"), None)
        assert helper_row is not None and helper_row["idle_turns"] == 0, "Active read must reset idle_turns to 0 on rotation"


# --- Round 4b Red Tests: Run-Pin Release, Turn-Start Hydration & Rewind Snapshot ---

def test_completing_last_plan_task_releases_run_pin(workspace):
    """Gap 1a: Completing the last open task in a plan releases run_pin=False on the brief so it ages and evicts normally."""
    (workspace["repo"] / "brief.md").write_text("# Brief\n", encoding="utf-8")
    (workspace["repo"] / "step1.py").write_text("S1 = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = "ses_release_last"
    plan = {
        "title": "Single Step Plan",
        "source_uri": "vfs://alpha/brief.md",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Only step", "targets": ["vfs://alpha/step1.py"], "reads": [], "completed": False},
        ],
    }
    init_ws = [
        {"filepath": "vfs://alpha/brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Release Last", time.time(), json.dumps(init_ws), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    settle_plan_task_action(agent_ctx, session_id=sid, action="complete_and_advance", task_id="T1")
    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    brief_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/brief.md"), None)
    assert brief_row is not None
    assert brief_row.get("run_pin") is False, "Completing the last task must release run_pin on the brief"

    aged = list(ws_after)
    for _ in range(10):
        aged = reconcile_working_set_ttl(aged, run_pins=[], advance_turn_age=True)
    assert not any(w.get("filepath") == "vfs://alpha/brief.md" for w in aged), "Released brief must age and evict normally"


@pytest.mark.parametrize(
    "case,old_src,new_src",
    [
        ("sourced_to_sourced", "vfs://alpha/old_brief.md", "vfs://alpha/new_brief.md"),
        ("sourced_to_unsourced", "vfs://alpha/old_brief.md", ""),
        ("unsourced_to_sourced", "", "vfs://alpha/new_brief.md"),
    ],
)
def test_replacing_plan_source_releases_old_run_pin_and_pins_new(workspace, case, old_src, new_src):
    """Gap 1b: Any change in plan source_uri from a stored plan with tasks (including to or from '') releases old run pins and pins the new source."""
    (workspace["repo"] / "old_brief.md").write_text("# Old\n", encoding="utf-8")
    (workspace["repo"] / "new_brief.md").write_text("# New\n", encoding="utf-8")
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_replace_plan_src_{case}"
    old_plan = {
        "title": "Old Plan",
        "source_uri": old_src,
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Old step", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    init_ws = [
        {"filepath": "vfs://alpha/old_brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/mod_a.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Replace Plan", time.time(), json.dumps(init_ws), json.dumps(old_plan)),
    )
    agent_ctx.db.commit()
    s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

    new_plan = {
        "title": "New Plan",
        "source_uri": new_src,
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "New step", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    env_rp = ["vfs://alpha/old_brief.md"] + ([new_src] if new_src else [])
    env = RoutineEnvelope(
        session_id=sid,
        routine_id="code",
        active_plan=new_plan,
        run_pinned_files=env_rp,
    )
    attached = ([new_src] if new_src else []) + ["vfs://alpha/mod_a.py"]
    env.apply_working_set_delta(add=attached, source="user_pinned")
    settle_completed_turn(
        agent_ctx,
        session_id=sid,
        s_row=s_row,
        user_prompt="Start new plan",
        mode="code",
        attached_files=attached,
        read_only_files=[],
        existing_ws_list=init_ws,
        existing_web_chat_state={},
        updated_summary="",
        updated_compacted_view={},
        routine_result={"response": "Started.", "raw_response": "Started.", "mode": "code", "routine_id": "code", "envelope": env},
    )
    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    old_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/old_brief.md"), None)
    assert old_row is not None and old_row.get("run_pin") is False, f"{case}: Old brief must have run_pin released: {old_row}"
    if new_src:
        new_row = next((w for w in ws_after if w.get("filepath") == new_src), None)
        assert new_row is not None and new_row.get("run_pin") is True, f"{case}: New brief must have run_pin=True: {new_row}"


def test_non_plan_run_pin_hydrated_at_turn_start_survives_step_deferral(workspace):
    """Gap 2: A run_pin=True working_set_json row that is not the plan source is hydrated at turn start and survives step deferral."""
    (workspace["repo"] / "non_plan_brief.md").write_text("# Extra Brief\nKeep me.\n", encoding="utf-8")
    (workspace["repo"] / "step1.py").write_text("S1 = 1\n", encoding="utf-8")
    (workspace["repo"] / "step2.py").write_text("S2 = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = "ses_hydrate_run_pin"
    plan = {
        "title": "Two Step Plan",
        "source_uri": "",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit step1", "targets": ["vfs://alpha/step1.py"], "reads": [], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Edit step2", "targets": ["vfs://alpha/step2.py"], "reads": [], "completed": False},
        ],
    }
    init_ws = [
        {"filepath": "vfs://alpha/non_plan_brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Hydrate Run Pin", time.time(), json.dumps(init_ws), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    res = _execute_agent_turn(
        agent_ctx,
        session_id=sid,
        user_prompt="Execute T1",
        mode="code",
        attached_files=["vfs://alpha/step1.py", "vfs://alpha/non_plan_brief.md"],
        read_only_files=[],
        extra_inputs={"transport": "manual"},
    )
    assert res["artifact"]["status"] == "paused_for_user"
    assert "vfs://alpha/non_plan_brief.md" in res["artifact"]["read_only_files"], (
        f"Non-plan run_pin must be hydrated read-only at full lens and survive step deferral: {res['artifact']['read_only_files']}"
    )
    assert "vfs://alpha/non_plan_brief.md" not in res["artifact"]["attached_files"]


def test_rewind_snapshot_preserves_run_pin_flag(workspace):
    """Gap 3: submit_prompt preserves run_pin on pre_ws rows so forward rewind restores run_pin=True."""
    (workspace["repo"] / "brief.md").write_text("# Brief\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = "ses_rewind_run_pin"
    init_ws = [
        {"filepath": "vfs://alpha/brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": True},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, '{}', 0)",
        (sid, "Rewind Run Pin", time.time(), json.dumps(init_ws)),
    )
    agent_ctx.db.commit()

    with patch.object(type(agent_ctx.jobs), "submit", return_value="job_rw_rp"):
        sent = agent_ctx.call(
            "agent.prompt",
            wait=False,
            session_id=sid,
            prompt="Run turn",
            mode="code",
            attached_files=["vfs://alpha/brief.md"],
        )
    msg_id = sent["message_id"]

    agent_ctx.db.execute("UPDATE chat_sessions SET working_set_json='[]' WHERE session_id=?", (sid,))
    agent_ctx.db.commit()

    settle_forward_rewind(agent_ctx, message_id=msg_id, restore_composer=False)
    restored_ws = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    brief_row = next((w for w in restored_ws if w.get("filepath") == "vfs://alpha/brief.md"), None)
    assert brief_row is not None
    assert brief_row.get("run_pin") is True, f"Rewind snapshot must preserve run_pin=True: {brief_row}"


# --- Round 5a Red Tests: Tier SSOT, HTTP 400 Routes, All Built-in/Extension Routines, Cost Accounting ---

def test_cognitive_tiers_single_home_in_llm_catalog_and_epistemic_modes_ssot():
    """I-26: COGNITIVE_TIERS and validate_tier_name live in llm_catalog.py; schemas/plan.py imports EPISTEMIC_MODES (retiring VALID_TASK_KINDS)."""
    assert hasattr(llm_catalog_mod, "COGNITIVE_TIERS"), "COGNITIVE_TIERS must live in insetu.core.llm.llm_catalog"
    assert hasattr(llm_catalog_mod, "validate_tier_name"), "validate_tier_name must live in insetu.core.llm.llm_catalog"
    assert step_state_mod.COGNITIVE_TIERS is llm_catalog_mod.COGNITIVE_TIERS
    assert step_state_mod.validate_tier_name is llm_catalog_mod.validate_tier_name
    assert engine_llm_mod.COGNITIVE_TIERS is llm_catalog_mod.COGNITIVE_TIERS
    assert not hasattr(plan_schema_mod, "VALID_TASK_KINDS"), "VALID_TASK_KINDS must be retired in favor of EPISTEMIC_MODES"
    assert plan_schema_mod.EPISTEMIC_MODES is step_state_mod.EPISTEMIC_MODES


@pytest.mark.parametrize("endpoint", ["resolve_target", "complete", "chat/completions"])
def test_llm_routes_return_400_on_invalid_tier(workspace, endpoint):
    """I-25: engine_llm routes return HTTP 400 with an error message on unknown/legacy tier names instead of HTTP 500."""
    _seed_api_llm_profile()
    app = as_person(Flask(__name__))
    app.register_blueprint(llm_bp.bp)
    client = app.test_client()
    payload = {
        "tier": "medium",
        "caller_tag": "test:i25",
        "messages": [{"role": "user", "content": "Hello"}],
    }
    resp = client.post(f"/api/default/llm/{endpoint}", json=payload)
    assert resp.status_code == 400, f"POST llm/{endpoint} with tier='medium' returned {resp.status_code}, expected 400"
    body = resp.get_json() or {}
    assert "medium" in str(body.get("error") or ""), f"Expected 'medium' in 400 error body, got {body}"


def test_every_discovered_builtin_and_extension_routine_is_canonical_and_passes_floor(workspace):
    """I-24 (D3): Every routine from list_available_routines(ctx) (extensions included) validates cleanly, declares default_epistemic_mode and carries_step_mode, and passes mode floors."""
    import insetu.core.sdk as _insetu_sdk
    import insetu.core.testing.engine_testing as _eng_testing
    import insetu.extensions.git.engine_git as _eng_git

    assert _eng_testing.testing_bp is not None and _eng_git.git_bp is not None
    agent_ctx = agent_bp.get_context("default")
    orig_is_ext_enabled = _insetu_sdk.is_extension_enabled
    orig_mods = agent_ctx.get_active_modules

    def _is_enabled(ext_name, *args, **kwargs):
        return True if ext_name == "git" else orig_is_ext_enabled(ext_name, *args, **kwargs)

    with patch.object(_insetu_sdk, "is_extension_enabled", side_effect=_is_enabled), \
            patch.object(agent_ctx, "get_active_modules", side_effect=lambda: list(dict.fromkeys(list(orig_mods()) + ["git"]))):
        summaries = list_available_routines(agent_ctx)
        ids = {s["id"] for s in summaries}
        assert {"code", "ask", "scout_context", "debt_ratchet", "map_reduce_audit", "symbol_refactor", "upkeep", "close_session", "diff_audit"}.issubset(ids)

        for summary in summaries:
            rid = summary["id"]
            routine = load_routine_definition(agent_ctx, rid)
            ok, err, _ = validate_routine_definition(routine)
            assert ok, f"Routine '{rid}' failed validation: {err}"

            findings = check_routine(agent_ctx, routine)
            bad_findings = [
                f for f in findings
                if f.get("severity") == "error" or f.get("code") == "missing_default_epistemic_mode"
            ]
            assert bad_findings == [], f"Routine '{rid}' has check_routine findings: {bad_findings}"

            all_llm = []
            for n in (routine.get("nodes") or []):
                if not isinstance(n, dict):
                    continue
                if str(n.get("type", "llm")).lower() == "llm":
                    all_llm.append(n)
                elif str(n.get("type") or "").lower() == "loop":
                    for bn in (n.get("body") or n.get("nodes") or []):
                        if isinstance(bn, dict) and str(bn.get("type", "llm")).lower() == "llm":
                            all_llm.append(bn)

            for ln in all_llm:
                assert isinstance(ln.get("carries_step_mode"), bool), (
                    f"Routine '{rid}' LLM node '{ln.get('id')}' must explicitly declare carries_step_mode: true|false"
                )

            if rid != "workspace_turn" and all_llm:
                def_mode = str(routine.get("default_epistemic_mode") or "").strip().lower()
                assert def_mode in EPISTEMIC_MODES, f"Routine '{rid}' must declare default_epistemic_mode in {EPISTEMIC_MODES}"
                draft_modes = list(routine.get("mode_sections") or [def_mode])
                for m_name in draft_modes:
                    resolved_tiers = [resolve_and_check_node_tier(ln, routine, m_name) for ln in all_llm]
                    min_tier = MODE_FLOOR_TIER[m_name]
                    assert any(TIER_RANK.get(t, -1) >= TIER_RANK[min_tier] for t in resolved_tiers), (
                        f"Routine '{rid}' under mode '{m_name}' resolved tiers {resolved_tiers}, expected >= '{min_tier}'"
                    )


def test_orchestrator_cost_accounting_uses_resolved_node_tier(workspace):
    """I-23: llm_contract records the resolved tier on node_record['tier'] and orchestrator passes it to estimate_call_cost_usd."""
    _seed_api_llm_profile()
    agent_ctx = agent_bp.get_context("default")
    seen_cost_tiers = []

    def _spy_cost(ws_id, tier, model, in_tok, out_tok, is_web_chat=False):
        seen_cost_tiers.append(tier)
        return 0.01

    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("Audit report.", None)), \
            patch("insetu.core.agent.orchestrator.estimate_call_cost_usd", side_effect=_spy_cost):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="ask",
            mode="audit",
            user_prompt="Audit this module",
        )
    node_state = res["envelope"].get_node("initial_answer") or {}
    assert node_state.get("tier") == "frontier", f"Expected node_record['tier']=='frontier', got {node_state.get('tier')!r}"
    assert seen_cost_tiers == ["frontier"], f"Expected estimate_call_cost_usd to receive 'frontier', got {seen_cost_tiers}"


# --- Round 5b Red Tests: Purity, Hygiene, I-15, I-22, I-36, I-38, I-40, I-44 ---

def test_step_state_module_purity_and_extractions():
    """5b purity & I-44a: accumulate_scout_candidates lives in rag_scout.py, resolve_raw_node_prompt in routine_loader.py, and step_state.py has no gather/prompts imports."""
    assert hasattr(rag_scout_mod, "accumulate_scout_candidates"), "accumulate_scout_candidates must move to rag_scout.py"
    assert hasattr(routine_loader_mod, "resolve_raw_node_prompt"), "resolve_raw_node_prompt must move to routine_loader.py"
    assert not hasattr(step_state_mod, "accumulate_scout_candidates"), "accumulate_scout_candidates must be removed from step_state.py"
    assert not hasattr(step_state_mod, "resolve_raw_node_prompt"), "resolve_raw_node_prompt must be removed from step_state.py"

    src = Path(step_state_mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported_mods = {
        node.module for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not any(m.startswith(("insetu.core.gather", "insetu.core.prompts")) for m in imported_mods), (
        f"step_state.py must stay pure without gather/prompts imports, found {imported_mods}"
    )


def test_resolve_tier_execution_target_is_public_in_llm_pool():
    """I-44e: llm_pool exposes public resolve_tier_execution_target (retiring private _resolve_tier_execution_target)."""
    assert hasattr(llm_pool_mod, "resolve_tier_execution_target")
    assert not hasattr(llm_pool_mod, "_resolve_tier_execution_target")


def test_query_context_force_resend_clears_after_pack(workspace):
    """I-15: query_context_requested_uris is cleared after packing so the file is not force-resent in full on every later pack."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")

    env = RoutineEnvelope(session_id="ses_i15", web_chat_window_mode="same_window", pinned_repos=["alpha"])
    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    pack_envelope_working_set(agent_ctx, env, [])
    env.sent_hashes.update(env.staged_sent_hashes)

    resolve_envelope_query_directives(agent_ctx, env, ["vfs://alpha/mod_a.py"])
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["changed_uris"]
    assert env.query_context_requested_uris == [], "query_context_requested_uris must be cleared after packing"

    env.sent_hashes.update(env.staged_sent_hashes)
    pack_envelope_working_set(agent_ctx, env, [])
    assert "vfs://alpha/mod_a.py" in env.web_chat_delta_meta["unchanged_uris"]
    assert "vfs://alpha/mod_a.py" not in env.web_chat_delta_meta["changed_uris"]


def test_check_routine_reports_invalid_tier_inside_loop_body(workspace):
    """I-22: check_routine inspects loop body LLM nodes and reports invalid_tier errors."""
    agent_ctx = agent_bp.get_context("default")
    routine = {
        "id": "loop_bad_tier",
        "default_epistemic_mode": "edit",
        "nodes": [
            {
                "id": "outer_loop",
                "type": "loop",
                "parents": [],
                "body": [
                    {"id": "inner_step", "type": "llm", "tier": "medium", "parents": [], "prompt": "Work."},
                ],
            }
        ],
    }
    findings = check_routine(agent_ctx, routine)
    assert any(
        f.get("code") == "invalid_tier" and f.get("node") == "inner_step" and f.get("severity") == "error"
        for f in findings
    ), f"Expected invalid_tier error on loop body node 'inner_step', got {findings}"


@pytest.mark.parametrize("case", ["string_false", "transitive_llm_exec_llm", "missing_id"])
def test_node_carries_step_mode_transitive_parents_string_false_and_missing_id(case):
    """I-36: node_carries_step_mode handles string 'false', transitive llm -> exec -> llm ancestry, and missing node id."""
    if case == "string_false":
        node = {"id": "scout", "type": "llm", "carries_step_mode": "false"}
        assert node_carries_step_mode(node, {"id": "r", "nodes": [node]}) is False
    elif case == "transitive_llm_exec_llm":
        n1 = {"id": "prep_llm", "type": "llm", "tier": "fast", "parents": []}
        n2 = {"id": "mid_exec", "type": "exec", "capability": "topology.overview", "parents": ["prep_llm"]}
        n3 = {"id": "final_llm", "type": "llm", "tier": "thinking", "parents": ["mid_exec"]}
        routine = {"id": "r", "nodes": [n1, n2, n3]}
        assert node_carries_step_mode(n1, routine) is False, "Upstream LLM feeding another LLM through an exec node must not carry step mode"
        assert node_carries_step_mode(n3, routine) is True
    else:
        node = {"type": "llm", "tier": "fast"}
        assert node_carries_step_mode(node, {"id": "r", "nodes": [node]}) is False


def test_invalid_mode_suffix_rejected_and_empty_templated_tier_falls_back_to_mode_default(workspace):
    """I-38: Unknown mode suffixes in ## node:mode are rejected by validate_routine_definition and check_routine; empty templated tier falls back to mode default."""
    agent_ctx = agent_bp.get_context("default")
    bad_suffix_routine = {
        "id": "bad_suffix",
        "default_epistemic_mode": "edit",
        "nodes": [
            {
                "id": "work",
                "type": "llm",
                "carries_step_mode": True,
                "parents": [],
                "mode_prompts": {"edit": "Edit prompt.", "bogus_mode": "Unknown mode section."},
            }
        ],
    }
    ok, err, _ = validate_routine_definition(bad_suffix_routine)
    assert not ok and "bogus_mode" in err, f"Expected validate_routine_definition to reject bogus_mode, got {(ok, err)}"
    findings = check_routine(agent_ctx, bad_suffix_routine)
    assert any(f.get("code") == "invalid_mode_section" and f.get("severity") == "error" for f in findings), (
        f"Expected invalid_mode_section error finding, got {findings}"
    )

    tpl_node = {
        "id": "work",
        "type": "llm",
        "tier": "{{ inputs.custom_tier }}",
        "carries_step_mode": True,
        "parents": [],
        "prompt": "Do work.",
    }
    tpl_routine = {"id": "tpl_tier", "default_epistemic_mode": "edit", "nodes": [tpl_node]}
    env = RoutineEnvelope(session_id="ses_i38", routine_id="tpl_tier", epistemic_mode="edit", user_prompt="Go")
    tier_val, _, _ = prepare_llm_prompt_and_system(
        agent_ctx, tpl_node, tpl_routine, env,
        user_prompt="Go", routine_includes=[], context_nonce="abcd", secret_values=[],
        extra_inputs={}, context_lock=threading.RLock(), include_context=False,
    )
    assert tier_val == "thinking", f"Empty interpolated tier must fall back to mode default 'thinking', got {tier_val!r}"


def test_code_verify_step_without_targets_skips_scout_and_plan_loop(workspace):
    """I-40: Running /code on a verify step with targets=[] skips load_overview and scout_and_plan_loop."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    verify_plan = {
        "title": "Verify Plan",
        "active_task_id": "T2",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": True},
            {"id": "T2", "kind": "verify", "description": "Verify test output", "targets": [], "reads": [], "completed": False},
        ],
    }
    calls = []

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        calls.append(messages[-1]["content"])
        if kwargs.get("output_schema") == "json":
            return json.dumps({"inspect_files": [], "requested_files": [], "tasks": [], "status": "ready", "reason": "ok"}), None
        return "Verification checks passed.", None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="code",
            mode="code",
            user_prompt="All 10 tests passed.",
            inputs={"active_plan": verify_plan, "epistemic_mode": "verify"},
        )
    assert res["status"] == "completed"
    assert len(calls) == 1, f"Verify step with targets=[] must skip scout_and_plan_loop (1 LLM call expected, got {len(calls)})"
    assert "evaluating verification output" in calls[0].lower()


def test_routine_authoring_guide_documents_step_state_frontmatter_and_floors():
    """I-44f: routine_authoring_guide.md documents default_epistemic_mode, carries_step_mode, mode_sections, ## node:mode, and tier floors with a valid example."""
    guide_path = Path(agent_pkg.__file__).resolve().parent / "prompts" / "routine_authoring_guide.md"
    guide_text = guide_path.read_text(encoding="utf-8")
    for token in ("default_epistemic_mode", "carries_step_mode", "mode_sections", "## step_two:edit", "## step_two:verify", "floor"):
        assert token in guide_text, f"routine_authoring_guide.md missing documentation for '{token}'"

    example_md = guide_text.split("```markdown\n", 1)[1].split("\n```", 1)[0]
    fm_block = example_md.split("---\n", 2)[1]
    nodes_keys = [ln for ln in fm_block.splitlines() if ln.strip() == "nodes:"]
    assert len(nodes_keys) == 1, f"Example frontmatter must declare exactly one 'nodes:' key, found {len(nodes_keys)}"

    parsed_example = parse_routine_content(example_md, fallback_id="my_custom_routine", is_markdown=True)
    ok_ex, err_ex, _ = validate_routine_definition(parsed_example)
    assert ok_ex, f"Authoring guide example routine failed validation: {err_ex}"
    step_two = next(n for n in parsed_example["nodes"] if n["id"] == "step_two")
    assert set((step_two.get("mode_prompts") or {}).keys()) == {"edit", "verify"}


# --- Step 7 Review Fix Red Tests (F1–F4) ---

@pytest.mark.parametrize("case", ["readonly_refusal", "out_of_target_warning"])
def test_auto_subroutine_carries_readonly_refusal_and_out_of_target_warnings(workspace, case):
    """F1: Under /auto (workspace_turn -> code), child refused_readonly and out_of_target_warnings propagate to the root result."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "helper.py").write_text("H = 1\n", encoding="utf-8")
    (workspace["repo"] / "unlisted.py").write_text("U = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    if case == "readonly_refusal":
        patch_reply = f"Editing helper.\n\n{c_open} FILE: vfs://alpha/helper.py\n{c_open} SEARCH\nH = 1\n{c_sep}\nH = 2\n{c_rep}"
    else:
        patch_reply = f"Editing unlisted.\n\n{c_open} FILE: vfs://alpha/unlisted.py\n{c_open} SEARCH\nU = 1\n{c_sep}\nU = 2\n{c_rep}"

    active_plan = {
        "title": "Auto Scope Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
        ],
    }

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": "EDIT_CODE"}), None
        return patch_reply, None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="workspace_turn",
            mode="auto",
            user_prompt="Update mod_a",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": active_plan},
        )

    if case == "readonly_refusal":
        assert res.get("refused_readonly") is True, f"/auto must carry child refused_readonly=True, got {res.get('refused_readonly')!r}"
        assert res["unapplied_patches"] == "", "/auto must not stage a child read-only refused patch"
        assert "⛔" in res["response"] and "helper.py" in res["response"]
    else:
        warnings = res.get("out_of_target_warnings") or []
        assert any("unlisted.py" in str(w) for w in warnings), f"/auto must carry child out_of_target_warnings, got {warnings}"
        assert "unlisted.py" in res["response"]
        assert "U = 2" in res["unapplied_patches"]


def test_active_step_target_outranks_run_pin_and_reverts_to_readonly_after_step(workspace):
    """F2: A file that is both a run pin and the active step's target is editable during that step, and read-only again once the step advances."""
    (workspace["repo"] / "brief.md").write_text("# Brief\nInitial.\n", encoding="utf-8")
    (workspace["repo"] / "step2.py").write_text("S2 = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    brief_patch = f"Updating brief.\n\n{c_open} FILE: vfs://alpha/brief.md\n{c_open} SEARCH\nInitial.\n{c_sep}\nUpdated.\n{c_rep}"

    plan_t1 = {
        "title": "Brief Plan",
        "source_uri": "vfs://alpha/brief.md",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Update brief", "targets": ["vfs://alpha/brief.md"], "reads": [], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Update step2", "targets": ["vfs://alpha/step2.py"], "reads": [], "completed": False},
        ],
    }
    def _fake_brief_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "json":
            return json.dumps({"inspect_files": [], "requested_files": [], "tasks": [], "status": "ready", "reason": "ok"}), None
        return brief_patch, None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_brief_infer):
        res_t1 = execute_declarative_routine(
            agent_ctx,
            routine_id="code",
            mode="code",
            user_prompt="Update brief",
            attached_files=["vfs://alpha/brief.md"],
            inputs={"active_plan": plan_t1, "run_pinned_files": ["vfs://alpha/brief.md"]},
        )

    assert res_t1.get("refused_readonly") is False, f"Active target brief.md must outrank run_pin: {res_t1.get('response')}"
    assert "Updated." in res_t1["unapplied_patches"]
    assert "vfs://alpha/brief.md" in res_t1["envelope"].editable_files
    assert "vfs://alpha/brief.md" not in res_t1["envelope"].readonly_files

    plan_t2 = {
        "title": "Brief Plan",
        "source_uri": "vfs://alpha/brief.md",
        "active_task_id": "T2",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Update brief", "targets": ["vfs://alpha/brief.md"], "reads": [], "completed": True},
            {"id": "T2", "kind": "edit", "description": "Update step2", "targets": ["vfs://alpha/step2.py"], "reads": [], "completed": False},
        ],
    }
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_brief_infer):
        res_t2 = execute_declarative_routine(
            agent_ctx,
            routine_id="code",
            mode="code",
            user_prompt="Update step2",
            attached_files=["vfs://alpha/step2.py"],
            inputs={"active_plan": plan_t2, "run_pinned_files": ["vfs://alpha/brief.md"]},
        )

    assert res_t2.get("refused_readonly") is True, "Run-pinned brief.md must be read-only again once T1 is done"
    assert res_t2["unapplied_patches"] == ""
    assert "vfs://alpha/brief.md" in res_t2["envelope"].readonly_files


def test_unsourced_plan_replacement_releases_old_run_pins(workspace):
    """F3: Replacing an unsourced plan (source_uri='') with a different unsourced plan releases old non-plan run pins."""
    (workspace["repo"] / "old_brief.md").write_text("# Old\n", encoding="utf-8")
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = "ses_unsourced_replace"
    old_plan = {
        "title": "Old Unsourced Plan",
        "source_uri": "",
        "active_task_id": "A1",
        "tasks": [{"id": "A1", "kind": "edit", "description": "Old step", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    init_ws = [
        {"filepath": "vfs://alpha/old_brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/mod_a.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Unsourced Replace", time.time(), json.dumps(init_ws), json.dumps(old_plan)),
    )
    agent_ctx.db.commit()
    s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

    new_plan = {
        "title": "New Unsourced Plan",
        "source_uri": "",
        "active_task_id": "B1",
        "tasks": [{"id": "B1", "kind": "edit", "description": "New step", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    env = RoutineEnvelope(
        session_id=sid,
        routine_id="code",
        active_plan=new_plan,
        run_pinned_files=["vfs://alpha/old_brief.md"],
    )
    env.apply_working_set_delta(add=["vfs://alpha/mod_a.py"], source="user_pinned")
    settle_completed_turn(
        agent_ctx,
        session_id=sid,
        s_row=s_row,
        user_prompt="Start new unsourced plan",
        mode="code",
        attached_files=["vfs://alpha/mod_a.py"],
        read_only_files=[],
        existing_ws_list=init_ws,
        existing_web_chat_state={},
        updated_summary="",
        updated_compacted_view={},
        routine_result={"response": "Started.", "raw_response": "Started.", "mode": "code", "routine_id": "code", "envelope": env},
    )
    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    old_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/old_brief.md"), None)
    assert old_row is not None and old_row.get("run_pin") is False, f"Unsourced->unsourced replacement must release old run_pin: {old_row}"


def test_plan_ledger_active_task_skips_completed_active_task_id():
    """F4: plan_ledger uses step_state's first-open-task rule, skipping a completed task even when active_task_id still points to it."""
    plan = {
        "title": "Stale Active ID Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Done step", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/done_read.py"], "completed": True},
            {"id": "T2", "kind": "edit", "description": "Open step", "targets": ["vfs://alpha/mod_b.py"], "reads": ["vfs://alpha/open_read.py"], "completed": False},
        ],
    }
    act_t, added = record_step_read(plan, ["vfs://alpha/new_read.py"])
    assert act_t is not None and act_t["id"] == "T2", f"Expected open T2, got {act_t}"
    assert "vfs://alpha/new_read.py" in plan["tasks"][1]["reads"]
    assert "vfs://alpha/new_read.py" not in plan["tasks"][0]["reads"]

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    open_read_patch = f"{c_open} FILE: vfs://alpha/open_read.py\n{c_open} SEARCH\nX = 1\n{c_sep}\nX = 2\n{c_rep}"
    ro_hits, _, _, _inexact = check_patch_against_step_scope(open_read_patch, active_plan=plan)
    assert ro_hits == ["vfs://alpha/open_read.py"]

    done_read_patch = f"{c_open} FILE: vfs://alpha/done_read.py\n{c_open} SEARCH\nX = 1\n{c_sep}\nX = 2\n{c_rep}"
    ro_done, warn_done, _, _inexact = check_patch_against_step_scope(done_read_patch, active_plan=plan)
    assert ro_done == [], f"Completed T1's read must not block T2: {ro_done}"
    assert any("done_read.py" in w for w in warn_done)


# --- Blind-Review Round Red Tests (Items 2–8) ---

@pytest.mark.parametrize(
    "case,step_kind,classifier_intent,expected_routine",
    [
        ("verify_chat", "verify", "CHAT_ONLY", "code"),
        ("audit_edit", "audit", "EDIT_CODE", "ask"),
        ("plan_edit", "plan", "EDIT_CODE", "ask"),
        ("explore_edit", "explore", "EDIT_CODE", "ask"),
        ("explain_edit", "explain", "EDIT_CODE", "ask"),
        ("edit_chat", "edit", "CHAT_ONLY", "code"),
    ],
)
def test_auto_open_step_kind_picks_routine_on_intent_mismatch(workspace, case, step_kind, classifier_intent, expected_routine):
    """Item 2a: Under /auto with an open plan step, the step's kind picks the routine (edit/verify -> code; explore/plan/audit/explain -> ask), never crashing on intent mismatch."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    plan = {
        "title": "Mismatch Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": step_kind, "description": f"Run {step_kind}", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": classifier_intent}), None
        if kwargs.get("output_schema") == "json":
            return json.dumps({"inspect_files": [], "requested_files": [], "tasks": [], "status": "ready", "reason": "ok"}), None
        return f"Handled {step_kind}.", None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="workspace_turn",
            mode="auto",
            user_prompt=f"Execute {step_kind}",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": plan},
        )
    assert res["status"] == "completed"
    dispatch_state = res["envelope"].get_node("dispatch_routine") or {}
    assert dispatch_state.get("sub_routine") == expected_routine, f"{case}: expected sub_routine='{expected_routine}', got {dispatch_state.get('sub_routine')!r}"
    assert res["envelope"].epistemic_mode == step_kind


@pytest.mark.parametrize(
    "case,classifier_intent,piggy_mode,expected_routine,expected_mode",
    [
        ("edit_code_audit", "EDIT_CODE", "audit", "code", "edit"),
        ("chat_only_verify", "CHAT_ONLY", "verify", "ask", "explain"),
        ("edit_plan_audit", "EDIT_PLAN", "audit", "plan", "plan"),
    ],
)
def test_auto_no_open_step_clamps_mismatched_mode_to_routine_default(workspace, case, classifier_intent, piggy_mode, expected_routine, expected_mode):
    """Item 2b: Under /auto with no open step, intent picks the routine and any piggybacked mode outside that routine's mode_sections falls back to default_epistemic_mode."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": classifier_intent, "epistemic_mode": piggy_mode, "scope_mode": "turn"}), None
        if kwargs.get("output_schema") == "json":
            return json.dumps({"inspect_files": [], "requested_files": [], "tasks": [], "status": "ready", "reason": "ok"}), None
        return f"Handled {expected_routine}.", None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="workspace_turn",
            mode="auto",
            user_prompt="Do work",
            attached_files=["vfs://alpha/mod_a.py"],
        )
    assert res["status"] == "completed"
    dispatch_state = res["envelope"].get_node("dispatch_routine") or {}
    assert dispatch_state.get("sub_routine") == expected_routine
    assert res["envelope"].epistemic_mode == expected_mode, f"{case}: expected fallback mode '{expected_mode}', got {res['envelope'].epistemic_mode!r}"


def test_piggybacked_scope_only_preserves_routine_default_epistemic_mode(workspace):
    """Item 2 (3rd review): apply_piggybacked_step_state preserves routine's default_epistemic_mode when a fast node returns only scope_mode."""
    _seed_api_llm_profile()
    agent_ctx = agent_bp.get_context("default")
    custom_md = (
        "---\n"
        "id: custom_scope_only\n"
        "title: Custom Scope Only\n"
        "default_epistemic_mode: edit\n"
        "nodes:\n"
        "  - id: fast_triage\n"
        "    type: llm\n"
        "    tier: fast\n"
        "    carries_step_mode: false\n"
        "    output_schema: json\n"
        "    parents: []\n"
        "  - id: main_step\n"
        "    type: llm\n"
        "    tier: thinking\n"
        "    carries_step_mode: true\n"
        "    parents: [fast_triage]\n"
        "---\n\n"
        "## fast_triage\nReturn scope JSON.\n\n"
        "## main_step\nDo edit.\n"
    )
    agent_ctx.vfs.save("ctx://routines/custom_scope_only.md", custom_md)
    sync_vfs_barrier("default")

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "json":
            return json.dumps({"scope_mode": "plan"}), None
        return "Done.", None

    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(agent_ctx, routine_id="custom_scope_only", mode="auto", user_prompt="Go")
    assert res["envelope"].epistemic_mode == "edit", f"Expected default_epistemic_mode 'edit' preserved, got {res['envelope'].epistemic_mode!r}"


@pytest.mark.parametrize("case", ["non_target_brief", "target_brief"])
def test_first_turn_plan_source_run_pin_mounts_readonly_unless_active_target(workspace, case):
    """Item 3a: On the turn that first discovers the plan source, expand_scouted_working_set_targets mounts it read-only at full lens unless it is the active step's target."""
    (workspace["repo"] / "brief.md").write_text("# Brief\nPlan details.\n", encoding="utf-8")
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    t1_targets = ["vfs://alpha/brief.md"] if case == "target_brief" else ["vfs://alpha/mod_a.py"]
    env = RoutineEnvelope(
        session_id=f"ses_3a_{case}",
        pinned_repos=["alpha"],
        scouted_tasks=[
            {"id": "T1", "kind": "edit", "description": "Step 1", "targets": t1_targets, "reads": []},
            {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": []},
        ],
    )
    env.apply_working_set_delta(add=["vfs://alpha/brief.md"], source="user_pinned")
    disc = expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Execute brief.md", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    apply_gather_plan_discoveries(env, disc)
    if case == "non_target_brief":
        assert "vfs://alpha/brief.md" in env.readonly_files, f"Plan source brief must mount read-only on first turn: editable={env.editable_files}"
        assert "vfs://alpha/brief.md" not in env.editable_files
        assert env.artifacts["vfs://alpha/brief.md"].lens == "full"
    else:
        assert "vfs://alpha/brief.md" in env.editable_files
        assert "vfs://alpha/brief.md" not in env.readonly_files


def test_settle_paused_turn_releases_old_run_pins_on_plan_replacement(workspace):
    """Item 3b: settle_paused_turn passes prev_plan to resolve_active_run_pins so replacing a plan on a paused web-chat turn releases old run pins."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_paused_replace"
    old_plan = {
        "title": "Old Plan",
        "source_uri": "vfs://alpha/old_brief.md",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Old", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    init_ws = [
        {"filepath": "vfs://alpha/old_brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/mod_a.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Paused Replace", time.time(), json.dumps(init_ws), json.dumps(old_plan)),
    )
    agent_ctx.db.commit()

    new_plan = {
        "title": "New Plan",
        "source_uri": "vfs://alpha/new_brief.md",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "New", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    env = RoutineEnvelope(
        session_id=sid,
        routine_id="code",
        active_plan=new_plan,
        run_pinned_files=["vfs://alpha/old_brief.md", "vfs://alpha/new_brief.md"],
    )
    settle_paused_turn(
        agent_ctx,
        session_id=sid,
        routine_id="code",
        routine_result={"status": "paused_for_user", "routine_id": "code", "pending_handoff": {"node_id": "generate_patch"}, "envelope": env},
        existing_ws_list=init_ws,
    )
    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    old_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/old_brief.md"), None)
    new_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/new_brief.md"), None)
    assert old_row is not None and old_row.get("run_pin") is False, f"Paused plan replacement must release old_brief.md: {old_row}"
    assert new_row is not None and new_row.get("run_pin") is True, f"Paused plan replacement must pin new_brief.md: {new_row}"


@pytest.mark.parametrize("case", ["completed_plan", "unset_active_task_id"])
def test_execute_agent_turn_hydrates_saved_plan_without_active_task_id(workspace, case):
    """Item 3c: _execute_agent_turn hydrates any saved plan with tasks even when active_task_id is None."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_3c_{case}"
    if case == "completed_plan":
        saved_plan = {
            "title": "Done Plan",
            "active_task_id": None,
            "tasks": [{"id": "T1", "kind": "edit", "description": "Done", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": True}],
        }
    else:
        saved_plan = {
            "title": "Unset ID Plan",
            "active_task_id": None,
            "tasks": [
                {"id": "T1", "kind": "edit", "description": "Done", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": True},
                {"id": "T2", "kind": "verify", "description": "Verify", "targets": [], "reads": [], "completed": False},
            ],
        }
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, '[]', ?, 0)",
        (sid, "Hydrate No Active ID", time.time(), json.dumps(saved_plan)),
    )
    agent_ctx.db.commit()

    captured_env = []
    orig_exec = execute_declarative_routine

    def _spy_exec(ctx, **kwargs):
        res = orig_exec(ctx, **kwargs)
        if not captured_env:
            captured_env.append(res["envelope"])
        return res

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": "CHAT_ONLY" if case == "completed_plan" else "EDIT_CODE"}), None
        if kwargs.get("output_schema") == "json":
            return json.dumps({"inspect_files": [], "requested_files": [], "tasks": [], "status": "ready", "reason": "ok"}), None
        return "Done.", None

    with patch("insetu.core.agent.engine_agent.execute_declarative_routine", side_effect=_spy_exec), \
            patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        _execute_agent_turn(agent_ctx, session_id=sid, user_prompt="What next?", mode="auto")

    assert captured_env
    if case == "completed_plan":
        assert (captured_env[0].epistemic_mode, captured_env[0].scope_mode) == ("explain", "plan")
    else:
        assert (captured_env[0].epistemic_mode, captured_env[0].scope_mode) == ("verify", "step")


@pytest.mark.parametrize("case", ["code_with_code_target", "ask_with_active_plan"])
def test_step_reads_mount_full_when_scouting_skipped(workspace, case):
    """Item 4: Active step's reads mount read-only at full lens at turn start even when scouting is skipped."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "ref_mod.py").write_text("def ref_fn():\n    return 99\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit" if case == "code_with_code_target" else "explain", "description": "Step 1", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/ref_mod.py"], "completed": False},
        ],
    }
    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=("Done.", None)):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="code" if case == "code_with_code_target" else "ask",
            mode="code" if case == "code_with_code_target" else "ask",
            user_prompt="Work on mod_a",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": plan},
        )
    env = res["envelope"]
    assert "vfs://alpha/ref_mod.py" in env.readonly_files, f"{case}: step read must mount in readonly_files when scouting is skipped"
    assert env.artifacts["vfs://alpha/ref_mod.py"].lens == "full", f"{case}: step read must mount at full lens"


@pytest.mark.parametrize("case", ["non_target_run_pin", "target_run_pin"])
def test_ingest_reply_enforces_run_pin_readonly_unless_active_target(workspace, case):
    """Item 5a: settle_ingested_reply refuses pasted patches to run-pinned files unless the file is an active step target."""
    (workspace["repo"] / "brief.md").write_text("# Brief\nInitial.\n", encoding="utf-8")
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_5a_{case}"
    t1_targets = ["vfs://alpha/brief.md"] if case == "target_run_pin" else ["vfs://alpha/mod_a.py"]
    plan = {
        "title": "Plan",
        "source_uri": "vfs://alpha/brief.md",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Step 1", "targets": t1_targets, "reads": [], "completed": False}],
    }
    ws_rows = [{"filepath": "vfs://alpha/brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True}]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "Paste Run Pin", time.time(), json.dumps(ws_rows), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    raw = f"Editing brief.\n\n{c_open} FILE: vfs://alpha/brief.md\n{c_open} SEARCH\nInitial.\n{c_sep}\nChanged.\n{c_rep}"
    res = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=raw)
    if case == "non_target_run_pin":
        assert res["unapplied_patches"] == "", "Pasted patch to run-pinned non-target must not be staged"
        assert "brief.md" in str(res.get("readonly_refusal") or res.get("content") or "")
    else:
        assert "Changed." in res["unapplied_patches"]
        assert not res.get("readonly_refusal")


def test_ingest_reply_refuses_invalid_kind_and_stages_nothing(workspace):
    """Item 5b: On the paste path, an invalid kind in TASK_MANAGE produces a refusal note and stages nothing from that reply."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    sid = "ses_5b_bad_kind"
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, active_plan_json, seq_counter) VALUES (?, ?, ?, '{}', 0)",
        (sid, "Paste Bad Kind", time.time()),
    )
    agent_ctx.db.commit()

    c_open, c_sep, c_rep, c_exe = "<" * 7, "=" * 7, ">" * 7 + " REPLACE", ">" * 7 + " EXECUTE"
    raw = (
        f"Adding step and patching.\n"
        f"{c_open} TASK_MANAGE\nADD: T2 | kind: bogus | Bad step\n{c_exe}\n\n"
        f"{c_open} FILE: vfs://alpha/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}"
    )
    res = settle_ingested_reply(agent_ctx, session_id=sid, role="assistant", raw_text=raw)
    assert res["unapplied_patches"] == "", "Paste reply with invalid kind must not stage patches"
    assert res["task_manage_actions"] == []
    assert "bogus" in str(res.get("content") or "")
    assert "verify" in str(res.get("content") or "")


def test_plan_uris_canonicalized_at_ingress_and_query_context_comparison(workspace):
    """Item 6: reduce_plan_actions(ADD), parse_plan_markdown, partition_turn_task_directives(promote_reads), and resolve_envelope_query_directives canonicalize plan URIs."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    # 1. reduce_plan_actions ADD canonicalizes targets and reads
    added_plan, _, _, _ = reduce_plan_actions(
        {"title": "Plan", "tasks": []},
        [{"op": "add", "task_id": "T1", "kind": "edit", "description": "Step", "targets": ["alpha/mod_a.py"], "reads": ["alpha/helper.py"]}],
    )
    assert added_plan["tasks"][0]["targets"] == ["vfs://alpha/mod_a.py"]
    assert added_plan["tasks"][0]["reads"] == ["vfs://alpha/helper.py"]

    # 2. parse_plan_markdown canonicalizes targets and reads
    ok, doc, err = parse_plan_markdown(
        "---\ntier: sprint\ntitle: P\n---\n- [ ] [T1] Step <!-- targets: alpha/mod_a.py, reads: alpha/helper.py -->\n"
    )
    assert ok and doc is not None, err
    assert doc.tasks[0].targets == ["vfs://alpha/mod_a.py"]
    assert doc.tasks[0].reads == ["vfs://alpha/helper.py"]

    # 3. partition_turn_task_directives canonicalizes promote_reads
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    _, staged, _ = partition_turn_task_directives(
        f"{c_open} TASK_MANAGE\nUPDATE: T1 | targets: alpha/mod_a.py alpha/helper.py | Promote\n{c_exe}",
        active_plan={"active_task_id": "T1", "tasks": [{"id": "T1", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/helper.py"], "completed": False}]},
    )
    assert staged and staged[0]["promote_reads"] == ["vfs://alpha/helper.py"]

    # 4. resolve_envelope_query_directives compares canonical target URIs so an uncanonical target in an older plan is not mounted read-only
    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_6_qc",
        pinned_repos=["alpha"],
        active_plan={"title": "Old", "active_task_id": "T1", "tasks": [{"id": "T1", "targets": ["alpha/mod_a.py"], "reads": [], "completed": False}]},
    )
    resolve_envelope_query_directives(agent_ctx, env, ["vfs://alpha/mod_a.py"])
    assert "vfs://alpha/mod_a.py" not in env.readonly_files, "Uncanonical target in active_plan must not be mounted as read-only probe"


@pytest.mark.parametrize("case", ["glob_no_false_refusal", "outside_target_warning"])
def test_rename_glob_scope_does_not_overmatch_and_warns_outside_targets(case):
    """Item 7: RENAME glob scopes are decided strictly by fnmatch (no prefix fallthrough), and RENAME outside step targets emits an out-of-target warning."""
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    if case == "glob_no_false_refusal":
        plan = {
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "targets": ["vfs://alpha/src/mod_a.py"], "reads": ["vfs://alpha/src/readme.md"], "completed": False}],
        }
        patch_txt = f"{c_open} RENAME\nTARGET: foo\nREPLACE_WITH: bar\nSCOPE: vfs://alpha/src/*.py\n{c_exe}"
        ro_hits, _, _, _inexact = check_patch_against_step_scope(patch_txt, active_plan=plan)
        assert ro_hits == [], f"Glob *.py must not match readme.md via prefix fallthrough: {ro_hits}"
    else:
        plan = {
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "targets": ["vfs://alpha/src/mod_a.py"], "reads": [], "completed": False}],
        }
        patch_txt = f"{c_open} RENAME\nTARGET: foo\nREPLACE_WITH: bar\nSCOPE: vfs://alpha/other/unlisted.py\n{c_exe}"
        ro_hits, warnings, _, _inexact = check_patch_against_step_scope(patch_txt, active_plan=plan)
        assert ro_hits == []
        assert any("unlisted.py" in w for w in warnings), f"RENAME outside targets must emit out-of-target warning, got {warnings}"


def test_settle_completed_turn_does_not_rotate_when_active_task_unchanged(workspace):
    """Item 8: Applying TASK_MANAGE ADD without changing the active task does not re-rotate the working set or demote user pins."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_8_no_rot"
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Step 1", "targets": ["vfs://alpha/step1.py"], "reads": [], "completed": False},
        ],
    }
    init_ws = [
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
        {"filepath": "vfs://alpha/extra.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "No Rotate On Add", time.time(), json.dumps(init_ws), json.dumps(plan)),
    )
    agent_ctx.db.commit()
    s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    raw_reply = f"Added T2.\n{c_open} TASK_MANAGE\nADD: T2 | kind: verify | targets: vfs://alpha/step2.py | Verify later\n{c_exe}"
    env = RoutineEnvelope(session_id=sid, routine_id="code", active_plan=plan)
    env.apply_working_set_delta(add=["vfs://alpha/step1.py", "vfs://alpha/extra.py"], source="user_pinned")
    settle_completed_turn(
        agent_ctx,
        session_id=sid,
        s_row=s_row,
        user_prompt="Add T2",
        mode="code",
        attached_files=["vfs://alpha/step1.py", "vfs://alpha/extra.py"],
        read_only_files=[],
        existing_ws_list=init_ws,
        existing_web_chat_state={},
        updated_summary="",
        updated_compacted_view={},
        routine_result={"response": "Added T2.", "raw_response": raw_reply, "mode": "code", "routine_id": "code", "envelope": env},
    )
    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    extra_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/extra.py"), None)
    assert extra_row is not None
    assert extra_row["tier"] == "pinned" and extra_row["user_pinned"] is True, (
        f"TASK_MANAGE ADD without active-task change must not re-rotate or demote user_pinned extra.py: {extra_row}"
    )


def test_settle_completed_turn_never_stages_invalid_kind_actions(workspace):
    """Completed turn settlement never stages invalid TASK_MANAGE kind actions for UI approval."""
    agent_ctx = agent_bp.get_context("default")
    sid = "ses_completed_bad_kind"
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, '[]', '{}', 0)",
        (sid, "Completed Bad Kind", time.time()),
    )
    agent_ctx.db.commit()
    s_row = agent_ctx.db.execute("SELECT * FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_raw = f"Bad step.\n{c_open} TASK_MANAGE\nADD: T2 | kind: bogus | Bad step\n{c_exe}"
    env = RoutineEnvelope(session_id=sid, routine_id="code")
    res = settle_completed_turn(
        agent_ctx,
        session_id=sid,
        s_row=s_row,
        user_prompt="Add step",
        mode="code",
        attached_files=[],
        read_only_files=[],
        existing_ws_list=[],
        existing_web_chat_state={},
        updated_summary="",
        updated_compacted_view={},
        routine_result={"response": bad_raw, "raw_response": bad_raw, "unapplied_patches": bad_raw, "mode": "code", "routine_id": "code", "envelope": env},
    )
    assert res["artifact"]["task_manage_actions"] == []
    assert res["artifact"]["task_actions"] == []
    assert res["artifact"]["unapplied_patches"] == ""


# --- Part 1 Closing Round Red Tests (Items 1–4) ---

@pytest.mark.parametrize(
    "case,extra_inp,plan_kind,classifier_intent,expected_routine,expected_mode",
    [
        ("pill_review_open_edit_step", {"pill": "review"}, "open_edit", "EDIT_CODE", "ask", "audit"),
        ("pill_review_completed_plan_edit_code", {"pill": "review"}, "completed", "EDIT_CODE", "ask", "audit"),
        ("explicit_audit_open_edit_step", {"epistemic_mode": "audit"}, "open_edit", "EDIT_CODE", "ask", "audit"),
        ("explicit_verify_completed_plan_chat_only", {"epistemic_mode": "verify"}, "completed", "CHAT_ONLY", "code", "verify"),
    ],
)
def test_auto_pill_or_explicit_mode_picks_routine_over_step_and_intent(
    workspace, case, extra_inp, plan_kind, classifier_intent, expected_routine, expected_mode
):
    """Closing Item 1: Under /auto, a pill or explicit epistemic_mode picks the routine (ask vs code) over open-step kind and classifier intent."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    _seed_api_llm_profile()

    if plan_kind == "open_edit":
        plan = {
            "title": "Open Edit Plan",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
        }
    else:
        plan = {
            "title": "Completed Plan",
            "active_task_id": None,
            "tasks": [{"id": "T1", "kind": "edit", "description": "Done", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": True}],
        }

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": classifier_intent}), None
        if kwargs.get("output_schema") == "json":
            return json.dumps({"inspect_files": [], "requested_files": [], "tasks": [], "status": "ready", "reason": "ok"}), None
        return f"Handled {expected_mode}.", None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id="workspace_turn",
            mode="auto",
            user_prompt="Review or verify",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={**extra_inp, "active_plan": plan},
        )
    assert res["status"] == "completed"
    dispatch_state = res["envelope"].get_node("dispatch_routine") or {}
    assert dispatch_state.get("sub_routine") == expected_routine, (
        f"{case}: expected sub_routine='{expected_routine}', got {dispatch_state.get('sub_routine')!r}"
    )
    assert res["envelope"].epistemic_mode == expected_mode, (
        f"{case}: expected epistemic_mode='{expected_mode}', got {res['envelope'].epistemic_mode!r}"
    )


@pytest.mark.parametrize("case", ["meta_banner", "scout_expansion"])
def test_stale_completed_active_task_id_skipped_by_meta_banner_and_scouting(workspace, case):
    """Closing Item 2 (Python): format_active_plan_meta_projection and expand_scouted_working_set_targets skip a completed active_task_id to the first open task."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (workspace["repo"] / "mod_b.py").write_text("B = 1\n", encoding="utf-8")
    (workspace["repo"] / "done_read.py").write_text("D = 1\n", encoding="utf-8")
    (workspace["repo"] / "open_read.py").write_text("O = 1\n", encoding="utf-8")
    force_topology_scan("default")

    stale_plan = {
        "title": "Stale ID Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Done T1", "targets": ["vfs://alpha/mod_a.py"], "reads": ["vfs://alpha/done_read.py"], "completed": True},
            {"id": "T2", "kind": "edit", "description": "Open T2", "targets": ["vfs://alpha/mod_b.py"], "reads": ["vfs://alpha/open_read.py"], "completed": False},
        ],
    }
    if case == "meta_banner":
        banner = format_active_plan_meta_projection(stale_plan)
        assert "CURRENT ACTIVE STEP [T2]" in banner, f"Expected 'CURRENT ACTIVE STEP [T2]' in banner:\n{banner}"
        assert "CURRENT ACTIVE STEP [T1]" not in banner
    else:
        agent_ctx = agent_bp.get_context("default")
        env = RoutineEnvelope(session_id="ses_stale_scout", pinned_repos=["alpha"], active_plan=stale_plan)
        expand_scouted_working_set_targets(
            agent_ctx, env, user_prompt="Continue plan", all_sister_repos=["alpha"],
            primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
        )
        assert "vfs://alpha/open_read.py" in env.readonly_files, f"Expected T2 read open_read.py in readonly_files: {env.readonly_files}"
        assert "vfs://alpha/mod_b.py" in env.editable_files, f"Expected T2 target mod_b.py in editable_files: {env.editable_files}"
        assert env.artifacts["vfs://alpha/done_read.py"].source != "step_read", "Completed T1's read must not mount as the active step's read"


def test_reconcile_working_set_canonicalizes_legacy_schemeless_plan_uris():
    """Closing Item 3: reconcile_working_set_ttl normalizes legacy scheme-less active_plan_targets, active_plan_reads, and run_pins to canonical URIs without raising."""
    ws_out = reconcile_working_set_ttl(
        [],
        active_plan_targets=["alpha/target.py"],
        active_plan_reads=["alpha/read.py"],
        run_pins=["alpha/brief.md"],
        advance_turn_age=False,
    )
    by_fp = {w["filepath"]: w for w in ws_out}
    assert "vfs://alpha/target.py" in by_fp and by_fp["vfs://alpha/target.py"]["tier"] == "pinned"
    assert "vfs://alpha/read.py" in by_fp and by_fp["vfs://alpha/read.py"]["tier"] == "reference"
    assert "vfs://alpha/brief.md" in by_fp and by_fp["vfs://alpha/brief.md"]["run_pin"] is True


@pytest.mark.parametrize("case", ["rotate_next_task", "approve_promotion"])
def test_user_pins_survive_rotation_and_promotion_approval(workspace, case):
    """Closing Item 4: User-pinned files keep tier='pinned' and user_pinned=True across step rotation and promotion approval."""
    agent_ctx = agent_bp.get_context("default")
    sid = f"ses_upin_{case}"
    plan = {
        "title": "User Pin Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "edit", "description": "Step 1", "targets": ["vfs://alpha/step1.py"], "reads": ["vfs://alpha/helper.py"], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Step 2", "targets": ["vfs://alpha/step2.py"], "reads": [], "completed": False},
        ],
    }
    init_ws = [
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
        {"filepath": "vfs://alpha/other_pin.py", "tier": "pinned", "idle_turns": 0, "user_pinned": True, "run_pin": False},
    ]
    agent_ctx.db.execute(
        "INSERT INTO chat_sessions (session_id, title, updated_at, working_set_json, active_plan_json, seq_counter) VALUES (?, ?, ?, ?, ?, 0)",
        (sid, "User Pin Survival", time.time(), json.dumps(init_ws), json.dumps(plan)),
    )
    agent_ctx.db.commit()

    if case == "rotate_next_task":
        settle_plan_task_action(agent_ctx, session_id=sid, action="complete_and_advance", task_id="T1")
    else:
        settle_plan_task_action(
            agent_ctx,
            session_id=sid,
            action="apply_task_actions",
            task_actions=[{"op": "update", "task_id": "T1", "targets": ["vfs://alpha/step1.py", "vfs://alpha/helper.py"]}],
        )

    ws_after = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"] or "[]"
    )
    other_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/other_pin.py"), None)
    assert other_row is not None
    assert other_row["tier"] == "pinned" and other_row["user_pinned"] is True, (
        f"{case}: User-pinned file must keep tier='pinned' and user_pinned=True across rotation: {other_row}"
    )
    if case == "rotate_next_task":
        step1_row = next((w for w in ws_after if w.get("filepath") == "vfs://alpha/step1.py"), None)
        assert step1_row is not None and step1_row["tier"] == "reference", "Non-user-pinned prior target must still demote"


def test_a_step_whose_writes_were_not_confirmed_says_so(workspace):
    """Gate-fix round 4 (the owner's call 12-22): a bridge transaction whose writes akasa didn't confirm in time is
    `not_confirmed`; the step reports that, never as a failed verification, and lists no failed cell (each patch
    resolved; only its landing is unknown)."""
    (workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(
        session_id="ses_not_confirmed", pinned_repos=["alpha"],
        active_plan={"title": "Plan", "active_task_id": "T1", "tasks": [
            {"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}]},
    )
    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    patch_txt = f"{c_open} FILE: vfs://alpha/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}"
    env.set_node("generate_patch", {"status": "completed", "text": patch_txt})
    message = "Not confirmed: the writes were sent, but akasa didn't confirm them within 30 s."
    answer = {"status": "not_confirmed", "can_commit": False, "message": message, "error": message,
              "unconfirmed_files": ["vfs://alpha/mod_a.py"],
              "patches": [{"status": "resolved", "resolved_file": "vfs://alpha/mod_a.py", "flags": ["not_confirmed"]}]}
    with patch.object(agent_ctx, "call", lambda name, **_k: answer if name == "bridge.sync" else {}):
        text, tx_id = execute_bridge_sync_and_test_gate(
            agent_ctx, {"id": "apply_and_verify", "payload": {"dry_run": False}}, {"id": "code"}, "code", env, threading.RLock(),
            cur_step=1, total_nodes=1, user_prompt="Edit", has_raw_patches=False, is_ai_assisted=False,
            active_profile_id=None, primary_repo_name="alpha", run_tests_val=False, strict_test_val=False,
            history_messages=None, final_response_text=patch_txt, last_transaction_id=None,
            turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None, set_node_state_fn=env.set_node,
        )
    gate_node = env.get_node("apply_and_verify") or {}
    assert gate_node.get("status") == "not_confirmed", gate_node
    assert gate_node.get("failed_cells") == [], gate_node
    assert "Patch Verification Failed" not in text
    assert "Not confirmed" in text and message in str(gate_node.get("error"))
    assert tx_id is None


def test_a_loop_stops_when_its_sync_was_not_confirmed(workspace):
    """The r4 check (Fable): a loop node stopped only on a refused body, so a body whose bridge.sync wasn't confirmed
    (sent, may still land) was sent again on the next iteration."""
    routine = {"id": "r4_loop", "title": "R4 loop", "nodes": [
        {"id": "apply_loop", "type": "loop", "max_iterations": 3, "parents": [],
         "body": [{"id": "apply", "type": "exec", "action": "bridge.sync", "parents": []}]}]}
    calls = []

    def fake_gate(ctx, node, routine_def, routine_id, envelope, lock, *, set_node_state_fn, final_response_text,
                  last_transaction_id, **_k):
        calls.append(node["id"])
        set_node_state_fn(node["id"], {"status": "not_confirmed", "error": "Not confirmed"})
        return final_response_text, last_transaction_id

    agent_ctx = agent_bp.get_context("default")
    with patch.object(orchestrator_mod, "load_routine_definition", return_value=routine), \
            patch.object(orchestrator_mod, "execute_bridge_sync_and_test_gate", fake_gate):
        orchestrator_mod.execute_declarative_routine(agent_ctx, routine_id="r4_loop", user_prompt="apply")
    assert calls == ["apply"], calls


def test_nothing_runs_after_a_sync_that_was_not_confirmed(workspace):
    """The recheck (Fable 3, Opus C): a later node still ran after a sync akasa didn't confirm, and a resumed run sent
    the same sync again. Both now treat not_confirmed like a refusal."""
    routine = {"id": "r4_chain", "title": "R4 chain", "nodes": [
        {"id": "apply1", "type": "exec", "action": "bridge.sync", "parents": []},
        {"id": "apply2", "type": "exec", "action": "bridge.sync", "parents": ["apply1"]}]}
    calls = []

    def fake_gate(ctx, node, routine_def, routine_id, envelope, lock, *, set_node_state_fn, final_response_text,
                  last_transaction_id, **_k):
        calls.append(node["id"])
        set_node_state_fn(node["id"], {"status": "not_confirmed", "error": "Not confirmed"})
        return final_response_text, last_transaction_id

    agent_ctx = agent_bp.get_context("default")
    with patch.object(orchestrator_mod, "load_routine_definition", return_value=routine), \
            patch.object(orchestrator_mod, "execute_bridge_sync_and_test_gate", fake_gate):
        result = orchestrator_mod.execute_declarative_routine(agent_ctx, routine_id="r4_chain", user_prompt="apply")
        assert calls == ["apply1"], calls
        resumed = orchestrator_mod.execute_declarative_routine(agent_ctx, routine_id="r4_chain", user_prompt="apply",
                                                               envelope=result["envelope"])
    assert calls == ["apply1"], calls
    assert resumed["envelope"].get_node("apply1")["status"] == "not_confirmed"


def test_a_sub_routines_unconfirmed_sync_stops_its_parent(workspace):
    """The second recheck (Fable 3): a nested routine's node read `completed` unless the child was refused, so the
    parent's next sync ran after the child's wasn't confirmed."""
    child = {"id": "r4_child", "title": "Child", "nodes": [{"id": "apply1", "type": "exec", "action": "bridge.sync", "parents": []}]}
    parent = {"id": "r4_parent", "title": "Parent", "nodes": [
        {"id": "sub", "type": "routine", "routine": "r4_child", "parents": []},
        {"id": "apply2", "type": "exec", "action": "bridge.sync", "parents": ["sub"]}]}
    calls = []

    def fake_gate(ctx, node, routine_def, routine_id, envelope, lock, *, set_node_state_fn, final_response_text,
                  last_transaction_id, **_k):
        calls.append(node["id"])
        set_node_state_fn(node["id"], {"status": "not_confirmed", "error": "Not confirmed"})
        return final_response_text, last_transaction_id

    agent_ctx = agent_bp.get_context("default")
    with patch.object(orchestrator_mod, "load_routine_definition", side_effect=lambda *a, **k: child if "r4_child" in a or k.get("routine_id") == "r4_child" else parent), \
            patch.object(orchestrator_mod, "execute_bridge_sync_and_test_gate", fake_gate):
        result = orchestrator_mod.execute_declarative_routine(agent_ctx, routine_id="r4_parent", user_prompt="apply")
    assert calls == ["apply1"], calls
    assert result["envelope"].get_node("sub")["status"] == "not_confirmed"


def test_a_loop_body_stops_after_a_sync_that_was_not_confirmed(workspace):
    """The third recheck (Fable 3): inside a loop's body, later waves still ran after a sync akasa didn't confirm."""
    routine = {"id": "r4_body", "title": "R4 body", "nodes": [
        {"id": "apply_loop", "type": "loop", "max_iterations": 3, "parents": [],
         "body": [{"id": "apply1", "type": "exec", "action": "bridge.sync", "parents": []},
                  {"id": "apply2", "type": "exec", "action": "bridge.sync", "parents": ["apply1"]}]}]}
    calls = []

    def fake_gate(ctx, node, routine_def, routine_id, envelope, lock, *, set_node_state_fn, final_response_text,
                  last_transaction_id, **_k):
        calls.append(node["id"])
        set_node_state_fn(node["id"], {"status": "not_confirmed", "error": "Not confirmed"})
        return final_response_text, last_transaction_id

    agent_ctx = agent_bp.get_context("default")
    with patch.object(orchestrator_mod, "load_routine_definition", return_value=routine), \
            patch.object(orchestrator_mod, "execute_bridge_sync_and_test_gate", fake_gate):
        orchestrator_mod.execute_declarative_routine(agent_ctx, routine_id="r4_body", user_prompt="apply")
    assert calls == ["apply1"], calls
