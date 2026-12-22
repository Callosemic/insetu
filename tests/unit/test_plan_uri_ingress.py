"""1b tests for plan URI ingress, LEGACY_URI_CANONICALIZE_BAN, routine frontmatter URIs, and gather plan-state isolation."""

import ast
import copy
import json
import hashlib
from pathlib import Path
import threading
from unittest.mock import patch

import akasa.extension as akasa_extension
from akasa.vfs import sync_vfs_barrier
from flask import Flask
import pytest

from insetu.core.agent import llm_contract as llm_contract_mod
from insetu.core.agent import orchestrator as orchestrator_mod
from insetu.core.agent import plan_ledger as plan_ledger_mod
from insetu.core.agent import routine_check as routine_check_mod
from insetu.core.agent import routine_grammar as routine_grammar_mod
from insetu.core.agent import routine_loader as routine_loader_mod
from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.agent.plan_ledger import (
    evaluate_ingested_reply_directives,
    partition_turn_task_directives,
)
from insetu.core.agent.routine_check import attach_routine_problems, check_routine
from insetu.core.agent.routine_grammar import (
    is_prose_document_uri,
    parse_routine_content,
    serialize_routine_to_markdown,
    suggest_canonical_routine_uri,
    validate_routine_definition,
)
from insetu.core.agent.routine_loader import list_available_routines, load_routine_definition
from insetu.core.mcp.engine_mcp import handle_mcp_jsonrpc, mcp_bp
from insetu.core.prompts.engine_prompts import prompts_bp, read_prompt_with_cascade, resolve_prompt_uri
from insetu.core.sdk import execution_frame
from tests.unit.person_entry import as_person
from insetu.core.agent.schemas import plan as plan_schema_mod
from insetu.core.agent.schemas.plan import (
    normalize_active_plan_dict,
    normalize_plan_uri,
    normalize_plan_uris,
    parse_plan_markdown,
    reduce_plan_actions,
)
from insetu.core.agent.schemas.task_manage import extract_task_manage_directives
from insetu.core.gather import context_assemble as context_assemble_mod
from insetu.core.gather import rag_proximity as rag_proximity_mod
from insetu.core.gather.context_assemble import (
    assemble_context_payload,
    discover_constitution_files,
    resolve_envelope_query_directives,
)
from insetu.core.gather.rag_proximity import expand_scouted_working_set_targets
from insetu.core.topology.engine_topology import force_topology_scan
from tests.fitness.rules_python import BackendFitnessVisitor


# --- Rows 1a & 1b: Unified Plan Ingress via InSetuURI.from_external_input ---

@pytest.mark.parametrize(
    "raw_input,expected",
    [
        ("alpha/mod_a.py", "vfs://alpha/mod_a.py"),
        ("vfs:/alpha/mod_a.py", "vfs://alpha/mod_a.py"),
        ("settings/topology.md", "vfs://settings/topology.md"),
        ("prompts/guide.md", "vfs://prompts/guide.md"),
        ("contexts/foo.txt", "vfs://contexts/foo.txt"),
        ("diffs/bar_diffs.txt", "vfs://diffs/bar_diffs.txt"),
    ],
)
def test_all_plan_ingress_paths_normalize_via_from_external_input(raw_input, expected):
    """Row 1a: Every plan ingress normalizes via from_external_input; bare shorthands resolve to vfs:// (never ctx://)."""
    assert normalize_plan_uri(raw_input) == expected
    assert normalize_plan_uris([raw_input, raw_input]) == [expected]

    ok, doc, err = parse_plan_markdown(
        f"---\ntier: sprint\ntitle: P\n---\n- [ ] [T1] Step <!-- targets: {raw_input}, reads: alpha/ref.py -->\n"
    )
    assert ok and doc is not None, err
    assert doc.tasks[0].targets == [expected]
    assert doc.tasks[0].reads == ["vfs://alpha/ref.py"]

    norm_plan = normalize_active_plan_dict([
        {"id": "T1", "kind": "edit", "description": "Step", "targets": [raw_input], "reads": ["alpha/ref.py"]}
    ])
    assert norm_plan is not None
    assert norm_plan["tasks"][0]["targets"] == [expected]
    assert norm_plan["tasks"][0]["reads"] == ["vfs://alpha/ref.py"]

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    tm_acts, _ = extract_task_manage_directives(
        f"{c_open} TASK_MANAGE\nADD: T2 | kind: edit | targets: {raw_input} | reads: alpha/ref.py | Add\n{c_exe}"
    )
    reduced, _, _, _ = reduce_plan_actions({"title": "P", "tasks": []}, tm_acts)
    assert reduced["tasks"][0]["targets"] == [expected]
    assert reduced["tasks"][0]["reads"] == ["vfs://alpha/ref.py"]

    paste_raw = f"Refining.\n{c_open} TASK_MANAGE\nUPDATE: T1 | targets: {raw_input} | Promote\n{c_exe}"
    _, staged_ui, _, _, _, _, _ = evaluate_ingested_reply_directives(
        paste_raw,
        active_plan={"active_task_id": "T1", "tasks": [{"id": "T1", "targets": [], "reads": [expected], "completed": False}]},
        working_set=[],
    )
    assert staged_ui and staged_ui[0]["promote_reads"] == [expected]


def test_wsgi_single_slash_ctx_uri_normalized_across_plan_ingress():
    """Row 1b (fail-first): WSGI single-slash ctx:/ URI is normalized to ctx:// across every plan ingress path (including plan_tasks JSON)."""
    ctx_input, expected = "ctx:/contexts/delta.txt", "ctx://contexts/delta.txt"
    assert normalize_plan_uri(ctx_input) == expected

    norm_plan = normalize_active_plan_dict([
        {"id": "T1", "kind": "edit", "description": "Step", "targets": ["vfs://alpha/a.py"], "reads": [ctx_input]}
    ])
    assert norm_plan is not None
    assert norm_plan["tasks"][0]["reads"] == [expected]


@pytest.mark.parametrize(
    "ctx_input",
    [
        "ctx://contexts/caller_search.txt",
        "ctx://prompts/guide.md",
    ],
)
def test_full_ctx_uris_survive_every_plan_ingress_path_guard(ctx_input):
    """Guard (Row 1b): Full ctx:// URIs survive unchanged across every plan ingress path."""
    assert normalize_plan_uri(ctx_input) == ctx_input

    ok, doc, err = parse_plan_markdown(
        f"---\ntier: sprint\ntitle: P\n---\n- [ ] [T1] Step <!-- targets: vfs://alpha/a.py, reads: {ctx_input} -->\n"
    )
    assert ok and doc is not None, err
    assert doc.tasks[0].reads == [ctx_input]

    norm_plan = normalize_active_plan_dict([
        {"id": "T1", "kind": "edit", "description": "Step", "targets": ["vfs://alpha/a.py"], "reads": [ctx_input]}
    ])
    assert norm_plan is not None
    assert norm_plan["tasks"][0]["reads"] == [ctx_input]

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    tm_acts, _ = extract_task_manage_directives(
        f"{c_open} TASK_MANAGE\nADD: T2 | kind: plan | reads: {ctx_input} | Read ctx\n{c_exe}"
    )
    reduced, _, _, _ = reduce_plan_actions({"title": "P", "tasks": []}, tm_acts)
    assert reduced["tasks"][0]["reads"] == [ctx_input]

    paste_raw = f"Update.\n{c_open} TASK_MANAGE\nUPDATE: T1 | targets: {ctx_input} | Promote ctx\n{c_exe}"
    _, staged_ui, _, _, _, _, _ = evaluate_ingested_reply_directives(
        paste_raw,
        active_plan={"active_task_id": "T1", "tasks": [{"id": "T1", "targets": [], "reads": [ctx_input], "completed": False}]},
        working_set=[],
    )
    assert staged_ui and staged_ui[0]["promote_reads"] == [ctx_input]


# --- Row 2: Single Plan URI Helper ---

def test_single_plan_uri_helper_replaces_duplicates():
    """Row 2: _canon_plan_uri and canonicalize_plan_uris are retired in favour of normalize_plan_uri(s)."""
    assert not hasattr(plan_ledger_mod, "_canon_plan_uri")
    assert not hasattr(plan_schema_mod, "canonicalize_plan_uris")
    assert hasattr(plan_schema_mod, "normalize_plan_uri")
    assert hasattr(plan_schema_mod, "normalize_plan_uris")


# --- Row 3: LEGACY_URI_CANONICALIZE_BAN & Path-Matched EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION ---

def test_legacy_uri_canonicalize_and_boundary_path_rules():
    """Row 3: LEGACY_URI_CANONICALIZE_BAN catches every call form outside the 4 allowlisted legacy-row reader functions; EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION checks relative file path."""
    planted_canonicalize = (
        "from insetu.core.utils_core import InSetuURI\n"
        "from insetu.core.utils_core import InSetuURI as _U\n"
        "def bad_caller(x):\n"
        "    a = InSetuURI.canonicalize(x)\n"
        "    U = InSetuURI\n"
        "    b = U.canonicalize(x)\n"
        "    c = _U.canonicalize(x)\n"
        "    fn = InSetuURI.canonicalize\n"
        "    d = fn(x)\n"
        "    e = getattr(InSetuURI, 'canonicalize')(x)\n"
        "    return a, b, c, d, e\n"
    )
    violations = []
    with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
        p_disallowed = Path("insetu/core/agent/plan_ledger.py")
        BackendFitnessVisitor(p_disallowed, p_disallowed.name, is_test=False).visit(ast.parse(planted_canonicalize))
        hits = [v for v in violations if v[0] == "LEGACY_URI_CANONICALIZE_BAN"]
        assert len(hits) == 5, f"Expected 5 LEGACY_URI_CANONICALIZE_BAN violations, got {hits}"

        violations.clear()
        p_ws = Path("insetu/core/agent/working_set.py")
        BackendFitnessVisitor(p_ws, p_ws.name, is_test=False).visit(ast.parse(planted_canonicalize))
        ws_hits = [v for v in violations if v[0] == "LEGACY_URI_CANONICALIZE_BAN"]
        assert len(ws_hits) == 5, f"Non-allowed function inside working_set.py must be flagged, got {ws_hits}"

        violations.clear()
        allowed_src = (
            "from insetu.core.utils_core import InSetuURI\n"
            "def reconcile_working_set_ttl(x):\n"
            "    return InSetuURI.canonicalize(x)\n"
        )
        BackendFitnessVisitor(p_ws, p_ws.name, is_test=False).visit(ast.parse(allowed_src))
        assert [v for v in violations if v[0] == "LEGACY_URI_CANONICALIZE_BAN"] == []

        ext_src = (
            "from insetu.core.utils_core import InSetuURI\n"
            "def f(x):\n"
            "    return InSetuURI.from_external_input(x)\n"
        )
        violations.clear()
        p_real_plan = Path("insetu/core/agent/schemas/plan.py")
        BackendFitnessVisitor(p_real_plan, p_real_plan.name, is_test=False).visit(ast.parse(ext_src))
        assert [v for v in violations if v[0] == "EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION"] == []

        violations.clear()
        p_fake_plan = Path("insetu/extensions/foo/plan.py")
        BackendFitnessVisitor(p_fake_plan, p_fake_plan.name, is_test=False).visit(ast.parse(ext_src))
        assert len([v for v in violations if v[0] == "EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION"]) == 1


# --- Raw-Input Boundary Normalization for assemble_context_payload ---

def test_assemble_context_payload_normalizes_raw_request_and_llm_ref_targets(agent_workspace):
    """Raw-input caller row: assemble_context_payload normalizes scheme-less request URIs and raw LLM context_slice reference_targets via from_external_input."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("def h():\n    return 2\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    fake_llm_slice = {"parsed": {"reference_targets": [{"filepath": "alpha/helper.py", "symbols": ["h"]}]}}
    with patch.object(type(agent_ctx), "call", return_value=fake_llm_slice):
        res = assemble_context_payload(
            agent_ctx,
            edit_targets=["alpha/mod_a.py"],
            reference_files=["alpha/helper.py"],
            constitution_files=[],
            user_message="Inspect mod_a",
            strategy="llm_scout",
        )
    assert res["edit_targets"] == ["vfs://alpha/mod_a.py"]
    assert any(r["filepath"] == "vfs://alpha/helper.py" for r in res["reference_targets"])
    assert "def h():" in res["content"]


# --- Routine Frontmatter Non-Canonical URI Refusal ---

def test_routine_frontmatter_schemeless_uri_refused_and_canonical_loads(agent_workspace):
    """Routine frontmatter row: scheme-less includes/show_if_*/response_path is refused with the full URI to write; full ctx:// loads."""
    agent_ctx = agent_bp.get_context("default")

    bad_md = (
        "---\n"
        "id: bad_inc\n"
        "title: Bad Include\n"
        "includes:\n"
        "  - contexts/foo.txt\n"
        "nodes:\n"
        "  - id: s1\n"
        "    type: llm\n"
        "    tier: standard\n"
        "    parents: []\n"
        "---\n\n"
        "## s1\nAnswer.\n"
    )
    with pytest.raises(ValueError, match=r"ctx://contexts/foo\.txt"):
        parse_routine_content(bad_md, fallback_id="bad_inc", is_markdown=True)

    bad_dict = {
        "id": "bad_inc",
        "includes": ["contexts/foo.txt"],
        "nodes": [{"id": "s1", "type": "llm", "tier": "standard", "parents": [], "prompt": "Answer."}],
    }
    ok, err, _ = validate_routine_definition(bad_dict)
    assert not ok and "ctx://contexts/foo.txt" in err
    findings = check_routine(agent_ctx, bad_dict)
    assert any(
        f.get("severity") == "error" and "ctx://contexts/foo.txt" in str(f.get("message") or "")
        for f in findings
    ), f"Expected error naming ctx://contexts/foo.txt, got {findings}"

    good_md = bad_md.replace("- contexts/foo.txt", "- ctx://contexts/foo.txt")
    parsed_ok = parse_routine_content(good_md, fallback_id="good_inc", is_markdown=True)
    assert parsed_ok["includes"] == ["ctx://contexts/foo.txt"]
    ok_g, err_g, _ = validate_routine_definition(parsed_ok)
    assert ok_g, err_g


# --- Rows 4 & 5: Gather Stops Writing Plan State; Agent Records Discoveries on /code and /auto ---

def test_gather_returns_discoveries_without_mutating_active_plan(agent_workspace):
    """Row 4: expand_scouted_working_set_targets and resolve_envelope_query_directives return discoveries with reasons and never mutate envelope.active_plan."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "extra.py").write_text("EXTRA = 2\n", encoding="utf-8")
    (agent_workspace["repo"] / "tests").mkdir(parents=True, exist_ok=True)
    (agent_workspace["repo"] / "tests" / "test_mod_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    force_topology_scan("default")

    agent_ctx = agent_bp.get_context("default")
    orig_plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {
                "id": "T1",
                "kind": "edit",
                "description": "Update mod_a.py while reading helper.py",
                "targets": ["vfs://alpha/mod_a.py"],
                "reads": [],
                "test_contract": "vfs://alpha/tests/test_mod_a.py",
                "completed": False,
            },
        ],
    }
    env = RoutineEnvelope(session_id="ses_gather_ro", pinned_repos=["alpha"], active_plan=copy.deepcopy(orig_plan))
    discoveries = expand_scouted_working_set_targets(
        agent_ctx, env, user_prompt="Update mod_a.py", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    assert env.active_plan == orig_plan, "gather must not mutate envelope.active_plan"
    assert isinstance(discoveries, dict)
    t1_disc = (discoveries.get("task_read_discoveries") or {}).get("T1") or []
    disc_uris = {d["uri"] for d in t1_disc}
    assert "vfs://alpha/helper.py" in disc_uris
    assert "vfs://alpha/tests/test_mod_a.py" in disc_uris
    assert all(d.get("reason") for d in t1_disc)

    added, dropped, qc_discoveries = resolve_envelope_query_directives(
        agent_ctx, env, ["vfs://alpha/extra.py", "vfs://alpha/mod_a.py", "- vfs://alpha/helper.py"]
    )
    assert env.active_plan == orig_plan, "resolve_envelope_query_directives must not mutate envelope.active_plan"
    assert "vfs://alpha/extra.py" in added
    assert any(d.get("uri") == "vfs://alpha/extra.py" and d.get("reason") for d in qc_discoveries)

    assert "enrich_plan_task_reads" not in Path(rag_proximity_mod.__file__).read_text(encoding="utf-8")
    assert "record_step_read" not in Path(context_assemble_mod.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize("mode,routine_id", [("code", "code"), ("auto", "workspace_turn")])
def test_agent_records_gather_discoveries_on_code_and_auto(agent_workspace, seed_api_llm_profile, mode, routine_id):
    """Row 5 (fail-first): With gather prevented from mutating active_plan in place, the agent itself records description, test_contract, and QUERY_CONTEXT read discoveries onto active_plan under both /code and /auto."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "extra.py").write_text("EXTRA = 9\n", encoding="utf-8")
    (agent_workspace["repo"] / "tests").mkdir(parents=True, exist_ok=True)
    (agent_workspace["repo"] / "tests" / "test_mod_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    qc_reply = f"{c_open} QUERY_CONTEXT\nvfs://alpha/extra.py\n{c_exe}"
    calls = []

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        calls.append(kwargs.get("output_schema"))
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": "EDIT_CODE"}), None
        if len([c for c in calls if c != "intent_classification"]) == 1:
            return qc_reply, None
        return "Completed edit analysis.", None

    orig_expand = orchestrator_mod.expand_scouted_working_set_targets
    orig_resolve_qc = llm_contract_mod.resolve_envelope_query_directives

    def _readonly_expand(ctx, env, *args, **kwargs):
        snap = copy.deepcopy(env.active_plan)
        ret = orig_expand(ctx, env, *args, **kwargs)
        env.active_plan = snap
        return ret

    def _readonly_resolve_qc(ctx, env, *args, **kwargs):
        snap = copy.deepcopy(env.active_plan)
        ret = orig_resolve_qc(ctx, env, *args, **kwargs)
        env.active_plan = snap
        return ret

    active_plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {
                "id": "T1",
                "kind": "edit",
                "description": "Update mod_a.py while reading helper.py",
                "targets": ["vfs://alpha/mod_a.py"],
                "reads": [],
                "test_contract": "vfs://alpha/tests/test_mod_a.py",
                "completed": False,
            },
        ],
    }
    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer), \
            patch.object(orchestrator_mod, "expand_scouted_working_set_targets", side_effect=_readonly_expand), \
            patch.object(llm_contract_mod, "resolve_envelope_query_directives", side_effect=_readonly_resolve_qc):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id=routine_id,
            mode=mode,
            user_prompt="Update mod_a.py",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": active_plan},
        )

    t1_reads = res["envelope"].active_plan["tasks"][0].get("reads") or []
    assert "vfs://alpha/helper.py" in t1_reads, f"{mode}: agent must record description read onto active_plan: {t1_reads}"
    assert "vfs://alpha/tests/test_mod_a.py" in t1_reads, f"{mode}: agent must record test_contract read onto active_plan: {t1_reads}"
    assert "vfs://alpha/extra.py" in t1_reads, f"{mode}: agent must record QUERY_CONTEXT read onto active_plan: {t1_reads}"


@pytest.mark.parametrize("mode,routine_id", [("code", "code"), ("auto", "workspace_turn")])
def test_agent_turn_reads_end_to_end_guard(agent_workspace, seed_api_llm_profile, mode, routine_id):
    """Guard (Row 5): Unpatched /code and /auto turns end with description, test_contract, and QUERY_CONTEXT reads recorded on active_plan."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "extra.py").write_text("EXTRA = 9\n", encoding="utf-8")
    (agent_workspace["repo"] / "tests").mkdir(parents=True, exist_ok=True)
    (agent_workspace["repo"] / "tests" / "test_mod_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    qc_reply = f"{c_open} QUERY_CONTEXT\nvfs://alpha/extra.py\n{c_exe}"
    calls = []

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        calls.append(kwargs.get("output_schema"))
        if kwargs.get("output_schema") == "intent_classification":
            return json.dumps({"intent": "EDIT_CODE"}), None
        if len([c for c in calls if c != "intent_classification"]) == 1:
            return qc_reply, None
        return "Completed edit analysis.", None

    active_plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [
            {
                "id": "T1",
                "kind": "edit",
                "description": "Update mod_a.py while reading helper.py",
                "targets": ["vfs://alpha/mod_a.py"],
                "reads": [],
                "test_contract": "vfs://alpha/tests/test_mod_a.py",
                "completed": False,
            },
        ],
    }
    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(
            agent_ctx,
            routine_id=routine_id,
            mode=mode,
            user_prompt="Update mod_a.py",
            attached_files=["vfs://alpha/mod_a.py"],
            inputs={"active_plan": active_plan},
        )
    t1_reads = res["envelope"].active_plan["tasks"][0].get("reads") or []
    assert {"vfs://alpha/helper.py", "vfs://alpha/tests/test_mod_a.py", "vfs://alpha/extra.py"}.issubset(set(t1_reads))


# --- Round 3 (D2: I-14, I-15): Refused routines stay listed with proposed_fix (or reason-only when ambiguous) + human-only approve route ---

def test_refused_routines_stay_listed_with_proposed_fix_and_ambiguous_reason_only(agent_workspace):
    """D2 (I-14, I-15): Routines with scheme-less frontmatter URIs stay listed as refused with proposed_fix for unambiguous prefixes/single-slash (explaining pre-A2 ctx:// meaning) and reason-only for ambiguous bare names."""
    agent_ctx = agent_bp.get_context("default")
    tpl = (
        "---\n"
        "id: {rid}\n"
        "title: {rid}\n"
        "includes:\n"
        "  - {inc}\n"
        "nodes:\n"
        "  - id: s1\n"
        "    type: llm\n"
        "    tier: standard\n"
        "    parents: []\n"
        "---\n\n## s1\nAnswer.\n"
    )
    agent_ctx.vfs.save("ctx://routines/leg_ctx.md", tpl.format(rid="leg_ctx", inc="contexts/foo.txt"))
    agent_ctx.vfs.save("ctx://routines/leg_slash.md", tpl.format(rid="leg_slash", inc="ctx:/contexts/bar.txt"))
    agent_ctx.vfs.save("ctx://routines/leg_ambig.md", tpl.format(rid="leg_ambig", inc="alpha_context.txt"))
    sync_vfs_barrier("default")

    listed = attach_routine_problems(agent_ctx, list_available_routines(agent_ctx))
    by_id = {r["id"]: r for r in listed}
    assert {"leg_ctx", "leg_slash", "leg_ambig"}.issubset(set(by_id.keys())), f"Refused routines must stay listed, got {sorted(by_id)}"

    for rid in ("leg_ctx", "leg_slash", "leg_ambig"):
        assert by_id[rid].get("refused") is True, f"{rid} must be marked refused"
        with pytest.raises(ValueError):
            load_routine_definition(agent_ctx, rid)

    ctx_finding = next(p for p in by_id["leg_ctx"]["problems"] if p.get("code") == "non_canonical_uri")
    assert ctx_finding.get("proposed_fix") == "ctx://contexts/foo.txt"
    assert ctx_finding.get("file_hash")
    assert "pre-a2" in ctx_finding.get("message", "").lower() or "ctx://" in ctx_finding.get("message", "")

    slash_finding = next(p for p in by_id["leg_slash"]["problems"] if p.get("code") == "non_canonical_uri")
    assert slash_finding.get("proposed_fix") == "ctx://contexts/bar.txt"

    ambig_finding = next(p for p in by_id["leg_ambig"]["problems"] if p.get("code") == "non_canonical_uri")
    assert not ambig_finding.get("proposed_fix"), f"Ambiguous bare name must give reason only, got {ambig_finding}"


def test_approve_routine_uri_fix_human_only_and_hash_guard(agent_workspace):
    """D2 (T23 #7): POST agent/routines/approve_uri_fix is human-only (refuses agent/routine/mcp with 403), refuses stale file hash with 409, and applies the fix through the bridge for human origin."""
    agent_ctx = agent_bp.get_context("default")
    bad_md = (
        "---\n"
        "id: fix_me_routine\n"
        "title: Fix Me\n"
        "includes:\n"
        "  - contexts/foo.txt\n"
        "nodes:\n"
        "  - id: s1\n"
        "    type: llm\n"
        "    tier: standard\n"
        "    parents: []\n"
        "---\n\n## s1\nSee literal mention contexts/foo.txt in body.\n"
    )
    agent_ctx.vfs.save("ctx://routines/fix_me_routine.md", bad_md)
    sync_vfs_barrier("default")
    good_hash = hashlib.sha256(bad_md.encode("utf-8")).hexdigest()

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    payload = {
        "filepath": "ctx://routines/fix_me_routine.md",
        "field": "includes",
        "raw_uri": "contexts/foo.txt",
        "proposed_fix": "ctx://contexts/foo.txt",
        "expected_hash": good_hash,
    }

    for machine_origin in ("agent", "routine", "mcp"):
        with execution_frame(workspace_id="default", origin=machine_origin):
            r_mach = client.post("/api/default/agent/routines/approve_uri_fix", json=payload)
        assert r_mach.status_code == 403, f"Origin {machine_origin!r} must be refused with 403, got {r_mach.status_code}"

    with execution_frame(workspace_id="default", origin="ui"):
        r_stale = client.post(
            "/api/default/agent/routines/approve_uri_fix",
            json={**payload, "expected_hash": "0" * 64},
        )
    assert r_stale.status_code == 409, f"Changed file hash must be refused with 409, got {r_stale.status_code}"

    # Wrong frontmatter field must be refused with 404 even though raw_uri appears in includes and in the body
    with execution_frame(workspace_id="default", origin="ui"):
        r_wrong_fld = client.post(
            "/api/default/agent/routines/approve_uri_fix",
            json={**payload, "field": "show_if_exists"},
        )
    assert r_wrong_fld.status_code == 404, f"Missing field in frontmatter must return 404, got {r_wrong_fld.status_code}"

    with execution_frame(workspace_id="default", origin="ui"):
        r_ok = client.post("/api/default/agent/routines/approve_uri_fix", json=payload)
    assert r_ok.status_code == 200, f"Human approval with matching hash must succeed: {r_ok.status_code} {r_ok.get_json()}"
    sync_vfs_barrier("default")
    loaded = load_routine_definition(agent_ctx, "fix_me_routine")
    assert loaded["includes"] == ["ctx://contexts/foo.txt"]
    assert "See literal mention contexts/foo.txt in body." in (agent_ctx.vfs.read("ctx://routines/fix_me_routine.md") or "")

    # Approving again when only the node body still contains contexts/foo.txt must return 404 and leave body untouched
    after_txt = agent_ctx.vfs.read("ctx://routines/fix_me_routine.md") or ""
    after_hash = hashlib.sha256(after_txt.encode("utf-8")).hexdigest()
    with execution_frame(workspace_id="default", origin="ui"):
        r_body_only = client.post(
            "/api/default/agent/routines/approve_uri_fix",
            json={**payload, "expected_hash": after_hash},
        )
    assert r_body_only.status_code == 404, f"Body-only match must return 404, got {r_body_only.status_code}"
    assert "See literal mention contexts/foo.txt in body." in (agent_ctx.vfs.read("ctx://routines/fix_me_routine.md") or "")


# --- Round 3 (D3: I-16): resolve_prompt_uri validation, vfs:// support, and HTTP 400 ---

def test_resolve_prompt_uri_validation_and_vfs_support(agent_workspace):
    """D3 (I-16 & T23 #8): resolve_prompt_uri fixes single-slash case-insensitively, keeps vfs:// repo prompts working, and refuses .., absolute paths, and unknown schemes with ValueError / HTTP 400."""
    assert resolve_prompt_uri("CTX:/prompts/guide.md") == "ctx://prompts/guide.md"
    assert resolve_prompt_uri("guide.md") == "ctx://prompts/guide.md"
    assert resolve_prompt_uri("prompts/guide.md") == "ctx://prompts/guide.md"
    assert resolve_prompt_uri("vfs://alpha/.insetu-data/prompts/guide.md") == "vfs://alpha/.insetu-data/prompts/guide.md"

    # vfs:// prompt file in a repository still reads through the cascade
    p_dir = agent_workspace["repo"] / ".insetu-data" / "prompts"
    p_dir.mkdir(parents=True, exist_ok=True)
    (p_dir / "repo_guide.md").write_text("Repo prompt body.\n", encoding="utf-8")
    p_ctx = prompts_bp.get_context("default")
    assert read_prompt_with_cascade(p_ctx, "vfs://alpha/.insetu-data/prompts/repo_guide.md") == "Repo prompt body.\n"

    for bad_uri in ("../secret.md", "ctx://prompts/../secret.md", "/etc/passwd", "virtual:/x", "yomama:/x", "http://evil.com/a.md"):
        with pytest.raises(ValueError):
            resolve_prompt_uri(bad_uri)

    app = as_person(Flask(__name__))
    app.register_blueprint(prompts_bp.bp)
    client = app.test_client()
    for bad_uri in ("../secret.md", "/etc/passwd", "http://evil.com/a.md"):
        resp = client.post("/api/default/prompts/resolve", json={"filepath": bad_uri})
        assert resp.status_code == 400, f"Expected 400 for invalid prompt URI {bad_uri!r}, got {resp.status_code}"


# --- Round 3 (I-18 & I-37): LEGACY_URI_CANONICALIZE_BAN receiver scoping, engine_gather allowlist, and standards doc ---

def test_legacy_uri_canonicalize_ban_receiver_and_save_manifest():
    """I-18 & I-37: LEGACY_URI_CANONICALIZE_BAN allows unrelated .canonicalize() receivers, flags _canonicalize_uri_str and hook_save_manifest while allowing _canonicalize_manifest_entry, and is documented in 01_engineering_standards.md."""
    unrelated_src = (
        "class CustomNorm:\n"
        "    def canonicalize(self, x): return x\n"
        "def ok_fn(other, x):\n"
        "    return CustomNorm().canonicalize(x), other.canonicalize(x)\n"
    )
    violations = []
    with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
        p_pl = Path("insetu/core/agent/plan_ledger.py")
        BackendFitnessVisitor(p_pl, p_pl.name, is_test=False).visit(ast.parse(unrelated_src))
        assert [v for v in violations if v[0] == "LEGACY_URI_CANONICALIZE_BAN"] == [], f"Unrelated .canonicalize() must not be flagged: {violations}"

        eg_path = Path("insetu/core/gather/engine_gather.py")
        for fn_name, expect_flag in (
            ("_canonicalize_uri_str", True),
            ("hook_save_manifest", True),
            ("_canonicalize_manifest_entry", False),
        ):
            violations.clear()
            src = f"from insetu.core.utils_core import InSetuURI\ndef {fn_name}(x):\n    return InSetuURI.canonicalize(x)\n"
            BackendFitnessVisitor(eg_path, eg_path.name, is_test=False).visit(ast.parse(src))
            hits = [v for v in violations if v[0] == "LEGACY_URI_CANONICALIZE_BAN"]
            assert bool(hits) is expect_flag, f"{fn_name}: expected flagged={expect_flag}, got {hits}"

    std_doc = (Path(__file__).resolve().parents[2] / "docs" / "01_engineering_standards.md").read_text(encoding="utf-8")
    assert "LEGACY_URI_CANONICALIZE_BAN" in std_doc


# --- Round 3 (I-19): normalize_plan_uri raises on invalid URIs at ingress & rejects bare string ---

def test_normalize_plan_uri_strict_ingress_and_bare_string_rejection():
    """I-19: normalize_plan_uri raises ValueError on invalid URIs at ingress; normalize_plan_uris rejects a bare string with TypeError; strict=False comparison sites stay tolerant."""
    for bad in ("http://evil.com/a.py", "vfs://alpha/../escape.py", "://missing_scheme", "vfs://"):
        with pytest.raises(ValueError):
            normalize_plan_uri(bad)
    with pytest.raises(TypeError):
        normalize_plan_uris("vfs://alpha/a.py")
    assert normalize_plan_uri("vfs://alpha/../legacy.py", strict=False) == "vfs://alpha/../legacy.py"


# --- Round 3 (I-27 boundary): submit_prompt normalizes bare attached_files at HTTP ingress ---

def test_submit_prompt_normalizes_bare_attached_files_at_ingress(agent_workspace):
    """Boundary bug (I-27): submit_prompt (POST agent/prompt) normalizes bare attached_files and read_only_files via InSetuURI.from_external_input before dispatching the worker."""
    from tests.unit.workspace_fixtures import seed_chat_session as _seed_ses

    agent_ctx = agent_bp.get_context("default")
    _seed_ses(agent_ctx, "ses_bare_attach")
    captured = {}

    def _fake_submit(job_mgr_self, task_name, **kwargs):
        captured.update(kwargs)
        return "job_bare_attach"

    with patch.object(type(agent_ctx.jobs), "submit", _fake_submit):
        agent_ctx.call(
            "agent.prompt",
            wait=False,
            session_id="ses_bare_attach",
            prompt="Inspect mod_a",
            mode="ask",
            attached_files=["alpha/mod_a.py"],
            read_only_files=["alpha/ref.py"],
        )
    assert captured.get("attached_files") == ["vfs://alpha/mod_a.py"]
    assert captured.get("read_only_files") == ["vfs://alpha/ref.py"]

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    for bad_path in ("vfs://", "::::", "../../etc/passwd", "C:\\x\\y.py"):
        r_att = client.post(
            "/api/default/agent/prompt",
            json={"session_id": "ses_bare_attach", "prompt": "Hi", "mode": "ask", "attached_files": [bad_path]},
        )
        assert r_att.status_code == 400, f"Expected 400 for bad attached_files={bad_path!r}, got {r_att.status_code}"
        r_ro = client.post(
            "/api/default/agent/prompt",
            json={"session_id": "ses_bare_attach", "prompt": "Hi", "mode": "ask", "read_only_files": [bad_path]},
        )
        assert r_ro.status_code == 400, f"Expected 400 for bad read_only_files={bad_path!r}, got {r_ro.status_code}"


# --- Round 4 (I-30): record_query_context_reads runs inside context_lock on both Web-Chat and API QUERY_CONTEXT hops ---

@pytest.mark.parametrize("hop_kind", ["web_chat", "api"])
def test_record_query_context_reads_runs_inside_context_lock_on_both_hops(agent_workspace, seed_api_llm_profile, hop_kind):
    """I-30: llm_contract.execute_llm_dag_node calls record_query_context_reads while holding context_lock on both Web-Chat and API QUERY_CONTEXT hops."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "extra.py").write_text("EXTRA = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()

    class _TrackingLock:
        def __init__(self):
            self._lock = threading.RLock()
            self.depth = 0

        def __enter__(self):
            self._lock.acquire()
            self.depth += 1
            return self

        def __exit__(self, *exc):
            self.depth -= 1
            self._lock.release()

    lock = _TrackingLock()
    lock_states = []
    orig_rec = llm_contract_mod.record_query_context_reads

    def _spy_rec(env, disc):
        lock_states.append(lock.depth > 0)
        return orig_rec(env, disc)

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    qc_reply = f"{c_open} QUERY_CONTEXT\nvfs://alpha/extra.py\n{c_exe}"
    plan = {
        "title": "Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Edit mod_a", "targets": ["vfs://alpha/mod_a.py"], "reads": [], "completed": False}],
    }
    env = RoutineEnvelope(session_id=f"ses_i30_{hop_kind}", routine_id="code", epistemic_mode="edit", pinned_repos=["alpha"], active_plan=copy.deepcopy(plan))
    node = {"id": "generate_patch", "type": "llm", "tier": "thinking", "prompt": "Work.", "carries_step_mode": True}
    routine = {"id": "code", "default_epistemic_mode": "edit", "nodes": [node]}
    agent_ctx = agent_bp.get_context("default")

    calls = []

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        calls.append(1)
        return (qc_reply if len(calls) == 1 else "Done."), None

    with patch.object(llm_contract_mod, "record_query_context_reads", side_effect=_spy_rec), \
            patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        llm_contract_mod.execute_llm_dag_node(
            agent_ctx, node, routine, "code", env, lock,
            node_t0=0.0, user_prompt="Update mod_a", history_messages=None,
            handoff_responses={"generate_patch": qc_reply} if hop_kind == "web_chat" else {},
            active_profile_id="default", session_id=env.session_id,
            all_sister_repos=["alpha"], primary_repo_name="alpha",
            routine_includes=[], context_nonce="abcd", secret_values=[],
            extra_inputs={}, pack_ws_fn=lambda nid: (None, ""),
            set_node_state_fn=env.set_node,
        )

    assert lock_states == [True], f"{hop_kind}: record_query_context_reads must run inside context_lock, got lock_states={lock_states}"


# --- Round 4 (I-22): routine_grammar.py purity & top-level step_state imports ---

def test_routine_grammar_purity_and_top_level_imports():
    """I-22: routine_grammar.py imports nothing from engine_prompts and keeps step_state imports at module top level."""
    tree = ast.parse(Path(routine_grammar_mod.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "insetu.core.prompts.engine_prompts":
            raise AssertionError("routine_grammar.py must not import from insetu.core.prompts.engine_prompts")
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef) and stmt.name == "validate_routine_definition":
            inline_ss = [
                n for n in ast.walk(stmt)
                if isinstance(n, ast.ImportFrom) and n.module == "insetu.core.agent.step_state"
            ]
            assert inline_ss == [], f"step_state imports in validate_routine_definition should be top-level, found {len(inline_ss)}"


# --- Pre-Commit Review Red Tests (Items 1, 3, 6, 7) ---

def test_strict_uri_ingress_refuses_instead_of_crashing_and_stored_plan_reads_stay_tolerant(agent_workspace, seed_api_llm_profile):
    """Item 1: Strict URI normalization refuses cleanly (tuple, 400, same-hop refusal) instead of crashing, while stored-plan reads in rag_proximity and context_assemble stay tolerant (strict=False)."""
    from tests.unit.workspace_fixtures import seed_chat_session as _seed_ses

    # 1a. parse_plan_markdown returns (False, None, err) instead of raising ValueError
    for bad_target in ("https://example.com/a.py", "../foo.py"):
        ok, doc, err = parse_plan_markdown(
            f"---\ntier: sprint\ntitle: P\n---\n- [ ] [T1] Step <!-- targets: {bad_target} -->\n"
        )
        assert ok is False and doc is None and err, f"Expected (False, None, err) for {bad_target!r}, got {(ok, doc, err)}"

    # 1b. POST agent/ensure_plan_file returns 400 (not 500) on traversal URI
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    r_ens = client.post("/api/default/agent/ensure_plan_file", json={"plan_uri": "vfs://alpha/../x.md"})
    assert r_ens.status_code == 400, f"Expected 400 for invalid plan_uri, got {r_ens.status_code}"

    # 1c. POST agent/ingest_reply refuses invalid URI in pasted TASK_MANAGE block with 400 (not 500)
    agent_ctx = agent_bp.get_context("default")
    _seed_ses(agent_ctx, "ses_bad_tm_uri")
    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_tm = f"Plan update.\n{c_open} TASK_MANAGE\nADD: T1 | kind: edit | targets: https://example.com/a.py | Bad target\n{c_exe}"
    r_ing = client.post("/api/default/agent/ingest_reply", json={"session_id": "ses_bad_tm_uri", "role": "assistant", "raw_text": bad_tm})
    assert r_ing.status_code == 400, f"Expected 400 for invalid TASK_MANAGE URI, got {r_ing.status_code}"

    # 1d. Scout plan_tasks with invalid URI triggers same-hop refusal instead of crashing normalize_active_plan_dict
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()
    env_sc = RoutineEnvelope(session_id="ses_bad_scout_uri", routine_id="code", epistemic_mode="edit", pinned_repos=["alpha"])
    node_sc = {"id": "scout", "type": "llm", "tier": "fast", "prompt": "Scout.", "output_schema": "json", "carries_step_mode": False}
    routine_sc = {"id": "code", "default_epistemic_mode": "edit", "nodes": [node_sc]}
    bad_plan_json = json.dumps({
        "status": "ready",
        "requested_files": ["vfs://alpha/mod_a.py"],
        "tasks": [{"id": "T1", "kind": "edit", "description": "Bad", "targets": ["../escape.py"]}],
    })
    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(bad_plan_json, None)):
        llm_contract_mod.execute_llm_dag_node(
            agent_ctx, node_sc, routine_sc, "code", env_sc, threading.RLock(),
            node_t0=0.0, user_prompt="Plan", history_messages=None, handoff_responses={},
            active_profile_id="default", session_id=env_sc.session_id,
            all_sister_repos=["alpha"], primary_repo_name="alpha",
            routine_includes=[], context_nonce="abcd", secret_values=[],
            extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env_sc.set_node,
        )
    assert (env_sc.get_node("scout") or {}).get("status") == "refused", f"Expected same-hop refusal for bad scout task URI, got {env_sc.get_node('scout')}"

    # 1e. Stored malformed pre-change plan rows do not crash rag_proximity.py or context_assemble.py
    malformed_plan = {
        "title": "Legacy Plan",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Read mod_a.py", "targets": ["vfs://alpha/../legacy.py"], "reads": [], "completed": False}],
    }
    env_leg = RoutineEnvelope(session_id="ses_leg_plan", pinned_repos=["alpha"], active_plan=copy.deepcopy(malformed_plan))
    disc = expand_scouted_working_set_targets(
        agent_ctx, env_leg, user_prompt="Inspect", all_sister_repos=["alpha"],
        primary_repo_name="alpha", is_prose_fn=is_prose_document_uri, discover_const_fn=discover_constitution_files,
    )
    assert isinstance(disc, dict)
    added, _, _ = resolve_envelope_query_directives(agent_ctx, env_leg, ["vfs://alpha/mod_a.py"])
    assert "vfs://alpha/mod_a.py" in added


def test_approve_uri_fix_reports_a_fix_not_confirmed(agent_workspace):
    """Gate-fix round 4: a fix whose write akasa didn't confirm in time may still land; the route says so (the bridge's
    own message), never that the bridge failed."""
    agent_ctx = agent_bp.get_context("default")
    md = "---\nid: late_fix\ntitle: Late\nincludes:\n  - contexts/foo.txt\n---\n\nBody.\n"
    with execution_frame(workspace_id="default", origin="ui"):
        agent_ctx.vfs.save("ctx://routines/late_fix.md", md)
    sync_vfs_barrier("default")
    message = "Not confirmed: the writes were sent, but akasa didn't confirm them within 30 s."
    real_call = akasa_extension.ExtensionContext.call

    def late_bridge(self, name, *a, **k):
        if name == "bridge.sync":
            return {"status": "not_confirmed", "can_commit": False, "message": message, "transaction_id": "tx_late"}
        return real_call(self, name, *a, **k)

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    with patch.object(akasa_extension.ExtensionContext, "call", late_bridge), \
            execution_frame(workspace_id="default", origin="ui"):
        r = app.test_client().post("/api/default/agent/routines/approve_uri_fix", json={
            "filepath": "ctx://routines/late_fix.md", "field": "includes", "raw_uri": "contexts/foo.txt",
            "proposed_fix": "ctx://contexts/foo.txt", "expected_hash": hashlib.sha256(md.encode("utf-8")).hexdigest()})
    body = r.get_json()
    assert r.status_code == 202, (r.status_code, body)
    assert body["status"] == "not_confirmed" and body["message"] == message, body
    assert "failed" not in json.dumps(body).lower(), body


def test_approve_uri_fix_rejects_arbitrary_fixes_handles_yaml_and_empty_single_slash(agent_workspace):
    """Item 3: approve_uri_fix only accepts recomputed single-line proposals (refusing traversal/newlines/arbitrary URIs with 400), handles .yaml routines, and suggest_canonical_routine_uri('ctx:/') returns None."""
    assert suggest_canonical_routine_uri("ctx:/") is None
    assert suggest_canonical_routine_uri("vfs:/") is None

    agent_ctx = agent_bp.get_context("default")
    md_body = (
        "---\n"
        "id: strict_fix\n"
        "title: Strict Fix\n"
        "includes:\n"
        "  - contexts/foo.txt\n"
        "nodes:\n"
        "  - id: s1\n"
        "    type: llm\n"
        "    tier: standard\n"
        "    parents: []\n"
        "---\n\n## s1\nAnswer.\n"
    )
    agent_ctx.vfs.save("ctx://routines/strict_fix.md", md_body)
    yaml_body = (
        "id: yaml_fix\n"
        "title: YAML Fix\n"
        "includes:\n"
        "  - contexts/bar.txt\n"
        "nodes:\n"
        "  - id: s1\n"
        "    type: llm\n"
        "    tier: standard\n"
        "    parents: []\n"
        "    prompt: Answer.\n"
    )
    agent_ctx.vfs.save("ctx://routines/yaml_fix.yaml", yaml_body)
    sync_vfs_barrier("default")

    md_hash = hashlib.sha256(md_body.encode("utf-8")).hexdigest()
    yaml_hash = hashlib.sha256(yaml_body.encode("utf-8")).hexdigest()
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()

    for bad_fix in (
        "ctx://contexts/../../evil.txt",
        "ctx://contexts/foo.txt\n  - vfs://evil/x.py",
        "vfs://alpha/unrelated.py",
    ):
        with execution_frame(workspace_id="default", origin="ui"):
            r_bad = client.post("/api/default/agent/routines/approve_uri_fix", json={
                "filepath": "ctx://routines/strict_fix.md",
                "field": "includes",
                "raw_uri": "contexts/foo.txt",
                "proposed_fix": bad_fix,
                "expected_hash": md_hash,
            })
        assert r_bad.status_code == 400, f"Arbitrary/unsafe proposed_fix={bad_fix!r} must return 400, got {r_bad.status_code}"
    assert agent_ctx.vfs.read("ctx://routines/strict_fix.md") == md_body

    with execution_frame(workspace_id="default", origin="ui"):
        r_yaml = client.post("/api/default/agent/routines/approve_uri_fix", json={
            "filepath": "ctx://routines/yaml_fix.yaml",
            "field": "includes",
            "raw_uri": "contexts/bar.txt",
            "proposed_fix": "ctx://contexts/bar.txt",
            "expected_hash": yaml_hash,
        })
    assert r_yaml.status_code == 200, f"YAML routine approval must succeed, got {r_yaml.status_code}: {r_yaml.get_json()}"
    sync_vfs_barrier("default")
    assert load_routine_definition(agent_ctx, "yaml_fix")["includes"] == ["ctx://contexts/bar.txt"]


def test_routine_loader_and_check_import_resolve_prompt_uri_from_prompt_uri():
    """Item 6: routine_loader.py and routine_check.py import resolve_prompt_uri from prompt_uri, not engine_prompts."""
    for mod in (routine_loader_mod, routine_check_mod):
        tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "insetu.core.prompts.engine_prompts":
                names = [a.name for a in node.names]
                assert "resolve_prompt_uri" not in names, f"{mod.__name__} must import resolve_prompt_uri from prompt_uri, not engine_prompts"


def test_review_item7_bugs_bare_attach_checkbox_flip_refused_routines_and_include_prompt_400(agent_workspace):
    """Item 7: Bare string attached_files returns 400 (and engine_agent.submit_prompt is not allowlisted for from_external_input); checkbox flip normalizes bare file URI; list_available_routines keeps routines with invalid prompt/frontmatter URIs; malformed include_prompt returns 400."""
    from tests.unit.workspace_fixtures import seed_chat_session as _seed_ses

    agent_ctx = agent_bp.get_context("default")
    _seed_ses(agent_ctx, "ses_bare_str")
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    app.register_blueprint(prompts_bp.bp)
    client = app.test_client()

    # 7a. Bare string attached_files / read_only_files -> 400 (never iterated char-by-char)
    r_str_att = client.post("/api/default/agent/prompt", json={"session_id": "ses_bare_str", "prompt": "Hi", "mode": "ask", "attached_files": "abc"})
    assert r_str_att.status_code == 400, f"Bare string attached_files must return 400, got {r_str_att.status_code}"
    r_str_ro = client.post("/api/default/agent/prompt", json={"session_id": "ses_bare_str", "prompt": "Hi", "mode": "ask", "read_only_files": "xyz"})
    assert r_str_ro.status_code == 400, f"Bare string read_only_files must return 400, got {r_str_ro.status_code}"

    # engine_agent.py::submit_prompt no longer needs EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION allowlist
    violations = []
    with patch("tests.fitness.rules_python.report_violation", side_effect=lambda rule, fp, ln, msg: violations.append((rule, ln, msg))):
        ea_path = Path("insetu/core/agent/engine_agent.py")
        src = "from insetu.core.utils_core import InSetuURI\ndef submit_prompt(x):\n    return InSetuURI.from_external_input(x)\n"
        BackendFitnessVisitor(ea_path, ea_path.name, is_test=False).visit(ast.parse(src))
        assert any(v[0] == "EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION" for v in violations), "submit_prompt should no longer be allowlisted for from_external_input"

    # 7b. _check_if_pure_checkbox_flip normalizes bare plan file URI
    c_open = "<" * 7
    flip_patch = (
        f"{c_open} FILE: alpha/docs/plans/p.md\n"
        f"{c_open} SEARCH\n"
        "- [ ] [T1] Step one\n"
        "=======\n"
        "- [x] [T1] Step one\n"
        ">>>>>>> REPLACE"
    )
    acts, _ = extract_task_manage_directives(flip_patch)
    assert acts and acts[0]["file"] == "vfs://alpha/docs/plans/p.md", f"Expected normalized file URI on checkbox flip, got {acts}"
    _, _, _, ticks = reduce_plan_actions({"title": "P", "tasks": [{"id": "T1", "description": "Step one", "completed": False}]}, acts)
    assert ticks and ticks[0][0] == "vfs://alpha/docs/plans/p.md"

    # 7c. list_available_routines keeps routines with invalid include_prompt, prompt_uri, or malformed :// URI
    bad_inc_p = (
        "---\nid: bad_inc_prompt\ntitle: Bad Inc Prompt\ninclude_prompt: ../secret.md\n"
        "nodes:\n  - id: s1\n    type: llm\n    tier: standard\n    parents: []\n---\n"
    )
    bad_node_p = (
        "---\nid: bad_node_prompt\ntitle: Bad Node Prompt\n"
        "nodes:\n  - id: s1\n    type: llm\n    tier: standard\n    prompt_uri: http://evil.com/a.md\n    parents: []\n---\n"
    )
    bad_fm_uri = (
        "---\nid: bad_fm_empty\ntitle: Bad FM Empty\nincludes:\n  - vfs://\n"
        "nodes:\n  - id: s1\n    type: llm\n    tier: standard\n    parents: []\n---\n\n## s1\nHi.\n"
    )
    agent_ctx.vfs.save("ctx://routines/bad_inc_prompt.md", bad_inc_p)
    agent_ctx.vfs.save("ctx://routines/bad_node_prompt.md", bad_node_p)
    agent_ctx.vfs.save("ctx://routines/bad_fm_empty.md", bad_fm_uri)
    sync_vfs_barrier("default")
    listed = attach_routine_problems(agent_ctx, list_available_routines(agent_ctx))
    by_id = {r["id"]: r for r in listed}
    for rid in ("bad_inc_prompt", "bad_node_prompt", "bad_fm_empty"):
        assert rid in by_id, f"Refused routine {rid!r} must stay listed, got {sorted(by_id)}"
        assert by_id[rid].get("refused") is True
        assert by_id[rid].get("problems"), f"Refused routine {rid!r} must carry problems"
        with pytest.raises(ValueError):
            load_routine_definition(agent_ctx, rid)

    # 7d (Guard). Traversal {{include_prompt: ../secret.md}} returns 200 with not-found marker and never leaks files outside prompts
    outside_secret = agent_workspace["control"] / "data" / "secret.md"
    outside_secret.parent.mkdir(parents=True, exist_ok=True)
    outside_secret.write_text("TOP_SECRET_OUTSIDE_PROMPTS\n", encoding="utf-8")
    r_inc = client.post("/api/default/prompts/resolve", json={
        "filepath": "ctx://prompts/preview.md",
        "content": "Header\n{{include_prompt: ../secret.md}}\n",
    })
    assert r_inc.status_code == 200, f"Expected 200 with macro not-found marker, got {r_inc.status_code}"
    inc_body = r_inc.data.decode("utf-8")
    assert "[!] MACRO TARGET NOT FOUND:" in inc_body, f"Expected macro not-found marker in resolved prompt: {inc_body}"
    assert "TOP_SECRET_OUTSIDE_PROMPTS" not in inc_body, "Must not leak content from outside the prompts volume"


# --- Second Review Round Red Tests (Items 1 & 4) ---

@pytest.mark.parametrize("transport", ["api", "api_kind_retry", "web_chat"])
def test_invalid_task_manage_uri_refused_in_hop_without_crashing(agent_workspace, seed_api_llm_profile, transport):
    """Item 1: An invalid URI in a model's TASK_MANAGE block is marked and refused in-hop on API and Web-Chat (never raising ValueError), and partition_turn_task_directives refuses it cleanly."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_reply = f"Plan update.\n{c_open} TASK_MANAGE\nADD: T1 | kind: edit | targets: https://example.com/a.py | Bad target\n{c_exe}"

    # partition_turn_task_directives must not raise and must stage nothing
    ops_now, staged_ui, cleaned = partition_turn_task_directives(bad_reply)
    assert (ops_now, staged_ui, cleaned) == ([], [], "")

    agent_ctx = agent_bp.get_context("default")
    node = {"id": "generate_patch", "type": "llm", "tier": "thinking", "prompt": "Work.", "carries_step_mode": True}
    routine = {"id": "code", "default_epistemic_mode": "edit", "nodes": [node]}
    env = RoutineEnvelope(session_id=f"ses_bad_tm_uri_{transport}", routine_id="code", epistemic_mode="edit", pinned_repos=["alpha"])

    if transport == "api":
        with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(bad_reply, None)):
            out_final, out_prose = llm_contract_mod.execute_llm_dag_node(
                agent_ctx, node, routine, "code", env, threading.RLock(),
                node_t0=0.0, user_prompt="Update", history_messages=None, handoff_responses={},
                active_profile_id="default", session_id=env.session_id,
                all_sister_repos=["alpha"], primary_repo_name="alpha",
                routine_includes=[], context_nonce="abcd", secret_values=[],
                extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env.set_node,
            )
        assert (env.get_node("generate_patch") or {}).get("status") == "refused"
        assert env.staged_task_actions == []
        assert (out_final, out_prose) == (None, None)
    elif transport == "api_kind_retry":
        bad_kind_first = f"First try.\n{c_open} TASK_MANAGE\nADD: T1 | kind: bogus | Bad kind\n{c_exe}"
        bad_uri_with_patch = (
            f"{bad_reply}\n\n"
            f"{c_open} FILE: vfs://alpha/mod_a.py\n"
            f"{c_open} SEARCH\nA = 1\n=======\nA = 2\n>>>>>>> REPLACE"
        )
        replies = iter([bad_kind_first, bad_uri_with_patch])
        with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=lambda *a, **kw: (next(replies), None)):
            out_final, out_prose = llm_contract_mod.execute_llm_dag_node(
                agent_ctx, node, routine, "code", env, threading.RLock(),
                node_t0=0.0, user_prompt="Update", history_messages=None, handoff_responses={},
                active_profile_id="default", session_id=env.session_id,
                all_sister_repos=["alpha"], primary_repo_name="alpha",
                routine_includes=[], context_nonce="abcd", secret_values=[],
                extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env.set_node,
            )
        assert (env.get_node("generate_patch") or {}).get("status") == "refused"
        assert env.staged_task_actions == []
        assert (out_final, out_prose) == (None, None)
    else:
        llm_contract_mod.execute_llm_dag_node(
            agent_ctx, node, routine, "code", env, threading.RLock(),
            node_t0=0.0, user_prompt="Update", history_messages=None,
            handoff_responses={"generate_patch": bad_reply},
            active_profile_id="default", session_id=env.session_id,
            all_sister_repos=["alpha"], primary_repo_name="alpha",
            routine_includes=[], context_nonce="abcd", secret_values=[],
            extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env.set_node,
        )
        assert (env.get_node("generate_patch") or {}).get("status") == "paused_for_query_hop"
        assert "https://example.com/a.py" in (env.transient_feedback or "")


def test_checkbox_flip_only_normalizes_confirmed_flips_and_marks_invalid_uri():
    """Item 1: An ordinary .md patch with '../docs/notes.md' does not raise in extract_task_manage_directives; a confirmed checkbox flip with '../docs/plans/p.md' marks invalid_uri instead of raising."""
    c_open = "<" * 7
    ordinary_md_patch = (
        f"{c_open} FILE: ../docs/notes.md\n"
        f"{c_open} SEARCH\nHello world\n"
        "=======\nHello updated\n"
        ">>>>>>> REPLACE"
    )
    acts_ord, cleaned_ord = extract_task_manage_directives(ordinary_md_patch)
    assert acts_ord == []
    assert "../docs/notes.md" in cleaned_ord

    bad_flip_patch = (
        f"{c_open} FILE: ../docs/plans/p.md\n"
        f"{c_open} SEARCH\n- [ ] [T1] Step one\n"
        "=======\n- [x] [T1] Step one\n"
        ">>>>>>> REPLACE"
    )
    acts_flip, _ = extract_task_manage_directives(bad_flip_patch)
    assert acts_flip and acts_flip[0].get("invalid_uri"), f"Expected invalid_uri marker on bad checkbox flip, got {acts_flip}"


def test_loop_body_and_top_level_invalid_prompt_uri_refused_at_parse_validate_save_and_listed(agent_workspace):
    """Item 4: Loop-body prompt_uri (and top-level include_prompt/prompt_uri) with '../secret.md' is refused at parse, validate, and save, and stays listed as refused on disk."""
    loop_bad_md = (
        "---\n"
        "id: loop_bad_prompt\n"
        "title: Loop Bad Prompt\n"
        "nodes:\n"
        "  - id: outer\n"
        "    type: loop\n"
        "    parents: []\n"
        "    body:\n"
        "      - id: inner\n"
        "        type: llm\n"
        "        tier: standard\n"
        "        prompt_uri: ../secret.md\n"
        "        parents: []\n"
        "---\n"
    )
    with pytest.raises(ValueError):
        parse_routine_content(loop_bad_md, fallback_id="loop_bad_prompt", is_markdown=True, strict_uris=True)

    parsed_loose = parse_routine_content(loop_bad_md, fallback_id="loop_bad_prompt", is_markdown=True, strict_uris=False)
    assert parsed_loose.get("refused") is True

    for bad_defn in (
        {"id": "bad_inc", "include_prompt": "../secret.md", "nodes": [{"id": "s1", "type": "llm", "tier": "standard", "parents": []}]},
        {"id": "bad_top", "nodes": [{"id": "s1", "type": "llm", "tier": "standard", "prompt_uri": "../secret.md", "parents": []}]},
        parsed_loose,
    ):
        ok, err, _ = validate_routine_definition(bad_defn)
        assert not ok and err, f"validate_routine_definition must refuse {bad_defn['id']}, got {(ok, err)}"

    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    r_save = client.post("/api/default/agent/routines/save", json={"id": "loop_bad_prompt", "raw_content": loop_bad_md})
    assert r_save.status_code == 422, f"Saving loop-body invalid prompt_uri must return 422, got {r_save.status_code}"

    agent_ctx = agent_bp.get_context("default")
    agent_ctx.vfs.save("ctx://routines/loop_bad_prompt.md", loop_bad_md)
    sync_vfs_barrier("default")
    listed = attach_routine_problems(agent_ctx, list_available_routines(agent_ctx))
    by_id = {r["id"]: r for r in listed}
    assert "loop_bad_prompt" in by_id and by_id["loop_bad_prompt"].get("refused") is True
    assert any(p.get("code") == "invalid_prompt_uri" for p in (by_id["loop_bad_prompt"].get("problems") or []))


# --- Third Review Item 2: Multi-hop until: loops refuse invalid hop-1 tasks before storing ---

@pytest.mark.parametrize(
    "transport,bad_case",
    [
        ("api", "invalid_uri"),
        ("api", "invalid_kind"),
        ("web_chat", "invalid_uri"),
        ("web_chat", "invalid_kind"),
    ],
)
def test_multihop_until_loop_refuses_invalid_hop1_tasks_before_storing(agent_workspace, seed_api_llm_profile, transport, bad_case):
    """Third Review Item 2: Both API and web-chat until: hops validate tasks before writing envelope.scouted_tasks and refuse in that hop."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    (agent_workspace["repo"] / "helper.py").write_text("H = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile()

    bad_task = {
        "id": "T1",
        "kind": "bogus" if bad_case == "invalid_kind" else "edit",
        "description": "Bad hop 1 task",
        "targets": ["vfs://alpha/../x.py"] if bad_case == "invalid_uri" else ["vfs://alpha/mod_a.py"],
    }
    hop1_json = json.dumps({
        "status": "need_context",
        "inspect_files": ["vfs://alpha/helper.py"],
        "tasks": [bad_task],
    })
    hop2_json = json.dumps({
        "status": "ready",
        "requested_files": ["vfs://alpha/mod_a.py"],
    })

    agent_ctx = agent_bp.get_context("default")
    node = {
        "id": "scout",
        "type": "llm",
        "tier": "fast",
        "prompt": "Scout.",
        "output_schema": "json",
        "until": "{{ nodes.scout.status }} == 'ready'",
        "max_iterations": 3,
        "carries_step_mode": False,
    }
    routine = {"id": "code", "default_epistemic_mode": "edit", "nodes": [node]}
    env = RoutineEnvelope(
        session_id=f"ses_hop1_bad_{transport}_{bad_case}",
        routine_id="code",
        epistemic_mode="edit",
        pinned_repos=["alpha"],
    )

    calls = []
    if transport == "api":
        replies = iter([hop1_json, hop2_json])

        def _fake_infer(*a, **kw):
            calls.append(1)
            return next(replies), None

        with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
            llm_contract_mod.execute_llm_dag_node(
                agent_ctx, node, routine, "code", env, threading.RLock(),
                node_t0=0.0, user_prompt="Plan", history_messages=None, handoff_responses={},
                active_profile_id="default", session_id=env.session_id,
                all_sister_repos=["alpha"], primary_repo_name="alpha",
                routine_includes=[], context_nonce="abcd", secret_values=[],
                extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env.set_node,
            )
        assert len(calls) == 1, f"API loop must stop on hop 1 instead of running hop 2, ran {len(calls)} hops"
    else:
        llm_contract_mod.execute_llm_dag_node(
            agent_ctx, node, routine, "code", env, threading.RLock(),
            node_t0=0.0, user_prompt="Plan", history_messages=None,
            handoff_responses={"scout": hop1_json},
            active_profile_id="default", session_id=env.session_id,
            all_sister_repos=["alpha"], primary_repo_name="alpha",
            routine_includes=[], context_nonce="abcd", secret_values=[],
            extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env.set_node,
        )

    n_state = env.get_node("scout") or {}
    assert n_state.get("status") == "refused", f"{transport}/{bad_case}: expected refused, got {n_state}"
    assert env.scouted_tasks == [], f"{transport}/{bad_case}: invalid hop-1 tasks must not be stored in scouted_tasks"
    if bad_case == "invalid_kind":
        assert n_state.get("invalid_kinds") and "INVALID TASK KIND" in str(n_state.get("error") or "")
    else:
        assert n_state.get("invalid_uris") and "invalid URI" in str(n_state.get("error") or "")


# --- Third Review Item 4: reduce_plan_actions tolerates malformed stored targets/reads ---

@pytest.mark.parametrize(
    "case,action",
    [
        ("update_targets", {"op": "update", "task_id": "T1", "targets": ["alpha/new_t.py"]}),
        ("update_reads", {"op": "update", "task_id": "T1", "reads": ["alpha/new_r.py"]}),
        ("readd_upsert", {"op": "add", "task_id": "T1", "targets": ["alpha/new_t.py"], "description": "Refined"}),
    ],
)
def test_reduce_plan_actions_tolerates_malformed_stored_uris_while_keeping_incoming_strict(case, action):
    """Third Review Item 4: Updating or re-adding a stored task with malformed pre-change URIs succeeds tolerantly, while malformed incoming URIs still raise ValueError."""
    stored_plan = {
        "title": "Legacy Plan",
        "active_task_id": "T1",
        "tasks": [
            {
                "id": "T1",
                "kind": "edit",
                "description": "Legacy step",
                "completed": False,
                "targets": ["vfs://alpha/../legacy_t.py"],
                "reads": ["vfs://alpha/../legacy_r.py"],
            },
        ],
    }
    updated, _, _, _ = reduce_plan_actions(stored_plan, [action])
    t1 = updated["tasks"][0]
    if case in ("update_targets", "readd_upsert"):
        assert t1["targets"] == ["vfs://alpha/new_t.py"]
        assert t1["reads"] == ["vfs://alpha/../legacy_r.py"]
    else:
        assert t1["targets"] == ["vfs://alpha/../legacy_t.py"]
        assert t1["reads"] == ["vfs://alpha/new_r.py"]

    with pytest.raises(ValueError):
        reduce_plan_actions(stored_plan, [{"op": "update", "task_id": "T1", "targets": ["vfs://alpha/../bad_incoming.py"]}])
    with pytest.raises(ValueError):
        reduce_plan_actions(stored_plan, [{"op": "update", "task_id": "T1", "reads": ["http://evil.com/r.py"]}])


# --- Third Review Item 5: Loop-body mode_prompts round-trip and validation parity ---

def test_loop_body_mode_prompts_round_trip_serialize_and_parse():
    """Third Review Item 5: serialize_routine_to_markdown emits ## <body_id>:<mode> sections instead of YAML frontmatter dicts, and parse -> serialize -> parse round-trips identically."""
    raw_md = (
        "---\n"
        "id: loop_modes\n"
        "title: Loop Modes\n"
        "default_epistemic_mode: edit\n"
        "mode_sections:\n"
        "  - edit\n"
        "  - verify\n"
        "nodes:\n"
        "  - id: outer\n"
        "    type: loop\n"
        "    parents: []\n"
        "    body:\n"
        "      - id: inner\n"
        "        type: llm\n"
        "        tier: thinking\n"
        "        parents: []\n"
        "---\n\n"
        "## inner:edit\n"
        "Edit body instructions.\n\n"
        "## inner:verify\n"
        "Verify body instructions.\n"
    )
    parsed = parse_routine_content(raw_md, fallback_id="loop_modes", is_markdown=True)
    serialized = serialize_routine_to_markdown(parsed)
    fm_text = serialized.split("---\n", 2)[1]
    assert "mode_prompts:" not in fm_text, f"mode_prompts leaked into YAML frontmatter:\n{fm_text}"
    assert "## inner:edit" in serialized and "## inner:verify" in serialized, (
        f"Expected ## inner:edit and ## inner:verify sections in serialized routine:\n{serialized}"
    )

    reparsed = parse_routine_content(serialized, fallback_id="loop_modes", is_markdown=True)
    assert reparsed == parsed


@pytest.mark.parametrize(
    "case,body_node",
    [
        ("reserved_id", {"id": "global", "type": "llm", "tier": "standard", "parents": [], "prompt": "Hi."}),
        ("unknown_mode", {"id": "inner", "type": "llm", "tier": "standard", "parents": [], "mode_prompts": {"bogus": "Do it."}}),
        ("missing_mode", {"id": "inner", "type": "llm", "tier": "thinking", "parents": [], "mode_prompts": {"edit": "Patch."}}),
    ],
)
def test_validate_routine_definition_checks_loop_body_reserved_id_and_mode_prompts(case, body_node):
    """Third Review Item 5: validate_routine_definition rejects reserved IDs and unknown/missing mode_prompts on loop-body nodes just like top-level nodes."""
    defn = {
        "id": f"loop_val_{case}",
        "default_epistemic_mode": "edit",
        "mode_sections": ["edit", "verify"],
        "nodes": [
            {
                "id": "outer",
                "type": "loop",
                "parents": [],
                "body": [body_node],
            },
        ],
    }
    ok, err, _ = validate_routine_definition(defn)
    assert not ok and err, f"{case}: expected validation failure, got {(ok, err)}"


# --- Third Review Item 6: MCP prompts/get invalid name returns -32602 ---

@pytest.mark.parametrize("bad_name", ["../x.md", "/etc/passwd", "http://evil.com/a.md"])
def test_mcp_prompts_get_invalid_name_returns_invalid_params_32602(agent_workspace, bad_name):
    """Third Review Item 6: MCP prompts/get with an invalid prompt name returns JSON-RPC -32602 (Invalid params) with the reason instead of -32603."""
    mcp_ctx = mcp_bp.get_context("default")
    resp = handle_mcp_jsonrpc(
        mcp_ctx,
        {"jsonrpc": "2.0", "id": 1, "method": "prompts/get", "params": {"name": bad_name}},
    )
    assert isinstance(resp, dict) and "error" in resp
    assert resp["error"]["code"] == -32602, f"Expected -32602 for {bad_name!r}, got {resp}"
    assert resp["error"].get("message") and "Internal MCP error" not in resp["error"]["message"]


# --- Fourth Review Item 2: normalize_plan_uris type strictness vs stored tolerance ---

def test_normalize_plan_uris_rejects_wrong_types_and_tolerates_stored():
    """Fourth Review Item 2: strict=True accepts only list/tuple of str (raising TypeError on dict, scalar, or non-str items); strict=False never raises (returns [] for non-list/tuple and skips non-str items)."""
    assert normalize_plan_uris(("alpha/a.py", "alpha/a.py"), strict=True) == ["vfs://alpha/a.py"]

    for bad_strict in (
        {"filepath": "vfs://alpha/a.py"},
        123,
        [123, True],
        ["vfs://alpha/a.py", None],
        ["vfs://alpha/a.py", {"filepath": "vfs://alpha/b.py"}],
    ):
        with pytest.raises(TypeError):
            normalize_plan_uris(bad_strict, strict=True)

    assert normalize_plan_uris({"filepath": "vfs://alpha/a.py"}, strict=False) == []
    assert normalize_plan_uris("vfs://alpha/a.py", strict=False) == []
    assert normalize_plan_uris(123, strict=False) == []
    assert normalize_plan_uris([123, True, None, "alpha/a.py"], strict=False) == ["vfs://alpha/a.py"]


@pytest.mark.parametrize(
    "bad_val",
    [
        {"filepath": "vfs://alpha/a.py"},
        [123, True],
    ],
)
def test_prompt_and_plan_tasks_refuse_wrong_type_uri_collections(agent_workspace, seed_api_llm_profile, bad_val):
    """Fourth Review Item 2: POST agent/prompt returns 400 for dict or non-string items in attached_files/read_only_files, and plan_tasks refuses wrong-type targets in-hop."""
    from tests.unit.workspace_fixtures import seed_chat_session as _seed_ses

    agent_ctx = agent_bp.get_context("default")
    _seed_ses(agent_ctx, "ses_wrong_uri_type")
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()

    r_att = client.post(
        "/api/default/agent/prompt",
        json={"session_id": "ses_wrong_uri_type", "prompt": "Hi", "mode": "ask", "attached_files": bad_val},
    )
    assert r_att.status_code == 400, f"Expected 400 for attached_files={bad_val!r}, got {r_att.status_code}"
    r_ro = client.post(
        "/api/default/agent/prompt",
        json={"session_id": "ses_wrong_uri_type", "prompt": "Hi", "mode": "ask", "read_only_files": bad_val},
    )
    assert r_ro.status_code == 400, f"Expected 400 for read_only_files={bad_val!r}, got {r_ro.status_code}"

    seed_api_llm_profile()
    env = RoutineEnvelope(session_id="ses_wrong_plan_type", routine_id="code", epistemic_mode="edit", pinned_repos=["alpha"])
    node = {"id": "scout", "type": "llm", "tier": "fast", "prompt": "Scout.", "output_schema": "json", "carries_step_mode": False}
    routine = {"id": "code", "default_epistemic_mode": "edit", "nodes": [node]}
    bad_plan_json = json.dumps({
        "status": "ready",
        "tasks": [{"id": "T1", "kind": "edit", "description": "Bad types", "targets": bad_val}],
    })
    with patch("insetu.core.llm.engine_llm._run_single_inference", return_value=(bad_plan_json, None)):
        llm_contract_mod.execute_llm_dag_node(
            agent_ctx, node, routine, "code", env, threading.RLock(),
            node_t0=0.0, user_prompt="Plan", history_messages=None, handoff_responses={},
            active_profile_id="default", session_id=env.session_id,
            all_sister_repos=["alpha"], primary_repo_name="alpha",
            routine_includes=[], context_nonce="abcd", secret_values=[],
            extra_inputs={}, pack_ws_fn=lambda nid: (None, ""), set_node_state_fn=env.set_node,
        )
    n_state = env.get_node("scout") or {}
    assert n_state.get("status") == "refused", f"Expected refused for plan_tasks targets={bad_val!r}, got {n_state}"
    assert n_state.get("invalid_uris") and env.scouted_tasks == []


# --- Fourth Review Item 3: approve_uri_fix rejects control characters in filepath with 400 before read ---

@pytest.mark.parametrize(
    "bad_filepath",
    [
        "ctx://routines/\x00x.md",
        "ctx://routines/a\nb.md",
        "ctx://routines/a\rb.md",
        "ctx://routines/a\x1fb.md",
    ],
)
def test_approve_uri_fix_rejects_control_chars_in_filepath_with_400(agent_workspace, bad_filepath):
    """Fourth Review Item 3: POST agent/routines/approve_uri_fix refuses control characters in filepath with HTTP 400 before any VFS read."""
    app = as_person(Flask(__name__))
    app.register_blueprint(agent_bp.bp)
    client = app.test_client()
    payload = {
        "filepath": bad_filepath,
        "field": "includes",
        "raw_uri": "contexts/foo.txt",
        "proposed_fix": "ctx://contexts/foo.txt",
        "expected_hash": "a" * 64,
    }
    with execution_frame(workspace_id="default", origin="ui"):
        resp = client.post("/api/default/agent/routines/approve_uri_fix", json=payload)
    assert resp.status_code == 400, f"Expected 400 for filepath={bad_filepath!r}, got {resp.status_code}: {resp.get_json()}"

    agent_ctx = agent_bp.get_context("default")
    with patch.object(agent_ctx.vfs, "read", side_effect=AssertionError("Must not read VFS on control-char filepath")):
        body, status = routine_loader_mod.approve_routine_uri_fix_payload(agent_ctx, payload)
    assert status == 400 and body.get("error")


# --- Fourth Review Item 4: dead find_invalid_task_manage_kinds removed ---

def test_find_invalid_task_manage_kinds_deleted():
    """Fourth Review Item 4: Unused plan_ledger.find_invalid_task_manage_kinds is removed."""
    assert not hasattr(plan_ledger_mod, "find_invalid_task_manage_kinds")
