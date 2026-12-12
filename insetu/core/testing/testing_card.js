/**
 * Declarative test_run entity actions, surface filters, <insetu-test-run-card>, and <insetu-testing-session-runs>.
 */
import { html } from 'lit';
import { InSetuElement } from '/static/extensions/system/insetu_element.js';
import { sharedStyles } from '/static/extensions/system/insetu_sdk.js';
import { TestingStore, formatRunCardModel } from '/static/extensions/testing/testing_store.js';

export const TEST_RUN_SURFACE_FILTERS = Object.freeze({
    tests_list: {},
    tests_detail: { suppress: ['test-run-open-log'] },
    bridge: { showOnly: ['test-run-stop', 'send', 'test-run-open-log'] },
    chat_inline: { showOnly: ['test-run-stop', 'send', 'test-run-open-log', 'test-run-rerun'] },
    chat_requested: { showOnly: ['test-run-start', 'test-run-open-log'] },
});

export const TEST_RUN_ENTITY_ACTIONS = [
    {
        targetEntity: 'test_run',
        id: 'test-run-start',
        label: 'Run',
        icon: 'play',
        intent: 'success',
        group: 'tools',
        surfaced: 1,
        order: 5,
        match: (d) => d?.status === 'requested',
        asyncAction: async (d) => TestingStore.getState().startRequestedRun(d.run_id),
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-stop',
        label: 'Stop',
        icon: 'square',
        intent: 'warning',
        group: 'tools',
        surfaced: 1,
        order: 6,
        match: (d) => d?.status === 'running',
        asyncAction: async (d) => TestingStore.getState().stopRun(d.run_id),
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-copy-chat',
        label: 'Copy for chat',
        successLabel: 'Copied',
        set: 'send',
        section: 'Raw',
        icon: 'clipboard',
        intent: 'primary',
        group: 'share',
        surfaced: 2,
        order: 10,
        match: (d) => Boolean(d?.finished_at),
        asyncAction: async (d) => TestingStore.getState().copyRunForChat(d.run_id),
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-copy-log',
        label: 'Copy full log',
        successLabel: 'Copied',
        set: 'send',
        section: 'Raw',
        icon: 'file-text',
        intent: 'neutral',
        group: 'share',
        order: 11,
        match: (d) => Boolean(d?.finished_at),
        asyncAction: async (d) => TestingStore.getState().copyRunLog(d.run_id),
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-rerun',
        label: 'Run again',
        icon: 'refresh-cw',
        intent: 'primary',
        group: 'tools',
        surfaced: 2,
        order: 12,
        match: (d) => Boolean(d?.finished_at) && d?.target_kind !== 'patch',
        asyncAction: async (d) => TestingStore.getState().startRun({
            repo: d.repo,
            command_name: d.command_name || 'unit',
            target: 'working_tree',
            selection: Array.isArray(d.selection) && d.selection.length > 0 ? d.selection : undefined,
        }),
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-open-log',
        label: 'Open log',
        icon: 'file-text',
        intent: 'neutral',
        group: 'edit',
        surfaced: 3,
        order: 15,
        match: (d) => Boolean(d?.run_id),
        onClick: (d) => TestingStore.getState().openRunInTestsTab(d.run_id),
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-compare',
        label: 'Compare with…',
        icon: 'git-compare',
        intent: 'highlight',
        group: 'edit',
        order: 30,
        match: (d) => Boolean(d?.finished_at),
        asyncAction: async (d) => {
            await TestingStore.getState().fetchCompare(d.run_id);
            TestingStore.getState().openRunInTestsTab(d.run_id);
        },
    },
    {
        targetEntity: 'test_run',
        id: 'test-run-pin',
        label: (d) => d?.pinned ? 'Unpin baseline' : 'Pin as baseline',
        icon: 'pin',
        intent: 'highlight',
        group: 'file',
        order: 40,
        isActive: (d) => Boolean(d?.pinned),
        match: (d) => Boolean(d?.finished_at),
        asyncAction: async (d) => TestingStore.getState().setPinned(d.run_id, !d?.pinned),
    },
];

export class InSetuTestRunCard extends InSetuElement {
    static get extensionName() { return 'testing'; }
    static properties = {
        run: { type: Object },
        surface: { type: String },
    };
    static styles = [sharedStyles];

    constructor() {
        super();
        this.run = null;
        this.surface = 'tests_list';
        this._unsubPoll = null;
        this._polledRunId = null;
    }

    updated(changed) {
        super.updated(changed);
        if (changed.has('run')) this._syncPolling();
    }

    disconnectedCallback() {
        super.disconnectedCallback();
        if (this._unsubPoll) { this._unsubPoll(); this._unsubPoll = null; this._polledRunId = null; }
    }

    _syncPolling() {
        const nextId = (this.run?.run_id && this.run.status === 'running' && !this.run.finished_at) ? this.run.run_id : null;
        if (nextId === this._polledRunId) return;
        if (this._unsubPoll) { this._unsubPoll(); this._unsubPoll = null; }
        this._polledRunId = nextId;
        if (nextId) {
            this._unsubPoll = TestingStore.getState().subscribeRunPolling(nextId);
        }
    }

    render() {
        if (!this.run) return html``;
        const m = formatRunCardModel(this.run);
        const surfFilter = TEST_RUN_SURFACE_FILTERS[this.surface] || {};
        const entityData = { ...this.run, ...surfFilter };
        const pinAction = (window.ExtensionRegistry?.getEntityActions?.('test_run', entityData) || []).find(a => a.id === 'test-run-pin');
        const firstFailure = m.failures[0];
        return html`
            <sutram-card
                .titleText=${m.titleText}
                .descriptionText=${m.descriptionText}
                .detailText=${m.detailText}
                .icon=${m.icon}
                .intent=${m.intent}
                ?disableSelection=${true}
                selectionStoreKey="none"
                entityType="test_run"
                .entityData=${entityData}
                @card-clicked=${() => TestingStore.getState().openRunInTestsTab(m.runId)}>
                <sutram-stack slot="header-actions" direction="row" align="center" gap="xs">
                    ${m.isRequested ? html`<sutram-tag text="Requested" intent="warning"></sutram-tag>` : ''}
                    ${m.isPartial ? html`<sutram-tag text="Partial" intent="neutral"></sutram-tag>` : ''}
                    ${pinAction ? html`
                        <sutram-async-btn
                            ?compact=${true}
                            icon=${pinAction.icon}
                            intent=${pinAction.isActive?.(entityData) ? 'highlight' : 'neutral'}
                            title=${typeof pinAction.label === 'function' ? pinAction.label(entityData) : pinAction.label}
                            .onClick=${(e) => { e?.stopPropagation?.(); return pinAction.asyncAction(entityData); }}>
                        </sutram-async-btn>
                    ` : ''}
                </sutram-stack>
                ${firstFailure?.message ? html`
                    <sutram-label ?monospace=${true} ?truncate=${true} intent="danger" .text=${`${firstFailure.test_id || 'failure'}: ${firstFailure.message}`}></sutram-label>
                ` : ''}
            </sutram-card>
        `;
    }
}
if (!customElements.get('insetu-test-run-card')) {
    customElements.define('insetu-test-run-card', InSetuTestRunCard);
}

export class InSetuTestingSessionRuns extends InSetuElement {
    static get extensionName() { return 'testing'; }
    static properties = {
        sessionId: { type: String },
        runs: { type: Array },
    };
    static styles = [sharedStyles];

    constructor() {
        super();
        this.sessionId = '';
        this.runs = [];
    }

    connectedCallback() {
        super.connectedCallback();
        this.subscribe(
            TestingStore,
            s => (this.sessionId ? (s.sessionRunsBySession?.[this.sessionId] || EMPTY_RUNS) : EMPTY_RUNS),
            (runs) => { this.runs = runs; }
        );
    }

    updated(changed) {
        super.updated(changed);
        if (changed.has('sessionId')) {
            this.runs = this.sessionId ? (TestingStore.getState().sessionRunsBySession?.[this.sessionId] || EMPTY_RUNS) : EMPTY_RUNS;
            if (this.sessionId) TestingStore.getState().fetchSessionRuns(this.sessionId);
        }
    }

    render() {
        const list = Array.isArray(this.runs) ? this.runs : [];
        if (list.length === 0) return html``;
        return html`
            <sutram-stack direction="col" gap="xs">
                ${list.map(r => html`
                    <insetu-test-run-card
                        .run=${r}
                        .surface=${r.status === 'requested' ? 'chat_requested' : 'chat_inline'}>
                    </insetu-test-run-card>
                `)}
            </sutram-stack>
        `;
    }
}
const EMPTY_RUNS = Object.freeze([]);

if (!customElements.get('insetu-testing-session-runs')) {
    customElements.define('insetu-testing-session-runs', InSetuTestingSessionRuns);
}

export class InSetuTestingBridgeRuns extends InSetuElement {
    static get extensionName() { return 'testing'; }
    static properties = { runs: { type: Array } };
    static styles = [sharedStyles];
    constructor() {
        super();
        this.runs = EMPTY_RUNS;
        this._cachedIds = null;
        this._cachedRunsRef = null;
        this._cachedList = EMPTY_RUNS;
    }
    connectedCallback() {
        super.connectedCallback();
        this.subscribe(
            TestingStore,
            s => {
                const ids = s.bridgeRunIds || EMPTY_RUNS;
                if (ids.length === 0) return EMPTY_RUNS;
                if (ids === this._cachedIds && s.runs === this._cachedRunsRef) return this._cachedList;
                this._cachedIds = ids;
                this._cachedRunsRef = s.runs;
                this._cachedList = (s.runs || EMPTY_RUNS).filter(r => ids.includes(r.run_id));
                return this._cachedList;
            },
            (runs) => { this.runs = runs; }
        );
        if (window.inSetu?.stores?.Bridge) {
            this.subscribe(
                'Bridge',
                b => (b.cells || []).map(c => `${c.id}:${c.active}`).join('|'),
                () => {
                    const t = TestingStore.getState();
                    if (!t.bridgeStackKey || t.bridgeStackKey.startsWith('post:')) return;
                    const curPayload = window.inSetu.stores.Bridge.getState().getCompiledPayload?.() || '';
                    if (curPayload !== t.bridgeStackKey) t.clearBridgeRuns();
                }
            );
        }
    }
    render() {
        const list = Array.isArray(this.runs) ? this.runs : [];
        if (list.length === 0) return html``;
        return html`
            <sutram-stack direction="col" gap="xs">
                ${list.map(r => html`<insetu-test-run-card .run=${r} surface="bridge"></insetu-test-run-card>`)}
            </sutram-stack>
        `;
    }
}
if (!customElements.get('insetu-testing-bridge-runs')) {
    customElements.define('insetu-testing-bridge-runs', InSetuTestingBridgeRuns);
}
