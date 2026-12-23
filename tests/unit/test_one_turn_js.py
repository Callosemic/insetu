"""The chat's side of one turn at a time: what it sends, follows, shows as waiting and hands back (ADR 0115)."""

import shutil
from pathlib import Path

import pytest
from insetu.core.utils_core import execute_binary

LOADER_PATH = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()

# A page with one open session, and a server the case scripts: `server.answers` are the replies to sent prompts, in
# order, `server.state` is what agent/waiting says, and `server.end(job, status)` ends a job the page follows.
PAGE = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { InSetuCoreAgent } = await import('/static/extensions/agent/agent.js');
const { InSetuAgentHandoffPanel } = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const { AgentStore } = await import('/static/extensions/agent/agent_store.js');
const turns = await import('/static/extensions/agent/agent_turns.js');

const settle = async () => { for (let i = 0; i < 20; i++) await new Promise(r => setImmediate(r)); };
const IDLE = { live_job_id: '', goes_in: 'with_next', waiting: [] };
const runs = (job, waiting = []) => ({ live_job_id: job, goes_in: 'after_turn', waiting });
const waits = (waiting_id, prompt, more = {}) => ({ waiting_id, prompt, mode: 'auto', routine_id: 'workspace_turn', scope: '', ...more });
const server = {
    answers: [], state: IDLE, posts: [], stop: { returned: [] }, jobs: new Map(), completed: [], opened: [],
    end(job, artifact = { status: 'success' }) { const cb = this.jobs.get(job); assert.ok(cb, job + ' is not followed'); return cb.onComplete({ status: 'completed', artifact }); },
    fail(job, message) { return this.jobs.get(job).onError(new Error(message)); }
};
const api = {
    getJson: async (path) => { assert.equal(path, 'agent/waiting?session_id=s1'); if (server.down) throw new Error('offline'); return server.state; },
    postJson: async (path, payload) => { server.posts.push([path, payload]); if (server.down) throw new Error('offline'); return path === 'agent/cancel' ? server.stop : (server.reply || {}); },
    pollJob: (job, cbs) => { assert.ok(!server.jobs.has(job), job + ' is followed twice'); server.jobs.set(job, cbs); },
    bindJobAction: (path, payload, cbs) => () => new Promise((resolve, reject) => {
        server.posts.push([path, payload]);
        const answer = server.answers.shift();
        if (answer instanceof Error) { cbs.onError(answer); reject(answer); return; }
        cbs.onAccepted(answer);
        if (!answer.job_id) { cbs.onComplete(answer); resolve(answer); return; }
        server.jobs.set(answer.job_id, cbs);
    })
};
const el = new InSetuCoreAgent();
Object.defineProperty(el, 'api', { value: api });
Object.assign(el, { activeSessionId: 's1', setStatus: (msg) => { el.status = msg; }, rechecks: [],
    registerTimeout: (fn) => { el.rechecks.push(fn); }, _handleCompletedTurnArtifact: async (art) => { server.completed.push(art); } });
AgentStore.setState({ activeSessionId: 's1', messages: [], promptInput: '', agentMode: 'auto', agentRoutineId: 'workspace_turn', agentScope: '',
    selectSession: async (id) => { server.opened.push(id); } });
const send = async (text) => { el.promptInput = text; await el._sendPrompt(); await settle(); };
const shown = () => (AgentStore.getState().messages || []).map(m => m.content);
const composer = () => { const s = AgentStore.getState(); return { text: s.promptInput, mode: s.agentMode, routine: s.agentRoutineId }; };
const flatten = (v) => (v === null || v === undefined || v === false || typeof v === 'function') ? '' : Array.isArray(v) ? v.map(flatten).join('')
    : (typeof v === 'object' && v.strings) ? v.strings.map((s, i) => s + (i < v.values.length ? flatten(v.values[i]) : '')).join('') : String(v);
"""


def run(case: str) -> None:
    if not shutil.which("node"):
        pytest.skip("Node.js binary is not installed in PATH")
    res = execute_binary(["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", PAGE + case + "\nconsole.log('CASE_DONE');"],
                         capture_output=True, text=True, timeout=30.0)
    assert res.returncode == 0 and "CASE_DONE" in res.stdout, f"Node case failed:\n{res.stdout}\n{res.stderr}"


def test_a_prompt_sent_while_a_turn_runs_waits_and_the_page_follows_its_turn():
    """Send is free again as soon as the server has the prompt; one that waits is listed, not shown as said, and its turn is followed once it starts."""
    run("""
server.answers = [{ status: 'processing', job_id: 'job1' }, { status: 'waiting', waiting_id: 'w1' }];
await send('first');
assert.deepEqual(shown(), ['first']);
assert.ok(el.activeJobMessage);
server.jobs.get('job1').onProgress('Thinking');

server.state = runs('job1', [waits('w1', 'second')]);
await send('second');
assert.deepEqual(shown(), ['first'], 'a waiting prompt is not in the chat yet');
assert.equal(el.activeJobMessage, 'Thinking', 'the running turn still shows');
assert.deepEqual(el.turnState.waiting.map(p => p.prompt), ['second']);

server.state = runs('job2');
await server.end('job1');
assert.deepEqual([...server.jobs.keys()], ['job1', 'job2']);
assert.ok(el.activeJobMessage, 'the next turn shows as running');
assert.deepEqual(el.turnState.waiting, []);
server.state = IDLE;
await server.end('job2');
assert.equal(server.completed.length, 2);
assert.equal(el.activeJobMessage, '');
""")


def test_a_refused_prompt_leaves_the_running_turn_showing():
    run("""
server.answers = [{ status: 'processing', job_id: 'job1' }, new Error('This session is still running a turn.')];
await send('first');
server.jobs.get('job1').onProgress('Thinking');
server.state = runs('job1');
await send('second');
assert.match(el.status, /still running a turn/);
assert.equal(el.activeJobMessage, 'Thinking');
assert.deepEqual(shown(), ['first']);
assert.equal(composer().text, 'second', 'the words go back to the composer');
""")


def test_a_refused_answer_to_a_handoff_goes_back_to_the_composer():
    run("""
server.answers = [new Error('This session is still running a turn.')];
el.pendingHandoff = { user_prompt: 'first', routine_id: 'code', pending_handoff: { node_id: 'n1' } };
await send('the reply I pasted');
assert.equal(composer().text, 'the reply I pasted');
assert.equal(AgentStore.getState().pendingHandoff.routine_id, 'code', 'the handoff still waits for its answer');

server.answers = [new Error('offline')];
AgentStore.setState({ promptInput: '' });
el.pendingHandoff = { user_prompt: 'first', routine_id: 'code', pending_handoff: { node_id: 'n1' } };
el.promptInput = 'my reply';
const sent = el._sendPrompt();
AgentStore.setState({ activeSessionId: 's2', pendingHandoff: null });
await sent; await settle();
assert.equal(AgentStore.getState().pendingHandoff, null, 'another session is open by now');
assert.equal(AgentStore.getState().activeSessionId, 's2');
assert.equal(composer().text, 'my reply');
""")


def test_a_refused_resume_keeps_its_checkpoint():
    run("""
server.answers = [new Error('This session is still running a turn.')];
el.pendingCheckpoint = { status: 'paused_for_budget' };
el.promptInput = 'continue, but leave b.py alone';
await el._sendPrompt({ resumeCheckpoint: true });
await settle();
assert.equal(AgentStore.getState().pendingCheckpoint.status, 'paused_for_budget');
assert.equal(composer().text, 'continue, but leave b.py alone');
turns.returnAnswer('s1', 'an answer', {});
assert.equal(composer().text, 'an answer\\n\\ncontinue, but leave b.py alone', 'in front of what is there');
""")


def test_a_resume_reaches_the_server_whatever_the_paused_prompt_held():
    """The page never sends the paused prompt again: its text could be taken for something else, like pasted patches."""
    run("""
const staged = [];
window.inSetu.stores.Bridge = { getState: () => ({ parseAndAppendCells: () => {} }) };
el._ingestPastedPatchesAndProse = async (text) => { staged.push(text); };
AgentStore.subscribe(s => { el.pendingCheckpoint = s.pendingCheckpoint; });  // as the open page's bindStore does
AgentStore.setState({ pendingCheckpoint: { status: 'paused_for_budget', user_prompt: 'why does this fail?\\n<<<<<<< SEARCH\\na\\n=======\\nb\\n>>>>>>> REPLACE' } });
server.answers = [{ job_id: 'job1' }];
await el._sendPrompt({ resumeCheckpoint: true });
await settle();
assert.deepEqual(staged, [], 'nothing is staged as a pasted patch');
const [path, payload] = server.posts.at(-1);
assert.equal(path, 'agent/prompt');
assert.equal(payload.resume_checkpoint, true);
assert.equal(payload.prompt, 'Resume from budget checkpoint', 'the server puts the paused prompt back');
""")


def test_two_prompts_refused_together_leave_nothing_running():
    run("""
const held = [];
api.bindJobAction = (path, payload, cbs) => () => new Promise((_ok, no) => held.push(() => { const e = new Error('refused'); cbs.onError(e); no(e); }));
el.promptInput = 'one'; const one = el._sendPrompt(); await settle();
el.promptInput = 'two'; const two = el._sendPrompt(); await settle();
held.forEach(refuse => refuse());
await Promise.all([one, two]); await settle();
assert.equal(el.activeJobMessage, '');
""")


def test_a_page_that_opens_on_a_running_turn_follows_it():
    run("""
server.state = runs('job1', [waits('w1', 'second')]);
await turns.openSessionTurns(el, 's1');
assert.ok(el.activeJobMessage, 'Stop is offered');
assert.deepEqual(el.turnState.waiting.map(p => p.prompt), ['second']);
await turns.syncTurns(el, 's1');  // asked again while it runs: still followed once
server.state = IDLE;
await server.end('job1');
await server.end('job1');
assert.equal(server.completed.length, 1, 'one end, one result');
AgentStore.setState({ activeSessionId: 's2' });
await turns.openSessionTurns(el, 's1');  // the answer for a session that is no longer open changes nothing
assert.deepEqual(el.turnState, turns.NO_TURN);
""")


def test_a_poll_that_gives_up_doesnt_lose_a_turn_that_still_runs():
    """The poller stops after five minutes; the server says the turn is live, so the page follows it again."""
    run("""
server.answers = [{ status: 'accepted', job_id: 'job1' }];
await send('first');
server.state = runs('job1');
const gaveUp = server.jobs.get('job1');
server.jobs.delete('job1');
await gaveUp.onError(new Error('Job polling timed out.'));
assert.ok(server.jobs.has('job1'));
assert.ok(el.activeJobMessage, 'Stop is still offered');
el.status = '';
const again = server.jobs.get('job1');
server.jobs.delete('job1');
await again.onError(new Error('Job polling timed out.'));
assert.equal(el.status, '', 'reported once');
const failed = server.jobs.get('job1');
server.jobs.delete('job1');
server.state = IDLE;
await failed.onError(new Error('the model is down'));
assert.match(el.status, /model is down/, 'another error is told');
""")


def test_a_turn_followed_again_ends_as_any_other():
    run("""
server.answers = [{ status: 'accepted', job_id: 'job1' }];
await send('first');
server.state = runs('job1');
const gaveUp = server.jobs.get('job1');
server.jobs.delete('job1');
await gaveUp.onError(new Error('Job polling timed out.'));
server.state = IDLE;
await server.end('job1');
assert.equal(server.completed.length, 1);
""")


def test_a_look_that_fails_is_asked_again():
    run("""
server.answers = [{ status: 'accepted', job_id: 'job1' }];
await send('first');
server.state = runs('job1', [waits('w1', 'second')]);
await turns.syncTurns(el, 's1');
server.down = true;
await server.end('job1');
assert.deepEqual(el.turnState.waiting.map(p => p.prompt), ['second'], 'nothing is known yet, so nothing changes');
server.down = false;
server.state = IDLE;  // second went in and its turn has ended before the page could look
await el.rechecks.pop()();
assert.deepEqual(el.turnState.waiting, []);
assert.deepEqual(server.opened, ['s1'], 'the chat is read again, to show what went in');
""")


def test_a_failed_turns_waiting_prompts_stay_listed_until_the_next_prompt():
    run("""
server.answers = [{ status: 'processing', job_id: 'job1' }];
await send('first');
server.state = { live_job_id: '', goes_in: 'with_next', waiting: [waits('w1', 'second')] };
await server.fail('job1', 'the provider is down');
assert.match(el.status, /provider is down/);
assert.equal(el.activeJobMessage, '');
assert.match(flatten(turns.renderWaitingPrompts(el)), /with your next message[\\s\\S]*second/);
assert.equal(el.rechecks.length, 0);

server.answers = [{ status: 'accepted', job_id: 'job2' }];
server.state = runs('job2');
await send('third');
assert.deepEqual(server.opened, ['s1'], 'what waited went in with it, so the chat is read again');
assert.deepEqual(el.turnState.waiting, []);
""")


def test_stop_hands_waiting_prompts_back_to_the_composer():
    """They go in front of the draft; with no draft, the last one's command comes back too."""
    run("""
const stop = async (returned, draft = {}) => {
    server.stop = { returned };
    AgentStore.setState({ promptInput: '', agentMode: 'auto', agentRoutineId: 'workspace_turn', agentScope: '', ...draft });
    el.turnState = { ...IDLE, live_job_id: 'job1', waiting: returned };
    await el._cancelTurn();
    assert.deepEqual(el.turnState.waiting, []);
    return composer();
};
const ask = { mode: 'ask', routine_id: 'ask' };
assert.deepEqual(await stop([waits('w1', 'one'), waits('w2', 'two', ask)]), { text: 'one\\n\\ntwo', mode: 'ask', routine: 'ask' });
assert.deepEqual(await stop([waits('w1', 'one', ask)], { promptInput: 'draft', agentMode: 'code', agentRoutineId: 'code' }),
    { text: 'one\\n\\ndraft', mode: 'code', routine: 'code' });
assert.deepEqual(await stop([waits('w1', '/test', { mode: 'user', routine_id: 'test' })]), { text: '', mode: 'user', routine: 'test' });
assert.deepEqual(await stop([], { promptInput: 'draft' }), { text: 'draft', mode: 'auto', routine: 'workspace_turn' });
""")


def test_a_stop_that_isnt_answered_loses_no_waiting_prompt():
    run("""
const listed = [waits('w1', 'second')];
server.state = runs('job1', listed);
await turns.openSessionTurns(el, 's1');
server.down = true;
assert.equal(await el._cancelTurn(), null);
assert.match(el.status, /didn't answer/);
assert.deepEqual(el.turnState.waiting, listed, 'still listed: the page knows no better');
assert.equal(composer().text, '');
server.down = false;
server.state = IDLE;  // it had reached the server, whose answer was lost
await el.rechecks.pop()();
assert.equal(composer().text, 'second');
await turns.syncTurns(el, 's1');
assert.equal(composer().text, 'second', 'handed back once');
""")


def test_a_look_from_before_a_stop_says_nothing_after_it():
    run("""
server.stop = { returned: [waits('w1', 'second')] };
const realGet = el.api.getJson;
let answer;
el.api.getJson = () => new Promise(r => { answer = r; });
const look = turns.syncTurns(el, 's1');
await el._cancelTurn();
answer(runs('job1', [waits('w1', 'second')]));
await look;
el.api.getJson = realGet;
assert.deepEqual(el.turnState.waiting, [], 'it is in the composer now');
assert.equal(el.activeJobMessage, '');
""")


def test_a_stop_answered_after_a_session_switch_leaves_the_open_session_alone():
    run("""
let answer;
el.api.postJson = () => new Promise(r => { answer = r; });
const stop = el._cancelTurn();
AgentStore.setState({ activeSessionId: 's2' });
Object.assign(el, { activeSessionId: 's2', activeJobMessage: 'Working...', turnState: runs('job9', [waits('w9', 'in s2')]) });
answer({ returned: [waits('w1', 'second')] });
await stop;
assert.equal(el.activeJobMessage, 'Working...');
assert.equal(el.turnState.waiting.length, 1);
assert.equal(composer().text, 'second');
""")


def test_a_prompt_sent_after_a_stop_is_followed_once_the_stopped_turn_has_ended():
    run("""
server.answers = [{ status: 'waiting', waiting_id: 'w1' }];
server.state = { live_job_id: '', goes_in: 'after_stop', waiting: [waits('w1', 'next')] };
await send('next');
assert.equal(el.activeJobMessage, '');
assert.match(flatten(turns.renderWaitingPrompts(el)), /once the stopped turn has ended[\\s\\S]*next/);
assert.equal(el.rechecks.length, 1);
server.state = runs('job2');
await el.rechecks.pop()();
assert.ok(server.jobs.has('job2'));
assert.deepEqual(server.opened, ['s1'], 'the chat is read again, to show the prompt that went in');
assert.equal(el.rechecks.length, 0);
""")


def test_a_waiting_prompt_can_be_removed():
    run("""
assert.equal(turns.renderWaitingPrompts(el), '');
server.reply = { returned: [waits('w1', 'second')] };
await turns.removeWaitingPrompt(el, 's1', 'w1');
assert.deepEqual(server.posts, [['agent/waiting/remove', { session_id: 's1', waiting_id: 'w1' }]]);
assert.equal(el.status, undefined);
server.reply = { returned: [] };
await turns.removeWaitingPrompt(el, 's1', 'w1');
assert.match(el.status, /already gone in/);
""")


def test_rewinding_a_running_turn_keeps_the_waiting_prompts_text():
    run("""
el.activeJobMessage = 'Thinking';
server.stop = { returned: [waits('w1', 'second')] };
await el._rewindToMessageBubble({ message_id: 'm1', content: 'first' }, 0);
assert.deepEqual(server.posts.map(p => p[0]), ['agent/cancel', 'agent/rewind']);
assert.equal(composer().text, 'first\\n\\nsecond');

el.activeJobMessage = 'Thinking';
server.down = true;
await el._rewindToMessageBubble({ message_id: 'm1', content: 'first' }, 0);
assert.equal(server.posts.length, 3, 'no rewind under a turn that may still run');
""")


def test_cancelling_a_handoff_hands_waiting_prompts_back():
    run("""
const panel = new InSetuAgentHandoffPanel();
Object.assign(panel, { pendingHandoff: { pending_handoff: { node_id: 'n1' } }, onCancel: () => el._cancelTurn() });
const clicks = [];
const collect = (v) => { if (typeof v === 'function') clicks.push(v); else if (Array.isArray(v)) v.forEach(collect); else if (v?.values) v.values.forEach(collect); };
collect(panel.render());
const cancel = clicks.find(f => /onCancel/.test(String(f)));
server.stop = { returned: [waits('w1', 'second')] };
cancel();
await settle();
assert.equal(composer().text, 'second');
""")


def test_bind_job_action_reports_the_servers_answer_before_the_job_ends():
    run("""
const seen = [];
await import('/static/extensions/system/api.js');
window.inSetu.api.post = async () => ({ ok: true, status: 200, json: async () => ({ status: 'waiting' }) });
await window.inSetu.api.bindJobAction('agent/prompt', {}, { onAccepted: a => seen.push(['accepted', a.status]), onComplete: a => seen.push(['complete', a.status]) })();
assert.deepEqual(seen, [['accepted', 'waiting'], ['complete', 'waiting']]);
""")
