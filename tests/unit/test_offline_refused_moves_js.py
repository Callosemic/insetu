"""Offline, a delete can be queued behind a move that the server then refuses. The file is still in its old place, so the delete could be of it."""
import json

from tests.unit.test_testing_card import _run_node

# The browser's queue as the page has it, on a small IndexedDB. `server(route, body)` answers what goes out while `net.up`.
PAGE = """
const stores = {};
const later = (fn) => setTimeout(fn, 0);
class Store {
    constructor(name) { this.rows = (stores[name] ||= { next: 1, map: new Map() }); }
    _ask(result) { const req = {}; later(() => { req.result = result(); req.onsuccess?.({ target: req }); }); return req; }
    _scan(want) {
        const req = {}, keys = [...this.rows.map.keys()];
        const step = () => later(() => {
            const key = keys.shift(), value = this.rows.map.get(key);
            if (key !== undefined && want && value?.scope_id !== want) return step();
            req.result = key === undefined ? null : { key, primaryKey: key, value, continue: step, update: (v) => this.rows.map.set(key, v) };
            req.onsuccess?.({ target: req });
        });
        step();
        return req;
    }
    _all(want) { return [...this.rows.map.values()].filter(v => v.scope_id === want); }
    get(key) { return this._ask(() => this.rows.map.get(key)); }
    put(value, key) { return this._ask(() => this.rows.map.set(key, value) && key); }
    add(value) { this.rows.map.set(this.rows.next++, structuredClone(value)); return this._ask(() => null); }
    delete(key) { this.rows.map.delete(key); return this._ask(() => null); }
    getAllKeys() { return this._ask(() => [...this.rows.map.keys()]); }
    openCursor() { return this._scan(null); }
    index() { return { openCursor: (want) => this._scan(want), count: (want) => this._ask(() => this._all(want).length), getAll: (want) => this._ask(() => this._all(want)) }; }
}
await import('/static/extensions/system/insetu_sdk.js');
const { SutramDB } = _sdk;
SutramDB._db = { transaction: () => {
    const tx = { objectStore: (name) => new Store(name) };
    setTimeout(() => tx.oncomplete?.(), 15);  // after every request of the transaction
    return tx;
} };
const net = { up: false }, sent = [], toasts = [];
let server = () => [202, { status: 'accepted' }];
globalThis.fetch = async (url, options = {}) => {
    if (!net.up) throw new TypeError('Failed to fetch');
    const route = String(url).split('/api/default/')[1];
    if (!route || options.method !== 'POST') return new Response('{}', { status: 200 });
    const body = JSON.parse(options.body);
    sent.push([route, body.filepath ?? body.operations.map(op => op.filepath)]);
    const [status, answer] = await server(route, body);
    return new Response(JSON.stringify(answer), { status });
};
await import('/static/extensions/fs/fs.js');
await import('/static/extensions/system/system.js');
await import('/static/extensions/system/api.js');
globalThis.confirm = window.confirm = () => true;
const App = window.inSetu.stores.App;
window.inSetu.stores.Toast = { getState: () => ({ addToast: (text, intent) => toasts.push([text, intent]) }) };
const send = (route, body, collapseKey) => window.inSetu.sys.executeWorkspaceMutation(route, body, { silent: true, collapseKey });
const goOffline = () => { net.up = navigator.onLine = false; App.setState({ isOffline: true }); };
const goOnline = async () => {
    net.up = navigator.onLine = true;
    App.setState({ isOffline: false });
    window.dispatchEvent(new Event('online'));
    await new Promise(r => setTimeout(r, 100));
    while (App.getState().isReconciling) await new Promise(r => setTimeout(r, 20));
};
const failed = async () => (await SutramDB.getDeadLetters('default')).map(row => [row.path.split('/default/')[1], row.error_status]);
const queued = async () => (await SutramDB.getOutboxItems('default')).map(row => row.path.split('/default/')[1]);
goOffline();
"""
FILE, FOLDER, TAKEN = "vfs://alpha/old/notes.md", "vfs://alpha/old", "vfs://alpha/kept/notes.md"
REASON = f"'{FILE}' was not moved: '{TAKEN}' already exists."
MOVE = f"await send('fs/move', {{ filepath: '{FILE}', dest_path: '{TAKEN}' }}, 'move');\n"
DELETE = f"await send('fs/delete', {{ filepath: '{FOLDER}' }}, 'delete');\n"
REFUSES = f"server = (route) => route === 'fs/move' ? [403, {{ error: {json.dumps(REASON)} }}] : [202, {{ status: 'accepted' }}];\n"
SHOWN = """
console.log(JSON.stringify({ sent: sent.map(([route]) => route), failed: await failed(), queued: await queued(), toasts }));
process.exit(0);
"""


def _page(script):
    return json.loads(_run_node(PAGE + script + SHOWN).strip().splitlines()[-1])


def test_a_delete_queued_behind_a_refused_move_is_kept_for_the_person():
    shown = _page(REFUSES + MOVE + DELETE + "await goOnline();")
    assert shown["sent"] == ["fs/move"]
    assert shown["failed"] == [["fs/move", 403], ["fs/delete", 424]], "the person can retry or discard both in the offline ledger"
    assert shown["queued"] == []
    [[text, intent]] = shown["toasts"]
    assert f"{REASON} 1 delete queued after it was not sent" in text
    assert intent == "warning"


def test_an_archive_and_bulk_requests_count_as_moves_and_deletes_too():
    bulk = "await send('fs/bulk', { operations: [{ action: '%s', filepath: 'vfs://alpha/%s' }] }, '%s');\n"
    for name, moving in (("archive", f"await send('fs/archive', {{ filepath: '{FILE}' }}, 'm');\n"), ("bulk move", bulk % ("move", "a", "m")), ("bulk archive", bulk % ("archive", "a", "m"))):
        shown = _page("server = () => [400, { error: { code: 'no' } }];\n" + moving + bulk % ("delete", "old", "d") + DELETE + "await goOnline();")
        assert len(shown["sent"]) == 1, name
        assert [status for _, status in shown["failed"]] == [400, 424, 424], name
        assert "2 deletes queued after it were not sent" in shown["toasts"][0][0], name


def test_a_bulk_move_done_in_part_keeps_the_deletes_too():
    """The server takes the request, and names what it didn't move."""
    shown = _page("""
server = () => [202, { status: 'accepted', message: 'One moved. Not done: notes.md', refused: [{ filepath: 'vfs://alpha/old/notes.md' }] }];
await send('fs/bulk', { operations: [{ action: 'move', filepath: 'vfs://alpha/old/notes.md', dest_path: 'vfs://alpha/kept/notes.md' }] }, 'move');
""" + DELETE + "await goOnline();")
    assert (shown["sent"], shown["failed"]) == (["fs/bulk"], [["fs/delete", 424]])
    assert "One moved. Not done: notes.md. 1 delete" in shown["toasts"][0][0]


def test_other_queued_work_goes_out_and_so_does_a_delete_that_comes_before_the_move():
    shown = _page(REFUSES + "await send('fs/delete', { filepath: 'vfs://alpha/junk.md' }, 'first');\n" + MOVE + DELETE + """
await send('fs/save', { filepath: 'vfs://alpha/todo.md', content: 'x' }, 'save');
await goOnline();""")
    assert shown["sent"] == ["fs/delete", "fs/move", "fs/save"]
    assert [route for route, _ in shown["failed"]] == ["fs/move", "fs/delete"]


def test_deletes_go_out_behind_moves_that_were_done():
    shown = _page(MOVE + DELETE + "await goOnline();")
    assert (shown["sent"], shown["failed"], shown["toasts"]) == (["fs/move", "fs/delete"], [], [])


def test_the_delete_is_still_kept_when_the_connection_drops_behind_the_refused_move():
    """The next try starts at the delete, perhaps in a page that was opened again since."""
    shown = _page(REFUSES + MOVE + "await send('fs/save', { filepath: 'vfs://alpha/todo.md', content: 'x' }, 'save');\n" + DELETE + """
const answers = server;
server = (route) => { if (route === 'fs/save') throw new TypeError('Failed to fetch'); return answers(route); };
await goOnline();
assert.deepEqual(await queued(), ['fs/save', 'fs/delete']);
server = answers;
Date.now = ((real) => () => real() + 60000)(Date.now);  // past the wait after a failed try
await goOnline();""")
    assert shown["sent"] == ["fs/move", "fs/save", "fs/save"]
    assert shown["failed"][1] == ["fs/delete", 424]


def test_a_move_that_waits_to_be_sent_again_keeps_the_delete_in_the_queue():
    for status in (401, 408, 429, 500):
        shown = _page(f"server = () => [{status}, {{ error: 'later' }}];\n" + MOVE + DELETE + "await goOnline();")
        assert (set(shown["sent"]), shown["failed"]) == ({"fs/move"}, []), status
        assert (shown["queued"], shown["toasts"]) == (["fs/move", "fs/delete"], []), status


def test_a_refused_move_with_no_delete_behind_it_says_nothing_of_deletes():
    assert _page(REFUSES + MOVE + "await goOnline();")["toasts"] == []


def test_only_the_deletes_of_that_workspace_are_kept_and_another_page_keeps_them_too():
    out = _run_node("""
const { keepDeletesBehindRefusedMoves } = await import('/static/extensions/system/outbox_sync.js');
const queued = [{ path: '/api/one/fs/move', bodyString: '{}', timestamp: 4 }, { path: '/api/one/fs/delete', bodyString: '{}', timestamp: 5 }];
const page = () => keepDeletesBehindRefusedMoves(async () => new Response('null', { status: 403 }), { getQueued: async () => queued, onRefused: () => {} });
await page()('/api/one/fs/move', { body: '{}' }, 'one');
assert.equal(localStorage.getItem('insetu_kept_deletes_one'), '[5]', 'where every page of the browser sees it');
assert.equal((await page()('/api/two/fs/delete', { body: '{}' }, 'two')).status, 403, 'sent');
assert.equal((await page()('/api/one/fs/delete', { body: '{}' }, 'one')).status, 424);
console.log('ok');
""")
    assert "ok" in out


def test_nothing_goes_out_unseen_when_the_queue_cannot_be_read():
    """sutram answers with no rows then."""
    out = _run_node("""
const { keepDeletesBehindRefusedMoves } = await import('/static/extensions/system/outbox_sync.js');
const send = keepDeletesBehindRefusedMoves(async () => new Response('{}', { status: 403 }), { getQueued: async () => [], onRefused: () => {} });
await assert.rejects(send('/api/one/fs/move', { body: '{}' }, 'one'), 'the drain stops at the move');
localStorage.setItem('insetu_kept_deletes_one', '[5]');
assert.equal((await send('/api/one/fs/delete', { body: '{}' }, 'one')).status, 424);
console.log('ok');
""")
    assert "ok" in out


def test_the_person_can_send_a_kept_delete_and_later_ones_are_not_kept():
    shown = _page(REFUSES + MOVE + DELETE + """
await goOnline();
const kept = (await SutramDB.getDeadLetters('default')).find(row => row.path.endsWith('fs/delete'));
Date.now = ((real) => () => real() - 3600000)(Date.now);  // the clock was an hour fast until now
await SutramDB.retryDeadLetter(kept);
goOffline();
await send('fs/delete', { filepath: 'vfs://alpha/other.md' }, 'other');
await goOnline();""")
    assert shown["sent"] == ["fs/move", "fs/delete", "fs/delete"]
    assert shown["failed"] == [["fs/move", 403]]


def test_the_ledger_says_why_a_kept_delete_was_not_sent():
    out = _run_node("""
await import('/static/extensions/offline/offline_ui.js');
const Ledger = customElements.get('insetu-core-offline-ledger');
const page = new Ledger();
window.inSetu.utils.formatDate = () => '';
page.deadLetters = [424, 403].map(error_status => ({ method: 'POST', path: '/api/default/fs/delete', error_status }));
const text = (part) => Array.isArray(part) ? part.map(text).join('') : part?.strings ? part.strings.map((s, i) => s + text(part.values[i])).join('') : String(part ?? '');
const [kept, refused] = text(page.render()).match(/fs.delete [(][^)]*[)]/g);
assert.equal(kept, 'fs/delete (not sent: a move or new file before it was not done)');
assert.equal(refused, 'fs/delete (HTTP 403)');
console.log('ok');
""")
    assert "ok" in out
