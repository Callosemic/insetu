// The Commit & Push window (git:push) for the Git extension: the targets, their changelogs and the commit message.
// Split from ext_git.js (Dec 12); ext_git.js imports it. It reads and writes the Git store by name, as git_branch_ui.js does.
import { html } from 'lit';
import { InSetuElement, sharedStyles } from '/static/extensions/system/insetu_sdk.js';

const Git = () => window.inSetu.stores.Git;

export class InSetuGitPushProjection extends InSetuElement {
    static get extensionName() { return 'git'; }
    static properties = {
        currentPushRepo: { type: String },
        currentPushDiffFile: { type: String },
        currentPushTargets: { type: Array },
        pushChangelogs: { type: Array },
        gitPushMessage: { type: String }
    };
    static styles = [sharedStyles];
    constructor() {
        super();
        const st = Git().getState();
        this.currentPushRepo = st.currentPushRepo || '';
        this.currentPushDiffFile = st.currentPushDiffFile || '';
        this.currentPushTargets = st.currentPushTargets || [];
        this.pushChangelogs = st.pushChangelogs || [];
        this.gitPushMessage = st.gitPushMessage || '';
    }
    connectedCallback() {
        super.connectedCallback();
        this.subscribe(
            Git(),
            state => ({
                currentPushRepo: state.currentPushRepo || '',
                currentPushDiffFile: state.currentPushDiffFile || '',
                currentPushTargets: state.currentPushTargets || [],
                pushChangelogs: state.pushChangelogs || [],
                gitPushMessage: state.gitPushMessage || ''
            }),
            (slice) => {
                this.currentPushRepo = slice.currentPushRepo;
                this.currentPushDiffFile = slice.currentPushDiffFile;
                this.currentPushTargets = slice.currentPushTargets;
                this.pushChangelogs = slice.pushChangelogs;
                this.gitPushMessage = slice.gitPushMessage;
            }
        );
    }
    _getPushAction() {
        let pushedLabel = '';
        return this.api.bindJobAction('git/push', () => {
            const msg = (this.gitPushMessage || '').trim();
            const repo = (this.currentPushRepo || '').trim();
            const diffFile = this.currentPushDiffFile || '';
            const targets = Array.isArray(this.currentPushTargets) && this.currentPushTargets.length > 0
                ? this.currentPushTargets
                : (repo ? [{ repo, diff_file: diffFile }] : []);
            if (!msg) throw new Error("Please enter a commit message.");
            if (targets.length === 0) throw new Error("Repository context missing.");
            pushedLabel = Array.from(new Set(targets.map(t => t.repo))).join(', ');
            if (window.Sutram?.stores?.Layout) window.Sutram.stores.Layout.getState().closeWindow('git:push');
            if (window.inSetu?.stores?.Selection) {
                window.inSetu.stores.Selection.getState().clearSelection();
            }
            return { repo: targets[0].repo, message: msg, diff_file: targets[0].diff_file, targets };
        }, {
            onProgress: (progressMsg) => {
                if (this.ui && this.ui.setGlobalStatus) this.ui.setGlobalStatus(`${progressMsg || "Pushing to remote..."}`, null);
            },
            onComplete: async (statusData) => {
                alert(`Successfully pushed ${pushedLabel}!\n\n${statusData.message}`, 'success');
            },
            onError: (err) => alert(`Push failed:\n\n${err.message}`, 'danger')
        });
    }
    render() {
        const selectValue = this.pushChangelogs.some(cl => cl.title === this.gitPushMessage) ? this.gitPushMessage : '';
        return html`
            <sutram-view>
                <sutram-stack direction="col" gap="md">
                    ${this.currentPushTargets && this.currentPushTargets.length > 1 ? html`
                        <sutram-surface variant="panel" padding="sm" gap="xs">
                            <strong>Selected Diff Buckets (${this.currentPushTargets.length}):</strong>
                            <sutram-stack direction="row" gap="xs" ?wrap=${true}>
                                ${this.currentPushTargets.map(t => html`
                                    <sutram-tag text="[${t.repo}] ${new this.utils.InSetuURI(t.diff_file || '').basename}" intent="highlight"></sutram-tag>
                                `)}
                            </sutram-stack>
                        </sutram-surface>
                    ` : ''}
                    <sutram-select 
                        label="Recent Changelogs"
                        .value=${selectValue}
                        .options=${[{ value: '', label: '-- Type a custom message below --' }, ...this.pushChangelogs.map(cl => ({ value: cl.title, label: cl.title }))]}
                        @sutram-input-changed=${(e) => Git().setState({ gitPushMessage: e.detail.value })}>
                    </sutram-select>
                    <sutram-textarea  
                        label="Commit Message"
                        placeholder="Enter commit message..."
                        .value=${this.gitPushMessage}
                        @sutram-input-changed=${(e) => Git().setState({ gitPushMessage: e.detail.value })}>
                    </sutram-textarea>
                </sutram-stack>
                <sutram-btn slot="footer" intent="neutral" icon="x" label="Cancel" @click=${() => {
                    if (window.Sutram?.stores?.Layout) window.Sutram.stores.Layout.getState().closeWindow('git:push');
                }}></sutram-btn>
                <sutram-async-btn slot="footer" icon="send" label="Execute Push" intent="primary" .onClick=${this._getPushAction()}></sutram-async-btn>
            </sutram-view>
        `;
    }
}
customElements.define('insetu-git-push-projection', InSetuGitPushProjection);
