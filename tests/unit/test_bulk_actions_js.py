"""Moving, archiving or deleting several items in the browser: what it sends, and that it says only what the server's answer says was done."""
import pytest

from tests.unit.test_delete_messages_js import NOTES, PARTLY, PROTECTED, SRC, _after

FILE = "vfs://alpha/setup.md"
REFUSED = f"'{PROTECTED}' is a protected file, so it can't be moved."

# The person picks the action for all files; a move then asks for the folder.
ACTIONS = {
    "Moved {} item(s) to /vfs://beta": ("vfs-move", "await window.inSetu.stores.App.getState().browserConfig.callback('vfs://beta/');"),
    "Archived {} item(s)": ("vfs-archive", ""),
    "Deleted {} item(s)": ("vfs-delete", ""),
}
MOVES = list(ACTIONS)[:2]
ACT = """
const action = window.ExtensionRegistry.getEntityActions('file', files[0]).find(a => a.id === '%s');
window.inSetu.stores.Selection.setState({ clearSelection: () => { shown.cleared = true; } });
const answered = window.inSetu.api.post;
window.inSetu.api.post = (route, { operations }, { pendingMutations, deletedMutations }) => {
    Object.assign(shown, { operations, arriving: pendingMutations, leaving: deletedMutations });
    return answered();
};
await action.bulkAction(files);
%s
"""


def _bulk(done, answer, *files):
    return _after(answer, files, ACT % ACTIONS[done])


def _relocated(*paths):
    """The changes that the server lists for a move: each file leaves its old place and lands in the new one."""
    pairs = [(path, path.replace("alpha/", "beta/")) for path in paths]
    return [change for old, new in pairs for change in (
        {"filepath": old, "operation": "delete", "relocated_to": new.rstrip("/")},
        {"filepath": new, "operation": "save", "relocated_from": old.rstrip("/")},
    )]


@pytest.mark.parametrize("done", MOVES)
@pytest.mark.parametrize("answer", [
    {"message": "Bulk operation (2 item(s)) queued.", "mutations": _relocated(NOTES, SRC + "/")},
    {"job_id": "offline_queue"},  # queued in the browser: the answer names no change
], ids=["online", "offline"])
def test_a_bulk_move_or_archive_that_was_taken_whole_counts_every_item(done, answer):
    shown = _bulk(done, {"status": "accepted", **answer}, (NOTES, False), (SRC, True))
    assert shown["toasts"] == [[done.format(2), "warning" if "job_id" in answer else "success"]]
    assert shown["status"] == [done.format(2)]
    assert shown["cleared"]


@pytest.mark.parametrize("done, action, arriving", [
    ("Moved {} item(s) to /vfs://beta", "move", ["vfs://beta/notes.md", "vfs://beta/src"]),
    ("Archived {} item(s)", "archive", []),
    ("Deleted {} item(s)", "delete", []),
], ids=["move", "archive", "delete"])
def test_a_bulk_action_sends_each_item_and_marks_what_leaves_and_arrives(done, action, arriving):
    """The file list shows a queued change by these marks."""
    shown = _bulk(done, {"job_id": "offline_queue"}, (NOTES, False), (SRC, True))
    places = [{"dest_path": place} for place in arriving] or [{}, {}]
    assert shown["operations"] == [
        {"action": action, "filepath": NOTES, "is_dir": False, **places[0]},
        {"action": action, "filepath": SRC, "is_dir": True, **places[1]},
    ]
    assert (shown["leaving"], shown["arriving"]) == ([NOTES, SRC], arriving)


def test_a_move_and_a_delete_queued_offline_stay_two_requests():
    """The server refuses a batch that does both. A queued request replaces an earlier one that has the same key."""
    shown = _after({"job_id": "offline_queue"}, [(NOTES, False), (SRC, True)], """
shown.sent = [];
Date.now = () => 1;  // both in one moment
const answered = window.inSetu.api.post;
window.inSetu.api.post = (route, { operations }, { collapseKey }) => { shown.sent.push([collapseKey, operations.map(op => op.action)]); return answered(); };
for (const id of ['vfs-archive', 'vfs-delete']) await window.ExtensionRegistry.getEntityActions('file', files[0]).find(a => a.id === id).bulkAction(files);
""")
    (first, moves), (second, deletes) = shown["sent"]
    assert (moves, deletes) == (["archive"] * 2, ["delete"] * 2)
    assert first != second


@pytest.mark.parametrize("done", MOVES)
def test_a_bulk_move_or_archive_done_in_part_names_the_rest(done):
    answer = {"status": "accepted", "message": PARTLY + REFUSED, "mutations": _relocated(NOTES), "refused": [{"filepath": PROTECTED, "kind": "protected"}]}
    shown = _bulk(done, answer, (NOTES, False), (PROTECTED, False))
    assert shown["toasts"] == [[PARTLY + REFUSED, "warning"]]
    assert shown["status"] == [PARTLY + REFUSED]


@pytest.mark.parametrize("done", MOVES)
def test_a_file_that_landed_on_a_refused_ones_place_does_not_count_for_it(done):
    """Another item's new place can be the refused item's own path."""
    landed = {"filepath": FILE, "operation": "save", "relocated_from": NOTES}
    answer = {"status": "accepted", "message": PARTLY + REFUSED, "mutations": [*_relocated(NOTES)[:1], landed], "refused": [{"filepath": FILE}]}
    assert _bulk(done, answer, (NOTES, False), (FILE, False))["status"] == [PARTLY + REFUSED]
