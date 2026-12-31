"""Apply sends every staged block for the file it names, and the bridge says so when a request leaves one out."""

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from insetu.core.utils_core import execute_binary

from .bridge_harness import BridgeCase, directive, file_patch

LOADER = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()
MOD, OTHER = "vfs://alpha/mod.py", "vfs://alpha/other.py"
EDIT = file_patch(MOD, "A = 1", "A = 2")
BLOCKS = {
    "delete": directive("DELETE_FILE", FILE=OTHER),
    "delete, by FROM": directive("DELETE_FILE", FROM=OTHER),
    "delete, keys in lower case": directive("DELETE_FILE", file=OTHER),
    "archive": directive("ARCHIVE_FILE", FILE=OTHER),
    "move": directive("MOVE_FILE", FROM=OTHER, TO="vfs://alpha/moved.py"),
    "relocate": directive("RELOCATE", SYMBOL="helper", FROM=OTHER, TO="vfs://alpha/moved.py"),
    "rename": directive("RENAME", TARGET="helper", REPLACE_WITH="helped", SCOPE="vfs://alpha/**/*.py"),
    "rename everywhere": directive("RENAME", TARGET="helper", REPLACE_WITH="helped", SCOPE="vfs://"),
    "rename, any file": directive("RENAME", TARGET="helper", REPLACE_WITH="helped", SCOPE="*"),
}

STAGE = """
import fs from 'node:fs';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const { normalizeVfsURI } = await import('/static/extensions/fs/fs_store.js');
window.inSetu = { ...(window.inSetu || {}), vfs: { ...(window.inSetu?.vfs || {}), normalizeVfsURI } };  // as the app sets it
const bridge = await import('/static/extensions/bridge/bridge.js');
const { BridgeStore } = bridge;
const Bridge = Object.values(bridge).find(v => typeof v === 'function' && v.prototype?._commitCleanFilesOnly) || customElements.get('insetu-ext-bridge');
const element = (props) => {
    const el = Object.create(Bridge.prototype);
    Object.entries(props).forEach(([k, value]) => Object.defineProperty(el, k, { value, configurable: true, writable: true }));
    return el;
};
const sent = [];
for (const text of JSON.parse(fs.readFileSync(IN, 'utf8'))) sent.push(await (async () => {
    BridgeStore.getState().clearPayload();
    BridgeStore.getState().parseAndAppendCells(text);
    for (const step of STEPS) {  // what the person does in the staged stack
        const st = BridgeStore.getState(), last = st.cells.at(-1);
        const [name, ...args] = JSON.parse(JSON.stringify(step).replaceAll('"ID"', JSON.stringify(last.id)));
        if (name !== 'autoSwap') { st[name](...args); continue; }
        window.inSetu.stores = { ...(window.inSetu.stores || {}), Fs: { getState: () => ({ verifyFiles: () => {} }) } };
        element({ vfs: { getGlobalManifest: true }, _autoSwaps: {}, _rejectedAutoSwaps: new Set(), _fileVerificationCache: { [args[0]]: false },
                  _findCandidateFilesForMissingTarget: () => [args[1]] })._evaluateAutoSwaps();
        await new Promise(done => setTimeout(done, 5));
    }
    const s = BridgeStore.getState();
    if (CLEAN) {  // the clean files only, by what the dry run answered
        BridgeStore.setState({ telemetry: { patches: s.cells.map((c, i) => ({ ...CLEAN[i], cell_id: c.id })) } });
        let payload = null;
        element({ api: { bindJobAction: (_url, body) => { payload = body; return async () => {}; } }, ecosystem: { pinnedRepos: new Set(['ALL']) } })._commitCleanFilesOnly();
        return { text: payload.text, active_files: payload.active_files };
    }
    return { text: s.getCompiledPayload(), active_files: s.getActiveFiles(), ids: s.cells.map(c => c.id), files: s.cells.map(c => c.file) };
})());
fs.writeFileSync(OUT, JSON.stringify(sent));
process.exit(0);
"""


def staged(*texts, clean=None, steps=()):
    """What Apply sends for each patch: the staged stack's text and the files it names. With `clean`, the dry run's
    patches, it is what "apply the clean files only" sends. `steps` are calls on the store before that, with
    'ID' for the last block's."""
    if not shutil.which("node"):
        pytest.skip("Node.js binary is not installed in PATH")
    with tempfile.TemporaryDirectory() as folder:
        given, sent = Path(folder) / "in.json", Path(folder) / "out.json"
        given.write_text(json.dumps(texts), encoding="utf-8")
        script = STAGE.replace("IN", json.dumps(given.as_posix())).replace("OUT", json.dumps(sent.as_posix())).replace("CLEAN", json.dumps(clean)).replace("STEPS", json.dumps(steps))
        res = execute_binary(["node", "--import", LOADER.as_posix(), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60.0)
        assert sent.exists(), (res.stderr or "")[-1500:]
        return json.loads(sent.read_text(encoding="utf-8"))


class TestApplyLeavesNothingOut(BridgeCase):
    def setUp(self):
        super().setUp()
        self.seed()

    def fresh(self):
        """A workspace of its own: inSetu's file list doesn't see what a test puts back by hand."""
        self.tearDown()
        self.doCleanups()
        self.setUp()

    def seed(self):
        self.put("alpha/mod.py", "A = 1\n")
        self.put("alpha/other.py", "def helper():\n    return 1\n")

    def apply(self, sent):
        answer = self.sync(sent["text"], active_files=sent["active_files"])
        print(answer.get("message"), [(p["original_file"], p["status"], p["error_message"]) for p in answer["patches"]])  # shown when a test fails
        return answer

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_text(encoding="utf-8") for p in sorted((self.root / "alpha").rglob("*.py"))}

    def test_a_block_beside_another_files_block_is_applied(self):
        """After it, alone or under a FILE line that names the other file, or before it."""
        texts = {f"{name}, {how}": f"{head}{block}{tail}" for name, block in BLOCKS.items() for how, head, tail in (
            ("alone", f"{EDIT}\n\n", ""), ("under another file's line", f"{EDIT}\n\n{'<' * 7} FILE: {MOD}\n", ""), ("first", "", f"\n\n{EDIT}"))}
        for case, text, sent in zip(texts, texts.values(), staged(*texts.values())):
            with self.subTest(case):
                self.fresh()
                self.sync(text)  # the whole patch, no file list
                whole = self.files()
                self.fresh()
                answer = self.apply(sent)
                self.assertEqual((answer["can_commit"], answer["summary"]["resolved"]), (True, 2), answer["patches"])
                self.assertEqual({p["cell_id"] for p in answer["patches"]}, set(sent["ids"]), "the answer finds its card")
                self.assertEqual(self.files(), whole)
                self.assertIn("A = 2", whole["alpha/mod.py"])
                self.assertNotIn("def helper", whole.get("alpha/other.py", ""))

    def test_the_last_of_a_repeated_key_and_file_before_from_name_the_file(self):
        """As the parser reads them."""
        blocks = [f"{'<' * 7} DELETE_FILE\nFILE: {MOD}\nFILE: {OTHER}\n{'>' * 7} EXECUTE", directive("DELETE_FILE", FROM=MOD, FILE=OTHER),
                  directive("ARCHIVE_FILE", FROM=MOD, FILE=OTHER),
                  directive("MOVE_FILE", FILE=MOD, FROM=OTHER, TO="vfs://alpha/moved.py")]
        for sent in staged(*(f"{EDIT}\n\n{b}" for b in blocks)):
            self.fresh()
            self.assertTrue(self.apply(sent)["can_commit"], sent)
            self.assertEqual(sent["files"], [MOD, OTHER])
            self.assertEqual((self.text("alpha/mod.py"), self.text("alpha/other.py")), ("A = 2\n", None))

    def test_a_path_without_its_scheme_is_shown_as_its_file_and_refused(self):
        [sent] = staged(f"{EDIT}\n\n{directive('DELETE_FILE', FILE='alpha/other.py')}")
        self.assertEqual(sent["files"], [MOD, OTHER])
        self.assertFalse(self.apply(sent)["can_commit"])
        self.assertEqual(self.text("alpha/mod.py"), "A = 1\n")

    def test_a_block_whose_file_the_person_changed_is_applied_to_the_new_one(self):
        """By a moved path, another file for the whole card, or the editor (its FILE line, or the block's own). Never to the old one."""
        third, text = "vfs://alpha/third.py", directive("DELETE_FILE", FILE=OTHER)
        for steps in ([["useMovedPath", "ID", third]], [["updateGroupFile", OTHER, third]], [["updateCellFile", "ID", third]],
                      [["updateCellText", "ID", f"{'<' * 7} FILE: {third}\n{text}"]],
                      [["updateCellText", "ID", f"{'<' * 7} FILE: {OTHER}\n{directive('DELETE_FILE', FILE=third)}"]]):
            with self.subTest(steps[0][0]):
                self.fresh()
                self.put("alpha/third.py", "T = 1\n")
                [sent] = staged(f"{EDIT}\n\n{text}", steps=steps)
                self.assertEqual(sent["files"], [MOD, third])
                self.assertTrue(self.apply(sent)["can_commit"])
                self.assertEqual((self.text("alpha/third.py"), self.text("alpha/other.py")), (None, "def helper():\n    return 1\n"))

    def test_only_the_person_points_a_directive_elsewhere(self):
        """A missing file's one look-alike, or the path the bridge resolved, moves an edit's card and never a delete's."""
        third = "vfs://alpha/third.py"
        for steps in ([["autoSwap", OTHER, third]], [["takeResolvedPaths", {"patches": [{"cell_id": "ID", "original_file": OTHER, "resolved_file": third}]}]]):
            for block, shown in ((directive("DELETE_FILE", FILE=OTHER), OTHER), (file_patch(OTHER, "return 1", "return 2"), third)):
                [sent] = staged(f"{EDIT}\n\n{block}", steps=steps)
                self.assertEqual(sent["files"], [MOD, shown], steps)

    def test_two_blocks_with_one_id_are_told_apart(self):
        """Two repaired patches in one text each number their blocks from zero."""
        numbered = [t.replace("\n", f"\n{'<' * 7} ID: cell_0\n", 1) for t in (EDIT, file_patch(OTHER, "return 1", "return 2"))]
        [sent] = staged("\n\n".join(numbered))
        self.assertEqual(len(set(sent["ids"])), 2)
        self.assertTrue(self.apply(sent)["can_commit"])

    def test_a_block_the_bridge_does_not_know_still_stops_the_patch(self):
        """A mistyped directive under its own FILE line, or an edit with a wrong name after a delete under one FILE line."""
        for text in (f"{EDIT}\n\n{'<' * 7} FILE: {OTHER}\n{'<' * 7} DELETEFILE\nFILE: {OTHER}\n{'>' * 7} EXECUTE",
                     f"{'<' * 7} FILE: {MOD}\n{directive('DELETE_FILE', FILE=OTHER)}\n{'<' * 7} REPLACE_ALL\nA = 1\n{'>' * 7} REPLACE"):
            before = self.files()
            self.assertFalse(self.sync(text)["can_commit"])
            self.assertEqual(self.files(), before)

    def test_a_cut_off_delete_is_refused(self):
        """Its path may have lost its end, so Apply names it and deletes nothing, with or without a FILE line above it."""
        cut = BLOCKS["delete"].rsplit("\n", 1)[0]
        for sent in staged(f"{EDIT}\n\n{cut}", cut):
            before = self.files()
            answer = self.apply(sent)
            self.assertFalse(answer["can_commit"])
            self.assertTrue(any("Unclosed" in str(p["error_message"]) for p in answer["patches"]), answer)
            self.assertEqual(self.files(), before)

    def test_applying_the_clean_files_only_leaves_none_of_their_blocks_out(self):
        """A rename is reported on a file it changed, not on the scope its block names."""
        text = f"{file_patch(MOD, 'A = 9', 'A = 2')}\n\n{BLOCKS['rename']}"
        [sent] = staged(text, clean=self.sync(text, dry_run=True)["patches"])
        answer = self.apply(sent)
        self.assertEqual((answer["can_commit"], answer["summary"]["resolved"]), (True, 1))
        self.assertEqual(self.files()["alpha/other.py"], "def helped():\n    return 1\n")

    def test_the_bridge_refuses_a_patch_with_a_block_for_a_file_the_request_leaves_out(self):
        """Nothing is written, and the answer names the block's file. It used to say it applied, without that block."""
        for name in ("delete", "archive", "move", "relocate", "rename"):
            for dry_run in (False, True):
                with self.subTest(name, dry_run=dry_run):
                    before = self.files()
                    answer = self.sync(f"{EDIT}\n\n{BLOCKS[name]}", active_files=[MOD], dry_run=dry_run)
                    self.assertFalse(answer["can_commit"])
                    self.assertEqual(self.files(), before)
                    left_out = [p for p in answer["patches"] if p["status"] == "failed"]
                    self.assertEqual((len(left_out), answer["summary"]["total_patches"]), (1, 2))
                    self.assertIn("active_files", left_out[0]["error_message"])
                    self.assertTrue(left_out[0]["cell_id"])
