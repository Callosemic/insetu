/**
 * The chat's side of "one turn at a time" (ADR 0115): sends a prompt, follows the session's live turn and the ones that
 * come after it, and shows the prompts that wait. The server decides what runs and what waits; this only asks it.
 */
import { html } from 'lit';
import { AgentStore, preWarmHandoffContext } from '/static/extensions/agent/agent_store.js';

export const NO_TURN = Object.freeze({ waiting: [], live_job_id: '', goes_in: 'with_next' });
const RECHECK_MS = 1500;
const SUBMITTING = 'Submitting prompt...';
const GOES_IN = { after_turn: 'when this turn ends', after_stop: 'once the stopped turn has ended', with_next: 'with your next message' };

const commandPill = (p) => (p.mode === 'user' && p.routine_id !== 'workspace_turn')
    ? `/${p.routine_id}${p.scope ? ':' + p.scope : ''}`
    : `/${p.mode || 'auto'}`;

/** What happens on the page as a followed turn runs and ends. `comp._followedJobs`: job id -> true while this page
 *  follows it, then the error it reported ("" for none), so an end heard twice is handled once. */
function turnHandlers(comp, sesId, turn) {
    const ended = async (settle, refresh, error = '') => {
        if (comp._followedJobs.get(turn.jobId) !== true) return;
        comp._followedJobs.set(turn.jobId, error);
        comp.activeJobMessage = '';
        await settle();
        await syncTurns(comp, sesId, { refresh });
    };
    return {
        onProgress: (msg) => { comp.activeJobMessage = msg; },
        onComplete: (statusData) => {
            const art = statusData?.artifact || statusData;
            return ended(async () => {
                if (art?.status === 'paused_for_user' && art.pending_handoff) {
                    AgentStore.setState(s => ({
                        pendingHandoff: art,
                        activePlan: art.active_plan || s.activePlan,
                        constitutionFiles: Array.isArray(art.constitution_files) ? art.constitution_files : s.constitutionFiles,
                        pinnedFiles: Array.isArray(art.attached_files) ? art.attached_files : s.pinnedFiles,
                        referenceFiles: Array.isArray(art.read_only_files) ? art.read_only_files : s.referenceFiles,
                        fileTokenMap: { ...(s.fileTokenMap || {}), ...(art.file_token_map || {}) },
                        executionTrace: art.execution_trace || s.executionTrace || [],
                        handoffBranchIdx: 0,
                        handoffBranchResponses: {}
                    }));
                    preWarmHandoffContext(art);
                } else if (art?.status === 'paused_for_budget') {
                    AgentStore.setState({ pendingCheckpoint: art.checkpoint || art });
                } else {
                    await comp._handleCompletedTurnArtifact(art, sesId);
                }
            }, Boolean(art?.superseded));
        },
        onError: async (err) => {
            await ended(() => err.message === turn.reported || comp.setStatus(`⚠️ Agent Turn Error: ${err.message}`, 4000, true), true, err.message);
        }
    };
}

/** Sends a prompt. Resolves once the server has taken it (or refused it), not when its turn ends, so the next one can
 *  be sent meanwhile. `takeBack` undoes what the page did for a prompt that isn't running: `takeBack(true)` when it was
 *  refused, so the person's words go back too, `takeBack(false)` when it waits. */
export function sendTurn(comp, sesId, payload, takeBack) {
    const before = comp.activeJobMessage === SUBMITTING ? '' : comp.activeJobMessage;
    const turn = { jobId: '' };
    const handlers = turnHandlers(comp, sesId, turn);
    comp.activeJobMessage = before || SUBMITTING;
    return new Promise(taken => {
        comp.api.bindJobAction('agent/prompt', payload, {
            onProgress: handlers.onProgress,
            onAccepted: (answer) => {
                if (answer.job_id) {
                    turn.jobId = answer.job_id;
                    comp._followedJobs.set(turn.jobId, true);
                    // What waited goes in with it: the chat shows what the server took.
                    if (comp.turnState.waiting.length > 0) syncTurns(comp, sesId, { refresh: true });
                } else {
                    comp.activeJobMessage = before;
                    takeBack(false);
                    syncTurns(comp, sesId, { refresh: true });
                }
                taken();
            },
            onComplete: (statusData) => (turn.jobId ? handlers.onComplete(statusData) : undefined),
            onError: async (err) => {
                if (turn.jobId) return handlers.onError(err);
                comp.activeJobMessage = before;
                comp.setStatus(`⚠️ Agent Turn Error: ${err.message}`, 4000, true);
                await takeBack(true);
                return syncTurns(comp, sesId, { refresh: true });
            }
        })().catch(() => {}).finally(taken);
    });
}

/** Asks the server which turn the open session runs and what waits, and follows that turn if this page doesn't.
 *  `refresh`: the page may not show that turn's prompt, so the chat is read again first. */
export async function syncTurns(comp, sesId, { refresh = false } = {}) {
    const isOpen = () => sesId && AgentStore.getState().activeSessionId === sesId;
    if (!isOpen()) return;
    clearTimeout(comp._turnRecheckTimer);
    const askAgain = () => { comp._turnRecheckTimer = comp.registerTimeout(() => syncTurns(comp, sesId, { refresh: true }), RECHECK_MS); };
    const asked = comp._turnSync = (comp._turnSync || 0) + 1;
    const state = await comp.api.getJson(`agent/waiting?session_id=${encodeURIComponent(sesId)}`).catch(() => null);
    if (asked !== comp._turnSync || !isOpen()) return;  // a later answer is on its way, or the page moved on
    if (!state) return askAgain();
    const listed = comp.turnState.waiting;
    comp.turnState = { ...NO_TURN, ...state };
    const { live_job_id: jobId, waiting, goes_in: goesIn } = comp.turnState;
    const follows = jobId && !comp._followedJobs.has(jobId);
    if (jobId) comp.activeJobMessage = comp.activeJobMessage || 'Working...';
    if (jobId && comp._followedJobs.get(jobId) !== true) {
        // Followed before and still live: its poll gave up, or its row failed under it. The same error isn't told twice.
        const reported = comp._followedJobs.get(jobId);
        comp._followedJobs.set(jobId, true);
        comp.api.pollJob(jobId, turnHandlers(comp, sesId, { jobId, reported }));
    } else if (goesIn === 'after_stop' && waiting.length > 0) {
        askAgain();
    }
    const gone = (prompts) => prompts.filter(p => !waiting.some(w => w.waiting_id === p.waiting_id));
    if (comp._unansweredStop?.sesId === sesId) {
        // The stop may have reached the server all the same: then no turn runs, and what it handed back is only here.
        if (!jobId) returnToComposer(comp, gone(comp._unansweredStop.listed));
        comp._unansweredStop = null;
    }
    const wentIn = gone(listed).length > 0;
    if (refresh && (follows || wentIn)) await AgentStore.getState().selectSession(sesId);
}

/** Another session is open: what waits there is not known yet. */
export function openSessionTurns(comp, sesId) {
    comp.turnState = NO_TURN;
    return syncTurns(comp, sesId);
}

/** Prompts a stop handed back go in front of what is in the composer. The last text's command is the composer's. */
export function returnToComposer(comp, returned) {
    if (!Array.isArray(returned) || returned.length === 0) return;
    const st = AgentStore.getState();
    const draft = String(st.promptInput || '').trim();
    const last = returned[returned.length - 1];
    const command = draft
        ? { mode: st.agentMode, routineId: st.agentRoutineId, scope: st.agentScope }
        : { mode: last.mode, routineId: last.routine_id, scope: last.scope };
    // A command sent alone comes back as the composer's command, not as text.
    const bare = draft ? '' : commandPill(last);
    const text = [...returned.map(p => String(p.prompt || '').trim()), draft].filter(t => t && t !== bare).join('\n\n');
    st.setComposerCommand({ ...command, promptInput: text });
    comp._clearComposerDomValue(null, text);
}

/** Stops the open session's turn. What waited for it goes back to the composer, and is returned; null when the server
 *  didn't answer. */
export async function stopTurn(comp, sesId) {
    const listed = comp.turnState.waiting;
    const stop = await comp.api.postJson('agent/cancel', { session_id: sesId }).catch(() => null);
    if (!stop) {
        comp.setStatus("⚠️ inSetu didn't answer the stop. Press Stop again if the turn is still running.", 4000, true);
        comp._unansweredStop = { sesId, listed };
        await syncTurns(comp, sesId, { refresh: true });
        return null;
    }
    if (AgentStore.getState().activeSessionId === sesId) {  // else another session's turn is on the page by now
        comp.activeJobMessage = '';
        comp.turnState = NO_TURN;
        comp._turnSync = (comp._turnSync || 0) + 1;  // a look from before the stop says nothing now
    }
    returnToComposer(comp, stop.returned);
    return stop.returned || [];
}

/** An answer to a paused turn was refused: the words go back to the composer, and what was paused to its panel, if its
 *  session is still open. */
export function returnAnswer(sesId, words, paused) {
    const st = AgentStore.getState();
    AgentStore.setState({ promptInput: [words, String(st.promptInput || '').trim()].filter(Boolean).join('\n\n'), ...(st.activeSessionId === sesId ? paused : {}) });
}

export async function removeWaitingPrompt(comp, sesId, waitingId) {
    const res = await comp.api.postJson('agent/waiting/remove', { session_id: sesId, waiting_id: waitingId }).catch(() => null);
    if (!res) comp.setStatus("⚠️ That message couldn't be removed.", 3000, true);
    else if (!(res.returned || []).length) comp.setStatus('That message has already gone in.', 3000);
    await syncTurns(comp, sesId, { refresh: true });
}

export function renderWaitingPrompts(comp) {
    const { waiting, goes_in: goesIn } = comp.turnState;
    if (!waiting.length) return '';
    return html`
        <sutram-surface slot="footer" variant="inset" border="top" padding="sm" gap="xs" data-testid="waiting-prompts">
            <sutram-label intent="neutral" .text=${`Waiting: goes in ${GOES_IN[goesIn]}`}></sutram-label>
            ${waiting.map(p => html`
                <sutram-stack direction="row" align="center" gap="xs">
                    <sutram-tag .text=${commandPill(p)} intent="neutral"></sutram-tag>
                    <sutram-label ?multiline=${true} .text=${p.prompt}></sutram-label>
                    <sutram-async-btn
                        icon="x"
                        label="Remove"
                        intent="neutral"
                        title="Remove this waiting message"
                        .onClick=${() => removeWaitingPrompt(comp, comp.activeSessionId, p.waiting_id)}>
                    </sutram-async-btn>
                </sutram-stack>
            `)}
        </sutram-surface>
    `;
}
