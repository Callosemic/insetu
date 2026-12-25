"""Behavioral unit tests executing real frontend ES modules via the zero-dependency Node ESM loader (js_loader.mjs)."""

import shutil
import unittest
from pathlib import Path
from insetu.core.utils_core import execute_binary

LOADER_PATH = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()


class TestJsBehavioralUnits(unittest.TestCase):
    """Executes real inSetu frontend ES modules in Node.js to verify URI, file tree, manifest, and Bridge state machines."""

    def test_real_frontend_modules_via_node_esm_loader(self):
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")

        node_script = """
import assert from 'node:assert/strict';
import { InSetuURI, BucketAddress, InSetuElement, resolveDirectoryState } from '/static/extensions/system/insetu_sdk.js';
import { AppStore } from '/static/extensions/system/store.js';
import { buildUriFileTree } from '/static/extensions/system/components/ui_file_tree.js';
import { pruneSubsumedTargets, updateManifestState } from '/static/extensions/fs/fs.js';
import { BridgeStore } from '/static/extensions/bridge/bridge.js';

// 1. InSetuURI & BucketAddress behavioural contracts
const u = new InSetuURI('vfs://insetu/insetu/core/fs/fs.js');
assert.equal(u.scheme, 'vfs');
assert.equal(u.repo, 'insetu');
assert.equal(u.relativePath, 'insetu/core/fs/fs.js');
assert.equal(u.basename, 'fs.js');
assert.equal(u.withName('engine_fs.py'), 'vfs://insetu/insetu/core/fs/engine_fs.py');
assert.equal(InSetuURI.canonicalize('repo/.insetu-data/settings/topology.md'), 'vfs://repo/.insetu-data/settings/topology.md');
assert.equal(InSetuURI.canonicalize('settings/topology.md'), 'ctx://settings/topology.md');

const addr = BucketAddress.fromKey('Axoneme::Docs');
assert.equal(addr.key, 'axoneme::Docs');
assert.equal(addr.contextUri, 'ctx://contexts/axoneme_Docs_context.txt');
assert.equal(addr.diffUri, 'ctx://diffs/axoneme_Docs_diffs.txt');

// 2. buildUriFileTree & resolveDirectoryState (ignores .gitkeep and drills down cleanly)
const tree = buildUriFileTree([
    'vfs://alpha/.gitkeep',
    'vfs://alpha/src/main.py',
    'vfs://alpha/src/utils.py',
    'vfs://alpha/README.md'
], 'vfs://');
const rootState = resolveDirectoryState(tree, ['alpha'], { hideFiles: false, ignoreDotKeep: true });
assert.deepEqual(rootState.validPath, ['alpha']);
assert.deepEqual(rootState.entries.map(e => e.name), ['src', 'README.md']);

// 3. pruneSubsumedTargets drops child files/folders when parent directory is selected
const pruned = pruneSubsumedTargets([
    { filepath: 'vfs://alpha/src/', isDir: true },
    { filepath: 'vfs://alpha/src/main.py', isDir: false },
    { filepath: 'vfs://alpha/src/sub/helper.py', isDir: false },
    { filepath: 'vfs://alpha/README.md', isDir: false }
]);
assert.deepEqual(pruned.map(t => t.path), ['vfs://alpha/src', 'vfs://alpha/README.md']);

// 4. updateManifestState (Two-View VFS invariant: updates existing tracked files, deletes removed files, never speculatively inserts unknown vfs:// files)
AppStore.setState({
    manifest: {
        vfs: {
            'alpha::main': {
                files: ['vfs://alpha/tracked.py', 'vfs://alpha/to_delete.py'],
                source_ts: 100
            }
        },
        ctx: {}
    }
});
updateManifestState([
    { filepath: 'vfs://alpha/tracked.py', operation: 'save' },
    { filepath: 'vfs://alpha/untracked_ignored.tmp', operation: 'save' },
    { filepath: 'vfs://alpha/to_delete.py', operation: 'delete' }
]);
const afterFiles = AppStore.getState().manifest.vfs['alpha::main'].files;
assert.deepEqual(afterFiles, ['vfs://alpha/tracked.py']);
assert.ok(AppStore.getState().manifest.vfs['alpha::main'].source_ts > 100);

// 5. BridgeStore.parseAndAppendCells & swapCell (parses multi-directive payloads cleanly)
BridgeStore.getState().clearPayload();
const rawYomama = [
    '<<<<<<< FILE: vfs://alpha/src/main.py',
    '<<<<<<< COMMENT',
    'Update main return value',
    '<<<<<<< SEARCH',
    'return 1',
    '=======',
    'return 2',
    '>>>>>>> REPLACE',
    '',
    '<<<<<<< FILE: vfs://alpha/README.md',
    '<<<<<<< TEXTEDIT',
    'Hello {{-world}}{{+inSetu}}!',
    '>>>>>>> REPLACE'
].join('\\n');
BridgeStore.getState().parseAndAppendCells(rawYomama);
const cells = BridgeStore.getState().cells;
assert.equal(cells.length, 2);
assert.equal(cells[0].file, 'vfs://alpha/src/main.py');
assert.equal(cells[1].file, 'vfs://alpha/README.md');

BridgeStore.getState().swapCell(cells[0].id);
const swappedContent = BridgeStore.getState().cells[0].content;
assert.match(swappedContent, /<<<<<<< SEARCH\\nreturn 2\\n=======\\nreturn 1\\n>>>>>>> REPLACE/);

// 5b. BridgeStore optimistic skip & Smart Replace-on-Paste
const c0Id = cells[0].id;
const c1Id = cells[1].id;
BridgeStore.setState({
    telemetry: {
        transaction_id: 'tx_test_opt',
        mode: 'dry_run',
        status: 'action_required',
        can_commit: false,
        summary: { total_patches: 2, resolved: 1, auto_skipped: 0, action_required: 0, failed: 1 },
        patches: [
            { cell_id: c0Id, patch_index: 0, resolved_file: 'vfs://alpha/src/main.py', status: 'failed', error_message: 'Anchor mismatch' },
            { cell_id: c1Id, patch_index: 1, resolved_file: 'vfs://alpha/README.md', status: 'resolved' }
        ]
    }
});
// Smart Replace-on-Paste: pasting a repaired block for vfs://alpha/src/main.py replaces the failed cell c0Id in-place!
BridgeStore.getState().parseAndAppendCells([
    '<<<<<<< FILE: vfs://alpha/src/main.py',
    '<<<<<<< SEARCH',
    'return 10',
    '=======',
    'return 20',
    '>>>>>>> REPLACE'
].join('\\n'));
const cellsAfterPaste = BridgeStore.getState().cells;
assert.equal(cellsAfterPaste.length, 2, 'Smart Replace-on-Paste must replace failed cell in-place rather than duplicating');
assert.equal(cellsAfterPaste[0].id, c1Id);
assert.match(cellsAfterPaste[1].content, /return 20/);

// Optimistic skip: skipping a failed patch updates telemetry.can_commit to true in 0ms without a backend round-trip
const newMainCellId = cellsAfterPaste[1].id;
BridgeStore.setState({
    telemetry: {
        transaction_id: 'tx_test_opt_2',
        mode: 'dry_run',
        status: 'action_required',
        can_commit: false,
        summary: { total_patches: 2, resolved: 1, auto_skipped: 0, action_required: 0, failed: 1 },
        patches: [
            { cell_id: c1Id, patch_index: 0, resolved_file: 'vfs://alpha/README.md', status: 'resolved' },
            { cell_id: newMainCellId, patch_index: 1, resolved_file: 'vfs://alpha/src/main.py', status: 'failed' }
        ]
    }
});
BridgeStore.getState().skipCellOptimistic(newMainCellId);
assert.equal(BridgeStore.getState().telemetry.can_commit, true, 'Optimistic skip of sole failed patch must immediately flip can_commit to true');
assert.equal(BridgeStore.getState().telemetry.summary.resolved, 1);
assert.equal(BridgeStore.getState().telemetry.summary.failed, 0);

// 5c. BridgeStore preserves <<<<<<< ID: headers and applyHealedCells updates in-place by cell.id even on partial heals
BridgeStore.getState().clearPayload();
BridgeStore.getState().parseAndAppendCells([
    '<<<<<<< FILE: vfs://alpha/src/main.py',
    '<<<<<<< ID: cell_explicit_42',
    '<<<<<<< SEARCH',
    'old_line = 1',
    '=======',
    'new_line = 2',
    '>>>>>>> REPLACE'
].join('\\n'));
assert.equal(BridgeStore.getState().cells[0].id, 'cell_explicit_42');
const healedCount = BridgeStore.getState().applyHealedCells({
    cell_explicit_42: {
        id: 'cell_explicit_42',
        file: 'vfs://alpha/src/main.py',
        content: '<<<<<<< SEARCH\\nreal_line = 1\\n=======\\nnew_line = 2\\n>>>>>>> REPLACE'
    }
});
assert.equal(healedCount, 1);
assert.equal(BridgeStore.getState().cells[0].id, 'cell_explicit_42');
assert.match(BridgeStore.getState().cells[0].content, /real_line = 1/);

// 6. InSetuElement.prototype.filterItems (repo pinning + fuzzy search)
const sampleItems = [
    { title: 'Alpha Service', repo: 'alpha', filepath: 'vfs://alpha/service.py' },
    { title: 'Beta Worker', repo: 'beta', filepath: 'vfs://beta/worker.py' }
];
const dummyEl = Object.create(InSetuElement.prototype);
dummyEl.ecosystem = { pinnedRepos: new Set(['alpha']) };
dummyEl.searchQuery = '';
const filteredByPin = dummyEl.filterItems(sampleItems);
assert.equal(filteredByPin.length, 1);
assert.equal(filteredByPin[0].repo, 'alpha');

// 7. VFS LRU/TTL share text cache & selective invalidation
const { cacheShareText, getCachedShareText, invalidateShareCache } = await import('/static/extensions/fs/fs_store.js');
invalidateShareCache();
cacheShareText('vfs://alpha/service.py', 'service body');
cacheShareText('ctx://contexts/alpha_context.txt', 'repo bucket');
cacheShareText('ctx://contexts/quickpack_123_context.txt', 'quickpack snapshot');
assert.equal(getCachedShareText('vfs://alpha/service.py'), 'service body');
invalidateShareCache('vfs://alpha/service.py');
assert.equal(getCachedShareText('vfs://alpha/service.py'), null);
assert.equal(getCachedShareText('ctx://contexts/alpha_context.txt'), null, 'Topological context must invalidate when a vfs:// file mutates');
assert.equal(getCachedShareText('ctx://contexts/quickpack_123_context.txt'), 'quickpack snapshot', 'Point-in-time Quickpack snapshot must survive');

// 8. Sprint U2: Send variant set, family defaults, multi-part pack fallback, Publish section, bulk Send, and Core prompts
await import('/static/extensions/gather/gather.js');
const { getRegisteredCorePrompts } = await import('/static/extensions/prompts/prompts.js');
await import('/static/extensions/publish/ext_publish.js');

// 8a. Core prompts includes the Yomama patch protocol declared by bridge.js
const corePrompts = getRegisteredCorePrompts();
assert.ok(corePrompts.includes('ctx://prompts/.templates/bridge/yomama_patch_protocol.md'));

// 8b. Single markdown file gets Send variant set with Raw, Expanded (when hasMacros), and Publish sections; default is Copy Raw
const mdFileActions = window.ExtensionRegistry.getEntityActions('file', {
    filepath: 'vfs://alpha/README.md',
    isFS: true,
    hasMacros: true
});
const sendSetMd = mdFileActions.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(sendSetMd, 'Expected collapsed send variant set on file entity');
assert.equal(sendSetMd.surfaced, 1);
assert.equal(sendSetMd.defaultVariant.id, 'file-copy');
assert.equal(sendSetMd.defaultVariant.label, 'Copy Raw');
assert.equal(sendSetMd.defaultVariant.successLabel, 'Copied');
assert.deepEqual(sendSetMd.sections, ['Raw', 'Expanded', 'Publish']);

// 8c. Single-part vs Multi-part pack (file:context): single-part defaults to Copy Raw; multi-part hides Copy Raw and falls back to Download Raw
const singlePartPackActions = window.ExtensionRegistry.getEntityActions('file:context', {
    filepath: 'ctx://contexts/single_context.txt',
    isFS: false,
    chunks: ['ctx://contexts/single_context.txt']
});
const sendSetSinglePack = singlePartPackActions.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.equal(sendSetSinglePack.defaultVariant.id, 'file-copy');

const multiPartPackActions = window.ExtensionRegistry.getEntityActions('file:context', {
    filepath: 'ctx://contexts/multi_context.txt',
    isFS: false,
    chunks: ['ctx://contexts/multi_context_part1.txt', 'ctx://contexts/multi_context_part2.txt']
});
const sendSetMultiPack = multiPartPackActions.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(!sendSetMultiPack.variants.some(v => v.id === 'file-copy'), 'Copy Raw must be hidden for multi-part context packs');
assert.equal(sendSetMultiPack.defaultVariant.id, 'file-download');
assert.equal(sendSetMultiPack.defaultVariant.label, 'Download Raw');

// 8d. Folder entity resolves Send default to Download Raw (ZIP)
const folderActions = window.ExtensionRegistry.getEntityActions('folder', {
    filepath: 'vfs://alpha/src/',
    folderpath: 'vfs://alpha/src',
    isDir: true
});
const sendSetFolder = folderActions.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(sendSetFolder, 'Expected send variant set on folder entity');
assert.equal(sendSetFolder.defaultVariant.id, 'vfs-download-zip');
assert.equal(sendSetFolder.defaultVariant.label, 'Download Raw');

// 8e. Bulk selection tray aggregates gather-pack-copy and gather-pack-download into bulk Send variant set
const bulkTrayActions = window.ExtensionRegistry.getAggregatableActions([
    { entityType: 'file:prompt', data: { filepath: 'ctx://prompts/.templates/bridge/yomama_patch_protocol.md' } },
    { entityType: 'file:context', data: { filepath: 'ctx://contexts/single_context.txt', chunks: ['ctx://contexts/single_context.txt'] } }
], { group: 'share' });
const bulkSendSet = bulkTrayActions.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(bulkSendSet, 'Expected bulk send variant set in selection tray');
assert.equal(bulkSendSet.defaultVariant.variantId, 'gather-pack-copy');
assert.equal(bulkSendSet.defaultVariant.label, 'Copy Raw');

// 8f. Files sub-tab menu (group: 'file') preserves bulk Download ZIP across regular files and folders
const bulkFileMenuActions = window.ExtensionRegistry.getAggregatableActions([
    { entityType: 'file', data: { filepath: 'vfs://alpha/src/main.py', isFS: true } },
    { entityType: 'file', data: { filepath: 'vfs://alpha/src/utils.py', isFS: true } }
], { group: 'file' });
assert.ok(bulkFileMenuActions.some(a => a.variantId === 'vfs-bulk-download-zip'), 'Files sub-tab menu must offer Download ZIP for multi-file selections');

// 8g. VFS_PUBLIC_API projects all fs_store.js helpers (getCachedShareText, cacheShareText, fetchArtifactText, isMultiPartArtifact) onto window.inSetu.vfs
assert.equal(typeof window.inSetu.vfs.getCachedShareText, 'function');
assert.equal(typeof window.inSetu.vfs.cacheShareText, 'function');
assert.equal(typeof window.inSetu.vfs.fetchArtifactText, 'function');
assert.equal(typeof window.inSetu.vfs.isMultiPartArtifact, 'function');

// 8h. Polymorphic getChunks & isMultiPartArtifact 3-way resolution contract (manifest vs ephemeral inline vs manifest override)
const { getChunks, isMultiPartArtifact, resolveEntityExportTarget } = window.inSetu.vfs;
// Case 1: Ephemeral/un-manifested multi-part pack (not in AppStore.manifest.ctx, but data.chunks has 2 parts)
const ephemeralMulti = {
    filepath: 'ctx://contexts/ephemeral_query_context.txt',
    chunks: ['ctx://contexts/ephemeral_query_context_part1.txt', 'ctx://contexts/ephemeral_query_context_part2.txt']
};
assert.equal(isMultiPartArtifact(ephemeralMulti), true);
assert.deepEqual(getChunks(ephemeralMulti), ephemeralMulti.chunks);
assert.deepEqual(resolveEntityExportTarget(ephemeralMulti).chunks, ephemeralMulti.chunks);

// Case 2: Manifest-backed multi-part pack where card .entityData only passes { filepath }
AppStore.setState({
    manifest: {
        vfs: AppStore.getState().manifest?.vfs || {},
        ctx: {
            'ctx://contexts/manifest_multi_context.txt': {
                chunks: ['ctx://contexts/manifest_multi_context_part1.txt', 'ctx://contexts/manifest_multi_context_part2.txt'],
                meta: { timestamp: 200 }
            }
        }
    }
});
assert.equal(isMultiPartArtifact({ filepath: 'ctx://contexts/manifest_multi_context.txt' }), true);
// Case 3: Live manifest (2 parts) overrides stale 1-part inline data.chunks snapshot
const staleInline = {
    filepath: 'ctx://contexts/manifest_multi_context.txt',
    chunks: ['ctx://contexts/manifest_multi_context.txt']
};
assert.equal(isMultiPartArtifact(staleInline), true);
assert.equal(getChunks(staleInline).length, 2);

// 9. Sprint U3: Sutram registry helpers, ws:// pre-collapse action filter, copyTextFromPromise (ClipboardItem), post-confirmation tray clear, and default workspace layout
assert.ok(Array.isArray(window.ExtensionRegistry.getExtensionNames({ activeOnly: false })));
assert.ok(window.ExtensionRegistry.getExtensionNames({ activeOnly: false }).includes('fs'));
const corePromptEntries = window.ExtensionRegistry.getManifestEntries('corePrompts');
assert.ok(corePromptEntries.some(e => e.extName === 'bridge'));

// 9a. Shared ws:// asset hides mutative actions (file-edit, vfs-move, vfs-rename, vfs-archive, vfs-delete) via ExtensionRegistry.setActionFilter
const wsFileActions = window.ExtensionRegistry.getEntityActions('file', {
    filepath: 'ws://peer_ws/prompts/shared.md',
    isFS: true
});
assert.ok(!wsFileActions.some(a => a.id === 'file-edit' || a.id === 'vfs-delete'), 'Mutative actions must be filtered out on ws:// items');

// 9b. copyTextFromPromise uses ClipboardItem with a Promise<Blob> when available (Safari gesture rule)
const { copyTextFromPromise } = window.inSetu.utils;
let capturedClipboardItems = null;
const origClipboard = globalThis.navigator.clipboard;
const OrigClipboardItem = globalThis.ClipboardItem;
class MockClipboardItem {
    constructor(items) { this.items = items; }
}
globalThis.ClipboardItem = MockClipboardItem;
Object.defineProperty(globalThis.navigator, 'clipboard', {
    value: {
        write: async (items) => { capturedClipboardItems = items; },
        writeText: async () => { throw new Error('Should have used ClipboardItem.write'); }
    },
    configurable: true
});
const resolvedCopyText = await copyTextFromPromise(async () => 'safari-gesture-safe-payload');
assert.equal(resolvedCopyText, 'safari-gesture-safe-payload');
assert.equal(capturedClipboardItems?.length, 1);
const writtenBlob = await capturedClipboardItems[0].items['text/plain'];
assert.equal(await writtenBlob.text(), 'safari-gesture-safe-payload');

// Single-card Copy Raw on a stale ctx://diffs/* pack triggers insetu:ensure-fresh-artifact inside the ClipboardItem factory
let freshHookFired = 0;
const onEnsureFresh = (ev) => {
    if (ev.detail?.filepath === 'ctx://diffs/alpha_diffs.txt' && Array.isArray(ev.inSetuResponses)) {
        ev.inSetuResponses.push((async () => {
            freshHookFired++;
            await Promise.resolve(); // the recompile writes the file on the server; nothing re-warms the cache
        })());
    }
};
window.addEventListener('insetu:ensure-fresh-artifact', onEnsureFresh);
try {
    const diffCardActions = window.ExtensionRegistry.getEntityActions('file:diff', {
        filepath: 'ctx://diffs/alpha_diffs.txt',
        isFS: false,
        outdated: true
    });
    const diffSendSet = diffCardActions.find(a => a.kind === 'variant-set' && a.setId === 'send');
    cacheShareText('ctx://diffs/alpha_diffs.txt', 'stale-diff-payload-from-before-the-recompile');
    window.inSetu.api = window.inSetu.api || {};
    const origApiRequest = window.inSetu.api.request;
    window.inSetu.api.request = async () => new Response('freshly-compiled-diff-payload', { status: 200 });
    capturedClipboardItems = null;
    try {
        await diffSendSet.defaultVariant.asyncAction({ filepath: 'ctx://diffs/alpha_diffs.txt', isFS: false });
    } finally {
        window.inSetu.api.request = origApiRequest;
    }
    assert.equal(freshHookFired, 1, 'Single-card Copy Raw must compile stale diff/context artifacts before reading');
    const diffBlob = await capturedClipboardItems[0].items['text/plain'];
    assert.equal(await diffBlob.text(), 'freshly-compiled-diff-payload');
} finally {
    window.removeEventListener('insetu:ensure-fresh-artifact', onEnsureFresh);
}

// 9c. Tray bulk Copy Raw delegates selection clearing to SutramSelectionTray (ignores unrelated window events until tray action settles)
const { SelectionStore } = await import('/static/extensions/system/store.js');
SelectionStore.getState().clearSelection();
SelectionStore.getState().toggleSelection('vfs://alpha/README.md', 'file', { filepath: 'vfs://alpha/README.md' });
assert.equal(SelectionStore.getState().selectedItems.size, 1);

window.inSetu.api = window.inSetu.api || {};
const origApiPost = window.inSetu.api.post;
const origPollJob = window.inSetu.utils.pollJob;
window.inSetu.api.post = async (path) => {
    if (path === 'gather/pack_selection') {
        return new Response(JSON.stringify({ job_id: 'job_qp_u3' }), { status: 202 });
    }
    return origApiPost ? origApiPost(path) : new Response('{}', { status: 200 });
};
window.inSetu.utils.pollJob = (jobId, opts) => {
    opts.onComplete({
        artifact: {
            base_filename: 'ctx://contexts/quickpack_u3_context.txt',
            chunks: ['ctx://contexts/quickpack_u3_context.txt'],
            manifest_entry: {
                files: ['vfs://alpha/README.md'],
                chunks: ['ctx://contexts/quickpack_u3_context.txt'],
                meta: { timestamp: 300 }
            }
        }
    });
};
cacheShareText('ctx://contexts/quickpack_u3_context.txt', 'packed-quickpack-u3-body');

const bulkActionsForCopy = window.ExtensionRegistry.getAggregatableActions([
    { entityType: 'file', data: { filepath: 'vfs://alpha/README.md' } }
], { group: 'share' });
const sendSetTray = bulkActionsForCopy.find(a => a.kind === 'variant-set' && a.setId === 'send');
await sendSetTray.defaultVariant.asyncAction({ target: {} });
assert.equal(SelectionStore.getState().selectedItems.size, 1, 'bulkAction must leave SelectionStore intact while "Copied" confirmation shows');
window.dispatchEvent(new CustomEvent('yenvui-action-confirmed', { detail: { phase: 'settled' } }));
assert.equal(SelectionStore.getState().selectedItems.size, 1, 'Unrelated window yenvui-action-confirmed events must not prematurely clear tray selection');

// Selection ownership: the tray or view menu clears after an action settles; actions that hand off to a dialog keep it
const fsBulkActions = window.ExtensionRegistry.getEntityActions('file', { filepath: 'vfs://alpha/README.md', isFS: true });
['vfs-move', 'vfs-archive', 'vfs-delete'].forEach(id => {
    const act = fsBulkActions.find(a => a.id === id) || window.ExtensionRegistry.getAggregatableActions([{ entityType: 'file', data: { filepath: 'vfs://alpha/README.md' } }]).find(a => a.id === id);
    assert.equal(Boolean(act?.keepSelection), true, `${id} opens a dialog, so it must declare keepSelection and clear on the dialog's success`);
});

// toggleRepoInPinSet SSOT invariants
const { toggleRepoInPinSet } = window.inSetu.utils;
assert.deepEqual(Array.from(toggleRepoInPinSet(['ALL'], 'alpha')), ['alpha']);
assert.deepEqual(Array.from(toggleRepoInPinSet(['alpha'], 'beta')), ['alpha', 'beta']);
assert.deepEqual(Array.from(toggleRepoInPinSet(['alpha'], 'alpha')), ['ALL']);
assert.deepEqual(Array.from(toggleRepoInPinSet(['alpha', 'beta'], 'ALL')), ['ALL']);
SelectionStore.getState().clearSelection();

window.inSetu.api.post = origApiPost;
window.inSetu.utils.pollJob = origPollJob;
globalThis.ClipboardItem = OrigClipboardItem;
Object.defineProperty(globalThis.navigator, 'clipboard', { value: origClipboard, configurable: true });

// 9d. Default layout for new workspaces: Col 1 Prompts (active) + Files, Col 2 Gather, Col 3 Yomama, mobileViewport = 1; never overwrites a saved layout
const { ensureDefaultWorkspaceLayout } = await import('/static/extensions/system/system.js');
const LayoutStore = window.Sutram.stores.Layout;
LayoutStore.setState({
    focusedColumn: 'center',
    mobileViewportIndex: 0,
    windows: [],
    columns: {
        left: { pinned: [], active: null, history: [] },
        center: { pinned: [], active: null, history: [] },
        right: { pinned: [], active: null, history: [] }
    }
});
const appliedDefault = ensureDefaultWorkspaceLayout({ hasExplicitHashTarget: false });
assert.equal(appliedDefault, true);
const lState = LayoutStore.getState();
assert.deepEqual(lState.columns.left.pinned.map(p => p.rawId || p.id), ['prompts', 'files']);
assert.ok(String(lState.columns.left.active).endsWith('prompts'), 'Prompts must be the active tab in Column 1');
assert.deepEqual(lState.columns.center.pinned.map(p => p.rawId || p.id), ['gather']);
assert.deepEqual(lState.columns.right.pinned.map(p => p.rawId || p.id), ['bridge']);
assert.equal(lState.mobileViewportIndex, 1, 'Phone viewport must open on Column 2 (index 1)');
assert.equal(lState.focusedColumn, 'center');

// Calling ensureDefaultWorkspaceLayout again when a layout is already saved must be a no-op
const appliedSecondTime = ensureDefaultWorkspaceLayout({ hasExplicitHashTarget: false });
assert.equal(appliedSecondTime, false, 'Saved layout must never be replaced');

// 10. Sprint A2.10: Forward Rewind collapsed event rendering & delete-vs-rewind composer parity
const { AgentStore, InSetuCoreAgent } = await import('/static/extensions/agent/agent.js');
const flattenLitResult = (val) => {
    if (val === null || val === undefined || val === false) return '';
    if (typeof val === 'string' || typeof val === 'number') return String(val);
    if (Array.isArray(val)) return val.map(flattenLitResult).join('');
    if (typeof val === 'object' && Array.isArray(val.strings) && Array.isArray(val.values)) {
        let out = '';
        for (let i = 0; i < val.strings.length; i++) {
            out += val.strings[i];
            if (i < val.values.length) out += flattenLitResult(val.values[i]);
        }
        return out;
    }
    return '';
};
const origAgentApiGet = window.inSetu.api.get;
let agentMessagesFetchCount = 0;
window.inSetu.api.get = async (path) => {
    if (path === 'agent/messages/ses_rewind_ui') {
        agentMessagesFetchCount++;
        return new Response(JSON.stringify({
            messages: [
                { message_id: 'msg_u1', seq: 1, role: 'user', content: 'Keep this turn', compaction_tier: 'hot' },
                {
                    message_id: 'msg_evt_1',
                    seq: 4,
                    role: 'event',
                    content: 'Rewound to before #2',
                    superseded_count: 2,
                    superseded_messages: [
                        { message_id: 'msg_u2', seq: 2, role: 'user', content: 'Superseded prompt body' },
                        { message_id: 'msg_a2', seq: 3, role: 'assistant', content: 'Superseded reply body' }
                    ]
                }
            ],
            working_set: [],
            file_token_map: {},
            token_ledger: { prompt_tokens: 0, completion_tokens: 0, saved_by_slicing: 0, by_tier: {}, total_cost_usd: 0 },
            constitution_files: []
        }), { status: 200 });
    }
    return origAgentApiGet ? origAgentApiGet(path) : new Response('{}', { status: 200 });
};
try {
    await AgentStore.getState().selectSession('ses_rewind_ui');
    assert.equal(agentMessagesFetchCount, 1, 'selectSession must hydrate superseded_messages in a single request');
    const stMessages = AgentStore.getState().messages;
    assert.equal(stMessages.length, 2);
    assert.equal(stMessages[1].role, 'event');
    assert.equal(stMessages[1].superseded_messages?.length, 2);

    const agentEl = new InSetuCoreAgent();
    agentEl.activeSessionId = 'ses_rewind_ui';
    agentEl.messages = stMessages;
    agentEl.promptInput = 'Untouched composer draft';
    const renderedHtml = flattenLitResult(agentEl.render());
    assert.match(renderedHtml, /<sutram-collapsible[\\s\\S]*2 messages rewound/i, 'Rewind event must render as a collapsed sutram-collapsible showing "2 messages rewound"');
    assert.ok(renderedHtml.includes('Superseded prompt body'), 'Expanded rewind collapsible must include superseded user message without extra fetch');
    assert.ok(renderedHtml.includes('Superseded reply body'), 'Expanded rewind collapsible must include superseded assistant message without extra fetch');
    assert.equal(agentMessagesFetchCount, 1, 'Rendering/expanding superseded messages must not trigger an extra network request');

    // Optimistic ID-less last bubble removal forwards to agent/rewind with restore_composer: false and resets transient trace state
    const origAgentPost = window.inSetu.api.post;
    const origAgentPostJson = window.inSetu.api.postJson;
    let capturedRewindPayload = null;
    window.inSetu.api.post = async (path, payload) => {
        if (path === 'agent/rewind') {
            capturedRewindPayload = payload;
            return new Response(JSON.stringify({ status: 'success', restore_composer: false }), { status: 200 });
        }
        return origAgentPost ? origAgentPost(path, payload) : new Response('{}', { status: 200 });
    };
    window.inSetu.api.postJson = async (path, payload) => {
        if (path === 'agent/rewind') {
            capturedRewindPayload = payload;
            return { status: 'success', restore_composer: false };
        }
        return origAgentPostJson ? origAgentPostJson(path, payload) : {};
    };
    try {
        AgentStore.setState({
            messages: [...stMessages, { role: 'user', content: 'Optimistic in-flight prompt' }],
            executionTrace: [{ id: 'scout_targets', status: 'running' }],
            stagedTaskActions: [{ op: 'complete', task_id: 'T1' }]
        });
        agentEl.messages = AgentStore.getState().messages;
        await agentEl._removeMessageBubble(agentEl.messages[2], 2);
        assert.deepEqual(capturedRewindPayload, { session_id: 'ses_rewind_ui', restore_composer: false });
        assert.deepEqual(AgentStore.getState().executionTrace, []);
        assert.deepEqual(AgentStore.getState().stagedTaskActions, []);
    } finally {
        window.inSetu.api.post = origAgentPost;
        window.inSetu.api.postJson = origAgentPostJson;
    }
} finally {
    window.inSetu.api.get = origAgentApiGet;
}

console.log('JS_BEHAVIORAL_UNITS_OK');
"""
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", node_script],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        self.assertEqual(
            res.returncode,
            0,
            f"Node behavioral unit suite failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
        )
        self.assertIn("JS_BEHAVIORAL_UNITS_OK", res.stdout)

    def test_use_this_file_rewrites_a_moved_path_in_place(self):
        """The owner's ruling (ADR 0113 §2): a person approves a moved path by rewriting it where the patch wrote it: a
        directive's FROM (or FILE) line when it wrote one, else the block's FILE header. A SEARCH's text is never touched."""
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")

        node_script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const { BridgeStore } = await import('/static/extensions/bridge/bridge.js');
BridgeStore.getState().clearPayload();
BridgeStore.setState({ cells: [
    { id: 'd', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< DELETE_FILE\\nFILE: vfs://alpha/n.py\\n>>>>>>> EXECUTE' },
    { id: 'm', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< MOVE_FILE\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'r', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< COMMENT\\nwhy\\n>>>>>>> COMMENT\\n<<<<<<< RELOCATE\\nSYMBOL: g\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/t.py\\n>>>>>>> EXECUTE' },
    { id: 'a', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< ARCHIVE_FILE\\n>>>>>>> EXECUTE' },
    { id: 's', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< SEARCH\\nFROM: vfs://alpha/n.py\\n=======\\nFROM: b\\n>>>>>>> REPLACE' },
] });
for (const id of ['d', 'm', 'r', 'a', 's']) BridgeStore.getState().useMovedPath(id, 'vfs://alpha/n1.py');
const by = Object.fromEntries(BridgeStore.getState().cells.map(c => [c.id, c]));
assert.match(by.d.content, /^FILE: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.equal(by.d.file, 'vfs://alpha/x.py');
assert.match(by.m.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.match(by.m.content, /^TO: vfs:\\/\\/alpha\\/n2\\.py$/m);
assert.equal(by.m.file, 'vfs://alpha/x.py');
assert.match(by.r.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.equal(by.r.file, 'vfs://alpha/n.py', 'RELOCATE wrote its FROM: the header stays');
assert.equal(by.a.file, 'vfs://alpha/n1.py', 'ARCHIVE took its source from the header');
assert.equal(by.s.file, 'vfs://alpha/n1.py');
assert.match(by.s.content, /^FROM: vfs:\\/\\/alpha\\/n\\.py$/m, 'a SEARCH text is never rewritten');
// The f1 check's finds: only the directive's own lines, by the parser's key order and in any case; a key with no
// value is the header's (as the parser reads it); a SEARCH whose text holds directive lines is never touched; CRLF kept.
BridgeStore.setState({ cells: [
    { id: 'c1', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< COMMENT\\nFROM: the old layout\\n>>>>>>> COMMENT\\n<<<<<<< MOVE_FILE\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'c2', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< COMMENT\\nFILE: notes\\n>>>>>>> COMMENT\\n<<<<<<< ARCHIVE_FILE\\n>>>>>>> EXECUTE' },
    { id: 'c3', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< MOVE_FILE\\nfrom: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'c4', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< MOVE_FILE\\nFROM:\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'c5', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< SEARCH\\n<<<<<<< DELETE_FILE\\nFILE: vfs://alpha/n.py\\n=======\\nx\\n>>>>>>> REPLACE' },
    { id: 'c6', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< DELETE_FILE\\r\\nFROM: vfs://alpha/q.py\\r\\nFILE: vfs://alpha/n.py\\r\\n>>>>>>> EXECUTE' },
    { id: 'c7', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< RELOCATE\\nSYMBOL: g\\nFILE: vfs://alpha/o.py\\nTO: vfs://alpha/t.py\\n>>>>>>> EXECUTE' },
] });
for (const id of ['c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7']) BridgeStore.getState().useMovedPath(id, 'vfs://alpha/n1.py');
const f = Object.fromEntries(BridgeStore.getState().cells.map(c => [c.id, c]));
assert.match(f.c1.content, /^FROM: the old layout$/m, 'a COMMENT is never rewritten');
assert.match(f.c1.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.match(f.c2.content, /^FILE: notes$/m);
assert.equal(f.c2.file, 'vfs://alpha/n1.py');
assert.match(f.c3.content, /^from: vfs:\\/\\/alpha\\/n1\\.py$/m, 'keys in any case, as the parser reads them');
assert.match(f.c4.content, /^TO: vfs:\\/\\/alpha\\/n2\\.py$/m, 'an empty FROM is the header: TO is kept');
assert.equal(f.c4.file, 'vfs://alpha/n1.py');
assert.match(f.c5.content, /^FILE: vfs:\\/\\/alpha\\/n\\.py$/m, 'a SEARCH text is never rewritten');
assert.equal(f.c5.file, 'vfs://alpha/n1.py');
assert.match(f.c6.content, /^FILE: vfs:\\/\\/alpha\\/n1\\.py\\r$/m, 'DELETE reads FILE before FROM; CRLF kept');
assert.match(f.c6.content, /^FROM: vfs:\\/\\/alpha\\/q\\.py\\r$/m);
assert.match(f.c7.content, /^FILE: vfs:\\/\\/alpha\\/o\\.py$/m, 'RELOCATE reads FROM only');
assert.equal(f.c7.file, 'vfs://alpha/n1.py');
// The f1b check's finds: RENAME's SCOPE; a repeated key's last line (the parser keeps the last); a marker with more
// than one space; the parser's key order where both keys are written; nothing after the block's close.
BridgeStore.setState({ cells: [
    { id: 'e1', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< RENAME\\nSCOPE: vfs://alpha/n.py\\nTARGET: g\\nREPLACE_WITH: gg\\n>>>>>>> EXECUTE' },
    { id: 'e2', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< MOVE_FILE\\nFROM: vfs://alpha/q.py\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'e3', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<<  MOVE_FILE\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'e4', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< MOVE_FILE\\nFILE: vfs://alpha/q.py\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'e5', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<< ARCHIVE_FILE\\nFROM: vfs://alpha/q.py\\nFILE: vfs://alpha/n.py\\n>>>>>>> EXECUTE' },
    { id: 'e6', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< DELETE_FILE\\n>>>>>>> EXECUTE\\nFILE: vfs://alpha/n.py' },
] });
for (const id of ['e1', 'e2', 'e3', 'e4', 'e5', 'e6']) BridgeStore.getState().useMovedPath(id, 'vfs://alpha/n1.py');
const e = Object.fromEntries(BridgeStore.getState().cells.map(c => [c.id, c]));
assert.match(e.e1.content, /^SCOPE: vfs:\\/\\/alpha\\/n1\\.py$/m, 'RENAME reads SCOPE before the header');
assert.equal(e.e1.file, 'vfs://alpha/x.py');
assert.match(e.e2.content, /^FROM: vfs:\\/\\/alpha\\/q\\.py$/m, 'the parser keeps the last of a repeated key');
assert.match(e.e2.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.match(e.e3.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m, 'a marker with two spaces is still the block');
assert.match(e.e4.content, /^FILE: vfs:\\/\\/alpha\\/q\\.py$/m, 'MOVE reads FROM before FILE');
assert.match(e.e4.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.match(e.e5.content, /^FROM: vfs:\\/\\/alpha\\/q\\.py$/m, 'ARCHIVE reads FILE before FROM');
assert.match(e.e5.content, /^FILE: vfs:\\/\\/alpha\\/n1\\.py$/m);
assert.match(e.e6.content, /^FILE: vfs:\\/\\/alpha\\/n\\.py$/m, 'nothing after the block closes');
assert.equal(e.e6.file, 'vfs://alpha/n1.py');
// The f1c check: marker shapes the parser accepts (three or more '<', with or without a space; '>' to close).
BridgeStore.setState({ cells: [
    { id: 'g1', file: 'vfs://alpha/x.py', active: true, content: '<<<<<<<MOVE_FILE\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>>>>>> EXECUTE' },
    { id: 'g2', file: 'vfs://alpha/x.py', active: true, content: '<<< MOVE_FILE\\nFROM: vfs://alpha/n.py\\nTO: vfs://alpha/n2.py\\n>>> EXECUTE' },
    { id: 'g3', file: 'vfs://alpha/n.py', active: true, content: '<<<<<<< DELETE_FILE\\n>>> EXECUTE\\nFILE: vfs://alpha/n.py' },
] });
for (const id of ['g1', 'g2', 'g3']) BridgeStore.getState().useMovedPath(id, 'vfs://alpha/n1.py');
const g = Object.fromEntries(BridgeStore.getState().cells.map(c => [c.id, c]));
assert.match(g.g1.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m, 'a marker with no space');
assert.match(g.g2.content, /^FROM: vfs:\\/\\/alpha\\/n1\\.py$/m, 'three <');
assert.match(g.g3.content, /^FILE: vfs:\\/\\/alpha\\/n\\.py$/m, 'a short close ends the block');
assert.equal(g.g3.file, 'vfs://alpha/n1.py');
assert.equal(BridgeStore.getState().candidateAction({ match_type: 'moved_path' }), 'use-moved-path');
assert.equal(BridgeStore.getState().candidateAction({ match_type: 'scored_path' }), 'confirm-candidate');
console.log('MOVED_PATH_REWRITE_OK');
"""
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", node_script],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        self.assertEqual(res.returncode, 0, f"Node moved-path test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        self.assertIn("MOVED_PATH_REWRITE_OK", res.stdout)

    def test_a_held_result_keeps_its_status_when_cells_are_toggled(self):
        """The step-down rule (the owner, 12-22): a live apply held for review wrote nothing, so switching its cells off
        and on in the panel keeps `held_for_review`; an ordinary dry run's status still follows the cells."""
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")

        node_script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const { BridgeStore } = await import('/static/extensions/bridge/bridge.js');
const cells = [{ id: 'ok', file: 'vfs://alpha/a.py', active: true, content: 'x' },
               { id: 'bad', file: 'vfs://alpha/b.py', active: true, content: 'y' }];
const patches = [{ cell_id: 'ok', status: 'resolved' }, { cell_id: 'bad', status: 'failed' }];
const run = (status, canCommit) => {
    BridgeStore.setState({ cells: cells.map(c => ({ ...c })), viewMode: 'console',
        telemetry: { mode: 'dry_run', status, can_commit: canCommit, patches, held_for_review: status === 'held_for_review' ? ['ok'] : undefined } });
    const seen = [];
    for (const id of ['bad', 'bad', 'ok', 'ok']) {
        BridgeStore.getState().toggleCellActive(id);
        seen.push(BridgeStore.getState().telemetry.status);
    }
    return seen;
};
assert.deepEqual(run('held_for_review', false), ['held_for_review', 'held_for_review', 'held_for_review', 'held_for_review']);
assert.deepEqual(run('action_required', false), ['dry_run_evaluated', 'failed', 'failed', 'failed']);
console.log('HELD_STATUS_KEPT_OK');
"""
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", node_script],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        self.assertEqual(res.returncode, 0, f"Node held-status test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        self.assertIn("HELD_STATUS_KEPT_OK", res.stdout)

    def test_a_pinned_renames_skip_shows_as_a_warning_tag(self):
        """The c2 check (round c2b): a resolved RENAME that skipped files in repositories not pinned says so with a
        warning tag naming the count, not a danger line."""
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")

        node_script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const { BRIDGE_FLAG_UI_MAP } = await import('/static/extensions/bridge/bridge.js');
const spec = BRIDGE_FLAG_UI_MAP.skipped_unpinned;
assert.ok(spec, 'the flag has a tag');
assert.equal(spec.intent, 'warning');
const p = { skipped_unpinned: ['vfs://beta/b.py', 'vfs://gamma/c.py'] };
assert.match(spec.label(p), /2/);
assert.match(spec.tooltip(p), /vfs:\\/\\/beta\\/b\\.py/);
console.log('SKIPPED_TAG_OK');
"""
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", node_script],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        self.assertEqual(res.returncode, 0, f"Node skipped-tag test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        self.assertIn("SKIPPED_TAG_OK", res.stdout)

    def _node(self, script, done):
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")
        res = execute_binary(["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", script],
                             capture_output=True, text=True, timeout=15.0)
        self.assertEqual(res.returncode, 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        self.assertIn(done, res.stdout)

    def test_run_tests_goes_by_the_files_a_transaction_changed(self):
        """A RENAME over every repository is reported on its scope ('*'), which was taken for a repository's name."""
        self._node("""
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const { touchedFiles } = await import('/static/extensions/bridge/bridge_store.js');
const files = (...patches) => touchedFiles({ patches });
assert.deepEqual(files({ resolved_file: '*', changed_files: ['vfs://alpha/a.py', 'vfs://beta/b.py'] }), ['vfs://alpha/a.py', 'vfs://beta/b.py']);
assert.deepEqual(files({ resolved_file: '*', changed_files: [] }, { resolved_file: 'vfs://alpha/a.py', changed_files: ['vfs://alpha/a.py'] }), ['vfs://alpha/a.py']);
// nothing changed (every block already applied): the repositories the patches name can still be tested
assert.deepEqual(files({ resolved_file: 'vfs://alpha/a.py', changed_files: [] }), ['vfs://alpha/a.py']);
assert.deepEqual(files({ original_file: 'vfs://alpha/', changed_files: [] }), ['vfs://alpha/']);
for (const scope of ['*', 'vfs://', 'vfs://*', 'vfs://*/a.py']) assert.deepEqual(files({ resolved_file: scope, changed_files: [] }), [], scope);
assert.deepEqual(touchedFiles(null), []);
console.log('TOUCHED_OK');
""", "TOUCHED_OK")

    def test_a_refused_change_is_never_sent_to_ai_repair(self):
        """The patch matched and its write was refused: the agent chat's Apply shows that, and repairs nothing. A patch
        that didn't match is still repaired."""
        self._node("""
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { BridgeStore, isRepairable, needsNewText, BRIDGE_FLAG_UI_MAP } = await import('/static/extensions/bridge/bridge_store.js');
const { InSetuAgentStagedStacks } = await import('/static/extensions/agent/agent_staged_stacks.js');
assert.ok(BRIDGE_FLAG_UI_MAP.not_written, 'the flag has a tag');
assert.equal(isRepairable({ status: 'failed', flags: ['not_written'] }), false);
assert.equal(isRepairable({ status: 'failed' }), true);
for (const flag of ['banned_target', 'would_delete']) assert.equal(isRepairable({ status: 'failed', flags: [flag] }), false);
assert.ok(BRIDGE_FLAG_UI_MAP.would_delete && needsNewText({ status: 'failed', flags: ['would_delete'] }));
assert.deepEqual([{ status: 'failed' }, { status: 'gate' }, { status: 'resolved' }, { status: 'failed', flags: ['not_written'] }].map(needsNewText), [true, true, false, false]);
window.inSetu.stores.Bridge = BridgeStore;
const applyWith = async (telemetry) => {
    BridgeStore.setState({ repairMode: 'algorithmic', telemetry: null, cells: [{ id: 'c1', file: 'vfs://alpha/a.py', content: '<<<<<<< SEARCH\\na\\n=======\\nb\\n>>>>>>> REPLACE', active: true }] });
    const sent = [];
    const el = new InSetuAgentStagedStacks();
    Object.defineProperty(el, 'api', { value: { bindJobAction: (_path, payload, cbs) => async () => { sent.push(payload); if (sent.length === 1) await cbs.onComplete({ artifact: telemetry }); } } });
    el.setStatus = () => {};
    const bState = BridgeStore.getState();
    for (const [k, v] of Object.entries({ cells: bState.cells, telemetry: null })) { try { el[k] = v; } catch (_) {} }
    let click = null;
    const walk = (node) => {
        if (Array.isArray(node)) return node.forEach(walk);
        if (!node || !Array.isArray(node.strings)) return;
        const at = node.strings.findIndex(s => s.includes('label="Apply ('));
        if (at >= 0) click = node.values.slice(at).find(v => typeof v === 'function');
        node.values.forEach(walk);
    };
    walk(el.render());
    assert.ok(click, 'the Apply button is there');
    await click();
    return { sent, shown: BridgeStore.getState().telemetry };
};
const refused = await applyWith({ mode: 'live', status: 'failed', can_commit: false, patches: [{ cell_id: 'c1', status: 'failed', flags: ['not_written'] }] });
assert.equal(refused.sent.length, 1, 'no repair is started');
assert.equal(refused.shown?.status, 'failed', 'the refusal is shown');
const missed = await applyWith({ mode: 'live', status: 'action_required', can_commit: false, patches: [{ cell_id: 'c1', status: 'needs_confirmation', flags: [] }] });
assert.equal(missed.sent.length, 2);
assert.equal(missed.sent[1].auto_heal, true);
console.log('NO_REPAIR_OK');
""", "NO_REPAIR_OK")

    def test_dropdown_entity_actions_expand_variant_sets(self):
        """The handoff card's context menu filters by action id; grouped Send actions must still reach it."""
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")

        node_script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');

const ctxData = {
    filepath: 'ctx://contexts/turn_abc_context.txt',
    isFS: false,
    chunks: ['ctx://contexts/turn_abc_context.txt'],
    suppress: ['file-edit', 'file-browse', 'file-view', 'file-window']
};

// The registry groups file-copy and file-download under the Send variant set.
const raw = window.ExtensionRegistry.getEntityActions('file:context', ctxData);
const sendSet = raw.find(a => a.kind === 'variant-set' && a.setId === 'send');
assert.ok(sendSet, 'expected a Send variant set for file:context');

// The handoff card's filter, verbatim.
const items = window.inSetu.utils.getDropdownEntityActions(
    'file:context',
    ctxData,
    a => !a.bulkOnly && ['file-copy', 'file-download', 'file-share', 'file-view-parts'].includes(a.id)
);
const ids = items.map(i => i.id);
assert.ok(ids.includes('file-copy'), 'handoff menu lost Copy: ' + JSON.stringify(ids));
assert.ok(ids.includes('file-download'), 'handoff menu lost Download: ' + JSON.stringify(ids));
assert.ok(!ids.some(id => id.startsWith('set-')), 'variant-set wrappers must not reach a flat dropdown');
assert.ok(items.every(i => typeof i.onClick === 'function' && i.label), 'every item needs a label and onClick');

// Ungrouped actions pass through unchanged (the Prompt + Directives menu).
const blobItems = window.inSetu.utils.getDropdownEntityActions('text_blob', {
    textContent: 'x', suggestedFilename: 'p.md', suppress: ['blob-save-vfs']
});
assert.ok(blobItems.some(i => i.id === 'blob-copy'));

console.log('DROPDOWN_VARIANT_SETS_OK');
"""
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", node_script],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        self.assertEqual(
            res.returncode,
            0,
            f"Node dropdown variant-set test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
        )
        self.assertIn("DROPDOWN_VARIANT_SETS_OK", res.stdout)


    def test_plan_step_drafts_and_download_fetches_every_part(self):
        """The next plan step lands in the composer (never auto-sent), and Download fetches every part of a multi-part artifact."""
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")

        node_script = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
const fs = await import('/static/extensions/fs/fs.js');
const plan = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const { AgentStore } = await import('/static/extensions/agent/agent_store.js');

// 1. Advancing a plan drafts the next step into the composer and sends nothing.
const sent = [];
const spy = (e) => sent.push(e.type);
const stepper = {
    sessionId: 'ses_plan',
    statuses: [],
    setStatus(msg) { this.statuses.push(msg); },
    dispatchEvent(e) { spy(e); return true; },
    api: { postJson: async () => ({ active_plan: { tasks: [] }, next_task: { id: 'T2', description: 'Wire the parser', targets: ['vfs://src/p.py'] } }) }
};
AgentStore.setState({ promptInput: '', pinnedFiles: [] });
await plan.InSetuAgentPlanStepper.prototype._completeTask.call(stepper, true, 'T1');
assert.equal(AgentStore.getState().promptInput, 'Execute [T2]: Wire the parser');
assert.deepEqual(AgentStore.getState().pinnedFiles, ['vfs://src/p.py']);
assert.ok(!sent.includes('insetu-start-next-plan-step'), 'completing a step must not auto-send the next one: ' + JSON.stringify(sent));
assert.ok(stepper.statuses.some(s => s.includes('[T2]') && s.includes('composer')), JSON.stringify(stepper.statuses));

// Mark Complete without drafting still moves the pins to the next step, and leaves the composer alone.
AgentStore.setState({ promptInput: 'my own words', pinnedFiles: [] });
await plan.InSetuAgentPlanStepper.prototype._completeTask.call(stepper, false, 'T1');
assert.equal(AgentStore.getState().promptInput, 'my own words');
assert.deepEqual(AgentStore.getState().pinnedFiles, ['vfs://src/p.py']);

AgentStore.setState({ promptInput: '' });
sent.length = 0;
await plan.InSetuAgentPlanStepper.prototype._applyStagedTaskActions.call(stepper, [{ op: 'complete', task_id: 'T1' }], true);
assert.equal(AgentStore.getState().promptInput, 'Execute [T2]: Wire the parser');
assert.ok(!sent.includes('insetu-start-next-plan-step'), 'applying staged actions must not auto-send: ' + JSON.stringify(sent));

// 2. Downloading a multi-part artifact fetches every part, not just part 1.
const base = 'ctx://contexts/turn_tel_context.txt';
const parts = ['ctx://contexts/turn_tel_context_part1.txt', 'ctx://contexts/turn_tel_context_part2.txt'];
window.inSetu.utils.extractManifestFiles = (m, p) => (p === base ? parts : null);
const fetched = [];
window.inSetu.api = window.inSetu.api || {};
window.inSetu.ui = window.inSetu.ui || {};
const globalStatuses = [];
window.inSetu.ui.setGlobalStatus = (msg) => globalStatuses.push(msg);
window.inSetu.api.request = async (url) => {
    fetched.push(url);
    return { ok: true, blob: async () => new Blob(['x']), headers: { get: () => null } };
};
window.URL.createObjectURL = () => 'blob:x';
window.URL.revokeObjectURL = () => {};
const saved = [];
const origCreateElement = document.createElement.bind(document);
document.createElement = (tag, ...rest) => {
    const el = origCreateElement(tag, ...rest);
    if (String(tag).toLowerCase() === 'a') {
        el.click = () => saved.push(el.download);
        if (typeof el.remove !== 'function') el.remove = () => {};
    }
    return el;
};
await fs.fetchAndDownloadState(base);
assert.ok(!globalStatuses.some(m => String(m).startsWith('❌')), 'download errored: ' + JSON.stringify(globalStatuses));
assert.equal(fetched.length, 2, 'expected one download per part: ' + JSON.stringify(fetched));
assert.ok(fetched[0].includes('part1') && fetched[1].includes('part2'), JSON.stringify(fetched));
assert.deepEqual(saved, ['turn_tel_context_part1.txt', 'turn_tel_context_part2.txt'], 'each part must be saved as its own file');
document.createElement = origCreateElement;

console.log('PLAN_DRAFT_AND_DOWNLOAD_OK');
"""
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", node_script],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        self.assertEqual(
            res.returncode,
            0,
            f"Node plan-draft/download test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
        )
        self.assertIn("PLAN_DRAFT_AND_DOWNLOAD_OK", res.stdout)

if __name__ == "__main__":
    unittest.main()
