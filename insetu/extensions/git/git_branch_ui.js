// Branch and remote UI for the Git tab: switching branches, following the remote's default, connecting a remote.
// Plan: docs/plans/2026-12-11-branch-identity.md. Each function takes the git control element as `host`.
import { html } from 'lit';

const Git = () => window.inSetu.stores.Git;

export async function checkoutBranch(host, repo, branch, createNew = false) {
    const action = host.api.bindJobAction('git/checkout', { repo, branch, create_new: createNew }, {
        onComplete: (statusData) => {
            alert(`✅ Checkout successful for ${repo}\n\n${statusData.message}`);
            Git().setState({ branchModalOpen: false });
            Git().getState().fetchStatus();
        },
        onError: (err) => alert(`❌ Checkout failed for ${repo}\n\n${err.message}`)
    });
    try { await action(); } catch(e) {}
}
export function connectRemoteAction(host, resolution = null) {
    return host.api.bindJobAction('git/remote/add', () => {
        const repo = host.activeRemoteRepo;
        const url = (host.remoteUrlInput || '').trim();
        if (!url) throw new Error("Please enter a valid Git URL.");
        const publish_as = (host.publishAsInput || '').trim() || null;
        return { repo, url, resolution, publish_as };
    }, {
        onComplete: (statusData) => {
            Git().setState({ remoteModalOpen: false, remoteConflict: false });
            alert(`✅ Remote connected and pushed successfully!\n\n${statusData.message}`);
            Git().getState().fetchStatus();
        },
        onError: (err) => {
            if (err.message.includes('fetch first') || err.message.includes('contains work that you do not have locally') || err.message.includes('non-fast-forward') || err.message.includes('branch tip is behind') || err.message.includes('Updates were rejected')) {
                Git().setState({ remoteConflict: true });
            } else {
                alert(`❌ Failed to connect remote for ${host.activeRemoteRepo}\n\n${err.message}`);
            }
        }
    });
}
export async function trackDefault(host, repo) {
    const target = host.reposStatus[repo]?.remote_default;
    const action = host.api.bindJobAction('git/branch/track_default', { repo }, {
        onComplete: (statusData) => {
            alert(`✅ ${statusData.message}`);
            Git().getState().fetchStatus();
        },
        onError: (err) => alert(`❌ Could not switch ${repo}${target ? ` to ${target}` : ''}\n\n${err.message}`)
    });
    try { await action(); } catch(e) {}
}
// The warning names what deleting loses, so the person checks before saying yes (your call, 2026-12-11).
export function staleBranchWarning(status, branch) {
    const stale = (status?.stale_branches || []).find(s => s.branch === branch) || {};
    const current = status?.current || 'the current branch';
    const unmerged = stale.unmerged || [];
    const up = stale.upstream ? `${stale.upstream.remote}/${stale.upstream.branch}` : 'its upstream';
    if (!unmerged.length) {
        return `⚠️ Check before deleting.\n\n'${branch}' tracked ${up}, which no longer exists, and every commit on it is already on '${current}'.\n\nDelete local '${branch}'?`;
    }
    const shown = unmerged.slice(0, 8).join('\n') + (unmerged.length > 8 ? `\n…and ${unmerged.length - 8} more` : '');
    return `⚠️ Check before deleting.\n\n'${branch}' has ${unmerged.length} commit${unmerged.length === 1 ? '' : 's'} that '${current}' does not have:\n\n${shown}\n\nLook at them first (git log ${current}..${branch}). After deleting, only the reflog can bring them back.\n\nDelete anyway?`;
}
// With no branch named (the card's action), each stale branch is offered in turn, so keeping one never hides the rest.
export async function deleteStale(host, repo, branch) {
    if (branch === undefined) {
        for (const stale of (host.reposStatus[repo]?.stale_branches || [])) await deleteStale(host, repo, stale.branch);
        return;
    }
    const status = host.reposStatus[repo];
    if (!confirm(staleBranchWarning(status, branch))) return;
    // Confirm exactly the commits the warning showed; the server refuses if the branch has changed since.
    const shownUnmerged = (status?.stale_branches || []).find(s => s.branch === branch)?.unmerged || [];
    const action = host.api.bindJobAction('git/branch/delete_stale', { repo, branch, confirm_unmerged: shownUnmerged }, {
        onComplete: (statusData) => {
            // The server re-checks: commits that appeared since the warning was shown stop the delete.
            alert(`${statusData.artifact?.needs_confirmation ? '⚠️' : '✅'} ${statusData.message}`);
            Git().getState().fetchStatus();
        },
        onError: (err) => alert(`❌ Could not delete ${branch} in ${repo}\n\n${err.message}`)
    });
    try { await action(); } catch(e) {}
}
// Refreshes remote branches when the Git tab comes on screen; the server skips any fetched in the last few minutes.
// One refresh at a time per workspace: a job left behind by a workspace switch never reports back, so it cannot block.
export async function refreshRemotes(host, { force = false } = {}) {
    const workspace = window.inSetu?.utils?.getActiveWorkspace?.() ?? null;
    // Status is read first, so its keys are the repositories this tab shows; with none, there is nothing to refresh.
    const repos = Object.keys(Git().getState().reposStatus || {});
    // A refresh started in another workspace never reports back after the switch, so its hold is dropped here.
    if (host._remoteRefreshWorkspace !== undefined && host._remoteRefreshWorkspace !== workspace) host._remoteRefreshWorkspace = undefined;
    if (!repos.length || host._remoteRefreshWorkspace === workspace) return;
    host._remoteRefreshWorkspace = workspace;
    const done = () => { if (host._remoteRefreshWorkspace === workspace) host._remoteRefreshWorkspace = undefined; };
    const action = host.api.bindJobAction('git/remotes/refresh', force ? { repos, force } : { repos }, {
        onComplete: (statusData) => {
            done();
            const results = Object.entries(statusData.artifact?.repos || {});
            const failed = results.filter(([, r]) => String(r).startsWith('error')).map(([repo]) => repo);
            if (failed.length && window.inSetu?.ui?.setGlobalStatus) {
                window.inSetu.ui.setGlobalStatus(`⚠️ Could not reach the remote for ${failed.join(', ')}`, 8000, true);
            }
            if (results.some(([, r]) => r === 'refreshed')) Git().getState().fetchStatus();
        },
        onError: done
    });
    try { await action(); } catch(e) { done(); }
}
export function branchOptions(status) {
    // Local branches, then remote branches not checked out here (checking one out creates a tracking branch).
    const local = status?.branches || [];
    const remoteOnly = (status?.remote_branches || []).filter(b => !local.includes(b));
    return [
        { value: '', label: '-- Select Branch --' },
        ...local.map(b => ({ value: b, label: b })),
        ...remoteOnly.map(b => ({ value: b, label: `${b} (remote)` }))
    ];
}
export function renderBranchModal(host) {
    return host.branchModalOpen ? html`
        <sutram-modal ?open=${true} titleText="Branch Management: ${host.activeRepo}" @sutram-modal-closed=${(e) => { if (e.target === e.currentTarget) Git().setState({ branchModalOpen: false }); }}>
            <sutram-stack slot="body" direction="col" gap="md">
                <sutram-select 
                    label="Switch to Existing Branch"
                    .value=""
                    .options=${branchOptions(host.reposStatus[host.activeRepo])}
                    @sutram-input-changed=${(e) => {
                        if (e.detail.value) checkoutBranch(host, host.activeRepo, e.detail.value, false);
                    }}>
                </sutram-select>
                <sutram-stack direction="row" align="end" gap="sm">
                    <sutram-input label="Create New Branch" placeholder="new-feature-branch" .value=${host.newBranchName} @sutram-input-changed=${e => Git().setState({ newBranchName: e.detail.value })} ?flush=${true} ?grow=${true}></sutram-input>
                    <sutram-btn intent="success" icon="plus" label="Create & Switch" @click=${() => {
                        if (host.newBranchName) checkoutBranch(host, host.activeRepo, host.newBranchName, true);
                    }}></sutram-btn>
                </sutram-stack>
            </sutram-stack>
        </sutram-modal>
    ` : '';
}
export function renderRemoteModal(host) {
    return host.remoteModalOpen ? html`
        <sutram-modal ?open=${true} titleText="Connect Remote: ${host.activeRemoteRepo}" @sutram-modal-closed=${(e) => { if (e.target === e.currentTarget) Git().setState({ remoteModalOpen: false }); }}>
            <sutram-stack slot="body" direction="col" gap="sm">
                ${host.remoteConflict ? html`
                    <sutram-surface variant="tinted" intent="danger" padding="md" gap="sm">
                        <sutram-stack direction="row" align="center" gap="xs">
                            <sutram-icon name="alert-triangle" size="md" intent="danger"></sutram-icon>
                            <h4>Remote Contains Unmerged Work</h4>
                        </sutram-stack>
                        <sutram-label text="The repository you created on GitHub likely has an initial README or License file. Git rejected the push to prevent overwriting it."></sutram-label>
                        <sutram-label text="Option 1 (Recommended): Pull those remote files down and merge them with your local code. Option 2: Force push your local code, completely overwriting whatever is currently on the remote."></sutram-label>
                    </sutram-surface>
                ` : html`
                    <sutram-stack direction="col" gap="sm">
                        <sutram-input label="Remote Git URL" placeholder="git@github.com:user/repo.git" .value=${host.remoteUrlInput} @sutram-input-changed=${e => Git().setState({ remoteUrlInput: e.detail.value })}></sutram-input>
                        <sutram-btn ?compact=${true} intent="neutral" icon="refresh-cw" label="Convert to SSH" @click=${() => {
                            const url = (host.remoteUrlInput || '').trim();
                            const match = url.match(/^https:\/\/(github\.com|gitlab\.com|bitbucket\.org)\/(.+?)(?:\.git)?\/?$/);
                            if (match) {
                                Git().setState({ remoteUrlInput: 'git@' + match[1] + ':' + match[2] + '.git' });
                            } else if (url.startsWith('https://')) {
                                alert("Could not auto-convert. Ensure it is a standard GitHub, GitLab, or Bitbucket HTTPS URL.");
                            }
                        }}></sutram-btn>
                        <sutram-input label="Publish as branch (optional)" placeholder="master becomes the remote's default, else main" .value=${host.publishAsInput} @sutram-input-changed=${e => Git().setState({ publishAsInput: e.detail.value })}></sutram-input>
                        <sutram-label text="We will set this as the 'origin' remote and publish the current branch under one name on both sides: the name above if given; otherwise a branch called master takes the remote's default branch (or main), and any other branch keeps its name. The local branch is renamed to match. Use an SSH URL to avoid headless authentication errors."></sutram-label>
                    </sutram-stack>
                `}
            </sutram-stack>
            <sutram-stack slot="footer" direction="row" gap="sm">
                ${host.remoteConflict ? html`
                    <sutram-async-btn icon="alert-triangle" label="Force Push (Overwrite)" intent="danger" ?grow=${true} .onClick=${connectRemoteAction(host, 'force')}></sutram-async-btn>
                    <sutram-async-btn icon="download" label="Pull & Merge" intent="success" ?grow=${true} .onClick=${connectRemoteAction(host, 'pull')}></sutram-async-btn>
                ` : html`
                    <sutram-btn intent="neutral" icon="x" label="Cancel" ?grow=${true} @click=${() => Git().setState({ remoteModalOpen: false })}></sutram-btn>
                    <sutram-async-btn icon="cloud" label="Connect & Push" intent="success" ?grow=${true} .onClick=${connectRemoteAction(host)}></sutram-async-btn>
                `}
            </sutram-stack>
        </sutram-modal>
    ` : '';
}
// Card actions for branch identity: follow the remote's default, and clean up a branch left behind.
export const branchEntityActions = [
    {
        targetEntity: 'repo',
        id: 'git-ctrl-track-default',
        label: (data) => {
            const status = window.inSetu?.stores?.Git?.getState?.()?.reposStatus?.[data.repoDir];
            return `Switch to ${status?.remote_default || 'default branch'}`;
        },
        icon: 'git-branch',
        intent: 'warning',
        group: 'share',
        vfsBound: true,
        order: 13,
        match: (data) => {
            if (!data?.isGitCtrl) return false;
            const status = window.inSetu?.stores?.Git?.getState?.()?.reposStatus?.[data.repoDir];
            return !!(status && status.is_git !== false && status.offer_track_default);  // the server's one rule
        },
        emitEvent: (data) => ({ name: 'insetu:git:ctrl-track-default', detail: { repoDir: data.repoDir } })
    },
    {
        targetEntity: 'repo',
        id: 'git-ctrl-delete-stale',
        label: (data) => {
            const stale = window.inSetu?.stores?.Git?.getState?.()?.reposStatus?.[data.repoDir]?.stale_branches || [];
            return stale.length > 1 ? `Clean up ${stale.length} old branches` : `Clean up ${stale[0]?.branch || 'old branch'}`;
        },
        icon: 'trash-2',
        intent: 'warning',
        group: 'tools',
        vfsBound: true,
        order: 15,
        match: (data) => {
            if (!data?.isGitCtrl) return false;
            const status = window.inSetu?.stores?.Git?.getState?.()?.reposStatus?.[data.repoDir];
            return !!(status && status.is_git !== false && (status.stale_branches || []).length > 0);
        },
        emitEvent: (data) => ({ name: 'insetu:git:ctrl-delete-stale', detail: { repoDir: data.repoDir } })  // each in turn
    }
];
