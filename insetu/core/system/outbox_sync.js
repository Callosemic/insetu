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
