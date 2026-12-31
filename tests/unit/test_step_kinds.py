"""Unit tests for insetu.core.agent.plans.step_kinds and step-kind integration across agent modules."""

import ast
import json
import re
import sys
from pathlib import Path
import threading
from unittest.mock import patch

import pytest
from akasa.vfs import sync_vfs_barrier

from insetu.core.agent import step_state as step_state_mod
from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.handoff_contract import build_web_chat_handoff_branch
from insetu.core.agent.orchestrator import execute_declarative_routine
from insetu.core.agent.plans import step_kinds as step_kinds_mod
from insetu.core.agent.plans.step_kinds import EPISTEMIC_MODES, STEP_KIND_WORDS, resolve_step_kind, resolve_step_mode
from insetu.core.agent.routine_loader import load_routine_definition
from insetu.core.agent.schemas.plan import (
    format_active_plan_meta_projection,
    get_plan_schema_directive,
    normalize_active_plan_dict,
    parse_plan_markdown,
    reduce_plan_actions,
    serialize_plan_markdown,
    tick_task_in_plan_markdown,
)
from insetu.core.agent.schemas.task_manage import extract_task_manage_directives
from insetu.core.agent.step_state import resolve_auto_sub_routine, resolve_step_state
from insetu.core.prompts.engine_prompts import resolve_prompt_text
from insetu.core.topology.engine_topology import force_topology_scan

REPO_ROOT = Path(__file__).resolve().parents[2]

_ALL_STEP_KINDS = [
    ("inquire", "inquire", "open", "explore", False),
    ("lookup", "inquire", "fixed", "explore", False),
    ("reframe", "reframe", "open", "plan", False),
    ("plan", "reframe", "fixed", "plan", False),
    ("experiment", "experiment", "open", "edit", False),
    ("edit", "experiment", "fixed", "edit", False),
    ("interpret", "interpret", "open", "explain", False),
    ("explain", "interpret", "fixed", "explain", False),
    ("challenge", "challenge", "open", "audit", False),
    ("check", "challenge", "fixed", "audit", False),
    ("imagine", "imagine", "open", "explain", True),
    ("propose", "imagine", "fixed", "explain", True),
    ("weigh", "weigh", "open", "explain", True),
    ("grade", "weigh", "fixed", "explain", True),
    ("reflect", "reflect", "open", "explain", True),
    ("sharpen", "reflect", "fixed", "explain", True),
    ("ping", "ping", "open", "explain", True),
    ("acknowledge", "ping", "fixed", "explain", True),
]
_STEP_WORDS = [row[0] for row in _ALL_STEP_KINDS]
_MODE_ONLY_WORDS = ["explore", "audit", "verify"]
_STEP_KINDS_INCLUDE = "{{include_prompt: ctx://prompts/.templates/agent/step_kinds.md}}"
# The meaning each of the 18 words has to keep in every prompt.
_REQUIRED_MEANING_SNIPPETS = {
    "inquire": "look into an open question",
    "lookup": "answer one fixed question",
    "reframe": "rework the request itself",
    "plan": "work out the steps for a request that's been settled",
    "experiment": "try a change whose outcome isn't known",
    "edit": "make a known change",
    "interpret": "read what something could mean",
    "explain": "say what something means",
    "challenge": "question the premises",
    "check": "test something against a fixed standard",
    "imagine": "picture possible goals",
    "propose": "offer candidates for a fixed goal",
    "weigh": "settle which criteria matter",
    "grade": "rate options on fixed criteria",
    "reflect": "mirror the person's thinking back",
    "sharpen": "make what's been said or brought in clearer or workable, keeping its meaning",
    "ping": "check whether the other side is there",
    "acknowledge": "confirm the connection",
}


def _assert_teaches_the_step_words(text: str, where: str) -> None:
    """`text` names and explains the exact 18 step words, marks only experiment/edit as able to change files, and offers none of the 3 dropped words as a step word."""
    missing = [word for word in _STEP_WORDS if not re.search(rf"\b{word}\b", text)]
    assert not missing, f"{where} doesn't name {missing}"
    lists = [line for line in text.splitlines() if re.search(r"\blookup\b", line) and re.search(r"\backnowledge\b", line)]
    for line in lists:
        body = line.split(":", 1)[1] if ":" in line else line
        tokens = {tok.strip(" `\"'.,[](){}") for tok in re.split(r"[,|]", body)}
        offered = [word for word in _MODE_ONLY_WORDS if word in tokens or re.search(rf"[`\x22]{word}[`\x22]", line)]
        assert not offered, f"{where} still offers {offered} among the step words: {line}"
    assert not re.search(r"^\s*[-*]\s+[`\x22]?(explore|audit|verify)[`\x22]?\s*:", text, flags=re.MULTILINE), (
        f"{where} defines a dropped word as a step word"
    )
    assert not re.search(r"(?:kind: ?|\"kind\"\s*:\s*\")(explore|audit|verify)\b", text), (
        f"{where} shows a dropped word as a step's kind"
    )
    lead_lines = [ln for ln in text.splitlines() if "valid step kinds" in ln.lower()]
    assert lead_lines and any(
        "only `experiment` and `edit` may change files" in ln.lower() and "read-only" in ln.lower()
        for ln in lead_lines
    ), f"{where} lead-in must state only experiment and edit may change files and all others are read-only"
    defined_bullets = re.findall(r"^\s*-\s+`([a-z]+)`\s*:(.*)$", text, flags=re.MULTILINE)
    defined_words = [w for w, _ in defined_bullets]
    assert defined_words == list(STEP_KIND_WORDS), (
        f"{where} bullet definitions {defined_words} do not match STEP_KIND_WORDS {list(STEP_KIND_WORDS)}"
    )
    for word, desc in defined_bullets:
        if word in ("experiment", "edit"):
            assert "may change files" in desc.lower(), f"{where} must mark {word!r} as '(may change files)'"
        else:
            assert "may change files" not in desc.lower(), f"{where} wrongly marks read-only {word!r} as changing files"
        assert _REQUIRED_MEANING_SNIPPETS[word] in desc.lower(), (
            f"{where} missing approved meaning for {word!r}: {desc!r}"
        )


@pytest.mark.parametrize("word,expected_kind,expected_side,expected_mode,expected_talk", _ALL_STEP_KINDS)
def test_all_step_kinds_resolve_to_kind_side_and_mode(
    word, expected_kind, expected_side, expected_mode, expected_talk
):
    """Each of the 18 step words resolves to its kind, side, and mode, and is kept as written by normalize_active_plan_dict and TASK_MANAGE."""
    info = resolve_step_kind(word)
    assert info is not None, f"Expected step kind {word!r} to resolve"
    assert (info.kind, info.side, info.mode, info.is_talk) == (
        expected_kind, expected_side, expected_mode, expected_talk
    )
    assert resolve_step_kind(f"  {word.upper()}  ") == info

    plan = normalize_active_plan_dict([{"id": "T1", "kind": word, "description": f"Run {word} step"}])
    assert plan is not None
    assert plan["tasks"][0]["kind"] == word
    assert plan["tasks"][0]["mode"] == expected_mode

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    tm_text = (
        f"{c_open} TASK_MANAGE\n"
        f"ADD: T2 | kind: {word} | Add {word}\n"
        f"UPDATE: T1 | kind: {word} | Update {word}\n"
        f"{c_exe}"
    )
    acts, _ = extract_task_manage_directives(tm_text)
    assert len(acts) == 2
    assert acts[0].get("kind") == word
    assert acts[1].get("kind") == word


@pytest.mark.parametrize("bad_word", ["bogus", "", "test", "improve", *_MODE_ONLY_WORDS])
def test_a_word_that_is_no_step_word_is_refused_everywhere(bad_word):
    """An unknown word, and a word that only names a mode, is refused by the table, a plan's steps, and a plan in Markdown (naming the step id)."""
    assert resolve_step_kind(bad_word) is None
    with pytest.raises(ValueError, match="acknowledge") as exc_info:
        normalize_active_plan_dict([{"id": "T1", "kind": bad_word, "description": "Run it"}])
    assert "T1" in str(exc_info.value)
    if bad_word:
        ok, doc, err = parse_plan_markdown(f"- [ ] [T1] Run it <!-- kind: {bad_word}, targets: vfs://alpha/a.py -->\n")
        assert not ok and doc is None
        assert "T1" in err and "acknowledge" in err


@pytest.mark.parametrize("dropped_word", ["explore", "audit", "verify", ""])
def test_a_session_that_still_holds_a_dropped_word_opens_and_goes_on(dropped_word):
    """Guard: a plan saved before the words went is not converted, settles safely to explain (/ask) instead of edit, and reading or changing its other steps raises nothing."""
    plan = {
        "title": "Saved before",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": dropped_word, "description": "Old step", "targets": [], "reads": [], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Next", "targets": ["vfs://alpha/a.py"], "reads": [], "completed": False},
        ],
    }
    banner = format_active_plan_meta_projection(plan)
    assert "Old step" in banner
    if dropped_word == "":
        assert "kind: edit" not in banner
    single_plan = {"title": "Single old", "active_task_id": "T1", "tasks": [dict(plan["tasks"][0])]}
    assert "Old step" in format_active_plan_meta_projection(single_plan)

    settled_mode, settled_scope = resolve_step_state(mode="auto", routine_id="workspace_turn", active_plan=plan)
    assert settled_mode == "explain" and settled_scope == "step"
    env = RoutineEnvelope(session_id="ses_old", mode="auto", active_plan=plan, epistemic_mode=settled_mode)
    assert resolve_auto_sub_routine({"routine_map": {"EDIT_CODE": "code", "CHAT_ONLY": "ask"}}, env, "EDIT_CODE") == "ask"

    after, done, upcoming, _ = reduce_plan_actions(plan, [{"op": "complete", "task_id": "T1"}])
    assert done["id"] == "T1" and upcoming["id"] == "T2"


def test_a_step_without_a_word_opens_as_an_edit_and_no_caller_sets_another_default():
    """A step that names no kind opens in edit mode, and resolve_step_mode takes nothing but the word."""
    assert resolve_step_mode(None) == "edit"
    with pytest.raises(TypeError):
        resolve_step_mode("audit", "edit")  # type: ignore[call-arg]


def test_the_mode_verify_is_still_there_and_no_step_word_opens_in_it():
    """A routine or a command may still ask for the mode verify, and none of the 18 words leads to it."""
    assert "verify" in EPISTEMIC_MODES
    assert "verify" not in {resolve_step_kind(word).mode for word in _STEP_WORDS}


def test_step_kinds_leaf_module_purity():
    """plans/__init__.py is empty, step_kinds.py imports nothing from insetu outside B1, and schemas/plan.py stops importing step_state."""
    init_path = REPO_ROOT / "insetu" / "core" / "agent" / "plans" / "__init__.py"
    assert init_path.read_text(encoding="utf-8").strip() == "", "plans/__init__.py must stay empty"

    sk_path = REPO_ROOT / "insetu" / "core" / "agent" / "plans" / "step_kinds.py"
    sk_tree = ast.parse(sk_path.read_text(encoding="utf-8"), filename=str(sk_path))
    allowed_prefixes = ("insetu.core.sdk", "insetu.core.utils_core", "insetu.core.agent.plans")
    stdlib_names = sys.stdlib_module_names
    for node in ast.walk(sk_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                assert top in stdlib_names or alias.name.startswith(allowed_prefixes), (
                    f"Disallowed import in step_kinds.py: {alias.name}"
                )
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"Relative import disallowed in step_kinds.py: level={node.level}"
            mod = node.module or ""
            top = mod.split(".", 1)[0]
            assert top in stdlib_names or mod.startswith(allowed_prefixes), (
                f"Disallowed import in step_kinds.py: {mod}"
            )

    plan_path = REPO_ROOT / "insetu" / "core" / "agent" / "schemas" / "plan.py"
    plan_tree = ast.parse(plan_path.read_text(encoding="utf-8"), filename=str(plan_path))
    for node in ast.walk(plan_tree):
        if isinstance(node, ast.ImportFrom):
            assert "step_state" not in (node.module or ""), f"schemas/plan.py must not import step_state: {node.module}"
            for alias in node.names:
                assert alias.name != "step_state", f"schemas/plan.py must not import step_state: {alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert "step_state" not in alias.name, f"schemas/plan.py must not import step_state: {alias.name}"

    assert step_state_mod.EPISTEMIC_MODES is step_kinds_mod.EPISTEMIC_MODES
    assert len(EPISTEMIC_MODES) == 6


def test_step_dict_carries_resolved_mode_without_writing_mode_to_markdown():
    """A step dict carries its resolved mode after parsing, ADD, and UPDATE, and mode is never written into the plan's Markdown."""
    md = (
        "---\n"
        "title: Mode Carrier Plan\n"
        "---\n"
        "- [ ] [T1] Check callers <!-- kind: inquire, targets: vfs://alpha/a.py -->\n"
    )
    ok, doc, err = parse_plan_markdown(md)
    assert ok and doc is not None, err
    assert doc.tasks[0].kind == "inquire"
    t1_dict = doc.tasks[0].to_dict()
    assert t1_dict.get("mode") == "explore"

    plan = normalize_active_plan_dict([t1_dict])
    assert plan is not None
    assert plan["tasks"][0]["kind"] == "inquire"
    assert plan["tasks"][0]["mode"] == "explore"

    plan, _, _, _ = reduce_plan_actions(
        plan,
        [{"op": "add", "task_id": "T2", "kind": "reframe", "description": "Reframe scope", "targets": []}],
    )
    t2 = next(t for t in plan["tasks"] if t["id"] == "T2")
    assert t2["kind"] == "reframe" and t2["mode"] == "plan"

    plan, _, _, _ = reduce_plan_actions(
        plan,
        [{"op": "update", "task_id": "T2", "kind": "challenge"}],
    )
    t2 = next(t for t in plan["tasks"] if t["id"] == "T2")
    assert t2["kind"] == "challenge" and t2["mode"] == "audit"

    rendered = serialize_plan_markdown(doc)
    assert "mode:" not in rendered
    assert "mode:" not in tick_task_in_plan_markdown(md, "T1")


@pytest.mark.parametrize(
    "word,expected_mode,expected_routine,expect_talk_label",
    [
        ("inquire", "explore", "ask", False),
        ("reframe", "plan", "ask", False),
        ("experiment", "edit", "code", False),
        ("challenge", "audit", "ask", False),
        ("interpret", "explain", "ask", False),
        ("imagine", "explain", "ask", True),
        ("propose", "explain", "ask", True),
        ("weigh", "explain", "ask", True),
        ("reflect", "explain", "ask", True),
        ("ping", "explain", "ask", True),
    ],
)
def test_step_state_routines_and_banner_use_kind_table_under_auto(
    word, expected_mode, expected_routine, expect_talk_label
):
    """/auto resolves a step's kind through the table to its mode, routes to the right sub-routine, and formats the plan banner by mode (labelling talk kinds only)."""
    plan = {
        "title": "Kind Plan",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": word, "description": f"Step {word}", "targets": ["vfs://alpha/a.py"], "reads": [], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Later", "targets": ["vfs://alpha/b.py"], "reads": [], "completed": False},
        ],
    }
    settled_mode, _ = resolve_step_state(
        mode="auto",
        routine_id="workspace_turn",
        active_plan=plan,
    )
    assert settled_mode == expected_mode

    env = RoutineEnvelope(session_id="ses_k", mode="auto", active_plan=plan, epistemic_mode=settled_mode)
    chosen = resolve_auto_sub_routine(
        {"routine_map": {"EDIT_CODE": "code", "CHAT_ONLY": "ask"}},
        env,
        "EDIT_CODE",
    )
    assert chosen == expected_routine

    banner = format_active_plan_meta_projection(plan)
    assert f"kind: {word}" in banner
    if expect_talk_label:
        assert f"Step Kind: {word}" in banner and "respond in explain mode" in banner
    else:
        assert "Step Kind:" not in banner


def test_plan_banner_goes_by_the_mode_and_not_by_the_word():
    """A single experiment step needs no banner, as an edit step doesn't; an inquire step gets the exploratory note, as explore mode does."""
    single_experiment = {
        "title": "Single",
        "active_task_id": "T1",
        "tasks": [{"id": "T1", "kind": "experiment", "description": "Try fix", "targets": ["vfs://alpha/a.py"], "reads": [], "completed": False}],
    }
    assert format_active_plan_meta_projection(single_experiment) == ""

    inquire_plan = {
        "title": "Explore",
        "active_task_id": "T1",
        "tasks": [
            {"id": "T1", "kind": "inquire", "description": "Inspect code", "targets": [], "reads": ["vfs://alpha/a.py"], "completed": False},
            {"id": "T2", "kind": "edit", "description": "Edit code", "targets": ["vfs://alpha/a.py"], "reads": [], "completed": False},
        ],
    }
    assert "Exploratory Output Note" in format_active_plan_meta_projection(inquire_plan)


@pytest.mark.parametrize(
    "bad_kinds",
    [("test",), ("",), ("editt",), ("explore",), ("audit",), ("verify",), ("explore", "audit")],
    ids=lambda ks: "+".join(k or "empty" for k in ks),
)
def test_invalid_kind_refused_with_same_hop_note_api(agent_workspace, seed_api_llm_profile, bad_kinds):
    """An invalid TASK_MANAGE kind (or multiple in one reply) is refused with a same-hop note naming every bad step and listing all accepted kinds over API."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default")

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_lines = "\n".join(f"ADD: T{idx + 2} | kind: {bk} | Run step {idx + 2}" for idx, bk in enumerate(bad_kinds))
    bad_reply = f"Planning next step.\n{c_open} TASK_MANAGE\n{bad_lines}\n{c_exe}"
    good_reply = f"Corrected kind.\n{c_open} TASK_MANAGE\nADD: T2 | kind: check | Run tests\n{c_exe}"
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

    assert len(seen_prompts) == 2
    assert "=== INVALID TASK KIND FEEDBACK ===" in seen_prompts[1]
    refusal_block = seen_prompts[1].split("=== INVALID TASK KIND FEEDBACK ===", 1)[1]
    for idx, bk in enumerate(bad_kinds):
        assert f"T{idx + 2}" in refusal_block and repr(bk) in refusal_block
    _assert_teaches_the_step_words(refusal_block, "the refusal note")
    staged = res["envelope"].staged_task_actions
    assert any(a.get("task_id") == "T2" and a.get("kind") == "check" for a in staged)
    assert [a.get("kind") for a in staged if a.get("task_id") == "T2"] == ["check"]


@pytest.mark.parametrize("bad_kind", ["test", "", "editt", *_MODE_ONLY_WORDS])
def test_invalid_kind_refused_in_web_chat_re_pauses_and_stages_nothing(agent_workspace, bad_kind):
    """Over web chat, a reply with an invalid kind re-pauses the same node with a refusal note listing accepted kinds and stages nothing."""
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

    c_open, c_sep, c_rep, c_exe = "<" * 7, "=" * 7, ">" * 7 + " REPLACE", ">" * 7 + " EXECUTE"
    bad_wc_reply = (
        f"Here is the plan update and patch.\n"
        f"{c_open} TASK_MANAGE\nADD: T2 | kind: {bad_kind} | Run tests\n{c_exe}\n\n"
        f"{c_open} FILE: vfs://alpha/mod_a.py\n{c_open} SEARCH\nA = 1\n{c_sep}\nA = 2\n{c_rep}"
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
    assert "INVALID TASK KIND FEEDBACK" in prompt_out and "acknowledge" in prompt_out
    _assert_teaches_the_step_words(
        prompt_out.split("=== INVALID TASK KIND FEEDBACK ===", 1)[1],
        "web-chat retry prompt",
    )
    assert not repaused.get("unapplied_patches")
    assert not repaused["envelope"].staged_task_actions


@pytest.mark.parametrize(
    "bad_kinds",
    [("bogus_kind",), ("explore",), ("audit",), ("verify",), ("explore", "audit")],
    ids=lambda ks: "+".join(ks),
)
def test_plan_tasks_invalid_kind_refused_without_staging(agent_workspace, seed_api_llm_profile, bad_kinds):
    """plan_tasks JSON declaring invalid or dropped step words never crashes fetch_context, stages nothing, and refuses on one short line naming every bad step."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default")

    def _fake_infer(provider, api_key, model, messages, system_prompt, base_url="", **kwargs):
        prompt = messages[-1]["content"]
        if "Fast File Scout" in prompt:
            return json.dumps({"inspect_files": [], "requested_files": ["vfs://alpha/mod_a.py"], "reason": "ok"}), None
        if "Fast Plan Synthesizer" in prompt:
            tasks = [
                {"id": f"T{idx + 1}", "kind": bk, "description": f"Step {idx + 1}", "targets": ["vfs://alpha/mod_a.py"]}
                for idx, bk in enumerate(bad_kinds)
            ]
            return json.dumps({"tasks": tasks, "inspect_files": [], "missing_context_notes": "", "status": "ready", "reason": "ok"}), None
        return "Should not patch after refused plan.", None

    agent_ctx = agent_bp.get_context("default")
    with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=_fake_infer):
        res = execute_declarative_routine(agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a.py")

    assert res["unapplied_patches"] == ""
    assert res["envelope"].staged_task_actions == []
    resp_lines = [ln for ln in res["response"].strip().splitlines() if ln.strip()]
    assert len(resp_lines) == 1, f"Person-facing refusal must be one short line without the 18-word guide, got:\n{res['response']}"
    for idx, bk in enumerate(bad_kinds):
        assert f"T{idx + 1}" in resp_lines[0] and bk in resp_lines[0]
    assert "staged" in resp_lines[0].lower() and "acknowledge" not in res["response"] and "look into an open question" not in res["response"]


@pytest.mark.parametrize(
    "surface",
    ["plan_tasks_include", "api_refusal", "web_chat_refusal", "handoff_plan", "handoff_insetu_plan"],
)
def test_user_override_of_step_kinds_reaches_prompts_refusal_and_schema_directive(agent_workspace, seed_api_llm_profile, surface):
    """A user override at ctx://prompts/.templates/user/step_kinds.md is read by routine includes, API/web-chat refusal notes, and plan/insetu_plan schema directives."""
    (agent_workspace["repo"] / "mod_a.py").write_text("A = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default")
    agent_ctx = agent_bp.get_context("default")

    sentinel = "USER_OVERRIDE_PLAN_SENTINEL"
    builtin_md = (REPO_ROOT / "insetu" / "core" / "agent" / "prompts" / "step_kinds.md").read_text(encoding="utf-8")
    agent_ctx.vfs.save("ctx://prompts/.templates/user/step_kinds.md", builtin_md.replace(_REQUIRED_MEANING_SNIPPETS["plan"], sentinel))
    sync_vfs_barrier("default")

    c_open, c_exe = "<" * 7, ">" * 7 + " EXECUTE"
    bad_reply = f"Planning.\n{c_open} TASK_MANAGE\nADD: T2 | kind: audit | Check\n{c_exe}"
    if surface == "plan_tasks_include":
        nodes = load_routine_definition(agent_ctx, "code")["nodes"]
        pt_node = next(n for n in next(n for n in nodes if n["id"] == "scout_and_plan_loop")["body"] if n["id"] == "plan_tasks")
        out = resolve_prompt_text(agent_ctx, target_uri="ctx://routines/code.md", raw_content=pt_node["prompt"], interpolate_vars=False) or ""
    elif surface == "api_refusal":
        good_reply = f"Fixed.\n{c_open} TASK_MANAGE\nADD: T2 | kind: check | Check\n{c_exe}"
        seen_prompts = []
        with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=lambda *a, **k: (seen_prompts.append(a[3][-1]["content"]) or (bad_reply if len(seen_prompts) == 1 else good_reply), None)):
            execute_declarative_routine(agent_ctx, routine_id="code", mode="code", user_prompt="Add a check step", attached_files=["vfs://alpha/mod_a.py"])
        assert len(seen_prompts) == 2
        out = seen_prompts[1]
    elif surface == "web_chat_refusal":
        paused = execute_declarative_routine(agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a.py", attached_files=["vfs://alpha/mod_a.py"], inputs={"transport": "manual"})
        repaused = execute_declarative_routine(
            agent_ctx, routine_id="code", mode="code", user_prompt="Update mod_a.py",
            envelope=RoutineEnvelope.from_checkpoint(paused["checkpoint"]),
            inputs={"transport": "manual", "handoff_responses": {"generate_patch": bad_reply}},
        )
        assert repaused["status"] == "paused_for_user"
        out = repaused["pending_handoff"]["compiled_prompt"].split("=== INVALID TASK KIND FEEDBACK ===", 1)[1]
    else:
        schema_name = "insetu_plan" if surface == "handoff_insetu_plan" else "plan"
        plan_node = {"id": "draft_plan", "type": "llm", "tier": "thinking", "output_schema": schema_name, "prompt": "Draft a plan."}
        plan_routine = {"id": "custom_plan", "default_epistemic_mode": "plan", "nodes": [plan_node]}
        env = RoutineEnvelope(session_id="ses_override", routine_id="custom_plan", epistemic_mode="plan", user_prompt="Draft")
        out = build_web_chat_handoff_branch(
            agent_ctx, plan_node, plan_routine, "custom_plan", 0, env, threading.RLock(),
            user_prompt="Draft", routine_includes=[], context_nonce="abcd1234", secret_values=[],
            extra_inputs={}, is_manual_transport=True, session_id="ses_override",
            session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
        )["compiled_prompt"]
    assert sentinel in out, f"{surface} did not pick up ctx://prompts/.templates/user/step_kinds.md override"


@pytest.mark.parametrize("where", ["plan_tasks", "generate_patch", "ask_plan", "schema_directive", "authoring_guide"])
def test_every_prompt_that_describes_steps_teaches_the_18_words(agent_workspace, where):
    """Each prompt that tells a model or an author how to write a step includes the single step-kinds home, names and explains the exact 18 words, and leaves no old word list beside the include."""
    agent_ctx = agent_bp.get_context("default")
    agent_dir = REPO_ROOT / "insetu" / "core" / "agent"
    canonical_file_text = (agent_dir / "prompts" / "step_kinds.md").read_text(encoding="utf-8").strip()
    if where == "schema_directive":
        text = get_plan_schema_directive()
        assert canonical_file_text in text, "get_plan_schema_directive must embed prompts/step_kinds.md verbatim"
    else:
        if where == "authoring_guide":
            raw_text = (agent_dir / "prompts" / "routine_authoring_guide.md").read_text(encoding="utf-8")
            target_uri = "ctx://prompts/.templates/agent/routine_authoring_guide.md"
            assert "insetu.core.agent.plans.step_kinds" not in raw_text, "authoring_guide must not name internal insetu module paths"
            fm_start = raw_text.index("```markdown\n")
            fm_end = raw_text.index("\n```", fm_start + len("```markdown\n"))
            assert fm_end < raw_text.index("### 1b."), "routine_authoring_guide.md example fence must close before ### 1b."
        elif where == "ask_plan":
            ask = (agent_dir / "routines" / "ask.md").read_text(encoding="utf-8")
            raw_text = ask.split("## initial_answer:plan\n", 1)[1].split("\n## initial_answer:", 1)[0]
            target_uri = "ctx://routines/ask.md"
        else:
            nodes = load_routine_definition(agent_ctx, "code")["nodes"]
            loop_node = next(n for n in nodes if n["id"] == "scout_and_plan_loop")
            node = next(n for n in [*nodes, *loop_node["body"]] if n["id"] == where)
            raw_text = "\n".join([node.get("prompt") or "", *(node.get("mode_prompts") or {}).values()])
            target_uri = "ctx://routines/code.md"
        assert _STEP_KINDS_INCLUDE in raw_text, f"{where} must include {_STEP_KINDS_INCLUDE}"
        assert not re.search(r"(?:step|task|valid)\s+kinds?[^\n]*\b(?:explore|audit|verify)\b", raw_text, flags=re.IGNORECASE)
        assert not re.search(r"\binquire\b.*\backnowledge\b", raw_text)
        text = resolve_prompt_text(agent_ctx, target_uri=target_uri, raw_content=raw_text, interpolate_vars=False) or ""
    _assert_teaches_the_step_words(text, where)


def test_the_task_manage_example_uses_step_words():
    """Every kind in the patch protocol's TASK_MANAGE section is a step word, and non-edit examples use reads: rather than targets:."""
    protocol = (REPO_ROOT / "insetu" / "core" / "bridge" / "prompts" / "yomama_patch_protocol.md").read_text(encoding="utf-8")
    matches = re.findall(r"^(?:ADD|UPDATE):.*\| kind: (\w+) \|(.*)$", protocol, flags=re.MULTILINE)
    assert matches
    for kind, rest in matches:
        info = resolve_step_kind(kind)
        assert info is not None, f"Invalid example kind: {kind!r}"
        if info.mode != "edit":
            assert "targets:" not in rest, f"Non-edit example step ({kind}) must not declare targets:: {rest}"
            assert "reads:" in rest, f"Non-edit example step ({kind}) should declare reads:: {rest}"
