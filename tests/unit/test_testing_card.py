"""Pytest-style Node behavioral tests (one process per case) for Sprint A2.12 Part 3."""
import re
import shutil
from pathlib import Path

import pytest

from insetu.core.agent.engine_agent import AGENT_SETTINGS_SCHEMA
from insetu.core.sdk import CORE_MODULES_TUPLE
from insetu.core.utils_core import execute_binary

LOADER_PATH = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()
REPO_ROOT = Path(__file__).resolve().parent.parent.parent

NODE_PRELUDE = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/store.js');
const _sdk = await import('/static/extensions/system/insetu_sdk.js');
const _proto = _sdk.AkasaBackendAdapter.prototype;
function mockApi(handlers) {
    const api = {
        get: handlers.get || (async () => new Response('{}', { status: 200 })),
        post: handlers.post || (async () => new Response('{}', { status: 200 })),
        delete: handlers.delete || (async () => new Response('{}', { status: 200 })),
        _readJsonResponse: _proto._readJsonResponse,
        getJson: _proto.getJson,
        postJson: _proto.postJson,
        deleteJson: _proto.deleteJson,
    };
    window.inSetu.api = api;
    return api;
}
"""


def _run_node(body: str) -> str:
    if not shutil.which("node"):
        pytest.skip("Node.js binary is not installed in PATH")
    res = execute_binary(
        ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", NODE_PRELUDE + "\n" + body],
        capture_output=True,
        text=True,
        timeout=15.0,
    )
    assert res.returncode == 0, f"Node case failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    return res.stdout


def test_card_action_model_and_surface_table():
    """Row 3.1: single test_run action declaration filtered across all 5 surfaces via showOnly/suppress."""
    out = _run_node("""
await import('/static/extensions/fs/fs.js');
const { TEST_RUN_SURFACE_FILTERS } = await import('/static/extensions/testing/testing.js');

// 1. Tests tab list: all matching actions available; Copy for chat joins the 'send' variant set; Run again hidden on patch
const listFin = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r1', status: 'passed', target_kind: 'working_tree', finished_at: 100, ...TEST_RUN_SURFACE_FILTERS.tests_list
});
const sendSet = listFin.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(sendSet, 'Copy for chat must join the send variant set');
assert.ok(sendSet.variants.some(v => v.id === 'test-run-copy-chat' && v.section === 'Raw' && v.label === 'Copy for chat'));
assert.ok(listFin.some(a => a.id === 'test-run-rerun'));
assert.ok(listFin.some(a => a.id === 'test-run-open-log'));
assert.ok(listFin.some(a => a.id === 'test-run-compare'));
assert.ok(listFin.some(a => a.id === 'test-run-pin'));

const listPatchFin = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r_p', status: 'passed', target_kind: 'patch', finished_at: 100, ...TEST_RUN_SURFACE_FILTERS.tests_list
});
assert.ok(!listPatchFin.some(a => a.id === 'test-run-rerun'), 'Run again must be hidden on finished patch runs');

// 2. Tests tab detail: suppresses test-run-open-log; primary is Stop when running, Copy for chat when finished
const detailRun = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r2', status: 'running', target_kind: 'working_tree', finished_at: 0, ...TEST_RUN_SURFACE_FILTERS.tests_detail
});
assert.equal(detailRun[0]?.id, 'test-run-stop');
assert.ok(!detailRun.some(a => a.id === 'test-run-open-log'));

// 3. Bridge surface: showOnly stop, copy-chat (send), open-log
const bridgeFin = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r3', status: 'passed', target_kind: 'patch', finished_at: 100, ...TEST_RUN_SURFACE_FILTERS.bridge
});
assert.ok(bridgeFin.some(a => a.id === 'test-run-open-log'));
assert.ok(bridgeFin.some(a => a.kind === 'variant-set' && a.setId === 'send'));
assert.ok(!bridgeFin.some(a => a.id === 'test-run-pin' || a.id === 'test-run-compare'));

// 4. Chat inline (non-requested): showOnly stop, copy-chat, open-log, rerun
const chatInlineFin = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r4', status: 'passed', target_kind: 'working_tree', finished_at: 100, ...TEST_RUN_SURFACE_FILTERS.chat_inline
});
assert.ok(chatInlineFin.some(a => a.kind === 'variant-set' && a.setId === 'send'));
assert.ok(chatInlineFin.some(a => a.id === 'test-run-open-log'));
assert.ok(chatInlineFin.some(a => a.id === 'test-run-rerun'));
assert.ok(!chatInlineFin.some(a => a.id === 'test-run-pin' || a.id === 'test-run-compare'));

// 5. Chat requested: primary action is test-run-start, plus test-run-open-log only
const chatReq = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r5', status: 'requested', target_kind: 'working_tree', finished_at: 0, ...TEST_RUN_SURFACE_FILTERS.chat_requested
});
assert.equal(chatReq[0]?.id, 'test-run-start');
assert.deepEqual(chatReq.map(a => a.id), ['test-run-start', 'test-run-open-log']);

// D6 & Point 9: openSlot resolves preferred column via sutram:resolve-preferred-column and sets hash
const slots = window.ExtensionRegistry.getLayoutSlots().filter(s => s.extName === 'testing');
assert.equal(slots[0]?.targetParent, 'ctrl');
assert.equal(slots[0]?.id, 'testing:tests');
const nav = window.inSetu.ui.openSlot('testing:tests');
assert.equal(nav.colId, 'center');
assert.equal(nav.slotId, 'testing:tests');
assert.ok(window.location.hash.endsWith('/center/testing%3Atests'));
console.log('ROW_3_1_OK');
""")
    assert "ROW_3_1_OK" in out


def test_card_model_renders_all_run_kinds():
    """Row 3.2: card model covers requested, running, all finished statuses, degraded, partial, pinned, and group."""
    out = _run_node("""
const { formatRunCardModel } = await import('/static/extensions/testing/testing.js');

const kinds = [
    { run_id: 'r_req', repo: 'alpha', status: 'requested', target_kind: 'working_tree' },
    { run_id: 'r_run', repo: 'alpha', status: 'running', target_kind: 'working_tree' },
    { run_id: 'r_pass', repo: 'alpha', status: 'passed', target_kind: 'working_tree', finished_at: 10, counts: { passed: 5, failed: 0, errors: 0, total: 5 }, comparison: { newly_failing: [], fixed: ['t1'], still_failing: [] } },
    { run_id: 'r_fail', repo: 'alpha', status: 'failed', target_kind: 'patch', finished_at: 10, counts: { passed: 3, failed: 2, errors: 0, total: 5 } },
    { run_id: 'r_err', repo: 'alpha', status: 'errored', target_kind: 'working_tree', finished_at: 10 },
    { run_id: 'r_to', repo: 'alpha', status: 'timed_out', target_kind: 'working_tree', finished_at: 10 },
    { run_id: 'r_can', repo: 'alpha', status: 'cancelled', target_kind: 'working_tree', finished_at: 10 },
    { run_id: 'r_int', repo: 'alpha', status: 'interrupted', target_kind: 'working_tree', finished_at: 10 },
    { run_id: 'r_exp', repo: 'alpha', status: 'expired', target_kind: 'patch', finished_at: 10 },
    { run_id: 'r_deg', repo: 'alpha', status: 'failed', target_kind: 'working_tree', finished_at: 10, result: { degraded: true, label: 'no per-test results' } },
    { run_id: 'r_part', repo: 'alpha', status: 'passed', target_kind: 'working_tree', partial: 1, pinned: 1, group_id: 'grp_1', finished_at: 10 },
];
for (const r of kinds) {
    const m = formatRunCardModel(r);
    assert.ok(m.titleText && m.intent && m.statusLabel, `Missing card fields for ${r.run_id}`);
}
const degM = formatRunCardModel(kinds[9]);
assert.ok(String(degM.descriptionText || '').includes('no per-test results'));
const partM = formatRunCardModel(kinds[10]);
assert.equal(partM.isPartial, true);
assert.equal(partM.isPinned, true);
assert.equal(partM.groupId, 'grp_1');
console.log('ROW_3_2_OK');
""")
    assert "ROW_3_2_OK" in out


def test_requested_card_run_outcomes():
    """Row 3.3: requested card Run handles 202, 409 already started, 410 expired, and 403 needs_approval."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

const responses = [
    new Response(JSON.stringify({ status: 'accepted', run_id: 'r_ok' }), { status: 202 }),
    new Response(JSON.stringify({ error: 'already running' }), { status: 409 }),
    new Response(JSON.stringify({ error: 'expired' }), { status: 410 }),
    new Response(JSON.stringify({ status: 'needs_approval', repo: 'alpha', command_name: 'unit', suggestion: { command_name: 'unit', template: 'pytest --junitxml={junit_xml}' } }), { status: 403 }),
    new Response(JSON.stringify({ status: 'approved', repo: 'alpha', signature: 'sig1' }), { status: 200 }),
];
mockApi({
    post: async () => responses.shift(),
    get: async (url) => url.includes('r_ok')
        ? new Response(JSON.stringify({ run_id: 'r_ok', repo: 'alpha', status: 'running', finished_at: 0 }), { status: 200 })
        : new Response(JSON.stringify({ runs: [] }), { status: 200 }),
});
const r1 = await TestingStore.getState().startRequestedRun('r_ok');
assert.equal(r1?.status, 'accepted');
assert.equal(TestingStore.getState().runs.find(r => r.run_id === 'r_ok')?.status, 'running');
assert.equal(TestingStore.getState().selectedRunId, 'r_ok');
await assert.rejects(() => TestingStore.getState().startRequestedRun('r_dup'), (e) => e.status === 409);
await assert.rejects(() => TestingStore.getState().startRequestedRun('r_exp'), (e) => e.status === 410);
window.location.hash = '#/default/right/bridge';
await assert.rejects(() => TestingStore.getState().startRequestedRun('r_unappr'), (e) => e.status === 403 && e.body?.status === 'needs_approval');
assert.ok(TestingStore.getState().approvalPrompt?.suggestion?.template);
assert.ok(window.location.hash.endsWith('/center/testing%3Atests'), 'D9: 403 needs_approval must open Tests tab');
const r5 = await TestingStore.getState().approveCommand('alpha', 'unit', 'pytest --junitxml={junit_xml}');
assert.equal(r5?.status, 'approved');
console.log('ROW_3_3_OK');
""")
    assert "ROW_3_3_OK" in out


def test_stop_action_states():
    """Row 3.4: Stop handles running, pending, and finished (409)."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

let idx = 0;
mockApi({
    post: async () => idx++ < 2
        ? new Response(JSON.stringify({ status: 'cancelled', run_id: 'r1' }), { status: 200 })
        : new Response(JSON.stringify({ error: 'already finished' }), { status: 409 }),
    get: async () => new Response(JSON.stringify({ runs: [] }), { status: 200 }),
});
assert.equal((await TestingStore.getState().stopRun('r_running'))?.status, 'cancelled');
assert.equal((await TestingStore.getState().stopRun('r_pending'))?.status, 'cancelled');
await assert.rejects(() => TestingStore.getState().stopRun('r_finished'), (e) => e.status === 409);
console.log('ROW_3_4_OK');
""")
    assert "ROW_3_4_OK" in out


def test_pin_idempotent_and_errors_card():
    """Row 3.5 (D3): testing/pin takes pinned: true/false; handles 409 unfinished, 413 over cap, idempotent pin, unpin."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

const sent = [];
const resps = [
    new Response(JSON.stringify({ error: 'not finished' }), { status: 409 }),
    new Response(JSON.stringify({ error: 'exceeds 20 MB cap' }), { status: 413 }),
    new Response(JSON.stringify({ status: 'ok', run_id: 'r1', pinned: true }), { status: 200 }),
    new Response(JSON.stringify({ status: 'ok', run_id: 'r1', pinned: true }), { status: 200 }),
    new Response(JSON.stringify({ status: 'ok', run_id: 'r1', pinned: false }), { status: 200 }),
];
mockApi({ post: async (_p, body) => { sent.push(body); return resps.shift(); } });
await assert.rejects(() => TestingStore.getState().setPinned('r_unfin', true), (e) => e.status === 409);
await assert.rejects(() => TestingStore.getState().setPinned('r_big', true), (e) => e.status === 413 && String(e.message).includes('20 MB'));
assert.equal((await TestingStore.getState().setPinned('r1', true))?.pinned, true);
assert.equal((await TestingStore.getState().setPinned('r1', true))?.pinned, true);
assert.equal((await TestingStore.getState().setPinned('r1', false))?.pinned, false);
assert.deepEqual(sent.map(b => b.pinned), [true, true, true, true, false]);
console.log('ROW_3_5_OK');
""")
    assert "ROW_3_5_OK" in out


def test_compare_with_explicit_and_missing_baseline():
    """Row 3.6: Compare with explicit baseline (200) and missing baseline (404)."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

mockApi({
    post: async (_p, body) => body.baseline_run_id === 'b_ok'
        ? new Response(JSON.stringify({ newly_failing: ['t.a'], fixed: ['t.b'], still_failing: [], added: [], removed: [] }), { status: 200 })
        : new Response(JSON.stringify({ error: 'No baseline run found.' }), { status: 404 }),
});
const ok = await TestingStore.getState().fetchCompare('r1', 'b_ok');
assert.deepEqual(ok?.newly_failing, ['t.a']);
await assert.rejects(() => TestingStore.getState().fetchCompare('r1', 'b_none'), (e) => e.status === 404);
console.log('ROW_3_6_OK');
""")
    assert "ROW_3_6_OK" in out


def test_run_again_and_multi_repo_group_response():
    """Row 3.7: Run again sends working_tree/selection, and multi-repo handles {group_id, run_ids}."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

const payloads = [];
mockApi({
    post: async (_p, body) => {
        payloads.push(body);
        if (Array.isArray(body.repos) && body.repos.length > 1) {
            return new Response(JSON.stringify({ status: 'accepted', group_id: 'grp_ab', run_ids: ['r_a', 'r_b'] }), { status: 202 });
        }
        return new Response(JSON.stringify({ status: 'accepted', run_id: 'r_single' }), { status: 202 });
    },
    get: async () => new Response(JSON.stringify({ runs: [] }), { status: 200 }),
});
const single = await TestingStore.getState().startRun({ repo: 'alpha', selection: ['tests/test_ok.py'] });
assert.equal(single?.run_id, 'r_single');
assert.deepEqual(payloads[0].selection, ['tests/test_ok.py']);
const grp = await TestingStore.getState().startRun({ repos: ['alpha', 'beta'] });
assert.equal(grp?.group_id, 'grp_ab');
assert.deepEqual(grp?.run_ids, ['r_a', 'r_b']);
console.log('ROW_3_7_OK');
""")
    assert "ROW_3_7_OK" in out


def test_live_polling_stops_on_finished_at_and_disconnect():
    """Row 3.8 (Condition 6): deterministic scheduler; 2 subscribers = 1 request/tick, unsub 1 keeps polling, stops at finished_at and last unsub."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

const timers = new Map();
let nextTimerId = 1;
const scheduler = {
    setTimer: (fn) => { const id = nextTimerId++; timers.set(id, fn); return id; },
    clearTimer: (id) => { timers.delete(id); },
    async tickAll() {
        const batch = Array.from(timers.entries());
        timers.clear();
        for (const [, fn] of batch) { await fn(); }
    }
};

let polls = 0;
let finishedAt = 0;
mockApi({
    get: async () => {
        polls++;
        return new Response(JSON.stringify({ run_id: 'r_live', status: finishedAt ? 'passed' : 'running', finished_at: finishedAt }), { status: 200 });
    }
});

const u1 = TestingStore.getState().subscribeRunPolling('r_live', { scheduler });
const u2 = TestingStore.getState().subscribeRunPolling('r_live', { scheduler });
assert.equal(timers.size, 1, 'Two subscribers for one run must share one timer');
await scheduler.tickAll();
assert.equal(polls, 1, 'Two subscribers must make one request per tick');

u1();
assert.equal(timers.size, 1, 'Unsubscribing one of two must keep polling');
await scheduler.tickAll();
assert.equal(polls, 2);

finishedAt = 1234.5;
await scheduler.tickAll();
assert.equal(polls, 3);
assert.equal(timers.size, 0, 'Polling must stop once finished_at > 0');
u2();

// Case B: stopping on last unsubscribe before finished_at
polls = 0;
finishedAt = 0;
const u3 = TestingStore.getState().subscribeRunPolling('r_live2', { scheduler });
assert.equal(timers.size, 1);
u3();
assert.equal(timers.size, 0, 'Last unsubscribe must cancel timer immediately');
await scheduler.tickAll();
assert.equal(polls, 0, 'Nothing sent after last unsubscribe');
console.log('ROW_3_8_OK');
""")
    assert "ROW_3_8_OK" in out


def test_log_viewer_offset_following_and_paging():
    """Row 3.9: deterministic followLog loop uses server next_offset only; handles empty, multi-byte UTF-8, refused read, final read after finished_at, and paging."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

const timers = new Map();
let nextTimerId = 1;
const scheduler = {
    setTimer: (fn) => { const id = nextTimerId++; timers.set(id, fn); return id; },
    clearTimer: (id) => { timers.delete(id); },
    async tickAll() {
        const batch = Array.from(timers.entries());
        timers.clear();
        for (const [, fn] of batch) { await fn(); }
    }
};

const offsets = [];
// 'héllo ' has JS string length 6, but UTF-8 byte length 7.
const logQueue = [
    { text: '', next_offset: 0, total_size: 0 },
    { text: 'héllo ', next_offset: 7, total_size: 14 },
    { text: '', next_offset: 7, total_size: 0 },
    { text: 'wörld', next_offset: 14, total_size: 14 },
];
let runFinishedAt = 0;
let detailPolls = 0;
mockApi({
    get: async (url) => {
        if (url.includes('/log')) {
            const m = url.match(/offset=(\\d+)/);
            offsets.push(Number(m ? m[1] : -1));
            const next = logQueue.shift() || { text: '', next_offset: 14, total_size: 14 };
            return new Response(JSON.stringify(next), { status: 200 });
        }
        detailPolls++;
        return new Response(JSON.stringify({ run_id: 'r_log', status: runFinishedAt ? 'passed' : 'running', finished_at: runFinishedAt }), { status: 200 });
    }
});

const unsubCardPoll = TestingStore.getState().subscribeRunPolling('r_log', { scheduler });
const stopFollow = TestingStore.getState().followLog('r_log', { scheduler });
assert.equal(timers.size, 1, 'Card poller and followLog must share one timer');
await scheduler.tickAll(); // empty chunk, finished_at=0 -> keeps following
assert.equal(detailPolls, 1, 'Shared poller makes only 1 detail request per tick');
assert.equal(timers.size, 1, 'Empty chunk while unfinished must keep following');
await scheduler.tickAll(); // 'héllo ' (len 6, next_offset 7)
await scheduler.tickAll(); // refused read (empty, next_offset 7, total_size 0) -> keeps following
assert.equal(timers.size, 1, 'Refused read while unfinished must not end following');
runFinishedAt = 500.0;
await scheduler.tickAll(); // final read after finished_at > 0 -> ends following
assert.equal(detailPolls, 4, 'Exactly 1 detail poll per tick across 4 ticks');
assert.equal(timers.size, 0, 'Following must stop after final read once finished_at > 0');
assert.deepEqual(offsets, [0, 0, 7, 7], 'Offsets must come from server next_offset (7), never JS length (6)');
assert.equal(TestingStore.getState().activeLogByRun?.r_log?.text, 'héllo wörld');
unsubCardPoll();

// Paging after finish
logQueue.push({ text: 'page1', next_offset: 5, total_size: 14 });
const page = await TestingStore.getState().readLogPage('r_log', 0, 5);
assert.equal(page.text, 'page1');
assert.equal(page.next_offset, 5);
stopFollow();
console.log('ROW_3_9_OK');
""")
    assert "ROW_3_9_OK" in out


def test_bridge_test_this_patch_and_post_apply_card():
    """Row 3.10 (D2, D4): Bridge Test this patch sends active cells only + sourceSessionId; post-Apply runs touched repos."""
    out = _run_node("""
const { BridgeStore } = await import('/static/extensions/bridge/bridge_store.js');
const { TestingStore } = await import('/static/extensions/testing/testing.js');

BridgeStore.setState({
    sourceSessionId: 'ses_bridge_1',
    cells: [
        { id: 'c1', file: 'vfs://alpha/a.py', content: '<<<<<<< SEARCH\\na\\n=======\\nb\\n>>>>>>> REPLACE', active: true },
        { id: 'c2', file: 'vfs://beta/b.py', content: '<<<<<<< SEARCH\\nc\\n=======\\nd\\n>>>>>>> REPLACE', active: false },
    ]
});
const sent = [];
mockApi({
    post: async (path, body) => {
        sent.push({ path, body });
        return new Response(JSON.stringify({ status: 'accepted', run_id: 'r_patch' }), { status: 202 });
    },
    get: async () => new Response(JSON.stringify({ runs: [] }), { status: 200 }),
});
const res = await TestingStore.getState().startPatchRunFromBridge();
assert.equal(res?.run_id, 'r_patch');
assert.equal(sent[0].path, 'testing/run');
assert.equal(sent[0].body.target, 'patch');
assert.equal(sent[0].body.session_id, 'ses_bridge_1');
assert.ok(sent[0].body.patch_text.includes('vfs://alpha/a.py'));
assert.ok(!sent[0].body.patch_text.includes('vfs://beta/b.py'), 'Inactive cells must be omitted');
assert.equal(sent[0].body.repo, undefined, 'D2: Bridge must not parse repos in JS');

const postRes = await TestingStore.getState().startPostApplyRunFromBridge(['vfs://alpha/a.py', 'vfs://beta/b.py']);
assert.ok(postRes);
assert.deepEqual(sent[1].body.repos, ['alpha', 'beta']);
assert.equal(sent[1].body.session_id, 'ses_bridge_1', '#24: post-Apply Run tests must carry sourceSessionId');
console.log('ROW_3_10_OK');
""")
    assert "ROW_3_10_OK" in out


def test_chat_session_runs_inline_cards():
    """Row 3.11 (D1): <insetu-testing-session-runs> fetches with session_id filter and renders one card per run with right surface."""
    out = _run_node("""
const { TestingStore, InSetuTestingSessionRuns } = await import('/static/extensions/testing/testing.js');

let requestedUrl = '';
mockApi({
    get: async (url) => {
        requestedUrl = url;
        return new Response(JSON.stringify({
            runs: [
                { run_id: 'r_req', repo: 'alpha', status: 'requested', session_id: 'ses_chat_1', finished_at: 0 },
                { run_id: 'r_done', repo: 'alpha', status: 'passed', session_id: 'ses_chat_1', finished_at: 100 },
            ]
        }), { status: 200 });
    }
});
const runs = await TestingStore.getState().fetchSessionRuns('ses_chat_1');
assert.ok(requestedUrl.includes('session_id=ses_chat_1'));
assert.equal(runs.length, 2);

const el = new InSetuTestingSessionRuns();
el.sessionId = 'ses_chat_1';
el.runs = runs;
const tpl = el.render();
const cards = [];
const walk = (node) => {
    if (!node) return;
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (typeof node === 'object' && Array.isArray(node.strings)) {
        const joined = node.strings.join('');
        if (joined.includes('<insetu-test-run-card')) cards.push(node);
        (node.values || []).forEach(walk);
    }
};
walk(tpl);
assert.equal(cards.length, 2, `Expected 2 <insetu-test-run-card> nodes, got ${cards.length}`);
assert.ok(cards[0].values.includes('chat_requested') || cards[0].strings.join('').includes('chat_requested'));
assert.ok(cards[1].values.includes('chat_inline') || cards[1].strings.join('').includes('chat_inline'));

// Point 3: applyTurnSettlement refreshes session test runs automatically
const { AgentStore } = await import('/static/extensions/agent/agent_store.js');
requestedUrl = '';
AgentStore.getState().applyTurnSettlement({ status: 'success', content: 'done' }, { sourceSessionId: 'ses_chat_1' });
await Promise.resolve();
assert.ok(requestedUrl.includes('session_id=ses_chat_1'), 'applyTurnSettlement must refresh session test runs');
console.log('ROW_3_11_OK');
""")
    assert "ROW_3_11_OK" in out


def test_copy_for_chat_card_action():
    """Row 3.13: Copy for chat fetches GET testing/run/<id>/text and copies it."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

let copied = '';
window.inSetu.utils.copyTextFromPromise = async (fn) => { copied = await fn(); return copied; };
mockApi({
    get: async (url) => {
        assert.equal(url, 'testing/run/r_copy/text');
        return new Response(JSON.stringify({ text: 'Test Run r_copy (alpha): passed' }), { status: 200 });
    }
});
await TestingStore.getState().copyRunForChat('r_copy');
assert.equal(copied, 'Test Run r_copy (alpha): passed');
console.log('ROW_3_13_OK');
""")
    assert "ROW_3_13_OK" in out


def test_copy_full_log_action_reads_every_page():
    """'Copy full log' sits in the send set beside 'Copy for chat', reads the log page by page to its end, and copies all of it."""
    out = _run_node("""
await import('/static/extensions/fs/fs.js');
const { TestingStore, TEST_RUN_SURFACE_FILTERS } = await import('/static/extensions/testing/testing.js');

const fin = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r_full', status: 'failed', target_kind: 'working_tree', finished_at: 100, ...TEST_RUN_SURFACE_FILTERS.tests_list
});
const sendSet = fin.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(sendSet.variants.some(v => v.id === 'test-run-copy-log' && v.section === 'Raw' && v.label === 'Copy full log'),
    'Copy full log must join the send variant set');
const running = window.ExtensionRegistry.getEntityActions('test_run', {
    run_id: 'r_live', status: 'running', target_kind: 'working_tree', finished_at: 0, ...TEST_RUN_SURFACE_FILTERS.tests_list
});
assert.ok(!JSON.stringify(running).includes('test-run-copy-log'), 'Copy full log waits for the run to finish');

let copied = null;
window.inSetu.utils.copyTextFromPromise = async (fn) => { copied = await fn(); return copied; };
const pages = { 0: 'page1-', 6: 'page2-', 12: 'page3' };
const seen = [];
mockApi({
    get: async (url) => {
        assert.ok(url.startsWith('testing/run/r_full/log?'), url);
        const offset = Number(new URL('http://x/' + url).searchParams.get('offset'));
        seen.push(offset);
        const text = pages[offset] ?? '';
        return new Response(JSON.stringify({ text, next_offset: offset + text.length, total_size: 17 }), { status: 200 });
    }
});
await TestingStore.getState().copyRunLog('r_full');
assert.equal(copied, 'page1-page2-page3');
assert.deepEqual(seen, [0, 6, 12]);

copied = null;
mockApi({ get: async () => new Response('', { status: 500 }) });
await assert.rejects(() => TestingStore.getState().copyRunLog('r_broken'), /log/i);
assert.equal(copied, null, 'A log that cannot be read is not copied in part');
console.log('COPY_FULL_LOG_OK');
""")
    assert "COPY_FULL_LOG_OK" in out


def test_untrusted_failure_markup_renders_as_text():
    """Row 3.14: untrusted markup renders strictly as plain text values (never innerHTML/unsafeHTML or directive)."""
    out = _run_node("""
const { InSetuTestRunCard } = await import('/static/extensions/testing/testing.js');
const PLANTED = '<img src=x onerror=alert(1)>';
const card = new InSetuTestRunCard();
card.run = {
    run_id: 'r_xss', repo: 'alpha', status: 'failed', finished_at: 10,
    result: { failures: [{ test_id: 't.xss', message: PLANTED }] }
};
const tpl = card.render();
let foundInSafeSlot = false;
const walk = (node) => {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (!Array.isArray(node.strings) || !Array.isArray(node.values)) return;
    for (let i = 0; i < node.values.length; i++) {
        const prev = String(node.strings[i] || '');
        const val = node.values[i];
        assert.ok(!/\\.innerHTML\\s*=\\s*$/.test(prev), 'innerHTML property binding is forbidden');
        if (typeof val === 'string' && val.includes(PLANTED)) {
            assert.ok(!/\\binnerHTML\\s*=\\s*["']?$/.test(prev), 'Planted markup must not enter innerHTML');
            foundInSafeSlot = true;
        } else if (val && typeof val === 'object') {
            assert.ok(!('_$litDirective$' in val), 'Lit directives (unsafeHTML) are forbidden');
            walk(val);
        }
    }
};
walk(tpl);
assert.ok(foundInSafeSlot, 'Planted failure message must appear in rendered template as a plain string value');
console.log('ROW_3_14_OK');
""")
    assert "ROW_3_14_OK" in out
    testing_dir = REPO_ROOT / "insetu" / "core" / "testing"
    for js_fp in sorted(testing_dir.glob("*.js")):
        src = js_fp.read_text(encoding="utf-8")
        assert "unsafeHTML" not in src, f"unsafeHTML forbidden in {js_fp.name}"
        assert "innerHTML" not in src, f"innerHTML forbidden in {js_fp.name}"


def test_tests_tab_list_and_filters():
    """Row 3.18 (Condition 4): Tests tab filters runs by repo, pinned, partial, both, and empty result."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');

const sample = [
    { run_id: 'r1', repo: 'alpha', pinned: 1, partial: 0 },
    { run_id: 'r2', repo: 'alpha', pinned: 0, partial: 1 },
    { run_id: 'r3', repo: 'alpha', pinned: 1, partial: 1 },
    { run_id: 'r4', repo: 'beta', pinned: 1, partial: 1 },
];
assert.deepEqual(TestingStore.getState().filterRuns(sample, { repo: 'alpha' }).map(r => r.run_id), ['r1', 'r2', 'r3']);
assert.deepEqual(TestingStore.getState().filterRuns(sample, { repo: 'alpha', pinned: true }).map(r => r.run_id), ['r1', 'r3']);
assert.deepEqual(TestingStore.getState().filterRuns(sample, { repo: 'alpha', partial: true }).map(r => r.run_id), ['r2', 'r3']);
assert.deepEqual(TestingStore.getState().filterRuns(sample, { repo: 'alpha', pinned: true, partial: true }).map(r => r.run_id), ['r3']);
assert.deepEqual(TestingStore.getState().filterRuns(sample, { repo: 'gamma' }), []);
console.log('ROW_3_18_OK');
""")
    assert "ROW_3_18_OK" in out


def test_base_core_matches_core_modules_tuple():
    """Row 3.15: _baseCore in insetu_sdk.js matches CORE_MODULES_TUPLE in insetu/core/sdk/__init__.py."""
    sdk_js = (REPO_ROOT / "insetu" / "core" / "system" / "insetu_sdk.js").read_text(encoding="utf-8")
    m = re.search(r"const\s+_baseCore\s*=\s*\[([^\]]+)\]", sdk_js)
    assert m, "_baseCore not found in insetu_sdk.js"
    js_core = set(re.findall(r"['\"]([a-z0-9_]+)['\"]", m.group(1)))
    assert js_core == set(CORE_MODULES_TUPLE), f"Mismatch: missing={set(CORE_MODULES_TUPLE) - js_core}, extra={js_core - set(CORE_MODULES_TUPLE)}"


def test_poller_reset_state_backoff_and_404_stop():
    """#16 (Condition 5): resetState cancels all timers; 404 stops polling."""
    out = _run_node("""
const { TestingStore } = await import('/static/extensions/testing/testing.js');
const timers = new Map();
let nextId = 1;
const scheduler = {
    setTimer: (fn) => { const id = nextId++; timers.set(id, fn); return id; },
    clearTimer: (id) => { timers.delete(id); },
    async tickAll() { const b = Array.from(timers.entries()); timers.clear(); for (const [, fn] of b) await fn(); }
};
mockApi({ get: async () => new Response(JSON.stringify({ error: 'not_found' }), { status: 404 }) });
const u404 = TestingStore.getState().subscribeRunPolling('r_404', { scheduler });
await scheduler.tickAll();
assert.equal(timers.size, 0, '404 must stop polling');
u404();

mockApi({ get: async () => new Response(JSON.stringify({ run_id: 'r_ws', status: 'running', finished_at: 0 }), { status: 200 }) });
TestingStore.getState().subscribeRunPolling('r_ws', { scheduler });
assert.equal(timers.size, 1);
TestingStore.getState().resetState();
assert.equal(timers.size, 0, 'resetState must cancel all active timers');
console.log('POLLER_HARDEN_OK');
""")
    assert "POLLER_HARDEN_OK" in out


def test_card_pin_mark_poller_rebind_and_bridge_runs():
    """#17, #21 (Point 3), #22/D8 (Point 11): no pin control on bridge/chat_inline; poller rebinds on run change; bridge runs component."""
    out = _run_node("""
const { InSetuTestRunCard, InSetuTestingBridgeRuns, TestingStore } = await import('/static/extensions/testing/testing.js');

for (const surf of ['bridge', 'chat_inline']) {
    const c = new InSetuTestRunCard();
    c.run = { run_id: 'r1', repo: 'alpha', status: 'passed', finished_at: 100 };
    c.surface = surf;
    const s = JSON.stringify(c.render());
    assert.ok(!s.includes('Pin as baseline') && !s.includes('Unpin baseline'), `No pin control may render on ${surf}`);
}
const cTests = new InSetuTestRunCard();
cTests.run = { run_id: 'r1', repo: 'alpha', status: 'passed', finished_at: 100 };
cTests.surface = 'tests_list';
assert.ok(JSON.stringify(cTests.render()).includes('sutram-async-btn'));

// #17: card rebinds poller when .run changes to a different running run
const subscribed = [];
const origSub = TestingStore.getState().subscribeRunPolling;
TestingStore.setState({ subscribeRunPolling: (id) => { subscribed.push(id); return () => {}; } });
const cRebind = new InSetuTestRunCard();
cRebind.run = { run_id: 'r_a', repo: 'alpha', status: 'running', finished_at: 0 };
cRebind.updated(new Map([['run', null]]));
cRebind.run = { run_id: 'r_b', repo: 'alpha', status: 'running', finished_at: 0 };
cRebind.updated(new Map([['run', null]]));
assert.deepEqual(subscribed, ['r_a', 'r_b']);
TestingStore.setState({ subscribeRunPolling: origSub });

// D8: <insetu-testing-bridge-runs> renders bridge cards
const br = new InSetuTestingBridgeRuns();
br.runs = [{ run_id: 'r1', repo: 'alpha', status: 'running', finished_at: 0 }];
assert.ok(JSON.stringify(br.render()).includes('insetu-test-run-card'));
console.log('CARD_BRIDGE_OK');
""")
    assert "CARD_BRIDGE_OK" in out


def test_chat_session_switch_stop_pin_and_detail_pane_features():
    """#18, #19, #20, #26/D11, #27: session switch clears old cards; stop/pin syncs chat; late followLog; compare lists & pager."""
    out = _run_node("""
const { InSetuTestingSessionRuns, InSetuCoreTesting, TestingStore } = await import('/static/extensions/testing/testing.js');

// #19: switching sessionId clears stale cards immediately
const r1Row = { run_id: 'r1', repo: 'alpha', status: 'passed', finished_at: 10, pinned: 0, session_id: 'ses_1' };
TestingStore.setState({ sessionRunsBySession: { ses_1: [r1Row] } });
mockApi({ get: async () => new Response(JSON.stringify({ runs: [r1Row] }), { status: 200 }) });
const sr = new InSetuTestingSessionRuns();
sr.sessionId = 'ses_1';
sr.updated(new Map([['sessionId', '']]));
await Promise.resolve();
await Promise.resolve();
assert.equal(sr.runs.length, 1);
sr.sessionId = '';
sr.updated(new Map([['sessionId', 'ses_1']]));
assert.equal(sr.runs.length, 0);

// #20: setPinned and stopRun update sessionRunsBySession as well as runs
TestingStore.setState({ runs: [r1Row], sessionRunsBySession: { ses_1: [r1Row] } });
mockApi({
    post: async () => new Response(JSON.stringify({ status: 'ok', run_id: 'r1', pinned: true }), { status: 200 }),
    get: async () => new Response(JSON.stringify({ ...r1Row, status: 'cancelled', finished_at: 20 }), { status: 200 }),
});
await TestingStore.getState().setPinned('r1', true);
assert.equal(TestingStore.getState().sessionRunsBySession.ses_1[0].pinned, 1);
await TestingStore.getState().stopRun('r1');
assert.equal(TestingStore.getState().sessionRunsBySession.ses_1[0].status, 'cancelled');

// #18: detail pane starts followLog when runs load after selectedRunId
const followed = [];
const origFollow = TestingStore.getState().followLog;
TestingStore.setState({ followLog: (id) => { followed.push(id); return () => {}; } });
const tab = new InSetuCoreTesting();
tab.selectedRunId = 'r_late';
tab.runs = [];
tab.updated(new Map([['selectedRunId', null]]));
assert.deepEqual(followed, []);
tab.runs = [{ run_id: 'r_late', repo: 'alpha', status: 'running', finished_at: 0 }];
tab.updated(new Map([['runs', []]]));
assert.deepEqual(followed, ['r_late']);
TestingStore.setState({ followLog: origFollow });

// #26/D11 & #27: baseline picker, 3 comparison lists, Start of Log, and Dismiss
tab.selectedRunId = 'r1';
tab.runs = [
    { run_id: 'r1', repo: 'alpha', status: 'failed', finished_at: 100 },
    { run_id: 'r0', repo: 'alpha', status: 'passed', finished_at: 50, pinned: 1 },
];
tab.compareByRun = { r1: { newly_failing: ['t.new'], fixed: ['t.fix'], still_failing: ['t.still'] } };
tab.activeLogByRun = { r1: { text: 'page2', offset: 65536, next_offset: 131072, total_size: 200000 } };
tab.approvalPrompt = { repo: 'alpha', command_name: 'unit', suggestion: { template: 'pytest' } };
const rendered = JSON.stringify(tab.render());
assert.ok(rendered.includes('Compare with default baseline') && rendered.includes('t.new') && rendered.includes('t.fix') && rendered.includes('t.still'));
assert.ok(rendered.includes('Start of Log') && rendered.includes('Dismiss'));

// #27: failed readLogPage keeps previous total_size; drain remaining chunks after finish; Run Tests on All Repositories
TestingStore.setState({ activeLogByRun: { r1: { text: 'ok', offset: 0, next_offset: 10, total_size: 500 } } });
mockApi({ get: async () => new Response('', { status: 500 }) });
await TestingStore.getState().readLogPage('r1', 10);
assert.equal(TestingStore.getState().activeLogByRun.r1.total_size, 500);

const timers = new Map();
let nid = 1;
const sched = { setTimer: (fn) => { const id = nid++; timers.set(id, fn); return id; }, clearTimer: (id) => timers.delete(id), async tickAll() { const b = Array.from(timers.entries()); timers.clear(); for (const [, fn] of b) await fn(); } };
const drainChunks = [
    { text: 'part1-', next_offset: 6, total_size: 11 },
    { text: 'part2', next_offset: 11, total_size: 11 },
];
mockApi({
    get: async (u) => u.includes('/log')
        ? new Response(JSON.stringify(drainChunks.shift() || { text: '', next_offset: 11, total_size: 11 }), { status: 200 })
        : new Response(JSON.stringify({ run_id: 'r_drain', status: 'passed', finished_at: 99 }), { status: 200 }),
});
const stopDrain = TestingStore.getState().followLog('r_drain', { scheduler: sched });
await sched.tickAll();
assert.equal(TestingStore.getState().activeLogByRun.r_drain.text, 'part1-part2', '#27: followLog must drain remaining chunks after finished_at');
stopDrain();
console.log('CHAT_DETAIL_OK');
""")
    assert "CHAT_DETAIL_OK" in out


def test_issue_53_toggle_labels_guard():
    """Row 3.17 (Guard): #53 toggle labels in AGENT_SETTINGS_SCHEMA state live-writing / P18 scope."""
    by_id = {f["id"]: f for f in AGENT_SETTINGS_SCHEMA}
    assert "live-writing" in by_id["run_tests_on_code"]["label"].lower()
    assert "p18" in by_id["strict_test_enforcement"]["label"].lower()
