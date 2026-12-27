"""What the page sends when a person makes a new file, so that the server can refuse a name that is taken, and what they read then."""
import json

from tests.unit.test_offline_refused_moves_js import _page

PLAN = "vfs://alpha/docs/plan.md"
REASON = f"403 Forbidden: '{PLAN}' was not saved: it already exists."
# Online with a server that takes everything. `bodies` holds the saves that went out.
ONLINE = """
const bodies = [];
let refuse = false;
server = (route, body) => {
    if (route === 'fs/save') bodies.push(body);
    return refuse && route === 'fs/save' ? [403, { status: 'error', error: %s }] : [200, { status: 'accepted' }];
};
const Fs = window.inSetu.stores.Fs;
const newFile = (content) => {
    Fs.getState().setModal('newFile', { open: true, basePath: 'vfs://alpha/docs/', fileName: 'plan.md', content });
    return window.inSetu.ui.saveNewFile();
};
const waiting = async () => (await SutramDB.getOutboxItems('default')).map(row => JSON.parse(row.bodyString));
const alerts = [];
globalThis.alert = window.alert = (text) => alerts.push(text);
""" % json.dumps(REASON)
SCREENS = {
    "New File": "await newFile('text');",
    "New Folder": """
Fs.getState().setModal('newFolder', { open: true, basePath: 'vfs://alpha/', folderName: 'docs' });
await (await import('/static/extensions/fs/fs.js')).saveNewFolder();""",
    "Save to VFS": """
window.inSetu.ui.openFolderBrowser = (chosen) => { picked = chosen('vfs://alpha/docs'); };
let picked;
const blob = { textContent: 'text', suggestedFilename: 'plan.md' };
window.ExtensionRegistry.getEntityActions('text_blob', blob).find(a => a.id === 'blob-save-vfs').onClick(blob);
await picked;""",
    "Fork to Workspace": """
await import('/static/extensions/prompts/prompts.js');
const template = { filepath: 'ctx://prompts/.templates/user/plan.md' };
await window.ExtensionRegistry.getEntityActions('prompt', template).find(a => a.id === 'prompt-fork-template').asyncAction(template).catch(() => {});""",
    "an accepted research note": """
await import('/static/extensions/research/ext_research.js');
const Research = window.inSetu.stores.Research;
Research.setState({ inbox: [{ id: 'r1', title: 'Plan', raw_markdown: 'text' }] });
await Research.getState().disposeInboxItem('r1', 'accepted').catch(() => {});""",
    "a new repository": """
await import('/static/extensions/config/config.js');
const form = { configForm: { target_repos: [{ repo_dir: 'alpha' }] }, _editingRepoIdx: 0, _isNewRepo: true, _createDirIfNeeded: true, _saveConfig: async () => {}, _notifyModeChange() {}, requestUpdate() {} };
await customElements.get('insetu-ext-config').prototype.saveAndCommitRepo.call(form);""",
}


def test_every_screen_that_makes_a_file_says_that_there_was_none():
    for name, act in SCREENS.items():
        out = _page(ONLINE + "net.up = navigator.onLine = true; App.setState({ isOffline: false });\n" + act + "\ntoasts.push(bodies);")
        [body] = out["toasts"][-1]
        assert body["base_hash"] == "absent", name


def test_a_refused_new_file_keeps_its_window_and_text_open():
    out = _page(ONLINE + """
net.up = navigator.onLine = true; App.setState({ isOffline: false });
refuse = true;
await assert.rejects(newFile('mine'));
toasts.push([alerts, Fs.getState().modals.newFile.open, Fs.getState().modals.newFile.content]);""")
    alerts, still_open, text = out["toasts"][-1]
    assert (still_open, text) == (True, "mine")
    assert REASON in alerts[0]


def test_text_typed_while_a_new_file_waits_in_the_queue_is_still_a_new_file():
    out = _page(ONLINE + f"""
await newFile('first');
Fs.setState({{ activeBuffers: {{ '{PLAN}': {{ filename: '{PLAN}', isFS: true, content: 'first and more', originalContent: 'first', baseHash: 'a-hash', docRevision: 1 }} }} }});
await window.inSetu.ui.saveBufferFile('{PLAN}');
toasts.push((await waiting()).map(body => [body.content, body.base_hash, body.base_content]));""")
    assert out["toasts"][-1] == [["first and more", "absent", "first"]], "with its first text, in case that was saved and the answer lost"


def test_a_new_file_does_not_take_the_place_of_a_save_that_waits():
    """The queue keeps one save per file, and the base of the first: the new text would replace the file without asking."""
    out = _page(ONLINE + f"""
await send('fs/save', {{ filepath: '{PLAN}', content: 'edited', base_hash: 'the-old-text' }}, 'vfs:save:{PLAN}');
await newFile('new');
toasts.push([alerts, (await waiting()).map(body => body.content), Fs.getState().modals.newFile.open]);""")
    assert out["toasts"][-1] == [[f"'{PLAN}' was not saved: an earlier save of it is still waiting to be sent."], ["edited"], True]


def test_a_new_file_does_not_take_the_name_of_an_open_file():
    """The open file's next save would take its place in the queue, and its text would be gone."""
    out = _page(ONLINE + f"""
Fs.setState({{ activeBuffers: {{ '{PLAN}': {{ filename: '{PLAN}', isFS: true, content: 'theirs', originalContent: 'theirs', baseHash: 'a-hash', docRevision: 1 }} }} }});
await newFile('mine');
toasts.push([alerts, await waiting(), Fs.getState().modals.newFile.open]);""")
    assert out["toasts"][-1] == [[f"'{PLAN}' was not saved: a file with that name is open."], [], True]


def test_a_delete_behind_a_refused_new_file_is_kept_for_the_person():
    """It would delete the file that has the name."""
    out = _page(ONLINE + f"""
await newFile('mine');
await send('fs/delete', {{ filepath: '{PLAN}' }}, 'delete');
refuse = true;
toasts.length = 0;
await goOnline();""")
    assert (out["sent"], out["failed"]) == (["fs/save"], [["fs/save", 403], ["fs/delete", 424]])
    assert out["toasts"] == [[f"The server refused a queued new file: {REASON} 1 delete queued after it was not sent, because that could delete another file. "
                              "All of it waits under Offline, Ledger, to retry or discard.", "warning"]]


def test_a_refused_new_file_that_is_still_open_stays_a_new_file():
    """On the base of the file that has the name, its next save would be merged into that file, or replace it. The page looks at
    what is on the disk ("{}" here) when somebody saves there: before the refusal, or after it."""
    out = _page(ONLINE + f"""
const {{ reconcileBufferWithDisk }} = await import('/static/extensions/fs/fs.js');
const open = (path, content, originalContent) => Fs.setState(s => ({{ activeBuffers: {{ ...s.activeBuffers, [path]: {{ filename: path, isFS: true, content, originalContent, baseHash: 'a-hash', docRevision: 1 }} }} }}));
await newFile('first');
open('{PLAN}', 'first and more', 'first');
open('vfs://alpha/other.md', 'text', 'text');
await send('fs/save', {{ filepath: 'vfs://alpha/other.md', content: 'text', base_hash: 'a-hash' }}, 'vfs:save:vfs://alpha/other.md');
net.up = navigator.onLine = true;
await reconcileBufferWithDisk('{PLAN}');
await reconcileBufferWithDisk('vfs://alpha/other.md');
refuse = true;
await goOnline();
await reconcileBufferWithDisk('{PLAN}');
await window.inSetu.ui.saveBufferFile('{PLAN}');
toasts.push([bodies.filter(body => body.filepath === '{PLAN}').map(body => [body.content, body.base_hash, body.base_content ?? '']), Fs.getState().activeBuffers['vfs://alpha/other.md'].content]);""")
    sent, other = out["toasts"][-1]
    assert sent == [["first", "absent", ""], ["first and more", "absent", "first"]]
    assert other == "{}", "another open file follows the disk, as before"


def test_the_person_is_told_when_a_new_file_from_the_queue_is_refused():
    """They saw it saved. An edit that the server refuses shows in the ledger, as before."""
    out = _page(ONLINE + """
await newFile('mine');
await send('fs/save', { filepath: 'vfs://alpha/other.md', content: 'x', base_hash: 'a-hash' }, 'other');
toasts.length = 0;
const answers = server;
server = () => [500, { error: 'later' }];
await goOnline();
assert.deepEqual([toasts, (await queued()).length], [[], 2], 'it is sent again later');
server = answers;
refuse = true;
Date.now = ((real) => () => real() + 60000)(Date.now);
await goOnline();
assert.deepEqual(Fs.getState().activeBuffers, {}, 'a file that is not open is not opened');""")
    assert out["failed"] == [["fs/save", 403], ["fs/save", 403]]
    assert out["toasts"] == [[f"The server refused a queued new file: {REASON} It waits under Offline, Ledger, to retry or discard.", "warning"]]
