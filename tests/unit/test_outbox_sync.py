"""Audit S2: edits queued offline went out only when the app came back from offline, so reopened online (or after a
drain stopped on a server error) they waited until the app next went offline and back."""
from pathlib import Path

from tests.unit.test_testing_card import _run_node

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

NODE_SETUP = """
const { createOutboxSync, ONLINE_DRAIN_RETRY_MS } = await import('/static/extensions/system/outbox_sync.js');
const make = (over = {}) => {
    const h = { state: { isOffline: false, isReconciling: false }, queued: 2, drains: 0, checks: 0, resets: 0, clock: 1000, reconciled: 0 };
    h.sync = createOutboxSync({
        getState: () => h.state,
        setState: (patch) => { h.state = { ...h.state, ...patch }; },
        activeWorkspace: () => 'ws1',
        countOutbox: async () => h.queued,
        drain: async () => { h.drains++; if (h.drainImpl) return h.drainImpl(h); h.queued = 0; },
        networkManager: { check: async (cb) => { h.checks++; await cb(); }, reset: () => { h.resets++; } },
        onReconciled: () => { h.reconciled++; },
        now: () => h.clock,
        ...over,
    });
    return h;
};
"""


def test_queued_edits_go_out_when_the_app_is_already_online():
    out = _run_node(NODE_SETUP + """
const h = make();
await h.sync();
assert.equal(h.drains, 1, 'online with edits queued: they are sent');
assert.equal(h.checks, 0, 'no reconnect check is needed while online');
assert.equal(h.queued, 0);
assert.equal(h.reconciled, 1);
assert.equal(h.state.isReconciling, false);
await h.sync();
assert.equal(h.drains, 1, 'nothing queued: nothing sent');
console.log('ok');
""")
    assert "ok" in out


def test_after_a_failed_drain_online_it_waits_before_trying_again():
    out = _run_node(NODE_SETUP + """
const h = make();
h.drainImpl = async () => ({ status: 'halted' });  // the server answered 5xx: the drain stops with everything still queued
await h.sync();
assert.equal(h.drains, 1);
h.clock += 5000; await h.sync();
assert.equal(h.drains, 1, 'not every tick');
h.clock += ONLINE_DRAIN_RETRY_MS; await h.sync();
assert.equal(h.drains, 2, 'retried after the wait');

// A newer save that arrived mid-send ('kept') goes out on the very next check, without the wait.
const k = make();
let n = 0;
k.drainImpl = async (hh) => { n++; if (n === 1) return { status: 'kept' }; hh.queued = 0; return { status: 'drained' }; };
await k.sync();
k.clock += 5000; await k.sync();
assert.equal(k.drains, 2);
assert.equal(k.queued, 0);
console.log('ok');
""")
    assert "ok" in out


def test_reconnecting_still_drains_through_the_stability_check():
    out = _run_node(NODE_SETUP + """
const h = make();
h.state.isOffline = true;
await h.sync();
assert.equal(h.checks, 1);
assert.equal(h.drains, 1);
assert.equal(h.state.isOffline, false);
const t = make();
t.drainImpl = async () => { throw new TypeError('Failed to fetch'); };
await t.sync();
assert.equal(t.state.isOffline, true, 'a drain that cannot reach the server marks the app offline');
assert.equal(t.state.isReconciling, false);
console.log('ok');
""")
    assert "ok" in out


def test_api_js_uses_the_outbox_sync_and_the_worker_precaches_it():
    api = (REPO_ROOT / "insetu" / "core" / "system" / "api.js").read_text(encoding="utf-8")
    assert "const attemptReconciliation = createOutboxSync({" in api
    assert "appState.isOffline && !appState.isReconciling" not in api, "the offline-only gate is gone"
    sw = (REPO_ROOT / "insetu" / "static" / "sw.js").read_text(encoding="utf-8")
    assert "'/static/extensions/system/outbox_sync.js'" in sw


def test_an_edit_saved_while_its_file_is_saving_is_saved_afterwards():
    """Audit S6: a save requested while the same file's save was in flight was dropped, so on a slow connection the
    newer text existed only in memory. It now goes out once the in-flight save settles."""
    out = _run_node("""
await import('/static/extensions/fs/fs.js');
const { FsStore, saveBufferFile } = await import('/static/extensions/fs/fs_store.js');
const path = 'vfs://alpha/notes.md';
const sent = [];
let release;
window.inSetu.utils = { ...(window.inSetu.utils || {}), getActiveWorkspace: () => 'default' };
window.inSetu.sys = { executeWorkspaceMutation: async (route, body, opts) => {
    sent.push(body.content);
    if (sent.length === 1) await new Promise(r => { release = r; });  // the first save hangs
    await opts.onSuccess?.({ status: 'success', base_hash: 'h' + sent.length });
} };
FsStore.setState({ activeBuffers: { [path]: { isFS: true, filename: 'notes.md', content: 'v1', originalContent: 'v0', docRevision: 1 } } });
const first = saveBufferFile(path);
await new Promise(r => setTimeout(r, 10));
FsStore.getState().updateBuffer(path, { content: 'v2', docRevision: 2 });
await saveBufferFile(path);
assert.deepEqual(sent, ['v1'], 'the second save waits for the first');
release();
await first;
await new Promise(r => setTimeout(r, 30));
assert.deepEqual(sent, ['v1', 'v2'], 'then the newer text is saved');
console.log('ok');
""")
    assert "ok" in out


def test_a_kept_save_is_moved_onto_what_landed():
    """sutram keeps a save that arrived while the one before it was being sent. Its replay must start from what the
    server now holds, or the server merges it against its own earlier write and writes a conflict file."""
    out = _run_node("""
const { rebaseKeptSave } = await import('/static/extensions/system/outbox_sync.js');
const kept = JSON.stringify({ filepath: 'vfs://a/n.md', content: 'hello', base_hash: 'H0', base_content: '' });
const sent = JSON.stringify({ filepath: 'vfs://a/n.md', content: 'hel', base_hash: 'H0', base_content: '' });
assert.deepEqual(JSON.parse(rebaseKeptSave(kept, sent, { status: 'success', base_hash: 'H1' })),
    { filepath: 'vfs://a/n.md', content: 'hello', base_hash: 'H1', base_content: 'hel' });
// After a server merge, the kept save must not overwrite what the server merged in from elsewhere.
assert.equal(rebaseKeptSave(kept, sent, { status: 'merged', base_hash: 'H2', merged_content: 'remote line\\nhel' }), null,
    'both sides changed: left as it is, so the server merges it (or reports a conflict) instead of overwriting');
const same = JSON.stringify({ filepath: 'vfs://a/n.md', content: 'hel', base_hash: 'H0', base_content: '' });
assert.deepEqual(JSON.parse(rebaseKeptSave(same, sent, { status: 'merged', base_hash: 'H2', merged_content: 'remote line\\nhel' })),
    { filepath: 'vfs://a/n.md', content: 'remote line\\nhel', base_hash: 'H2', base_content: 'remote line\\nhel' },
    'kept equals sent: it becomes the merged text');
assert.equal(rebaseKeptSave(kept, sent, {}), null, 'no hash in the answer: left as it is');
assert.equal(rebaseKeptSave(JSON.stringify({ name: 'x' }), sent, { base_hash: 'H1' }), null, 'not a save: left as it is');
console.log('ok');
""")
    assert "ok" in out


def test_insetu_wires_the_offline_hooks_sutram_offers():
    api = (REPO_ROOT / "insetu" / "core" / "system" / "api.js").read_text(encoding="utf-8")
    assert "{ rebaseKeptRow: rebaseKeptSave }" in api
    assert "bootstrapTimeoutMs: 5000" in api
    assert "'sutram-outbox-auth-required'" in api
    assert "type === 'outbox_reconciled'" in api, "other tabs hear when the outbox was sent"
    update = (REPO_ROOT / "insetu" / "core" / "system" / "app_update.js").read_text(encoding="utf-8")
    assert "reportSutramBuildBooted(" in update and "'insetu:boot-complete', reportBootedBuild" in update
    system = (REPO_ROOT / "insetu" / "core" / "system" / "system.js").read_text(encoding="utf-8")
    assert system.count("assetsFromShell: moduleAssetsFromShell") == 1
    html = (REPO_ROOT / "insetu" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "type:'SUTRAM_ROLLBACK_BUILD'},[ch.port2]" in html, "the crash screen goes back only once the worker says it can"
    assert "No earlier version is kept on this device." in html
    sw = (REPO_ROOT / "insetu" / "static" / "sw.js").read_text(encoding="utf-8")
    for split_out in ("shell_vault.js", "net_timeouts.js"):
        assert f"'/static/vendor/sutram/js/{split_out}'" in sw, "precached at install: the old page staging the first build does not know it"
    assert "if (_authNoticeShown) return;" in api, "the sign-in notice is shown once, not on every retry"


def test_the_offline_copy_always_includes_the_vendored_startup_modules():
    """Audit G5: the build manifest's 'vendor' list reaches the offline copy whatever the active extensions."""
    out = _run_node("""
const { collectOfflineBootModuleUrls } = await import('/static/extensions/system/manifest_sync.js');
window.ACTIVE_EXTENSIONS = [];
window.inSetu = { ...(window.inSetu || {}), isCore: () => false };
const urls = collectOfflineBootModuleUrls([], { vendor: ['/static/vendor/sutram/js/offline.js'], notes: ['/static/extensions/notes/ext_notes.js'] });
assert.ok(urls.includes('/static/vendor/sutram/js/offline.js'), 'vendor modules are always included');
assert.ok(!urls.includes('/static/extensions/notes/ext_notes.js'), 'an inactive extension still is not');
console.log('ok');
""")
    assert "ok" in out
