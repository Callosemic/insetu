// prompts.js - Tier 2 Core Prompt Library & Virtual Module Templates
import { html } from 'lit';
import { createExtensionStore, InSetuElement, NEW_FILE, sharedStyles } from '/static/extensions/system/insetu_sdk.js';
window.inSetu = window.inSetu || { stores: {}, extensions: {}, ui: {} };
const AppStore = window.inSetu.stores.App;
const syncPromptsState = window.inSetu.utils.coalescedAsync(async (forceRewarm = false) => {
    try {
        const st = PromptsStore.getState();
        const warmedSet = forceRewarm ? new Set() : new Set(st.warmedPromptUrls || []);
        const res = await window.inSetu.api.get('prompts/list?t=' + Date.now(), { cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            const cleanPrompts = data.prompts || [];
            const currentPrompts = st.prompts;
            if (JSON.stringify(currentPrompts) !== JSON.stringify(cleanPrompts)) {
                PromptsStore.setState({ prompts: cleanPrompts });
            }
            const activeWs = window.inSetu.utils.getActiveWorkspace();
            const urlsToWarm = cleanPrompts
                .filter(p => p && !p.endsWith('/.gitkeep') && !p.endsWith('/.keep'))
                .map(p => `/api/${activeWs}/prompts/resolve?file=${encodeURIComponent(p)}`)
                .filter(u => !warmedSet.has(u));
            if (urlsToWarm.length > 0 && window.inSetu?.stores?.App) {
                urlsToWarm.forEach(u => warmedSet.add(u));
                PromptsStore.setState({ warmedPromptUrls: warmedSet });
                window.inSetu.stores.App.getState().enqueueWarming(urlsToWarm);
            } else if (forceRewarm) {
                PromptsStore.setState({ warmedPromptUrls: warmedSet });
            }
            window.inSetu.events?.emit('insetu:prompts-synced', {
                prompts: cleanPrompts,
                profileDir: data.profile_dir || ".insetu/data/prompts"
            });
        }
    } catch (e) {
        console.warn("Headless prompt sync failed:", e);
    }
});

/**
 * Collects deduplicated canonical corePrompts URIs declared across active extension manifests.
 */
export function getRegisteredCorePrompts() {
    const rawList = window.ExtensionRegistry?.collectManifestField
        ? window.ExtensionRegistry.collectManifestField('corePrompts')
        : [];
    const seen = new Set();
    const coreUris = [];
    rawList.forEach(rawUri => {
        if (!rawUri || typeof rawUri !== 'string') return;
        const clean = rawUri.trim();
        if (clean && !seen.has(clean)) {
            seen.add(clean);
            coreUris.push(clean);
        }
    });
    return coreUris;
}

export const PromptsStore = createExtensionStore('Prompts', {
    prompts: [],
    warmedPromptUrls: new Set(),
    loading: false,
    searchQuery: '',
    fetchPrompts: async () => {
        PromptsStore.setState({ loading: true });
        try {
            await syncPromptsState();
        } catch (e) {
            console.error("Failed to fetch prompts:", e);
        } finally {
            PromptsStore.setState({ loading: false });
        }
    }
});

window.inSetu.stores.Prompts = PromptsStore;

export class InSetuExtPrompts extends InSetuElement {
    static get extensionName() { return 'prompts'; }
    get extName() { return 'prompts'; }
    static properties = {
        loading: { type: Boolean },
        prompts: { type: Array },
        searchQuery: { type: String },
        browsePath: { type: Array }
    };
    static styles = [sharedStyles];
    constructor() {
        super();
        this.loading = false;
        this.prompts = [];
        this.searchQuery = '';
        this.browsePath = [];
    }
    _getSubKey() {
        return this.dataset?.subId || 'prompts:prompts';
    }
    connectedCallback() {
        super.connectedCallback();
        this.subscribe(
            PromptsStore,
            state => ({
                prompts: state.prompts || [],
                loading: state.loading || false,
                searchQuery: state.searchQuery || ''
            }),
            ({ prompts, loading, searchQuery }) => {
                this.prompts = prompts;
                this.loading = loading;
                this.searchQuery = searchQuery;
            }
        );
        this.subscribe(
            AppStore,
            state => {
                const subKey = this._getSubKey();
                const tPaths = state.tabBrowsePaths || {};
                return tPaths[subKey] || tPaths['prompts:prompts'] || tPaths['prompts'] || [];
            },
            (browsePath) => {
                this.browsePath = browsePath;
            }
        );
        this.browsePath = AppStore.getState().getBrowsePath ? AppStore.getState().getBrowsePath(this._getSubKey()) : [];
        this.subscribe(AppStore, state => state.promptsForceRefreshTick, (tick) => {
            if (tick) PromptsStore.getState().fetchPrompts();
        });
        this.registerGlobalListener('insetu:context-metadata', window, (e) => {
            if (e.detail === 'ctx://contexts/prompts_context.txt') {
                e.inSetuResponses.push({
                    cat: "Prompts & State",
                    desc: "The Master Ingestion Prompt and CLI templates.",
                    displayName: 'prompts_context.txt'
                });
            }
        });

        this.registerGlobalListener('insetu:global-manifest-files', window, (e) => {
            const rawPrompts = PromptsStore.getState().prompts || [];
            if (rawPrompts.length === 0) e.inSetuResponses.push(['ctx://prompts/.gitkeep']);
            else e.inSetuResponses.push(rawPrompts);
        });
        this.registerGlobalListener('insetu:global-manifest-whitelist', window, (e) => {
            const allRepos = AppStore?.getState?.()?.allRepos || [];
            e.inSetuResponses.push([
                'ctx://prompts/',
                ...allRepos.map(r => `vfs://${r}/.insetu-data/prompts/`)
            ]);
        });
        this.registerGlobalListener('insetu:vfs-mutated', window, (e) => {
            const payload = e.detail;
            if (!payload || !payload.mutations) return;
            const touchedPrompt = payload.mutations.some(m => isPromptPath(m.filepath));
            if (touchedPrompt) syncPromptsState(true);
        });
        this.registerGlobalListener('insetu:soft-refresh', window, () => {
            syncPromptsState();
        });
        this.registerGlobalListener('sutram-sync-complete', window, () => {
            syncPromptsState();
        });
        this.registerGlobalListener('sutram:extension-registered', window, () => {
            this.requestUpdate();
        });

        PromptsStore.getState().fetchPrompts();
    }
    onWorkspaceLoad(workspaceId) {
        PromptsStore.getState().fetchPrompts();
    }
    onProjectionShown() {
        syncPromptsState();
    }
    onForceRefresh() {
        PromptsStore.getState().fetchPrompts();
    }
    static openPromptEmbedModal() {
        if (window.inSetu.ui && window.inSetu.ui.openWorkspaceBrowser) {
            const rawPrompts = PromptsStore.getState().prompts || [];
            if (rawPrompts.length === 0) {
                alert("No prompts available to embed.");
                return;
            }
            window.inSetu.ui.openWorkspaceBrowser({
                mode: 'file',
                title: 'Select Prompt to Embed',
                files: rawPrompts,
                autoDrilldown: true,
                callback: (val) => {
                    const embedString = `{{include_prompt: ${val}}}`;
                    if (window.inSetu.editor && window.inSetu.editor.insertTextAtCursor) {
                        window.inSetu.editor.insertTextAtCursor(embedString);
                    }
                }
            });
        }
    }
    _openPromptFile(fn) {
        if (!fn || !window.inSetu?.vfs?.viewSourceFile) return;
        const parsed = new this.utils.InSetuURI(fn);
        const isEditable = parsed.isEditable;
        window.inSetu.vfs.viewSourceFile(fn, isEditable, false, { previewMode: !isEditable });
    }
    render() {
        const corePromptUris = getRegisteredCorePrompts();
        const filteredCorePrompts = this.searchQuery
            ? this.utils.fuzzyFilterObjects(corePromptUris, this.searchQuery)
            : corePromptUris;
        const showCorePrompts = ((!this.browsePath || this.browsePath.length === 0) || Boolean(this.searchQuery)) && filteredCorePrompts.length > 0;

        return html`
            <sutram-view ?flush=${true} ?noScroll=${true}>
                ${this.loading ? html`
                    <sutram-surface slot="header" variant="panel" border="bottom" padding="sm">
                        <sutram-spinner text="Loading prompts..."></sutram-spinner>
                    </sutram-surface>
                ` : ''}
                <insetu-file-tree    
                    .files=${this.prompts} 
                    stripPrefix="ctx://prompts/"
                    basePath="ctx://prompts/"
                    .enableSearch=${true}
                    searchPlaceholder="Fuzzy search prompts & .templates..."
                    .searchQuery=${this.searchQuery}
                    .currentPath=${this.browsePath}
                    entityType="file:prompt"
                    @search-changed=${(e) => PromptsStore.setState({ searchQuery: e.detail?.value || '' })}
                    @card-clicked=${(e) => {
                        if (e.detail.isSource) {
                            this._openPromptFile(e.detail.filename || '');
                        }
                    }}
                    @path-changed=${(e) => AppStore.getState().setBrowsePath(e.detail.path || [], this._getSubKey())}>
                    ${showCorePrompts ? html`
                        <sutram-collapsible slot="pinned-top" titleText="Core prompts" intent="highlight" ?open=${true}>
                            <sutram-stack direction="col" gap="none">
                                ${filteredCorePrompts.map(uri => {
                                    const parsed = new this.utils.InSetuURI(uri);
                                    const displayName = parsed.filename || parsed.basename || uri;
                                    return html`
                                        <sutram-card
                                            .filename=${uri}
                                            .titleText=${displayName}
                                            .detailText=${uri}
                                            .detailSuffix=${parsed.isReadOnlyTemplate ? 'Template' : ''}
                                            descriptionText=""
                                            icon="book-open"
                                            intent="highlight"
                                            entityType="file:prompt"
                                            .entityData=${{
                                                filepath: uri,
                                                titleText: displayName,
                                                isSource: parsed.isSource,
                                                isFS: parsed.isEditable,
                                                isTemplate: parsed.isTemplate
                                            }}
                                            @card-clicked=${(e) => {
                                                e.stopPropagation();
                                                this._openPromptFile(uri);
                                            }}>
                                        </sutram-card>
                                    `;
                                })}
                            </sutram-stack>
                        </sutram-collapsible>
                    ` : ''}
                </insetu-file-tree>
            </sutram-view>
        `;
    }
}
customElements.define('insetu-ext-prompts', InSetuExtPrompts);
function _buildPromptsMenuActions(slotCfg = {}) {
    const isOffline = window.inSetu?.stores?.App?.getState()?.isOffline;
    if (isOffline) {
        return [{ label: 'Read-Only (Offline)', icon: 'lock', onClick: () => {} }];
    }
    const subKey = slotCfg?.id || 'prompts:prompts';
    const browseParts = AppStore.getState().getBrowsePath ? AppStore.getState().getBrowsePath(subKey) : [];
    const allRepos = AppStore.getState().allRepos || [];
    const isInsideRepoPrompts = browseParts.length > 0 && allRepos.includes(browseParts[0]);
    const isInsideUserTemplates = browseParts[0] === '.templates' && browseParts[1] === 'user';
    const cpPath = isInsideUserTemplates ? browseParts : browseParts.filter(p => p !== '.templates');
    const repoSubPath = isInsideRepoPrompts && browseParts.length > 1 ? browseParts.slice(1).join('/') + '/' : '';
    const prefix = isInsideRepoPrompts
        ? `vfs://${browseParts[0]}/.insetu-data/prompts/${repoSubPath}`
        : (cpPath.length > 0 ? "ctx://prompts/" + cpPath.join('/') + "/" : "ctx://prompts/");
    return [
        {
            label: 'New Folder',
            icon: 'folder-plus',
            onClick: () => {
                if (window.inSetu?.ui?.openNewFolderModal) window.inSetu.ui.openNewFolderModal(prefix);
            }
        },
        {
            label: isInsideUserTemplates ? 'New User Template' : 'New Prompt',
            icon: 'file-plus',
            onClick: () => {
                if (window.inSetu?.ui?.openNewFileModal) window.inSetu.ui.openNewFileModal(prefix);
            }
        },
        ...(!isInsideUserTemplates ? [{
            label: 'New Global User Template',
            icon: 'user-plus',
            onClick: () => {
                if (window.inSetu?.ui?.openNewFileModal) window.inSetu.ui.openNewFileModal('ctx://prompts/.templates/user/');
            }
        }] : [])
    ];
}
function isPromptPath(filepath) {
    if (!filepath) return false;
    const raw = typeof filepath === 'object' ? (filepath.src || filepath.filepath || filepath.oldPath || '') : filepath;
    const parsed = new window.inSetu.utils.InSetuURI(raw);
    if (parsed.isCompiledArtifact || parsed.basename.endsWith('_diffs.txt') || parsed.basename.endsWith('_context.txt')) {
        return false;
    }
    return (
        (parsed.scheme === 'ctx' && parsed.volume === 'prompts') ||
        parsed.isRepoPrompt ||
        parsed.isTemplate ||
        (parsed.isSharedMount && parsed.canonical.includes('/prompts/'))
    );
}

window.addEventListener('insetu:can-preview-file', (e) => {
    if (e.detail && isPromptPath(e.detail)) {
        e.inSetuResponses.push(true);
    }
});

window.addEventListener('insetu:resolve-buffer-preview', (e) => {
    const { filepath, content, isDirty } = e.detail || {};
    const hasIncludeMacro = window.inSetu?.vfs?.hasMacroSyntax
        ? window.inSetu.vfs.hasMacroSyntax(content)
        : (typeof content === 'string' && content.includes('{{'));
    if (filepath && (isPromptPath(filepath) || hasIncludeMacro)) {
        e.inSetuResponses.push((async () => {
            if (isDirty && typeof content === 'string') {
                try {
                    const postRes = await window.inSetu.api.post('prompts/resolve', { filepath, content });
                    if (postRes.ok) return await postRes.text();
                } catch (_) {}
            }
            const getRes = await window.inSetu.api.get(`prompts/resolve?file=${encodeURIComponent(filepath)}&t=${Date.now()}`, { cache: 'no-store' });
            return getRes.ok ? await getRes.text() : (content ?? '');
        })());
    }
});

window.ExtensionRegistry.registerExtension('prompts', {
    name: "Prompt Library",
    version: "2.0.0",
    offline_mode: "read_only",
    entityActions: [
        {
            targetEntity: 'prompt',
            id: 'prompt-fork-template',
            label: (data) => data?.filepath?.startsWith('ws://') ? 'Import to Local Prompts' : 'Fork to Workspace',
            icon: 'git-fork',
            intent: 'highlight',
            group: 'edit',
            vfsBound: false,
            order: 5,
            match: (data) => Boolean(data?.filepath && (data.filepath.includes('/.templates/') || data.filepath.startsWith('ws://'))),
            asyncAction: async (data) => {
                const srcUri = data.filepath;
                const isWs = srcUri.startsWith('ws://');
                const destUri = isWs
                    ? `ctx://prompts/${new window.inSetu.utils.InSetuURI(srcUri).basename}`
                    : srcUri.replace('/.templates/', '/');
                const activeWs = window.inSetu.utils.getActiveWorkspace();
                const res = await window.inSetu.api.request(`/api/${activeWs}/prompts/resolve?file=${encodeURIComponent(srcUri)}`, {}, activeWs);
                if (!res.ok) throw new Error("Failed to read prompt content.");
                const text = await res.text();
                const relDest = new window.inSetu.utils.InSetuURI(destUri).relativePath || destUri;
                await window.inSetu.sys.executeWorkspaceMutation('fs/save', {
                    filepath: destUri,
                    content: text,
                    base_hash: NEW_FILE
                }, {
                    successMessage: `Imported prompt to ${relDest}`
                });
                await syncPromptsState();
                if (window.inSetu.vfs?.viewSourceFile) {
                    window.inSetu.vfs.viewSourceFile(destUri, true);
                }
            }
        }
    ],
    customEditors: [
        {
            match: (filepath) => window.inSetu?.stores?.App?.getState()?.isOffline && isPromptPath(filepath),
            onOpen: async (filepath) => {
                const activeWs = window.inSetu.utils.getActiveWorkspace();
                const fetchUrl = `/api/${activeWs}/prompts/resolve?file=${encodeURIComponent(filepath)}`;
                try {
                    const res = await window.inSetu.api.request(fetchUrl, {}, activeWs);
                    const text = res.ok ? await res.text() : "Offline cache miss. This prompt was not pre-cached.";
                    if (window.inSetu.ui && window.inSetu.ui.viewTextBlob) {
                        const baseName = new window.inSetu.utils.InSetuURI(filepath).basename;
                        window.inSetu.ui.viewTextBlob(`[Read-Only] ${baseName}`, text, baseName);
                    }
                } catch (e) {
                    alert("Failed to load prompt offline.");
                }
            }
        }
    ],
    layoutSlots: [
        {
            slot: "slots:sub-navigation",
            targetParent: "context",
            id: "prompts",
            label: "Prompts",
            icon: "terminal",
            intent: "neutral",
            order: 3,
            menuStores: ["App"],
            menuActions: _buildPromptsMenuActions,
            component: "insetu-ext-prompts"
        }
    ]
});