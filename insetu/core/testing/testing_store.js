/**
 * TestingStore state container, shared per-run poller, offset-based log follower/pager, and card/comparison formatters.
 */
import { createExtensionStore, InSetuURI } from '/static/extensions/system/insetu_sdk.js';

const STATUS_META = Object.freeze({
    requested: { label: 'Requested', intent: 'warning', icon: 'clock' },
    running: { label: 'Running', intent: 'primary', icon: 'loader' },
    passed: { label: 'Passed', intent: 'success', icon: 'check-circle-2' },
    failed: { label: 'Failed', intent: 'danger', icon: 'x-circle' },
    errored: { label: 'Errored', intent: 'danger', icon: 'alert-octagon' },
    timed_out: { label: 'Timed out', intent: 'warning', icon: 'clock' },
    cancelled: { label: 'Cancelled', intent: 'neutral', icon: 'slash' },
    interrupted: { label: 'Interrupted', intent: 'warning', icon: 'alert-triangle' },
    expired: { label: 'Expired', intent: 'neutral', icon: 'clock' },
});

export function formatComparisonOneLiner(comparison) {
    if (!comparison || typeof comparison !== 'object') return '';
    const nf = (comparison.newly_failing || []).length;
    const fx = (comparison.fixed || []).length;
    const sf = (comparison.still_failing || []).length;
    const parts = [];
    if (nf > 0) parts.push(`+${nf} newly failing`);
    if (fx > 0) parts.push(`${fx} fixed`);
    if (sf > 0) parts.push(`${sf} still failing`);
    return parts.join(', ');
}

export function formatRunCardModel(run) {
    if (!run || typeof run !== 'object') return {};
    const status = String(run.status || 'requested');
    const meta = STATUS_META[status] || STATUS_META.requested;
    const counts = run.counts || {};
    const res = run.result || {};
    const total = Number(counts.total ?? res.total_count ?? 0);
    const passed = Number(counts.passed ?? res.passed_count ?? 0);
    const failed = Number(counts.failed ?? res.failed_count ?? 0);
    const errors = Number(counts.errors ?? res.error_count ?? 0);
    const countStr = total > 0 ? `${passed}/${total} passed${failed ? `, ${failed} failed` : ''}${errors ? `, ${errors} errors` : ''}` : '';
    const cmpLine = formatComparisonOneLiner(run.comparison || res.comparison);
    const degradedLabel = res.degraded ? (res.label || 'no per-test results') : '';
    const targetLabel = run.target_kind === 'patch' ? 'patch' : (run.target_kind || 'working_tree');
    const descParts = [countStr, cmpLine, degradedLabel].filter(Boolean);
    return {
        runId: run.run_id || '',
        repo: run.repo || '',
        titleText: `${run.repo || 'repo'} · ${run.command_name || 'unit'} (${meta.label})`,
        descriptionText: descParts.join(' · '),
        detailText: `${targetLabel}${run.group_id ? ` · group ${run.group_id}` : ''}`,
        statusLabel: meta.label,
        intent: meta.intent,
        icon: meta.icon,
        isRequested: status === 'requested',
        isRunning: status === 'running' || !run.finished_at && status !== 'requested' && status !== 'expired',
        isFinished: Boolean(run.finished_at),
        isPartial: Boolean(run.partial),
        isPinned: Boolean(run.pinned),
        isDegraded: Boolean(res.degraded),
        groupId: run.group_id || '',
        targetKind: targetLabel,
        failures: Array.isArray(res.failures) ? res.failures : [],
    };
}

const _defaultScheduler = {
    setTimer: (fn, ms) => setTimeout(fn, ms),
    clearTimer: (id) => clearTimeout(id),
};

export const MAX_FOLLOW_LOG_CHARS = 256 * 1024;

function _upsertRun(list, run) {
    if (!run || !run.run_id) return list || [];
    const arr = Array.isArray(list) ? list : [];
    const idx = arr.findIndex(r => r && r.run_id === run.run_id);
    if (idx === -1) return [run, ...arr];
    const next = [...arr];
    next[idx] = { ...next[idx], ...run };
    return next;
}

function _patchRunInAllLists(state, runId, patch) {
    const applyPatch = (arr) => (Array.isArray(arr) ? arr.map(r => r && r.run_id === runId ? { ...r, ...patch } : r) : []);
    const nextSes = {};
    for (const [sid, list] of Object.entries(state.sessionRunsBySession || {})) {
        nextSes[sid] = applyPatch(list);
    }
    return { runs: applyPatch(state.runs), sessionRunsBySession: nextSes };
}

export const TestingStore = createExtensionStore('Testing', (() => {
    const pollers = new Map();

    return {
        runs: [],
        sessionRunsBySession: {},
        bridgeRunIds: [],
        bridgeStackKey: '',
        selectedRunId: null,
        activeLogByRun: {},
        compareByRun: {},
        approvalPrompt: null,
        filterRepo: '',
        filterPinned: false,
        filterPartial: false,
        commandsByRepo: {},
        selectedCommand: 'unit',

        resetState: () => {
            for (const entry of pollers.values()) {
                if (entry.timerId !== null) entry.scheduler.clearTimer(entry.timerId);
            }
            pollers.clear();
        },

        clearBridgeRuns: () => TestingStore.setState({ bridgeRunIds: [], bridgeStackKey: '' }),

        filterRuns: (runs, { repo = '', pinned = false, partial = false } = {}) => {
            return (Array.isArray(runs) ? runs : []).filter(r => {
                if (!r) return false;
                if (repo && r.repo !== repo) return false;
                if (pinned && !r.pinned) return false;
                if (partial && !r.partial) return false;
                return true;
            });
        },

        fetchRuns: async (repo = '') => {
            const qs = repo ? `?repo=${encodeURIComponent(repo)}` : '';
            try {
                const data = await window.inSetu.api.getJson(`testing/runs${qs}`);
                const runs = Array.isArray(data?.runs) ? data.runs : [];
                TestingStore.setState({ runs });
                return runs;
            } catch (_) {
                return [];
            }
        },

        fetchCommands: async (repo) => {
            if (!repo) return [];
            try {
                const data = await window.inSetu.api.getJson(`testing/commands?repo=${encodeURIComponent(repo)}`);
                const commands = Array.isArray(data?.commands) ? data.commands : [];
                TestingStore.setState(s => {
                    const names = commands.map(c => c.name);
                    const keep = names.includes(s.selectedCommand) ? s.selectedCommand : (names.includes('unit') ? 'unit' : (names[0] || 'unit'));
                    return { commandsByRepo: { ...(s.commandsByRepo || {}), [repo]: commands }, selectedCommand: keep };
                });
                return commands;
            } catch (_) {
                return [];
            }
        },

        runPayloadFor: (repo, repos, commandName) => {
            if (!repo) return { repos, target: 'working_tree' };
            return { repo, target: 'working_tree', command_name: commandName || 'unit' };
        },

        fetchSessionRuns: async (sessionId) => {
            if (!sessionId) return [];
            try {
                const data = await window.inSetu.api.getJson(`testing/runs?session_id=${encodeURIComponent(sessionId)}`);
                const runs = Array.isArray(data?.runs) ? data.runs : [];
                TestingStore.setState(s => ({
                    sessionRunsBySession: { ...(s.sessionRunsBySession || {}), [sessionId]: runs },
                }));
                return runs;
            } catch (_) {
                return [];
            }
        },

        fetchRunDetail: async (runId) => {
            if (!runId) return null;
            let run;
            try {
                run = await window.inSetu.api.getJson(`testing/run/${encodeURIComponent(runId)}`);
            } catch (err) {
                if (err?.status === 404) return { _notFound: true };
                throw err;
            }
            TestingStore.setState(s => {
                const nextSessionMap = { ...(s.sessionRunsBySession || {}) };
                if (run.session_id && Array.isArray(nextSessionMap[run.session_id])) {
                    nextSessionMap[run.session_id] = _upsertRun(nextSessionMap[run.session_id], run);
                }
                return { runs: _upsertRun(s.runs, run), sessionRunsBySession: nextSessionMap };
            });
            return run;
        },

        startRun: async (payload = {}) => {
            let body;
            try {
                body = await window.inSetu.api.postJson('testing/run', payload);
            } catch (err) {
                if (err?.status === 403 && err?.body?.status === 'needs_approval') {
                    TestingStore.setState({ approvalPrompt: err.body });
                    TestingStore.getState().openRunInTestsTab();
                }
                throw err;
            }
            const ids = Array.isArray(body.run_ids) ? body.run_ids : (body.run_id ? [body.run_id] : []);
            if (ids[0]) TestingStore.setState({ selectedRunId: ids[0], approvalPrompt: null });
            for (const id of ids) {
                await TestingStore.getState().fetchRunDetail(id).catch(() => {});
            }
            return body;
        },

        startRequestedRun: async (runId) => {
            return await TestingStore.getState().startRun({ run_id: runId });
        },

        stopRun: async (runId) => {
            const body = await window.inSetu.api.postJson('testing/stop', { run_id: runId });
            await TestingStore.getState().fetchRunDetail(runId).catch(() => {});
            return body;
        },

        setPinned: async (runId, pinned) => {
            let body;
            try {
                body = await window.inSetu.api.postJson('testing/pin', { run_id: runId, pinned: Boolean(pinned) });
            } catch (err) {
                window.inSetu?.ui?.setGlobalStatus?.(err?.body?.error || err?.message || 'Pin failed', 4000, true);
                throw err;
            }
            TestingStore.setState(s => _patchRunInAllLists(s, runId, { pinned: body.pinned ? 1 : 0 }));
            return body;
        },

        fetchCompare: async (runId, baselineRunId = '') => {
            const payload = baselineRunId ? { run_id: runId, baseline_run_id: baselineRunId } : { run_id: runId };
            const body = await window.inSetu.api.postJson('testing/compare', payload);
            TestingStore.setState(s => ({ compareByRun: { ...(s.compareByRun || {}), [runId]: body } }));
            return body;
        },

        fetchRunText: async (runId) => {
            const body = await window.inSetu.api.getJson(`testing/run/${encodeURIComponent(runId)}/text`);
            return body?.text ?? '';
        },

        copyRunForChat: async (runId) => {
            const text = await window.inSetu.utils.copyTextFromPromise(() => TestingStore.getState().fetchRunText(runId));
            window.inSetu?.ui?.setGlobalStatus?.('Copied test run summary!', 2000);
            return text;
        },

        fetchFullLog: async (runId) => {
            const parts = [];
            let offset = 0;
            for (;;) {
                const chunk = await TestingStore.getState().readLogChunk(runId, offset, 262144);
                if (chunk.failed) throw new Error('Could not read the test log.');
                parts.push(chunk.text);
                if (chunk.next_offset <= offset || chunk.next_offset >= chunk.total_size) break;
                offset = chunk.next_offset;
            }
            return parts.join('');
        },

        copyRunLog: async (runId) => {
            const text = await window.inSetu.utils.copyTextFromPromise(() => TestingStore.getState().fetchFullLog(runId));
            window.inSetu?.ui?.setGlobalStatus?.('Copied full test log!', 2000);
            return text;
        },

        readLogChunk: async (runId, offset = 0, maxBytes = 65536) => {
            try {
                const body = await window.inSetu.api.getJson(
                    `testing/run/${encodeURIComponent(runId)}/log?offset=${Number(offset)}&max_bytes=${Number(maxBytes)}`
                );
                return {
                    text: String(body?.text || ''),
                    next_offset: Number(body?.next_offset ?? offset),
                    total_size: Number(body?.total_size ?? 0),
                    failed: false,
                };
            } catch (_) {
                return { text: '', next_offset: Number(offset), total_size: null, failed: true };
            }
        },

        readLogPage: async (runId, offset = 0, maxBytes = 65536) => {
            const chunk = await TestingStore.getState().readLogChunk(runId, offset, maxBytes);
            TestingStore.setState(s => {
                const prev = s.activeLogByRun?.[runId] || {};
                const total = chunk.failed ? (prev.total_size || 0) : chunk.total_size;
                return {
                    activeLogByRun: {
                        ...(s.activeLogByRun || {}),
                        [runId]: { text: chunk.failed ? (prev.text || '') : chunk.text, offset: Number(offset), next_offset: chunk.next_offset, total_size: total },
                    },
                };
            });
            return chunk;
        },

        followLog: (runId, { scheduler = _defaultScheduler, intervalMs = 500 } = {}) => {
            let stopped = false;
            let offset = 0;
            let accumulated = '';
            let truncated = false;
            const appendChunk = (chunk) => {
                if (chunk.text) {
                    accumulated += chunk.text;
                    if (accumulated.length > MAX_FOLLOW_LOG_CHARS) {
                        accumulated = accumulated.slice(-MAX_FOLLOW_LOG_CHARS);
                        truncated = true;
                    }
                }
                offset = chunk.next_offset;
                TestingStore.setState(s => {
                    const prev = s.activeLogByRun?.[runId] || {};
                    const total = chunk.failed ? (prev.total_size || 0) : chunk.total_size;
                    return {
                        activeLogByRun: {
                            ...(s.activeLogByRun || {}),
                            [runId]: { text: accumulated, offset: 0, next_offset: offset, total_size: total, truncated },
                        },
                    };
                });
            };
            const onPollTick = async (detail) => {
                if (stopped) return;
                const chunk = await TestingStore.getState().readLogChunk(runId, offset);
                if (stopped) return;
                appendChunk(chunk);
                if (detail && Number(detail.finished_at || 0) > 0) {
                    let guard = 0;
                    let last = chunk;
                    while (!stopped && !last.failed && last.next_offset < last.total_size && guard++ < 16) {
                        const prevOff = offset;
                        last = await TestingStore.getState().readLogChunk(runId, offset);
                        if (stopped) break;
                        appendChunk(last);
                        if (last.next_offset <= prevOff) break;
                    }
                    stopped = true;
                    unsubPoll();
                }
            };
            const unsubPoll = TestingStore.getState().subscribeRunPolling(runId, { scheduler, intervalMs, onDetail: onPollTick });
            return () => {
                stopped = true;
                unsubPoll();
            };
        },

        approveCommand: async (repo, commandName, template) => {
            const body = await window.inSetu.api.postJson('testing/approve', { repo, command_name: commandName, template });
            TestingStore.setState({ approvalPrompt: null });
            return body;
        },

        startPatchRunFromBridge: async () => {
            const bStore = window.inSetu?.stores?.Bridge?.getState?.();
            const patchText = bStore?.getCompiledPayload?.() || '';
            if (!patchText.trim()) throw new Error('No active patch cells to test.');
            const payload = { target: 'patch', patch_text: patchText };
            if (bStore?.sourceSessionId) payload.session_id = bStore.sourceSessionId;
            const res = await TestingStore.getState().startRun(payload);
            const ids = Array.isArray(res?.run_ids) ? res.run_ids : (res?.run_id ? [res.run_id] : []);
            if (ids.length > 0) TestingStore.setState({ bridgeRunIds: ids, bridgeStackKey: patchText });
            return res;
        },

        startPostApplyRunFromBridge: async (touchedFiles = []) => {
            const repos = [];
            for (const fp of (touchedFiles || [])) {
                try {
                    const u = new InSetuURI(fp);
                    if (u.scheme === 'vfs' && u.repo && !repos.includes(u.repo)) repos.push(u.repo);
                } catch (_) {}
            }
            if (repos.length === 0) throw new Error('No repository files were touched to test.');
            const bStore = window.inSetu?.stores?.Bridge?.getState?.();
            const payload = repos.length > 1 ? { repos, target: 'working_tree' } : { repo: repos[0], target: 'working_tree' };
            if (bStore?.sourceSessionId) payload.session_id = bStore.sourceSessionId;
            const res = await TestingStore.getState().startRun(payload);
            const ids = Array.isArray(res?.run_ids) ? res.run_ids : (res?.run_id ? [res.run_id] : []);
            if (ids.length > 0) TestingStore.setState({ bridgeRunIds: ids, bridgeStackKey: `post:${repos.join(',')}` });
            return res;
        },

        openRunInTestsTab: (runId) => {
            if (runId) TestingStore.setState({ selectedRunId: runId });
            window.inSetu?.ui?.openSlot?.('testing:tests');
        },

        subscribeRunPolling: (runId, { scheduler = _defaultScheduler, intervalMs = 1500, onDetail = null } = {}) => {
            if (!runId) return () => {};
            const startEpoch = TestingStore._scopeEpoch;
            let entry = pollers.get(runId);
            if (!entry) {
                entry = { count: 0, timerId: null, scheduler, intervalMs, baseIntervalMs: intervalMs, failures: 0, listeners: new Set() };
                pollers.set(runId, entry);
                const tick = async () => {
                    const cur = pollers.get(runId);
                    if (!cur || cur.count <= 0 || TestingStore._scopeEpoch !== startEpoch) return;
                    let detail = null;
                    try {
                        detail = await TestingStore.getState().fetchRunDetail(runId);
                        if (detail === undefined || detail?._notFound) {
                            cur.timerId = null;
                            pollers.delete(runId);
                            return;
                        }
                        cur.failures = 0;
                        for (const fn of Array.from(cur.listeners)) {
                            await fn(detail);
                        }
                    } catch (_) {
                        cur.failures += 1;
                    }
                    const after = pollers.get(runId);
                    if (!after || after.count <= 0 || TestingStore._scopeEpoch !== startEpoch) return;
                    if (detail && Number(detail.finished_at || 0) > 0) {
                        after.timerId = null;
                        pollers.delete(runId);
                        return;
                    }
                    const delay = after.failures > 0
                        ? Math.min(after.baseIntervalMs * Math.pow(2, after.failures), 30000)
                        : after.intervalMs;
                    after.timerId = after.scheduler.setTimer(tick, delay);
                };
                entry.timerId = scheduler.setTimer(tick, intervalMs);
            } else if (intervalMs < entry.intervalMs) {
                entry.intervalMs = intervalMs;
                entry.baseIntervalMs = intervalMs;
            }
            entry.count += 1;
            if (typeof onDetail === 'function') entry.listeners.add(onDetail);
            let released = false;
            return () => {
                if (released) return;
                released = true;
                const cur = pollers.get(runId);
                if (!cur) return;
                if (typeof onDetail === 'function') cur.listeners.delete(onDetail);
                cur.count -= 1;
                if (cur.count <= 0) {
                    if (cur.timerId !== null) cur.scheduler.clearTimer(cur.timerId);
                    pollers.delete(runId);
                }
            };
        },
    };
})());
