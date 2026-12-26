"""What the browser says after a delete: only what the server's answer says was deleted."""
import json

import pytest

from tests.unit.test_testing_card import _run_node

HELD = "'{}' is a protected file. The change was not written; it waits for a person to confirm it."
PROTECTED, NOTES, SRC, GONE = "vfs://alpha/pyproject.toml", "vfs://alpha/notes.md", "vfs://alpha/src", "vfs://nowhere/x.py"
PARTLY = "Bulk operation (1 item(s)) queued. Not done: "

# The real screen code and a server that gives one answer. `shown` is what the person sees; `evicted`, the files the screen drops.
PAGE = """
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
await import('/static/extensions/system/system.js');
const answer = %s;
const shown = { toasts: [], status: [], evicted: [] };
globalThis.confirm = window.confirm = () => true;
window.inSetu.api = { post: async () => ({ ok: true, status: 202, json: async () => answer }) };
window.inSetu.stores.Toast = { getState: () => ({ addToast: (text, intent) => shown.toasts.push([text, intent]) }) };
window.inSetu.ui.setGlobalStatus = (text) => shown.status.push(text);
const Fs = window.inSetu.stores.Fs;
const files = %s;
Fs.setState({ activeBuffers: Object.fromEntries(files.map(f => [f.isDir ? f.filepath + 'main.py' : f.filepath, { isFS: true }])), closeBuffer: (path) => { if (!shown.evicted.includes(path)) shown.evicted.push(path); } });
const remove = (file) => window.ExtensionRegistry.getEntityActions('file', file).find(a => a.id === 'vfs-delete');
"""


def _after(answer, files, act):
    """What the page shows after the script `act`, on `files` ((path, is a folder) pairs), was answered with `answer`."""
    listed = [{"filepath": path + "/" * is_dir, "isDir": is_dir, "isFS": True} for path, is_dir in files]
    out = _run_node(PAGE % (json.dumps(answer), json.dumps(listed)) + act + "\nconsole.log(JSON.stringify(shown));")
    return json.loads(out.strip().splitlines()[-1])


def _single(answer, path=NOTES):
    return _after(answer, [(path, False)], "await remove(files[0]).asyncAction(files[0]);")


def _bulk(answer, *files):
    return _after(answer, files, "await remove(files[0]).bulkAction(files);")


def _deleted(*paths):
    return [{"filepath": path, "operation": "delete"} for path in paths]


@pytest.mark.parametrize("answer", [
    {"status": "accepted", "mutations": _deleted(NOTES)},
    {"status": "accepted", "job_id": "offline_queue"},  # queued in the browser: the answer names no change
], ids=["online", "offline"])
def test_a_single_delete_that_was_taken_closes_the_file(answer):
    shown = _single(answer)
    assert shown["evicted"] == [NOTES]
    offline = "job_id" in answer
    assert shown["toasts"] == [["Queued offline: notes.md", "warning"] if offline else ["Deleted notes.md", "success"]]


def test_a_single_delete_held_for_a_person_says_so_and_keeps_the_file():
    held = HELD.format(PROTECTED)
    shown = _single({"status": "pending_confirmation", "protected": True, "message": held}, PROTECTED)
    assert shown == {"toasts": [[held, "warning"]], "status": [], "evicted": []}


@pytest.mark.parametrize("answer", [
    {"status": "accepted", "message": "Bulk operation (2 item(s)) queued.", "mutations": _deleted(NOTES, SRC + "/")},
    {"status": "accepted", "job_id": "offline_queue"},
], ids=["online", "offline"])
def test_a_bulk_delete_that_was_taken_whole_counts_every_item(answer):
    shown = _bulk(answer, (NOTES, False), (SRC, True))
    assert shown["status"] == ["Deleted 2 item(s)"]
    assert shown["toasts"] == [["Deleted 2 item(s)", "warning" if "job_id" in answer else "success"]]
    assert shown["evicted"] == [NOTES, SRC + "/main.py"]


@pytest.mark.parametrize("path, reason, extra", [
    (PROTECTED, HELD.format(PROTECTED), {"protected": [{"filepath": PROTECTED, "status": "pending_confirmation", "status_code": 202}]}),
    (GONE, f"'{GONE}' does not resolve to a path in a mounted volume", {"refused": [{"filepath": GONE, "kind": "unresolvable"}]}),
], ids=["held", "refused"])
def test_a_bulk_delete_done_in_part_names_the_rest_and_keeps_it(path, reason, extra):
    answer = {"status": "accepted", "message": PARTLY + reason, "mutations": _deleted(NOTES), **extra}
    shown = _bulk(answer, (NOTES, False), (path, False))
    assert shown == {"toasts": [[PARTLY + reason, "warning"]], "status": [PARTLY + reason], "evicted": [NOTES]}


def test_saving_a_protected_file_keeps_its_own_message():
    """Its answer says `protected` too, but it was written."""
    answer = {"status": "accepted", "protected": True, "message": f"Saved '{PROTECTED}' after its checks passed."}
    shown = _after(answer, [(PROTECTED, False)], "await window.inSetu.sys.executeWorkspaceMutation('fs/save', { filepath: files[0].filepath });")
    assert shown["toasts"] == [["Saved pyproject.toml", "success"]]


# Opens a file in the editor of its extension and presses Delete there. `closed` are the windows that shut.
EDITORS = {
    "note": ("vfs://alpha/.insetu-data/notes/plan.md", """
await import('/static/extensions/notes/ext_notes.js');
const Notes = window.inSetu.stores.Notes;
Notes.setState({ editNoteFilepath: files[0].filepath, fetchNotes: () => {} });
const editor = new (customElements.get('insetu-ext-notes-editor'))();
editor.filepath = files[0].filepath;
const press = () => editor._deleteNote();
const open = () => Notes.getState().editNoteFilepath;
"""),
    "ticket": ("vfs://alpha/.insetu-data/tracker/tasks/open/task_1.md", """
await import('/static/extensions/tracker/ext_tracker.js');
const Kanban = window.inSetu.stores.Kanban;
Kanban.setState({ editTaskForm: { filepath: files[0].filepath }, fetchTasks: () => {} });
const press = () => new (customElements.get('insetu-tracker-edit-projection'))()._deleteTask();
const open = () => Kanban.getState().editTaskForm.filepath;
"""),
}
PRESS_DELETE = """
shown.closed = [];
window.Sutram.stores.Layout.setState({ closeWindow: (id) => shown.closed.push(id), unpinFromColumn: () => {} });
await press();
shown.open = open();
"""


@pytest.mark.parametrize("editor", EDITORS)
def test_a_delete_held_for_a_person_keeps_the_editor_open(editor):
    path, page = EDITORS[editor]
    held = HELD.format(path)
    shown = _after({"status": "pending_confirmation", "protected": True, "message": held}, [(path, False)], page + PRESS_DELETE)
    assert shown["closed"] == []
    assert shown["open"] == path
    assert shown["toasts"] == [[held, "warning"]]


@pytest.mark.parametrize("editor, window", [("note", "notes:editor"), ("ticket", "tracker:edit")])
@pytest.mark.parametrize("answer", [{"mutations": []}, {"job_id": "offline_queue"}], ids=["online", "offline"])
def test_a_delete_that_was_taken_closes_the_editor(editor, window, answer):
    path, page = EDITORS[editor]
    shown = _after({"status": "accepted", **answer}, [(path, False)], page + PRESS_DELETE)
    assert window in shown["closed"]
