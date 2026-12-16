"""1b tests for run-pin preservation, soft-ceiling slicing exemption, and shared working-set assembly paths."""

import json
from unittest.mock import patch

import pytest
from akasa.vfs import sync_vfs_barrier

from insetu.core.agent.engine_agent import _execute_agent_turn, agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.agent.routine_grammar import is_prose_document_uri
from insetu.core.agent.turn_settlement import settle_forward_rewind
from insetu.core.agent.working_set import mount_run_pins_on_envelope
from insetu.core.gather.context_assemble import discover_constitution_files, pack_envelope_working_set
from insetu.core.gather.rag_proximity import expand_scouted_working_set_targets
from insetu.core.topology.engine_topology import clamp_uris_to_topology, force_topology_scan
from tests.unit.workspace_fixtures import seed_chat_session


# --- Guard: clamp_uris_to_topology keeps ctx:// run pins ---

def test_clamp_uris_to_topology_keeps_ctx_run_pins(agent_workspace):
    """Guard: clamp_uris_to_topology preserves ctx:// run pins alongside tracked vfs:// files."""
    (agent_workspace["repo"] / "brief.md").write_text("# Brief\n", encoding="utf-8")
    force_topology_scan("default")
    kept = clamp_uris_to_topology(
        "default",
        ["ctx://contexts/caller_search.txt", "vfs://alpha/brief.md", "vfs://alpha/untracked.py"],
        expand_dirs=False,
    )
    assert "ctx://contexts/caller_search.txt" in kept
    assert "vfs://alpha/brief.md" in kept
    assert "vfs://alpha/untracked.py" not in kept


# --- Row 6: Run pins exempt from soft-ceiling slicing ---

def test_run_pins_exempt_from_soft_ceiling_slicing(agent_workspace):
    """Row 6: Both vfs:// code and ctx:// run pins stay at full lens over context_soft_ceiling, while non-pinned scout_hop1 code files slice."""
    big_code = "def run_pin_fn():\n" + "".join(f"    x_{i} = {i}\n" for i in range(120)) + "    return x_0\n"
    scout_code = "def scout_fn():\n" + "".join(f"    y_{i} = {i}\n" for i in range(120)) + "    return y_0\n"
    (agent_workspace["repo"] / "pinned_code.py").write_text(big_code, encoding="utf-8")
    (agent_workspace["repo"] / "scouted_code.py").write_text(scout_code, encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    agent_ctx.vfs.save("ctx://contexts/caller_search_pin.txt", "CALLER_SEARCH_SENTINEL\n" * 80)
    sync_vfs_barrier("default")

    env = RoutineEnvelope(session_id="ses_ceiling", pinned_repos=["alpha"], context_soft_ceiling=100)
    env.apply_working_set_delta(add=["vfs://alpha/scouted_code.py"], source="scout_hop1")
    env.add_reference_target("vfs://alpha/pinned_code.py", reason="run_pin", lens="full", source="run_pin")
    env.add_reference_target("ctx://contexts/caller_search_pin.txt", reason="run_pin", lens="full", source="run_pin")

    _, packed = pack_envelope_working_set(agent_ctx, env, [])
    assert env.artifacts["vfs://alpha/pinned_code.py"].served_lens == "full", "vfs:// run_pin must not be sliced under soft ceiling"
    assert "x_119 = 119" in packed
    assert env.artifacts["ctx://contexts/caller_search_pin.txt"].served_lens == "full", "ctx:// run_pin must stay full"
    assert env.artifacts["vfs://alpha/scouted_code.py"].served_lens == "slice", "Non-pinned scout_hop1 code file must still slice over ceiling"


# --- Row 7: Shared helper across turn-start seeding and scout expansion (/code and /auto) ---

@pytest.mark.parametrize("mode,routine_id", [("code", "code"), ("auto", "workspace_turn")])
def test_run_pins_preserved_on_turn_start_and_scout_expansion(agent_workspace, seed_api_llm_profile, mode, routine_id):
    """Row 7: Both turn-start seeding and scout expansion mount ctx:// and vfs:// run pins read-only at full lens with source='run_pin' (upgrading pre-existing scout_hop1/auto sources, and never clobbered to user_pinned on /auto handoff) unless active target."""
    big_code = "def pin_body():\n" + "".join(f"    v_{i} = {i}\n" for i in range(100)) + "    return v_0\n"
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "pinned_ref.py").write_text(big_code, encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()

    agent_ctx = agent_bp.get_context("default")
    agent_ctx.vfs.save("ctx://contexts/caller_pin.txt", "CTX_PIN_BODY\n")
    sync_vfs_barrier("default")

    # Path A: Scout expansion when artifact already exists with source='scout_hop1'
    env_scout = RoutineEnvelope(
        session_id=f"ses_scout_rp_{mode}",
        pinned_repos=["alpha"],
        context_soft_ceiling=80,
        run_pinned_files=["vfs://alpha/pinned_ref.py", "ctx://contexts/caller_pin.txt"],
        active_plan={
            "title": "Plan",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
        },
    )
    env_scout.apply_working_set_delta(add=["vfs://alpha/pinned_ref.py"], source="scout_hop1")
    expand_scouted_working_set_targets(
        agent_ctx, env_scout, user_prompt="Edit mod_a", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    assert env_scout.artifacts["vfs://alpha/pinned_ref.py"].source == "run_pin", "Scout expansion must upgrade pre-existing scout_hop1 source to run_pin"
    assert "ctx://contexts/caller_pin.txt" in env_scout.readonly_files
    assert env_scout.artifacts["ctx://contexts/caller_pin.txt"].source == "run_pin"
    pack_envelope_working_set(agent_ctx, env_scout, [])
    assert env_scout.artifacts["vfs://alpha/pinned_ref.py"].served_lens == "full"

    # Path B: Turn-start seeding through execute_declarative_routine under /code and /auto
    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": "EDIT_CODE"}), None
        return "Done.", None

    pre_env = RoutineEnvelope(session_id=f"ses_turn_rp_{mode}", pinned_repos=["alpha"])
    pre_env.apply_working_set_delta(add=["vfs://alpha/pinned_ref.py"], source="scout_hop1")
    plan_t1 = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id=routine_id,
            mode=mode,
            user_prompt="Update mod_a",
            attached_files=["vfs://alpha/mod_a.py"],
            envelope=pre_env,
            inputs={"active_plan": plan_t1, "run_pinned_files": ["vfs://alpha/pinned_ref.py", "ctx://contexts/caller_pin.txt"]},
        )
    out_env = res["envelope"]
    assert out_env.artifacts["vfs://alpha/pinned_ref.py"].source == "run_pin", f"{mode}: turn-start seeding must keep source='run_pin', got {out_env.artifacts['vfs://alpha/pinned_ref.py'].source!r}"
    assert "vfs://alpha/pinned_ref.py" in out_env.readonly_files
    assert "ctx://contexts/caller_pin.txt" in out_env.readonly_files
    assert out_env.artifacts["ctx://contexts/caller_pin.txt"].source == "run_pin"

    # Direct shared helper check: active target outranks run pin
    env_tgt = RoutineEnvelope(session_id="ses_tgt_rp", pinned_repos=["alpha"])
    mount_run_pins_on_envelope(
        env_tgt,
        ["vfs://alpha/mod_a.py", "ctx://contexts/caller_pin.txt"],
        active_plan=plan_t1,
    )
    assert "vfs://alpha/mod_a.py" in env_tgt.editable_files
    assert "vfs://alpha/mod_a.py" not in env_tgt.readonly_files
    assert "ctx://contexts/caller_pin.txt" in env_tgt.readonly_files


def test_run_pin_target_upgrades_scout_source_and_stays_full_over_ceiling(agent_workspace):
    """I-4: A run pin that is also the active step's target upgrades scout_hop1/auto to run_pin (preserving user_pinned/constitution) and stays full lens over context_soft_ceiling."""
    big_code = "def target_pin_fn():\n" + "".join(f"    z_{i} = {i}\n" for i in range(120)) + "    return z_0\n"
    (agent_workspace["repo"] / "scout_target.py").write_text(big_code, encoding="utf-8")
    (agent_workspace["repo"] / "auto_target.py").write_text("AUTO = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "user_target.py").write_text("USER = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "const_doc.md").write_text("# Standards\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [{
            "id": "T1",
            "kind": "edit",
            "description": "Edit targets",
            "targets": ["vfs://alpha/scout_target.py", "vfs://alpha/auto_target.py", "vfs://alpha/user_target.py"],
            "reads": [],
            "completed": False,
        }],
    }
    env = RoutineEnvelope(session_id="ses_i4", pinned_repos=["alpha"], context_soft_ceiling=80, active_plan=plan)
    env.apply_working_set_delta(add=["vfs://alpha/scout_target.py"], source="scout_hop1")
    env.apply_working_set_delta(add=["vfs://alpha/auto_target.py"], source="auto")
    env.apply_working_set_delta(add=["vfs://alpha/user_target.py"], source="user_pinned")
    env.refresh_constitution(["vfs://alpha/const_doc.md"], "alpha")

    mount_run_pins_on_envelope(
        env,
        ["vfs://alpha/scout_target.py", "vfs://alpha/auto_target.py", "vfs://alpha/user_target.py", "vfs://alpha/const_doc.md"],
        active_plan=plan,
    )
    assert env.artifacts["vfs://alpha/scout_target.py"].source == "run_pin"
    assert env.artifacts["vfs://alpha/auto_target.py"].source == "run_pin"
    assert env.artifacts["vfs://alpha/user_target.py"].source == "user_pinned"
    assert env.artifacts["vfs://alpha/const_doc.md"].source == "constitution"

    _, packed = pack_envelope_working_set(agent_ctx, env, [])
    assert env.artifacts["vfs://alpha/scout_target.py"].served_lens == "full"
    assert "z_119 = 119" in packed


# --- Guard (Row 8): engine_agent.py hydrates and rewinds both ctx:// and vfs:// run pins ---

def test_engine_agent_hydrates_and_rewinds_ctx_and_vfs_run_pins_guard(agent_workspace):
    """Guard (Row 8): engine_agent.py preserves both ctx:// and vfs:// run pins in rewind snapshots and when hydrating run_pinned_files into routine_inputs."""
    (agent_workspace["repo"] / "brief.md").write_text("# Brief\nKeep me.\n", encoding="utf-8")
    (agent_workspace["repo"] / "step1.py").write_text("S1 = 1\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    agent_ctx.vfs.save("ctx://contexts/caller_search_run.txt", "CALLER_HIT_1\n")
    sync_vfs_barrier("default")

    sid = "ses_ctx_vfs_rp"
    plan = {
        "title": "Two Pin Plan",
        "source_uri": "vfs://alpha/brief.md",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Edit step1", "targets": ["vfs://alpha/step1.py"], "reads": [], "completed": False}],
    }
    init_ws = [
        {"filepath": "ctx://contexts/caller_search_run.txt", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/brief.md", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True},
        {"filepath": "vfs://alpha/step1.py", "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": False},
    ]
    seed_chat_session(agent_ctx, sid, working_set_json=json.dumps(init_ws), active_plan_json=json.dumps(plan))

    with patch.object(type(agent_ctx.jobs), "submit", return_value="job_rp_snap"):
        sent = agent_ctx.call("agent.prompt", wait=False, session_id=sid, prompt="Work on T1", mode="code", attached_files=["vfs://alpha/step1.py"])
    agent_ctx.db.execute("UPDATE chat_sessions SET working_set_json='[]' WHERE session_id=?", (sid,))
    agent_ctx.db.commit()
    settle_forward_rewind(agent_ctx, message_id=sent["message_id"], restore_composer=False)
    restored_ws = json.loads(
        agent_ctx.db.execute("SELECT working_set_json FROM chat_sessions WHERE session_id=?", (sid,)).fetchone()["working_set_json"]
    )
    by_fp = {w["filepath"]: w for w in restored_ws}
    assert by_fp["ctx://contexts/caller_search_run.txt"]["run_pin"] is True
    assert by_fp["vfs://alpha/brief.md"]["run_pin"] is True

    res = _execute_agent_turn(
        agent_ctx,
        session_id=sid,
        user_prompt="Execute T1",
        mode="code",
        attached_files=["vfs://alpha/step1.py"],
        read_only_files=[],
        extra_inputs={"transport": "manual"},
    )
    assert res["artifact"]["status"] == "paused_for_user"
    ro_files = res["artifact"]["read_only_files"]
    assert "ctx://contexts/caller_search_run.txt" in ro_files
    assert "vfs://alpha/brief.md" in ro_files
    assert "ctx://contexts/caller_search_run.txt" not in res["artifact"]["attached_files"]


# --- Third Review Item 1: run_pinned_files recorded on every pass ---

@pytest.mark.parametrize("case", ["targetless_open_step", "all_tasks_completed"])
def test_expand_scouted_records_run_pins_on_targetless_and_completed_plans(agent_workspace, case):
    """Third Review Item 1: expand_scouted_working_set_targets records run_pinned_files even when the active step has no targets/reads or all tasks are complete."""
    (agent_workspace["repo"] / "brief.md").write_text("# Brief\nPlan context.\n", encoding="utf-8")
    (agent_workspace["repo"] / "a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")

    if case == "targetless_open_step":
        plan = {
            "title": "Verify Plan",
            "active_task_id": "T1",
            "tasks": [{"id": "T1", "kind": "verify", "description": "Check results", "targets": [], "reads": [], "completed": False}],
        }
    else:
        plan = {
            "title": "Completed Plan",
            "active_task_id": None,
            "tasks": [{"id": "T1", "kind": "edit", "description": "Done", "targets": ["vfs://alpha/a.py"], "reads": [], "completed": True}],
        }

    agent_ctx = agent_bp.get_context("default")
    env = RoutineEnvelope(session_id=f"ses_rp_rec_{case}", pinned_repos=["alpha"], active_plan=plan)
    env.apply_working_set_delta(add=["vfs://alpha/brief.md"], source="user_pinned")

    expand_scouted_working_set_targets(
        agent_ctx,
        env,
        user_prompt="Check results",
        all_sister_repos=["alpha"],
        primary_repo_name="alpha",
        is_prose_fn=is_prose_document_uri,
        discover_const_fn=discover_constitution_files,
    )
    assert "vfs://alpha/brief.md" in env.run_pinned_files, (
        f"{case}: plan source brief.md must be recorded in envelope.run_pinned_files, got {env.run_pinned_files}"
    )
