"""Back online, a move or a new file can still wait in the queue. A delete sent past it could take a file, so it is queued behind it."""
import json

from tests.unit.test_offline_refused_moves_js import DELETE, FILE, FOLDER, MOVE, REFUSES, _page
from tests.unit.test_testing_card import _run_node

BULK = "await send('fs/bulk', { operations: [{ action: '%s', filepath: 'vfs://alpha/%s' }] }, '%s');\n"
# The server can't do the move the first time, so it stays in the queue with the app online.
FAILS_ONCE = "server = () => [500, { error: 'later' }];\n"
WORKS_AGAIN = "server = () => [202, { status: 'accepted' }];\nsent.length = 0;\n"
# The next try, past the wait after a failed one.
NEXT_TRY = "Date.now = ((real) => () => real() + 60000)(Date.now);\nawait goOnline();\n"


def test_a_delete_waits_behind_a_queued_move_and_goes_out_after_it():
    shown = _page(FAILS_ONCE + MOVE + "await goOnline();\n" + WORKS_AGAIN + DELETE + """
assert.deepEqual([sent, await queued()], [[], ['fs/move', 'fs/delete']]);
""" + NEXT_TRY)
    assert (shown["sent"], shown["failed"], shown["queued"]) == (["fs/move", "fs/delete"], [], [])


def test_the_delete_is_kept_for_the_person_when_that_move_is_refused():
    shown = _page(FAILS_ONCE + MOVE + "await goOnline();\nsent.length = 0;\n" + REFUSES + DELETE + NEXT_TRY)
    assert (shown["sent"], shown["failed"]) == (["fs/move"], [["fs/move", 403], ["fs/delete", 424]])


def test_a_delete_waits_from_the_moment_the_app_is_online_until_the_move_is_answered():
    """In the seconds before the queue goes out, and while the move is on its way."""
    shown = _page(MOVE + "net.up = navigator.onLine = true;\n" + DELETE + """
assert.deepEqual(sent, [], 'the app still thinks it is offline, and the server can be reached');
App.setState({ isOffline: false });
navigator.onLine = false;
await send('fs/delete', { filepath: 'vfs://alpha/older' }, 'older');
assert.deepEqual(sent, [], 'no network, and the server is on this machine');
navigator.onLine = true;
let answer;
server = (route) => route === 'fs/move' ? new Promise(done => { answer = () => done([202, { status: 'accepted' }]); }) : [202, { status: 'accepted' }];
window.dispatchEvent(new Event('online'));
while (!answer) await new Promise(r => setTimeout(r, 5));
await send('fs/delete', { filepath: 'vfs://alpha/late' }, 'late');
assert.deepEqual(sent.map(([route]) => route), ['fs/move']);
answer();
while (App.getState().isReconciling) await new Promise(r => setTimeout(r, 20));
await goOnline();""")
    assert (shown["sent"], shown["queued"]) == (["fs/move"] + ["fs/delete"] * 3, [])


def test_archives_new_files_and_bulk_requests_count_too():
    new = "await send('fs/save', { filepath: 'vfs://alpha/old', content: 'x', base_hash: 'absent' }, 'm');\n"
    for name, moving in (("new file", new), ("archive", f"await send('fs/archive', {{ filepath: '{FILE}' }}, 'm');\n"), ("bulk move", BULK % ("move", "a", "m"))):
        shown = _page(FAILS_ONCE + moving + "await goOnline();\n" + WORKS_AGAIN + DELETE + BULK % ("delete", "old", "d"))
        assert shown["sent"] == [], name
        assert shown["queued"][1:] == ["fs/delete", "fs/bulk"], name


def test_nothing_else_waits():
    """Other requests go out at once past a waiting move, and a delete does where no move waits."""
    shown = _page(FAILS_ONCE + MOVE + "await goOnline();\n" + WORKS_AGAIN + BULK % ("move", "b", "b") + """
await send('fs/save', { filepath: 'vfs://alpha/todo.md', content: 'x' }, 'save');
const other = await window.inSetu.api.adapter.request('/api/other/fs/delete', { method: 'POST', body: '{}' }, 'other');
assert.equal(other.status, 200, "another workspace's queue is its own");""")
    assert shown["sent"] == ["fs/bulk", "fs/save"] and shown["queued"] == ["fs/move"]
    shown = _page("await send('fs/save', { filepath: 'vfs://alpha/todo.md', content: 'x' }, 'save');\n" + BULK % ("delete", "junk", "junk")
                  + FAILS_ONCE + "await goOnline();\n" + WORKS_AGAIN + DELETE)
    assert (shown["sent"], shown["queued"]) == (["fs/delete"], ["fs/save", "fs/bulk"])


def test_a_delete_that_cannot_be_queued_is_not_said_to_wait():
    out = _run_node("""
const { holdDeletesBehindWaitingMoves } = await import('/static/extensions/system/outbox_sync.js');
const answer = new Response('{"error":"Feature disabled while offline."}', { status: 503 });
const send = holdDeletesBehindWaitingMoves(null, { isCutOff: () => false, getQueued: async () => [{ path: '/api/one/fs/move', bodyString: '{}' }], enqueue: async () => answer });
assert.equal(await send('/api/one/fs/delete', 'POST', '{}', {}, 'one'), answer);
console.log('ok');
""")
    assert "ok" in out


def test_the_person_reads_that_the_delete_waits():
    """Nothing says "Deleted", in the message or in the status bar. With no network, the words stay as they were."""
    file = f"{{ filepath: '{FOLDER}/', isDir: true, isFS: true }}"
    remove = f"window.ExtensionRegistry.getEntityActions('file', {file}).find(a => a.id === 'vfs-delete')"
    one, bulk = f"{remove}.asyncAction({file})", f"{remove}.bulkAction([{file}])"
    waits = "Not deleted yet: a move or a new file is still waiting to be sent, and the delete goes out after it."
    for name, delete, offline in (("one", one, "Queued offline: old"), ("bulk", bulk, "Deleted 1 item(s)")):
        out = _page("const bar = [];\nwindow.inSetu.ui.setGlobalStatus = (text) => bar.push(text);\n" + MOVE + f"await {delete};\n"
                    + FAILS_ONCE + "await goOnline();\n" + f"await {delete};\ntoasts.push(['bar', bar.filter(text => /delete/i.test(text)).at(-1) ?? '']);")
        before, now, bar = out["toasts"]
        assert before == [offline, "warning"], name
        assert now == [waits, "warning"], name
        assert bar[1] in ("", waits), name
