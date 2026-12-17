"""#151: Refresh UI with no connection wiped the offline copy, so the app could not start until the connection came back.

Update app now asks the server first, builds the complete new app shell beside the current one, and reloads only once it
is complete; Reset app (the full wipe) asks first and refuses while the server cannot be reached. The crash and boot
screens' wipes carry the same server check.
"""
import re
from pathlib import Path

from tests.unit.test_testing_card import _run_node

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
INDEX_HTML = REPO_ROOT / "insetu" / "templates" / "index.html"
APP_UPDATE_JS = REPO_ROOT / "insetu" / "core" / "system" / "app_update.js"

NODE_SETUP = """
const mod = await import('/static/extensions/system/app_update.js');
const calls = [];
// A browser that says it is online, with spies on everything that could destroy the offline copy.
navigator.onLine = true;
navigator.serviceWorker = { getRegistrations: async () => { calls.push('getRegistrations'); return [{ unregister: async () => calls.push('unregister') }]; } };
globalThis.caches = { keys: async () => { calls.push('caches.keys'); return ['sutram-build-old']; }, delete: async (n) => { calls.push('caches.delete'); return true; } };
const spies = (over = {}) => ({
    buildShell: async () => { calls.push('buildShell'); return { complete: true, buildId: 'b2' }; },
    newAssets: async () => ({ system: ['/static/extensions/system/new_in_b2.js'] }),
    refetch: async () => { calls.push('refetch'); },
    reload: () => calls.push('reload'),
    notify: (msg) => calls.push(`notify:${msg}`),
    ...over,
});
const destructive = () => calls.filter(c => ['caches.delete', 'unregister', 'reload', 'wipe'].includes(c));
"""


def test_update_changes_nothing_when_the_server_cannot_be_reached():
    """The plane case: the browser says it is online, the server does not answer. Nothing is touched."""
    out = _run_node(NODE_SETUP + """
const res = await mod.updateApp(spies({ probe: async () => false }));
assert.equal(res.status, 'unreachable');
assert.ok(!calls.includes('buildShell'), 'no download is attempted');
assert.deepEqual(destructive(), [], 'caches, service worker and page are left alone');
assert.ok(calls.some(c => c.startsWith('notify:') && c.includes("Can't reach")), 'the person is told why');
console.log('ok');
""")
    assert "ok" in out


def test_update_keeps_the_current_copy_when_the_download_is_incomplete():
    out = _run_node(NODE_SETUP + """
const res = await mod.updateApp(spies({ probe: async () => true, buildShell: async () => { calls.push('buildShell'); return { complete: false }; } }));
assert.equal(res.status, 'incomplete');
assert.deepEqual(destructive(), [], 'an incomplete download never deletes caches, unregisters or reloads');
const thrown = await mod.updateApp(spies({ probe: async () => true, buildShell: async () => { throw new Error('network'); } }));
assert.equal(thrown.status, 'incomplete');
assert.deepEqual(destructive(), []);
console.log('ok');
""")
    assert "ok" in out


def test_update_reloads_only_after_a_complete_build():
    out = _run_node(NODE_SETUP + """
let seen = null;
const res = await mod.updateApp(spies({ probe: async () => true, buildShell: async (opts) => { seen = opts; calls.push('buildShell'); return { complete: true, buildId: 'b2' }; } }));
assert.equal(res.status, 'updated');
assert.equal(seen.force, true, 'the new shell is built in full');
assert.equal(typeof seen.additionalAssets, 'function', 'boot modules are part of the shell');
window.inSetu = { ...(window.inSetu || {}), isCore: (m) => m === 'system' };
assert.ok(seen.additionalAssets().includes('/static/extensions/system/new_in_b2.js'), 'a module new in this version is in the new copy');
const order = calls.filter(c => ['buildShell', 'refetch', 'reload'].includes(c));
assert.deepEqual(order, ['buildShell', 'refetch', 'reload']);
assert.ok(!calls.includes('caches.delete') && !calls.includes('unregister'), 'updating never wipes; old builds go only once the new one is active');
console.log('ok');
""")
    assert "ok" in out


def test_update_needs_the_new_versions_module_list_and_a_browser_that_is_online():
    """The new copy is built from the new version's own module list; without it (recovery mode, a redirect) nothing
    changes. With a local server answering but the browser reporting no network, nothing is built, and the message
    says so instead of blaming the connection."""
    out = _run_node(NODE_SETUP + """
const noList = await mod.updateApp(spies({ probe: async () => true, newAssets: async () => null }));
assert.equal(noList.status, 'incomplete');
assert.ok(!calls.includes('buildShell'));
assert.deepEqual(destructive(), []);
navigator.onLine = false;
const offline = await mod.updateApp(spies({ probe: async () => true }));
navigator.onLine = true;
assert.equal(offline.status, 'browser_offline');
assert.ok(!calls.includes('buildShell'));
assert.deepEqual(destructive(), []);
const page = '<script>\\n        window.INSETU_MODULE_ASSETS = {"system": ["/static/extensions/system/a.js"]};\\n</script>';
const map = await mod.fetchNewModuleAssets({ fetchImpl: async (u, o) => { assert.equal(o.cache, 'no-store'); return { ok: true, text: async () => page }; } });
assert.deepEqual(map, { system: ['/static/extensions/system/a.js'] });
assert.equal(await mod.fetchNewModuleAssets({ fetchImpl: async () => ({ ok: false }) }), null);
console.log('ok');
""")
    assert "ok" in out


def test_reset_asks_first_and_refuses_while_the_server_cannot_be_reached():
    out = _run_node(NODE_SETUP + """
const wipe = async () => calls.push('wipe');
let probed = 0;
const cancelled = await mod.resetApp(spies({ confirmFn: async () => false, probe: async () => { probed++; return true; }, wipe }));
assert.equal(cancelled.status, 'cancelled');
assert.equal(probed, 0);
assert.deepEqual(destructive(), []);
const refused = await mod.resetApp(spies({ confirmFn: async () => true, probe: async () => false, wipe }));
assert.equal(refused.status, 'unreachable');
assert.deepEqual(destructive(), [], 'no wipe while the server cannot be reached');
const done = await mod.resetApp(spies({ confirmFn: async () => true, probe: async () => true, wipe }));
assert.equal(done.status, 'reset');
assert.deepEqual(destructive(), ['wipe', 'reload']);
calls.length = 0;
const broken = await mod.resetApp(spies({ confirmFn: async () => true, probe: async () => true, wipe: async () => { throw new Error('quota'); } })).catch(e => e);
assert.ok(calls.includes('reload'), 'a failed wipe still reloads into a fresh start');
console.log('ok');
""")
    assert "ok" in out


def test_the_probe_trusts_only_a_json_answer_from_the_server():
    """The browser's online flag is never consulted; a captive portal's page or a redirect does not count."""
    out = _run_node(NODE_SETUP + """
const resp = (status, type, extra = {}) => async (url, opts) => {
    assert.ok(url.startsWith(mod.SERVER_PROBE_URL));
    assert.equal(opts.cache, 'no-store');
    return { status, redirected: false, headers: { get: () => type }, json: async () => ({ status: 'challenge' }), ...extra };
};
navigator.onLine = false;
assert.equal(await mod.probeServer({ fetchImpl: resp(200, 'application/json') }), true, 'the server answering wins over the flag');
navigator.onLine = true;
assert.equal(await mod.probeServer({ fetchImpl: resp(401, 'application/json; charset=utf-8') }), true);
assert.equal(await mod.probeServer({ fetchImpl: resp(200, 'text/html') }), false, 'captive portal page');
assert.equal(await mod.probeServer({ fetchImpl: resp(200, 'application/json', { redirected: true }) }), false);
assert.equal(await mod.probeServer({ fetchImpl: resp(503, 'application/json') }), false, 'a gateway error is a proxy, not insetu');
assert.equal(await mod.probeServer({ fetchImpl: resp(500, 'application/json', { json: async () => ({ error: 'boom' }) }) }), true, 'a server whose bootstrap errors still answers, so it can be reset');
assert.equal(await mod.probeServer({ fetchImpl: resp(200, 'application/json', { json: async () => ({ ok: true }) }) }), false, 'a portal that answers JSON of its own');
assert.equal(await mod.probeServer({ fetchImpl: async () => { throw new TypeError('Failed to fetch'); } }), false);
assert.equal(await mod.probeServer({ fetchImpl: (u, o) => new Promise((_, rej) => o.signal.addEventListener('abort', () => rej(new Error('aborted')))), timeoutMs: 20 }), false, 'a hung network times out');
console.log('ok');
""")
    assert "ok" in out


def test_the_gear_menu_offers_update_and_a_separate_reset():
    out = _run_node(NODE_SETUP + """
const items = mod.appShellMenuItems();
assert.deepEqual(items.map(i => i.label), ['Update app', 'Reset app']);
assert.equal(items[1].intent, 'danger');
console.log('ok');
""")
    assert "ok" in out
    settings = (REPO_ROOT / "insetu" / "core" / "system" / "components" / "ui_system_settings.js").read_text(encoding="utf-8")
    assert "appShellMenuItems" in settings and "fullRefresh" not in settings


def test_the_only_wipe_in_app_update_is_reset_after_its_probe():
    source = APP_UPDATE_JS.read_text(encoding="utf-8")
    assert source.count("purgeSutramCaches(") == 1 and source.count("caches.delete(") == 1
    reset = source[source.index("export async function resetApp"):]
    assert reset.index("await probe()") < reset.index("await wipe()")
    update = source[source.index("export async function updateApp"):source.index("async function _confirmReset")]
    assert "wipe" not in update and "caches.delete" not in update and "unregister" not in update


def test_crash_and_boot_screen_wipes_ask_the_server_first():
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "window.insetuIfServer = function(el, wipe)" in html
    handlers = re.findall(r'onclick="([^"]*caches\.delete[^"]*)"', html)
    assert len(handlers) == 3, "the crash airbag, Reset app and Lifeboat"
    for handler in handlers:
        guard = handler.find("insetuIfServer(")
        assert 0 <= guard < handler.find("caches.delete"), handler[:120]
    reset = next(h for h in handlers if "localStorage.clear()" in h)
    assert reset.find("confirm(") < reset.find("insetuIfServer("), "Reset app asks first"


def test_the_service_worker_precaches_the_update_module():
    """system.js imports app_update.js, so a first offline boot needs it in the install-time precache."""
    sw = (REPO_ROOT / "insetu" / "static" / "sw.js").read_text(encoding="utf-8")
    assert "'/static/extensions/system/app_update.js'" in sw


def test_the_crash_screen_guard_wipes_only_when_the_server_answers():
    """insetuIfServer, run as the page defines it: it must work with the app's own JS broken."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    start = html.index("window.insetuIfServer = function(el, wipe)")
    end = html.index("};", start) + 2
    guard = html[start:end]
    out = _run_node(f"""
const window = globalThis;
let answer = null;
globalThis.fetch = async () => answer();
{guard}
const run = (respond) => new Promise(done => {{
    answer = respond;
    const el = {{ innerText: '' }};
    let wiped = false;
    window.insetuIfServer(el, () => {{ wiped = true; }});
    setTimeout(() => done({{ wiped, text: el.innerText }}), 50);
}});
const json = (status, body) => async () => ({{ status, redirected: false, headers: {{ get: () => 'application/json' }}, json: async () => body }});
assert.equal((await run(json(401, {{ status: 'challenge' }}))).wiped, true);
assert.equal((await run(json(500, {{ error: 'boom' }}))).wiped, true, 'a broken server can still be reset');
const offline = await run(async () => {{ throw new TypeError('Failed to fetch'); }});
assert.equal(offline.wiped, false);
assert.ok(offline.text.includes('nothing was reset'));
assert.equal((await run(json(503, {{ error: 'gateway' }}))).wiped, false);
assert.equal((await run(async () => ({{ status: 200, redirected: false, headers: {{ get: () => 'text/html' }} }}))).wiped, false);
console.log('ok');
""")
    assert "ok" in out


def test_the_panic_test_does_not_wipe_while_the_server_cannot_be_reached():
    system = (REPO_ROOT / "insetu" / "core" / "system" / "system.js").read_text(encoding="utf-8")
    panic = system[system.index("export async function simulatePanic") if "export async function simulatePanic" in system else system.index("async function simulatePanic"):]
    assert panic.index("await probeServer()") < panic.index("purgeSutramCaches(")
    assert panic.index("await probeServer()") < panic.index("sessionStorage.clear()"), "a refusal touches nothing"


def test_the_crash_screen_shows_the_error_as_text_and_reset_waits_for_its_wipe():
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "${e.message}" not in html, "an error can quote a file's contents: never as markup"
    assert "crashMessage.textContent = String(e.message" in html
    reset = next(h for h in re.findall(r'onclick="([^"]*)"', html) if "localStorage.clear()" in h)
    assert "Promise.all(jobs)" in reset and reset.index("Promise.all(jobs)") < reset.index("window.location.reload()"), \
        "the page reloads only after the caches are deleted, or a reload can cancel the wipe" 
