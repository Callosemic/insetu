"""Pytest-style Node behavioral tests (one process per case) for Sprint A2.8 Part 1."""

import json
import shutil
from pathlib import Path

import pytest
from insetu.core.agent.step_state import resolve_step_state
from insetu.core.utils_core import execute_binary

LOADER_PATH = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()

_FLATTEN_LIT_JS = """
const flattenLit = (val) => {
    if (val === null || val === undefined || val === false) return '';
    if (typeof val === 'string' || typeof val === 'number') return String(val);
    if (Array.isArray(val)) return val.map(flattenLit).join('');
    if (typeof val === 'object' && Array.isArray(val.strings) && Array.isArray(val.values)) {
        let out = '';
        for (let i = 0; i < val.strings.length; i++) {
            out += val.strings[i];
            if (i < val.values.length) out += flattenLit(val.values[i]);
        }
        return out;
    }
    return '';
};
"""


def _run_node_stdout(script: str) -> str:
    if not shutil.which("node"):
        pytest.skip("Node.js binary is not installed in PATH")
    res = execute_binary(
        ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15.0,
    )
    assert res.returncode == 0, f"Node case failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    return res.stdout


def _run_node_case(script: str, sentinel: str) -> None:
    assert sentinel in _run_node_stdout(script)


@pytest.mark.parametrize(
    "kind,server_mode,expected_draft_mode,expected_agent_mode,expected_routine",
    [
        ("plan", "plan", "plan", "ask", "ask"),
        ("explain", "explain", "explain", "ask", "ask"),
        ("edit", "edit", "edit", "code", "code"),
        ("inquire", "explore", "explore", "ask", "ask"),
        ("lookup", "explore", "explore", "ask", "ask"),
        ("reframe", "plan", "plan", "ask", "ask"),
        ("experiment", "edit", "edit", "code", "code"),
        ("interpret", "explain", "explain", "ask", "ask"),
        ("challenge", "audit", "audit", "ask", "ask"),
        ("check", "audit", "audit", "ask", "ask"),
        ("imagine", "explain", "explain", "ask", "ask"),
        ("propose", "explain", "explain", "ask", "ask"),
        ("weigh", "explain", "explain", "ask", "ask"),
        ("grade", "explain", "explain", "ask", "ask"),
        ("reflect", "explain", "explain", "ask", "ask"),
        ("sharpen", "explain", "explain", "ask", "ask"),
        ("ping", "explain", "explain", "ask", "ask"),
        ("acknowledge", "explain", "explain", "ask", "ask"),
        ("inquire", None, "edit", "code", "code"),
    ],
)
def test_queue_next_plan_step_mode_for_each_kind(
    kind, server_mode, expected_draft_mode, expected_agent_mode, expected_routine
):
    """queueNextPlanStep, InSetuAgentPlanStepper, and agent.js follow the server-provided mode (defaulting to edit when omitted)."""
    task_obj = {
        "id": "T2",
        "kind": kind,
        "description": "Run step T2",
        "targets": ["vfs://alpha/mod.py"],
        "completed": False,
    }
    if server_mode is not None:
        task_obj["mode"] = server_mode
    expect_non_edit = expected_draft_mode != "edit"
    script = f"""
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const plan = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const {{ InSetuCoreAgent }} = await import('/static/extensions/agent/agent.js');
const {{ AgentStore }} = await import('/static/extensions/agent/agent_store.js');
{_FLATTEN_LIT_JS}
const sent = [];
const comp = {{
    setStatus() {{}},
    dispatchEvent(e) {{ sent.push(e.type); return true; }}
}};
const task = {json.dumps(task_obj)};
AgentStore.setState({{ agentMode: 'auto', agentRoutineId: 'workspace_turn', promptInput: '', pinnedFiles: [] }});
plan.queueNextPlanStep(comp, task, {{ draft: true }});

const st = AgentStore.getState();
assert.equal(st.agentMode, {json.dumps(expected_agent_mode)}, 'wrong agentMode for ' + JSON.stringify(task));
assert.equal(st.agentRoutineId, {json.dumps(expected_routine)}, 'wrong agentRoutineId for ' + JSON.stringify(task));
assert.equal(st.draftEpistemicMode, {json.dumps(expected_draft_mode)}, 'wrong draftEpistemicMode for ' + JSON.stringify(task));
assert.equal(st.promptInput, 'Execute [T2]: Run step T2');
assert.ok(!sent.includes('insetu-start-next-plan-step'), 'must draft, never auto-send');

const stepper = new plan.InSetuAgentPlanStepper();
stepper.sessionId = 'ses_mode_js';
stepper.activePlan = {{ title: 'Plan', active_task_id: 'T2', tasks: [task] }};
const stepperOut = flattenLit(stepper.render());
assert.equal(stepperOut.includes('Mark [T2] Complete'), {json.dumps(expect_non_edit)}, 'stepper canCompleteNow mismatch for ' + JSON.stringify(task));

const agentEl = new InSetuCoreAgent();
agentEl.activeSessionId = 'ses_mode_js';
agentEl.activePlan = {{ title: 'Plan', active_task_id: 'T2', tasks: [task] }};
const agentOut = flattenLit(agentEl.render());
assert.equal(agentOut.includes('<insetu-agent-plan-stepper'), {json.dumps(expect_non_edit)}, 'agent.js standalone stepper mismatch for ' + JSON.stringify(task));
console.log('DRAFT_KIND_OK');
"""
    _run_node_case(script, "DRAFT_KIND_OK")


def test_staged_read_to_target_promotion_button_names_file_and_move():
    """A staged read-to-target promotion renders the promoted filename and move on its button instead of 'update: T2'."""
    script = (
        "import assert from 'node:assert/strict';\n"
        + _FLATTEN_LIT_JS
        + """
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { InSetuAgentPlanStepper } = await import('/static/extensions/agent/agent_handoff_and_plan.js');

const el = new InSetuAgentPlanStepper();
el.sessionId = 'ses_promote';
el.activePlan = {
    title: 'Plan',
    active_task_id: 'T2',
    tasks: [
        { id: 'T2', kind: 'edit', description: 'Edit mod_a', targets: ['vfs://alpha/mod_a.py'], reads: ['vfs://alpha/helper.py'], completed: false }
    ]
};
el.stagedTaskActions = [
    {
        op: 'update',
        task_id: 'T2',
        promote_reads: ['vfs://alpha/helper.py'],
        targets: ['vfs://alpha/mod_a.py', 'vfs://alpha/helper.py']
    }
];

const rendered = flattenLit(el.render());
assert.ok(rendered.includes('helper.py'), 'promotion button must name the file: ' + rendered);
assert.ok(/targets/i.test(rendered), 'promotion button must name the move to targets: ' + rendered);
assert.ok(!rendered.includes('update: T2'), 'promotion button must not render generic "update: T2": ' + rendered);
console.log('PROMOTE_BTN_OK');
"""
    )
    _run_node_case(script, "PROMOTE_BTN_OK")


def test_applying_one_staged_action_keeps_remaining_staged_actions():
    """I-49: Applying one staged task action drives the real agent.js listener and keeps remaining staged actions."""
    script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { InSetuCoreAgent } = await import('/static/extensions/agent/agent.js');
const { InSetuAgentPlanStepper } = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const { AgentStore } = await import('/static/extensions/agent/agent_store.js');

const findEventHandler = (val, attrMarker) => {
    if (!val || typeof val !== 'object') return null;
    if (Array.isArray(val)) {
        for (const item of val) {
            const hit = findEventHandler(item, attrMarker);
            if (hit) return hit;
        }
        return null;
    }
    if (Array.isArray(val.strings) && Array.isArray(val.values)) {
        for (let i = 0; i < val.strings.length; i++) {
            if (val.strings[i].includes(attrMarker) && typeof val.values[i] === 'function') {
                return val.values[i];
            }
            if (i < val.values.length) {
                const nested = findEventHandler(val.values[i], attrMarker);
                if (nested) return nested;
            }
        }
    }
    return null;
};

const act1 = { op: 'update', task_id: 'T1', promote_reads: ['vfs://alpha/a.py'], targets: ['vfs://alpha/a.py'] };
const act2 = { op: 'complete', task_id: 'T2' };
AgentStore.setState({ stagedTaskActions: [act1, act2] });

const agentEl = new InSetuCoreAgent();
agentEl.activeSessionId = 'ses_i49';
agentEl.activePlan = {
    title: 'Plan',
    active_task_id: 'T1',
    tasks: [{ id: 'T1', kind: 'edit', description: 'Step 1', targets: ['vfs://alpha/a.py'], completed: false }]
};
agentEl.stagedTaskActions = [act1, act2];

const clearHandler = findEventHandler(agentEl.render(), '@insetu-clear-task-actions=');
assert.equal(typeof clearHandler, 'function', 'Could not locate real @insetu-clear-task-actions listener on InSetuCoreAgent');

const stepper = {
    sessionId: 'ses_i49',
    stagedTaskActions: [act1, act2],
    setStatus() {},
    dispatchEvent(e) {
        if (e.type === 'insetu-clear-task-actions') clearHandler(e);
        return true;
    },
    api: { postJson: async () => ({ active_plan: { tasks: [] }, next_task: null }) }
};

await InSetuAgentPlanStepper.prototype._applyStagedTaskActions.call(stepper, [act1], false);
const remaining = AgentStore.getState().stagedTaskActions;
assert.equal(remaining.length, 1, 'Applying act1 must keep act2 in stagedTaskActions: ' + JSON.stringify(remaining));
assert.equal(remaining[0].task_id, 'T2');
console.log('KEEP_REMAINING_STAGED_OK');
"""
    _run_node_case(script, "KEEP_REMAINING_STAGED_OK")


def test_queue_next_plan_step_preserves_run_pins_clears_stale_targets_and_sets_reads():
    """I-8: queueNextPlanStep keeps run_pin files, clears stale prior targets when nextTask.targets is empty, and populates referenceFiles from nextTask.reads."""
    script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const plan = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const { AgentStore } = await import('/static/extensions/agent/agent_store.js');

const comp = { setStatus() {}, dispatchEvent() { return true; } };
AgentStore.setState({
    agentMode: 'code',
    agentRoutineId: 'code',
    promptInput: '',
    pinnedFiles: ['vfs://alpha/step1.py', 'vfs://alpha/brief.md'],
    referenceFiles: [],
    workingSetRaw: [
        { filepath: 'vfs://alpha/brief.md', tier: 'pinned', run_pin: true, user_pinned: true },
        { filepath: 'vfs://alpha/step1.py', tier: 'pinned', run_pin: false, user_pinned: false }
    ]
});
plan.queueNextPlanStep(comp, {
    id: 'T2',
    kind: 'check',
    mode: 'audit',
    description: 'Check outputs',
    targets: [],
    reads: ['vfs://alpha/helper.py']
}, { draft: true });

const st = AgentStore.getState();
assert.deepEqual(st.pinnedFiles, [], 'Must clear stale step1.py and keep run_pin brief.md out of pinnedFiles: ' + JSON.stringify(st.pinnedFiles));
assert.deepEqual(st.referenceFiles, ['vfs://alpha/brief.md', 'vfs://alpha/helper.py'], 'Must place run_pin brief.md and nextTask.reads in referenceFiles: ' + JSON.stringify(st.referenceFiles));
console.log('QUEUE_ROTATION_OK');
"""
    _run_node_case(script, "QUEUE_ROTATION_OK")


def test_format_staged_task_action_label_handles_trailing_slash_with_insetu_uri():
    """I-43: formatStagedTaskActionLabel uses InSetuURI so URIs with a trailing slash do not yield an empty name."""
    script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { formatStagedTaskActionLabel } = await import('/static/extensions/agent/agent_store.js');

const lbl = formatStagedTaskActionLabel({
    op: 'update',
    task_id: 'T1',
    promote_reads: ['vfs://alpha/docs/']
});
assert.ok(lbl.includes('docs'), 'Expected basename docs for trailing-slash URI, got: ' + lbl);
assert.ok(!lbl.includes('Move  →'), 'Trailing slash must not produce an empty filename: ' + lbl);
console.log('TRAILING_SLASH_LABEL_OK');
"""
    _run_node_case(script, "TRAILING_SLASH_LABEL_OK")


@pytest.mark.parametrize(
    "kind,mode", [("inquire", "explore"), ("reframe", "plan"), ("check", "audit"), ("experiment", "edit"), ("weigh", "explain")]
)
def test_drafted_next_step_carries_its_mode_browser_to_server(kind, mode):
    """queueNextPlanStep -> InSetuCoreAgent._sendPrompt sends epistemic_mode to agent/prompt, and the server settles to the same mode."""
    script = f"""
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const {{ InSetuCoreAgent }} = await import('/static/extensions/agent/agent.js');
const plan = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const {{ AgentStore }} = await import('/static/extensions/agent/agent_store.js');

const comp = {{ setStatus() {{}}, dispatchEvent() {{ return true; }} }};
AgentStore.setState({{ activeSessionId: 'ses_draft', agentMode: 'auto', agentRoutineId: 'workspace_turn', promptInput: '', pinnedFiles: [], referenceFiles: [] }});
plan.queueNextPlanStep(comp, {{
    id: 'T2',
    kind: {json.dumps(kind)},
    mode: {json.dumps(mode)},
    description: 'Run T2',
    targets: ['vfs://alpha/mod.py']
}}, {{ draft: true }});

let captured = null;
const el = new InSetuCoreAgent();
const st = AgentStore.getState();
Object.defineProperty(el, 'api', {{
    value: {{
        bindJobAction(endpoint, payload) {{
            captured = {{ endpoint, payload }};
            return async () => {{}};
        }}
    }},
    configurable: true
}});
Object.assign(el, {{
    activeSessionId: 'ses_draft',
    agentMode: st.agentMode,
    agentRoutineId: st.agentRoutineId,
    agentScope: '',
    promptInput: st.promptInput,
    pinnedFiles: st.pinnedFiles,
    referenceFiles: st.referenceFiles,
    activeProfileId: 'default',
    webChatWindowMode: 'same_window'
}});
await el._sendPrompt();
assert.ok(captured && captured.endpoint === 'agent/prompt', 'must submit to agent/prompt');
console.log('PAYLOAD_JSON:' + JSON.stringify(captured.payload));
"""
    out = _run_node_stdout(script)
    json_line = next(ln for ln in out.splitlines() if ln.startswith("PAYLOAD_JSON:"))
    payload = json.loads(json_line[len("PAYLOAD_JSON:"):])
    assert payload.get("epistemic_mode") == mode, f"agent/prompt payload must carry epistemic_mode={mode!r}, got {payload}"
    settled_mode, settled_scope = resolve_step_state(
        mode=payload["mode"],
        routine_id=payload["routine_id"],
        active_plan={"active_task_id": "T2", "tasks": [{"id": "T2", "kind": kind, "completed": False}]},
        inputs={"epistemic_mode": payload.get("epistemic_mode")},
    )
    assert (settled_mode, settled_scope) == (mode, "step")


def test_drafted_epistemic_mode_cleared_on_mode_change_or_slash():
    """Item 1: Switching the composer mode or typing a slash command clears the drafted epistemic_mode."""
    script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { InSetuCoreAgent } = await import('/static/extensions/agent/agent.js');
const plan = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const { AgentStore } = await import('/static/extensions/agent/agent_store.js');

const comp = { setStatus() {}, dispatchEvent() { return true; } };
const captureSend = async (promptOverride = null) => {
    let sent = null;
    const st = AgentStore.getState();
    const el = new InSetuCoreAgent();
    Object.defineProperty(el, 'api', {
        value: { bindJobAction(ep, p) { sent = p; return async () => {}; } },
        configurable: true
    });
    Object.assign(el, {
        activeSessionId: 'ses_clr',
        agentMode: st.agentMode,
        agentRoutineId: st.agentRoutineId,
        agentScope: '',
        promptInput: promptOverride !== null ? promptOverride : st.promptInput,
        pinnedFiles: st.pinnedFiles,
        referenceFiles: st.referenceFiles,
        activeProfileId: 'default',
        webChatWindowMode: 'same_window'
    });
    await el._sendPrompt();
    return sent;
};

// 1. A drafted check step sends epistemic_mode='audit'
plan.queueNextPlanStep(comp, { id: 'T2', kind: 'check', mode: 'audit', description: 'Check', targets: [] }, { draft: true });
const beforeClear = await captureSend();
assert.equal(beforeClear.epistemic_mode, 'audit', 'a drafted check step must send epistemic_mode before clearing');

// 2. Switching mode clears draftEpistemicMode
plan.queueNextPlanStep(comp, { id: 'T2', kind: 'check', mode: 'audit', description: 'Check', targets: [] }, { draft: true });
AgentStore.getState().setModePrefix('code');
const afterSwitch = await captureSend('Edit something');
assert.equal(afterSwitch.epistemic_mode, undefined, 'mode switch must clear drafted epistemic_mode');

// 3. Typing a slash command clears draftEpistemicMode
plan.queueNextPlanStep(comp, { id: 'T2', kind: 'check', mode: 'audit', description: 'Check', targets: [] }, { draft: true });
const afterSlash = await captureSend('/ask explain this');
assert.equal(afterSlash.epistemic_mode, undefined, 'typing a slash command must clear drafted epistemic_mode');
console.log('DRAFT_CLEAR_OK');
"""
    _run_node_case(script, "DRAFT_CLEAR_OK")


def test_format_staged_task_action_label_add_with_promote_reads():
    """Item 6: formatStagedTaskActionLabel renders the promotion label for an ADD that promotes reads."""
    script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { formatStagedTaskActionLabel } = await import('/static/extensions/agent/agent_store.js');

const lbl = formatStagedTaskActionLabel({
    op: 'add',
    task_id: 'T1',
    promote_reads: ['vfs://alpha/helper.py']
});
assert.equal(lbl, 'Move helper.py → targets [T1]', 'ADD with promote_reads must render promotion label, got: ' + lbl);
console.log('ADD_PROMOTE_LABEL_OK');
"""
    _run_node_case(script, "ADD_PROMOTE_LABEL_OK")


def test_plan_stepper_skips_completed_active_task_id():
    """Closing Item 2 (JS): InSetuAgentPlanStepper skips a completed active_task_id and displays the first open task."""
    script = (
        "import assert from 'node:assert/strict';\n"
        + _FLATTEN_LIT_JS
        + """
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { InSetuAgentPlanStepper } = await import('/static/extensions/agent/agent_handoff_and_plan.js');

const el = new InSetuAgentPlanStepper();
el.sessionId = 'ses_stale_js';
el.activePlan = {
    title: 'Stale Plan',
    active_task_id: 'T1',
    tasks: [
        { id: 'T1', kind: 'edit', description: 'Done T1', targets: ['vfs://alpha/a.py'], completed: true },
        { id: 'T2', kind: 'check', mode: 'audit', description: 'Open T2', targets: [], completed: false }
    ]
};
const rendered = flattenLit(el.render());
assert.ok(rendered.includes('Active: T2'), 'Plan stepper must skip completed active_task_id T1 and show T2: ' + rendered);
assert.ok(rendered.includes('Open T2'), 'Plan stepper must render T2 description: ' + rendered);
assert.ok(!rendered.includes('Active: T1'), 'Plan stepper must not show completed T1 as active: ' + rendered);
console.log('STEPPER_SKIP_DONE_OK');
"""
    )
    _run_node_case(script, "STEPPER_SKIP_DONE_OK")
