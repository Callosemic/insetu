"""What the Bridge screen and the agent chat offer after a patch that didn't go through: the real bridge's answers, given
to the real screen code in Node.js. The repair buttons go by one field, `new_text_helps`, set where a failure is made."""
import json
import unittest
from unittest.mock import patch

from insetu.core.bridge import bridge_commit, bridge_resolve
from insetu.core.bridge.engine_bridge import _background_bridge_sync, bridge_bp
from insetu.core.sdk import execution_frame
from tests.unit.bridge_harness import MARK, BridgeCase, directive, file_patch, full
from tests.unit.bridge_screen import node

A, B = "vfs://alpha/a.py", "vfs://alpha/b.py"


class TestWhatIsOffered(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "def go():\n    return 1\n\n\ndef stay():\n    return 1\n")
        self.put("alpha/b.py", "def go():\n    return 2\n")
        self.put("alpha/conftest.py", "def keep():\n    return 1\n")
        self.put("alpha/n.json", '{"a": 1}\n')

    def test_the_repair_buttons_are_there_only_when_new_text_can_help(self):
        relocate = lambda symbol, start=A, end=B: directive("RELOCATE", FROM=start, SYMBOL=symbol, TO=end)  # noqa: E731
        moved = directive("MOVE_FILE", FROM=A, TO="vfs://alpha/c.py")
        cases = {
            "the text isn't there": (True, file_patch(A, "no such line", "x"), {}),
            "the text is there twice": (True, file_patch(A, "    return 1", "    return 3"), {}),
            "it breaks the syntax": (True, file_patch(A, "def go():\n    return 1", "def go(:\n    return 1"), {}),
            "a JSON path that fits nothing": (True, f"{MARK} FILE: vfs://alpha/n.json\n{MARK} JSON_PATCH\nnot json\n{'>' * 7} REPLACE", {}),
            "an edit cut off": (True, f"{MARK} FILE: {A}\n{MARK} SEARCH\ndef go", {}),
            "a new file cut off": (True, f"{MARK} FILE: vfs://alpha/new.py\n{MARK} SEARCH\n{'=' * 7}\nx = 1", {}),
            "a move cut off": (True, f"{MARK} MOVE_FILE\nFROM: {A}\nTO: vfs://alpha/c.py", {}),
            "no such symbol": (True, relocate("nope"), {}),
            "a delete to confirm": (False, directive("DELETE_FILE", FILE=A), {}),
            "a file to overwrite": (False, file_patch(A, "", "x = 1"), {}),
            "text that is there already": (False, file_patch(A, "def stay():", "def stay():\n    return 1"), {}),
            "a read-only mount": (False, file_patch("ws://other/a.py", "x", "y"), {}),
            "a locked repository": (False, file_patch(A, "def go", "def went"), {"pinned_repos": ["beta"]}),
            "an inexact address": (False, file_patch("alpha/a.py", "def go", "def went"), {}),
            "an unknown repository": (False, file_patch("vfs://nope/a.py", "def go", "def went"), {}),
            "an unknown file": (False, file_patch("vfs://alpha/none.py", "def go", "def went"), {}),
            "an unknown source": (False, relocate("go", start="vfs://alpha/none.py"), {}),
            "a file moved earlier": (False, moved + "\n" + file_patch(A, "def go", "def went"), {}),
            "a credential file": (False, file_patch("vfs://alpha/.env", "a", "b"), {}),
            "out of a protected file": (False, relocate("keep", start="vfs://alpha/conftest.py"), {}),
            "the target has it": (False, relocate("go"), {}),
            "a file already there": (False, directive("MOVE_FILE", FROM=A, TO=B), {}),
            "a refused protected change": (False, file_patch("vfs://alpha/conftest.py", "return 1", "return 2"), {}),
        }
        answers = {}
        for name, (helps, text, data) in cases.items():
            with full():
                answers[name] = self.sync(text, dry_run=True, **data)
            self.assertFalse(answers[name]["can_commit"], name)
            self.assertEqual(any(p.get("new_text_helps") for p in answers[name]["patches"]), helps, (name, answers[name]["patches"]))
        offered = node("const answers = " + json.dumps(answers) + """;
const result = {};
for (const [name, tel] of Object.entries(answers)) {
    const b = buttons(tel);
    result[name] = [!!b['copy-repair-prompt'], !!b['ai-repair-all'], !!b['ai-repair-cell'], BridgeStore.getState().hasRepairable(tel)];
}
console.log(JSON.stringify(result));
""")
        self.assertEqual(offered, {name: [helps] * 4 for name, (helps, *_rest) in cases.items()})

    def test_a_refused_patch_wrote_nothing_and_every_block_says_so(self):
        """One change is refused, so no file is offered as clean; with a plain miss the others still are."""
        plain, kept = file_patch(B, "return 2", "return 3"), file_patch("vfs://alpha/conftest.py", "return 1", "return 2")
        with full():
            refused = self.sync(plain + "\n\n" + kept, dry_run=True)
        missed = self.sync(plain + "\n\n" + file_patch(A, "no such line", "x"), dry_run=True)
        self.assertEqual([(p["status"], "not_written" in p["flags"]) for p in refused["patches"]], [("failed", True)] * 2)
        self.assertEqual((refused["summary"]["resolved"], refused["summary"]["failed"]), (0, 2))
        self.assertIn("already waiting", refused["patches"][1]["error_message"])
        offered = node(f"console.log(JSON.stringify([{json.dumps(refused)}, {json.dumps(missed)}].map(t => !!buttons(t)['commit-clean-files'])));")
        self.assertEqual(offered, [False, True])

    def test_every_way_to_refuse_a_whole_patch_fails_every_block(self):
        text = file_patch(A, "def go", "def went") + "\n\n" + file_patch(B, "return 2", "return 3")
        real, resolve_group = bridge_commit.recheck_disk, bridge_resolve.resolve_group

        def edited_meanwhile(tx):
            self.put("alpha/b.py", "x = 'mine'\n")
            real(tx)

        def unreadable(tx, raw_target_file, blocks):
            if raw_target_file == A:
                raise PermissionError("may not be read")
            return resolve_group(tx, raw_target_file, blocks)
        for way in (patch("insetu.core.bridge.confirmations.session_write_refusal", return_value="read-only in this session"),
                    patch.object(bridge_commit, "execute_vfs_batch", side_effect=PermissionError("the door says no")),
                    patch.object(bridge_commit, "recheck_disk", edited_meanwhile),
                    patch.object(bridge_resolve, "resolve_group", unreadable)):
            self.put("alpha/b.py", "def go():\n    return 2\n")
            with self.subTest(way=way.attribute), way:
                answer = self.sync(text, session_id="s1")
            self.assertEqual((answer["status"], answer["can_commit"]), ("failed", False), answer)
            self.assertEqual([(p["status"], "not_written" in p["flags"]) for p in answer["patches"]], [("failed", True)] * 2, answer["patches"])

    def test_blocks_after_an_unreadable_file_are_listed_once_beside_a_refused_header(self):
        banned = "vfs://alpha/.env"
        text = "\n\n".join([file_patch(banned, "a", "b"), file_patch(banned, "c", "d"), file_patch(A, "def go", "def went"), file_patch(B, "return 2", "return 3")])
        real = bridge_resolve.resolve_group

        def unreadable(tx, raw_target_file, blocks):
            if raw_target_file == A:
                raise PermissionError("may not be read")
            return real(tx, raw_target_file, blocks)
        with patch.object(bridge_resolve, "resolve_group", unreadable):
            answer = self.sync(text)
        self.assertEqual([p["original_file"] for p in answer["patches"]], [banned, A, B], "one answer for the header, one for each other block")

    def test_the_repair_prompt_gets_the_files_as_the_rest_of_the_patch_leaves_them(self):
        """Also with an edit below the block that failed, which its author hasn't seen applied."""
        text = "\n\n".join([directive("RELOCATE", FROM=A, SYMBOL="nope", TO=B), file_patch(A, "def stay", "def stayed")])
        with execution_frame(origin="ui"):
            answer = _background_bridge_sync(bridge_bp.get_context("default"), text=text, dry_run=True)["artifact"]
        self.assertEqual(answer["post_valid_buffers"], {A: "def go():\n    return 1\n\n\ndef stayed():\n    return 1\n"})

    def test_only_a_failure_that_new_text_can_help_reaches_the_healer(self):
        """The healer is told to do a failed RELOCATE another way, which could delete what the target already has."""
        for symbol, asked in (("go", 0), ("nope", 1)):
            with self.subTest(symbol=symbol), execution_frame(origin="ui"), \
                    patch("insetu.core.bridge.engine_bridge.log_bridge_heal_audit") as healed:  # called for each block it gets
                text = directive("RELOCATE", FROM=A, SYMBOL=symbol, TO=B)
                _background_bridge_sync(bridge_bp.get_context("default"), text=text, dry_run=True, auto_heal=True)
                told = [call.kwargs["instructions_sent"] for call in healed.call_args_list]
                self.assertEqual((len(told), all("the same RELOCATE" in words for words in told)), (asked, True))


class TestTheScreensOwnRules(unittest.TestCase):
    def test_run_tests_goes_by_the_files_a_transaction_changed(self):
        """A RENAME over every repository is reported on its scope ('*'), which was taken for a repository's name."""
        node("""
const files = (...patches) => touchedFiles({ patches });
assert.deepEqual(files({ resolved_file: '*', changed_files: ['vfs://alpha/a.py', 'vfs://beta/b.py'] }, { changed_files: ['vfs://alpha/a.py'] }), ['vfs://alpha/a.py', 'vfs://beta/b.py']);
assert.deepEqual(files({ resolved_file: '*', changed_files: [] }, { resolved_file: 'vfs://alpha/a.py', changed_files: ['vfs://alpha/a.py'] }), ['vfs://alpha/a.py']);
// nothing changed (every block already applied): the repositories the patches name can still be tested
assert.deepEqual(files({ resolved_file: 'vfs://alpha/a.py', changed_files: [] }), ['vfs://alpha/a.py']);
assert.deepEqual(files({ original_file: 'vfs://alpha/', changed_files: [] }), ['vfs://alpha/']);
for (const scope of ['*', 'vfs://', 'vfs://*', 'vfs://*/a.py']) assert.deepEqual(files({ resolved_file: scope, changed_files: [] }), [], scope);
assert.deepEqual(touchedFiles(null), []);
for (const flag of ['not_written', 'already_there']) assert.ok(BRIDGE_FLAG_UI_MAP[flag], flag);
console.log('true');
""")

    def test_the_agent_chats_apply_repairs_only_what_new_text_can_help(self):
        """It shows a refused write as it is, and starts a repair for a patch that didn't match."""
        node("""
const { InSetuAgentStagedStacks } = await import('/static/extensions/agent/agent_staged_stacks.js');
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
const answer = (patch) => ({ mode: 'live', status: 'failed', can_commit: false, patches: [{ cell_id: 'c1', status: 'failed', flags: [], ...patch }] });
const refused = await applyWith(answer({ flags: ['not_written'], new_text_helps: false }));
assert.equal(refused.sent.length, 1, 'no repair is started');
assert.equal(refused.shown?.status, 'failed', 'the refusal is shown');
const missed = await applyWith(answer({ new_text_helps: true }));
assert.equal(missed.sent.length, 2);
assert.equal(missed.sent[1].auto_heal, true);
console.log('true');
""")
