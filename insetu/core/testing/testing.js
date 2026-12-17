/**
 * Tests tab component (<insetu-core-testing>) and declarative 'testing' ExtensionRegistry registration.
 */
import { html, repeat } from 'lit';
import { InSetuElement } from '/static/extensions/system/insetu_element.js';
import { sharedStyles } from '/static/extensions/system/insetu_sdk.js';
import { TestingStore, formatComparisonOneLiner, formatRunCardModel } from '/static/extensions/testing/testing_store.js';
import { InSetuTestRunCard, InSetuTestingBridgeRuns, InSetuTestingSessionRuns, TEST_RUN_ENTITY_ACTIONS, TEST_RUN_SURFACE_FILTERS } from '/static/extensions/testing/testing_card.js';

export { TestingStore, formatComparisonOneLiner, formatRunCardModel, InSetuTestRunCard, InSetuTestingBridgeRuns, InSetuTestingSessionRuns, TEST_RUN_ENTITY_ACTIONS, TEST_RUN_SURFACE_FILTERS };

export class InSetuCoreTesting extends InSetuElement {
    static get extensionName() { return 'testing'; }
    static properties = {
        runs: { type: Array },
        selectedRunId: { type: String },
        activeLogByRun: { type: Object },
        compareByRun: { type: Object },
        approvalPrompt: { type: Object },
        filterRepo: { type: String },
        filterPinned: { type: Boolean },
        filterPartial: { type: Boolean },
        commandsByRepo: { type: Object },
        selectedCommand: { type: String },
    };
    static styles = [sharedStyles];

    constructor() {
        super();
        this.runs = [];
        this.selectedRunId = null;
        this.activeLogByRun = {};
        this.compareByRun = {};
        this.approvalPrompt = null;
        this.filterRepo = '';
        this.filterPinned = false;
        this.filterPartial = false;
        this.commandsByRepo = {};
        this.selectedCommand = 'unit';
        this._stopFollowLog = null;
    }

    connectedCallback() {
        super.connectedCallback();
        this.bindStore(TestingStore, s => ({
            runs: s.runs || [],
            selectedRunId: s.selectedRunId,
            activeLogByRun: s.activeLogByRun || {},
            compareByRun: s.compareByRun || {},
            approvalPrompt: s.approvalPrompt || null,
            filterRepo: s.filterRepo || '',
            filterPinned: Boolean(s.filterPinned),
            filterPartial: Boolean(s.filterPartial),
            commandsByRepo: s.commandsByRepo || {},
            selectedCommand: s.selectedCommand || 'unit',
        }), { autoFetch: () => TestingStore.getState().fetchRuns() });
    }

    updated(changed) {
        super.updated(changed);
        if (changed.has('filterRepo') && this.filterRepo) TestingStore.getState().fetchCommands(this.filterRepo);
        if (changed.has('selectedRunId') || changed.has('runs')) {
            const run = this.selectedRunId ? (this.runs || []).find(r => r.run_id === this.selectedRunId) : null;
            const shouldFollow = Boolean(run && !run.finished_at && run.status === 'running');
            if (changed.has('selectedRunId')) {
                if (this._stopFollowLog) { this._stopFollowLog(); this._stopFollowLog = null; this._followingRunId = null; }
                if (this.selectedRunId && !shouldFollow) {
                    TestingStore.getState().readLogPage(this.selectedRunId, 0);
                }
            }
            if (shouldFollow && this._followingRunId !== run.run_id) {
                if (this._stopFollowLog) { this._stopFollowLog(); }
                this._followingRunId = run.run_id;
                this._stopFollowLog = TestingStore.getState().followLog(run.run_id);
            } else if (!shouldFollow && this._stopFollowLog) {
                this._stopFollowLog();
                this._stopFollowLog = null;
                this._followingRunId = null;
            }
        }
    }

    disconnectedCallback() {
        super.disconnectedCallback();
        if (this._stopFollowLog) { this._stopFollowLog(); this._stopFollowLog = null; }
    }

    /** The selected run opens in place of its card in the list, so its log sits under it rather than at the foot of
     * every run (a run filtered out of the list opens above it). */
    _renderDetail(selected, logState, cmpState) {
        return html`
            <sutram-surface variant="panel" padding="sm" gap="sm">
                <insetu-test-run-card .run=${selected} surface="tests_detail"></insetu-test-run-card>
                ${selected.finished_at ? html`
                    <sutram-select
                        ?flush=${true}
                        .options=${[
                            { value: '', label: 'Compare with default baseline…' },
                            ...(this.runs || [])
                                .filter(r => r.repo === selected.repo && (r.command_name || 'unit') === (selected.command_name || 'unit') && r.run_id !== selected.run_id && r.finished_at)
                                .slice(0, 15)
                                .map(r => ({ value: r.run_id, label: `${r.pinned ? '[Pinned] ' : ''}${r.run_id} (${r.status})` })),
                        ]}
                        @sutram-input-changed=${e => TestingStore.getState().fetchCompare(selected.run_id, e.detail.value).catch(() => {})}>
                    </sutram-select>
                ` : ''}
                ${cmpState ? html`
                    <sutram-label intent="highlight" .text=${formatComparisonOneLiner(cmpState) || 'No differences from baseline.'}></sutram-label>
                    ${(cmpState.newly_failing || []).length ? html`<sutram-label ?monospace=${true} intent="danger" .text=${`Newly failing: ${cmpState.newly_failing.join(', ')}`}></sutram-label>` : ''}
                    ${(cmpState.fixed || []).length ? html`<sutram-label ?monospace=${true} intent="success" .text=${`Fixed: ${cmpState.fixed.join(', ')}`}></sutram-label>` : ''}
                    ${(cmpState.still_failing || []).length ? html`<sutram-label ?monospace=${true} intent="warning" .text=${`Still failing: ${cmpState.still_failing.join(', ')}`}></sutram-label>` : ''}
                ` : ''}
                ${logState.truncated ? html`<sutram-label intent="warning" text="Showing trailing 256 KB of live log; use paging after finish for earlier output."></sutram-label>` : ''}
                <sutram-label ?monospace=${true} ?multiline=${true} .text=${logState.text || 'No log output yet.'}></sutram-label>
                <sutram-stack direction="row" gap="xs">
                    ${selected.finished_at && Number(logState.offset || 0) > 0 ? html`
                        <sutram-async-btn ?compact=${true} intent="neutral" label="Start of Log" .onClick=${() => TestingStore.getState().readLogPage(selected.run_id, 0)}></sutram-async-btn>
                    ` : ''}
                    ${selected.finished_at && Number(logState.next_offset || 0) < Number(logState.total_size || 0) ? html`
                        <sutram-async-btn ?compact=${true} intent="neutral" label="Load Next Page" .onClick=${() => TestingStore.getState().readLogPage(selected.run_id, logState.next_offset || 0)}></sutram-async-btn>
                    ` : ''}
                    <sutram-btn ?compact=${true} intent="neutral" icon="x" label="Close Log" @click=${() => TestingStore.setState({ selectedRunId: null })}></sutram-btn>
                </sutram-stack>
            </sutram-surface>
        `;
    }

    render() {
        const repos = this.ecosystem?.allRepos || [];
        const visibleRuns = TestingStore.getState().filterRuns(this.runs, {
            repo: this.filterRepo,
            pinned: this.filterPinned,
            partial: this.filterPartial,
        });
        const selected = (this.runs || []).find(r => r.run_id === this.selectedRunId) || null;
        const logState = selected ? (this.activeLogByRun?.[selected.run_id] || {}) : {};
        const cmpState = selected ? (this.compareByRun?.[selected.run_id] || selected.comparison || null) : null;
        const commands = this.filterRepo ? (this.commandsByRepo?.[this.filterRepo] || []) : [];
        // The pick made for another repository may not exist here; until this one's profiles arrive, run 'unit'.
        const command = commands.some(c => c.name === this.selectedCommand) ? this.selectedCommand : 'unit';

        return html`
            <sutram-view titleText="Tests">
                <sutram-stack direction="row" align="center" gap="sm" padding="sm" ?wrap=${true}>
                    <sutram-select
                        ?flush=${true}
                        .value=${this.filterRepo}
                        .options=${[{ value: '', label: 'All Repositories' }, ...repos.map(r => ({ value: r, label: r }))]}
                        @sutram-input-changed=${e => TestingStore.setState({ filterRepo: e.detail.value })}>
                    </sutram-select>
                    ${commands.length > 1 ? html`
                        <sutram-select
                            ?flush=${true}
                            .value=${command}
                            .options=${commands.map(c => ({ value: c.name, label: c.local ? `${c.name} (local)` : c.name }))}
                            @sutram-input-changed=${e => TestingStore.setState({ selectedCommand: e.detail.value })}>
                        </sutram-select>
                    ` : ''}
                    <sutram-pill ?compact=${true} labelText="Pinned" ?active=${this.filterPinned} @sutram-pill-toggled=${() => TestingStore.setState({ filterPinned: !this.filterPinned })}></sutram-pill>
                    <sutram-pill ?compact=${true} labelText="Partial" ?active=${this.filterPartial} @sutram-pill-toggled=${() => TestingStore.setState({ filterPartial: !this.filterPartial })}></sutram-pill>
                    <sutram-async-btn
                        ?compact=${true}
                        intent="primary"
                        icon="play"
                        label="Run Tests"
                        .onClick=${() => TestingStore.getState().startRun(
                            TestingStore.getState().runPayloadFor(this.filterRepo, repos, command)
                        )}>
                    </sutram-async-btn>
                </sutram-stack>

                ${this.approvalPrompt ? html`
                    <sutram-surface variant="tinted" intent="warning" padding="sm" gap="xs">
                        <strong>Approve Test Command (${this.approvalPrompt.repo})</strong>
                        <sutram-label ?monospace=${true} .text=${this.approvalPrompt.suggestion?.template || ''}></sutram-label>
                        <sutram-stack direction="row" gap="xs">
                            <sutram-async-btn
                                ?compact=${true}
                                intent="success"
                                icon="check"
                                label="Approve Command"
                                .onClick=${() => TestingStore.getState().approveCommand(
                                    this.approvalPrompt.repo,
                                    this.approvalPrompt.suggestion?.command_name || this.approvalPrompt.command_name || 'unit',
                                    this.approvalPrompt.suggestion?.template || ''
                                )}>
                            </sutram-async-btn>
                            <sutram-btn ?compact=${true} intent="neutral" label="Dismiss" @click=${() => TestingStore.setState({ approvalPrompt: null })}></sutram-btn>
                        </sutram-stack>
                    </sutram-surface>
                ` : ''}

                <sutram-stack direction="col" gap="sm" padding="sm">
                    ${selected && !visibleRuns.includes(selected) ? this._renderDetail(selected, logState, cmpState) : ''}
                    ${visibleRuns.length === 0 ? html`
                        <sutram-empty-state icon="flask-conical" text="No test runs match the current filters."></sutram-empty-state>
                    ` : repeat(visibleRuns, r => r.run_id, r => r === selected ? this._renderDetail(selected, logState, cmpState) : html`
                        <insetu-test-run-card .run=${r} surface="tests_list"></insetu-test-run-card>
                    `)}
                </sutram-stack>

            </sutram-view>
        `;
    }
}
if (!customElements.get('insetu-core-testing')) {
    customElements.define('insetu-core-testing', InSetuCoreTesting);
}

window.ExtensionRegistry.registerExtension('testing', {
    name: 'Test Runner',
    version: '1.0.0',
    offline_mode: 'read_only',
    entityActions: TEST_RUN_ENTITY_ACTIONS,
    layoutSlots: [
        {
            slot: 'slots:sub-navigation',
            targetParent: 'ctrl',
            id: 'tests',
            label: 'Tests',
            icon: 'flask-conical',
            intent: 'primary',
            order: 10,
            component: 'insetu-core-testing',
        },
    ],
});
