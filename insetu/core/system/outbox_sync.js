import { NEW_FILE } from '/static/extensions/system/insetu_sdk.js';

/**
 * When the offline outbox is sent (audit S2).
 *
 * Edits queued offline used to go out only when the app came back from offline. Reopened online, or after a drain
 * stopped on a server error, they waited until the app next went offline and back. Now every check sends them while
 * the app is online and edits are queued, waiting a while after a failed attempt rather than retrying every tick.
 */
export const ONLINE_DRAIN_RETRY_MS = 30000;
// Drain results that mean "try again later" rather than "something is still queued for the next pass" (sutram's drain
// reports 'kept' when a newer save arrived mid-send: that one goes out on the next tick).
const RETRY_LATER = new Set(['halted', 'auth_required', 'backoff']);

/** sutram's rebaseKeptRow hook for fs/save: a save kept queued because a newer one arrived while it was being sent still
 * carries the base the sent one started from. Move it onto what the server now holds (the hash and text that landed),
 * so its replay is a plain overwrite instead of a three-way merge against its own earlier write, which conflicts when
 * the person kept typing on the same line. Other requests are left as they are. */
export function rebaseKeptSave(keptBody, sentBody, response) {
    if (!response || typeof response.base_hash !== 'string') return null;
    const kept = JSON.parse(keptBody || '{}');
    const sent = JSON.parse(sentBody || '{}');
    if (!('base_hash' in kept) || typeof sent.content !== 'string' || typeof kept.content !== 'string') return null;
    if (typeof response.merged_content !== 'string') {
        return JSON.stringify({ ...kept, base_hash: response.base_hash, base_content: sent.content });
    }
    // The server merged someone else's change into what was sent. The kept save must carry that change too, or its
    // replay (now matching the server's hash) would overwrite it. Only the clean cases are rebased, as fs_store.js does
    // online; otherwise the row stays as it is and the server merges or reports a conflict.
    const merged = response.merged_content;
    let content = null;
    if (kept.content === sent.content) content = merged;
    else if (merged === sent.content) content = kept.content;
    if (content === null) return null;
    return JSON.stringify({ ...kept, content, base_hash: response.base_hash, base_content: merged });
}

// The answers after which sutram's drain keeps a request queued and sends it again later. Any other 4xx is a refusal: the
// request goes to the failed ones, and the drain goes on with the next.
const SENT_AGAIN = new Set([401, 408, 429]);
/** The status of a delete that was not sent ("failed dependency"): it is with the failed ones, to retry or discard. */
export const NOT_SENT = 424;

/** 'move', 'new' (a new file) or 'delete' for a request that does that to files, else null. A bulk request does one, never two. */
function fileEffect(path, body) {
    const route = /\/fs\/(move|archive|delete|bulk|save)$/.exec(path)?.[1];
    if (route === 'save') return JSON.parse(body).base_hash === NEW_FILE ? 'new' : null;
    if (route === 'bulk') return JSON.parse(body).operations?.some(op => op.action === 'delete') ? 'delete' : 'move';
    return route ? (route === 'delete' ? 'delete' : 'move') : null;
}

/** Wraps the drain's sender. A move that the server refuses, or does in part, leaves a file in its old place, and a delete
 * queued behind it in that workspace could be of that file, say with the folder it was to leave. A new file is refused where
 * another has the name, and a delete behind it could be of that other one. So those deletes are not sent: each goes to the
 * failed ones, for the person. The times they were queued at are kept in localStorage, because the drain may stop before it
 * reaches them. One that the person retries, or queues later, has a new time, so it goes out. `onRefused(deletes, reason,
 * newFile)` tells the person: how many deletes were kept, and of a new file (its path) always, because they saw it saved. */
export function keepDeletesBehindRefusedMoves(send, { getQueued, onRefused }) {
    return async (path, options, scopeId) => {
        const effect = fileEffect(path, options.body);
        const key = `insetu_kept_deletes_${scopeId}`;
        const kept = JSON.parse(localStorage.getItem(key) || 'null');
        if (effect === 'delete' && kept) {
            const row = (await getQueued(scopeId)).find(r => r.path === path && r.bodyString === options.body);
            if (!row || kept.includes(row.timestamp)) return new Response('{}', { status: NOT_SENT });
        }
        const res = await send(path, options, scopeId);
        if (effect !== 'move' && effect !== 'new') return res;
        const answer = await res.clone().json().catch(() => null);
        const refused = res.status >= 400 && res.status < 500 && !SENT_AGAIN.has(res.status);
        if (refused || answer?.refused?.length) {
            const queued = await getQueued(scopeId);
            // The refused request itself is still in there. An error stops the drain, and it is sent again later.
            if (!queued.length) throw new Error("The queue can't be read.");
            const deletes = queued.filter(r => fileEffect(r.path, r.bodyString) === 'delete').map(r => r.timestamp);
            localStorage.setItem(key, JSON.stringify(deletes));
            const newFile = effect === 'new' ? JSON.parse(options.body).filepath : null;
            if (deletes.length || newFile) onRefused(deletes.length, answer?.error || answer?.message || `HTTP ${res.status}`, newFile);
        }
        return res;
    };
}

/** Wraps the sending of a request at once. With the app online, a move or a new file can still wait in the queue: the server
 * failed on it, or the queue hasn't gone out yet. A delete sent past it could take a file, as above, so it is queued behind it
 * with `enqueue`. Cut off from the server, every request is queued anyway. */
export function holdDeletesBehindWaitingMoves(send, { isCutOff, getQueued, enqueue }) {
    return async (path, method, body, options, scopeId) => {
        const held = !isCutOff() && fileEffect(path, body) === 'delete'
            && (await getQueued(scopeId)).some(r => ['move', 'new'].includes(fileEffect(r.path, r.bodyString)));
        if (!held) return send(path, method, body, options, scopeId);
        const res = await enqueue(path, method, body, options, scopeId);
        if (!res.ok) return res;
        const message = 'Not deleted yet: a move or a new file is still waiting to be sent, and the delete goes out after it.';
        return new Response(JSON.stringify({ ...await res.json(), message, delete_waits: true }), { status: res.status });
    };
}

/** Returns attemptReconciliation(): call it on the browser's online event and on every maintenance tick. */
export function createOutboxSync({
    getState, setState, activeWorkspace, countOutbox, drain, networkManager, log = () => {},
    onReconciled = () => {}, now = () => Date.now(), retryMs = ONLINE_DRAIN_RETRY_MS,
}) {
    let lastFailure = -Infinity;

    // One drain of the active workspace's outbox. True when it should be tried again only after a wait.
    const drainOnce = async () => {
        const ws = activeWorkspace();
        setState({ isReconciling: true });
        let retryLater = false;
        try {
            const result = await drain(ws);
            retryLater = RETRY_LATER.has(result?.status);
        } catch (_) {
            setState({ isOffline: true });
            retryLater = true;
        } finally {
            setState({ isReconciling: false });
        }
        const remaining = await countOutbox(ws);
        setState({ outboxCount: remaining });
        if (remaining === 0) {
            log('Outbox fully reconciled.', 'success');
            onReconciled(ws);
        }
        return retryLater;
    };

    return async function attemptReconciliation() {
        const state = getState();
        if (!state || state.isReconciling) return;
        if (state.isOffline) {
            await networkManager.check(async () => {
                setState({ isOffline: false });
                log('Network stability verified. Beginning outbox reconciliation...', 'info');
                if (await drainOnce()) lastFailure = now();
            });
            return;
        }
        networkManager.reset();
        if (now() - lastFailure < retryMs) return;
        const pending = await countOutbox(activeWorkspace());
        if (!pending) return;
        log(`Sending ${pending} queued edit(s)...`, 'info');
        if (await drainOnce()) lastFailure = now();
    };
}
