"""What machines may do, checked against the real app (see docs/models/origins_and_authority.md).

Each app-level test boots insetu in a throwaway HOME and workspace in its own process (authority_harness.py), so no
boot ever reaches the checkout (#58). Each test names, in its docstring, why it fails before the plan's Phase 1.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from akasa.process import execute_binary
from tests.fitness.rules_threads import check_thread_context

UNIT_DIR = Path(__file__).resolve().parent
REPO_ROOT = UNIT_DIR.parents[1]
HARNESS = UNIT_DIR / "authority_harness.py"
LOADER_PATH = (UNIT_DIR / "js_loader.mjs").resolve()

# Key-like settings fields that are deliberately not secure, each with its reason. The list only shrinks.
SECRET_FIELD_REVIEWED = {}


def run_scenario(name, timeout=600, env=None):
    proc = subprocess.run(
        [sys.executable, "-I", HARNESS.as_posix(), name],
        capture_output=True, text=True, timeout=timeout, cwd=UNIT_DIR.as_posix(), env={**os.environ, **(env or {})},
    )
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT: "):
            return json.loads(line[len("RESULT: "):])
    raise AssertionError(f"Scenario '{name}' produced no result.\nSTDOUT:\n{proc.stdout[-4000:]}\nSTDERR:\n{proc.stderr[-4000:]}")


class TestMachineAuthority(unittest.TestCase):

    def test_no_route_returns_a_secret(self):
        """Fails today: security.settings, security.settings.schema and system.config (also over MCP) return the master key."""
        result = run_scenario("sweep")
        self.assertGreater(result["swept"], 200, "The sweep must walk the whole registry.")
        self.assertEqual(result["leaks"], {}, "No reply may carry a secret, a key, the session token or ciphertext.")
        self.assertEqual(result["on_disk"], {}, "No file but the three key files may hold a planted secret in the clear "
                                                "(Neon medium, high, Carbon: the sweep searched no files).")

    def test_mcp_list_call_and_routine_ban_agree(self):
        """Fails today: the 32 settings routes are neither MCP tools nor banned in routines, and hooks.execute,
        system.reboot and system.workspaces.delete are MCP tools although banned in routines. Since Decisions 12-18 Q1,
        MCP is read-only: it lists the machine-callable reads (risk="read", or a GET), and routines may call any."""
        result = run_scenario("exposure")
        summary = sorted({f"{m['cap']} (listed={m['mcp_listed']}, banned={m['routine_banned']})" for m in result["mismatches"]})
        self.assertEqual(summary, [], "MCP lists exactly the machine-callable read routes; the routine ban is the machine answer.")

    def test_no_machine_capability_writes_a_workspace_file_without_a_session(self):
        """Decisions 12-18 Q1: every capability a machine may call, called as a routine with no agent session and aimed
        at a repository's files, changes none of them; the VFS write gate (where the session rule is installed) refuses."""
        result = run_scenario("machine_writes")
        self.assertTrue(result["gate_installed"], "App boot must install the session rule in akasa's write gate.")
        self.assertGreater(result["called"], 50, "The sweep must walk every machine-callable capability.")
        self.assertEqual(result["changed"], [], "A machine changed a workspace file with no session.")
        for writer in ("fs.save", "fs.move", "fs.delete"):
            self.assertIn(writer, result["refused_at_the_gate"], f"{writer} must reach the write gate and be refused there.")
        self.assertIn("only inside an agent session", result["replies"].get("bridge.sync", ""), "the bridge refuses before its ledger")

    def test_mcp_cannot_call_unlisted_capabilities(self):
        """Fails today: tools/call runs any capability by name that tools/list hides, settings writes included."""
        result = run_scenario("unlisted")
        self.assertEqual(result["ran"], [], "A capability missing from tools/list must answer 'Unknown tool'.")
        self.assertFalse(result["pypi_token_changed"], "An MCP client stored a PyPI token through a hidden route.")

    def test_machines_cannot_change_configuration(self):
        """Fails today: MCP calls and routine-origin calls change settings, secrets and config files."""
        result = run_scenario("configuration")
        self.assertEqual(result["changed"], {}, "No machine may change a configuration file.")
        self.assertTrue(result["llm_profiles_read_ok"], "Reading llm.profiles stays open to machines.")
        self.assertEqual(result["write_branch_reached"], [], "All five blind reviews: _method='GET' with a write payload "
                         "ran the write branch of llm.profiles and system.config (only Layer 2 stopped the write).")
        self.assertEqual(result["reads_failed"], [], "The reads must succeed, not just avoid the write branch (fix review).")
        self.assertEqual(result["changed_after_reads"], [], "A read with a write payload changes no file.")

    def test_machines_cannot_write_a_repositorys_git_folder(self):
        """Failed before #142: fs.save accepted vfs://alpha/.git/config from an MCP client, and git status then ran
        the core.fsmonitor command it named."""
        result = run_scenario("git_config")
        self.assertEqual(result["changed"], [], f"No machine may change a repository's git folder: {result['replies']}")
        self.assertFalse(result["fsmonitor_ran"])

    def test_machines_cannot_plant_a_bare_repository_for_git_to_find(self):
        """Failed before safe.bareRepository=explicit (#142, check 4): a bare repository written into alpha/sub, then
        git.fetch_preview on alpha/sub, ran the uploadpack command its config named."""
        result = run_scenario("bare_sub")
        self.assertFalse(result["uploadpack_ran"], f"git ran a command from a planted repository: {result['fetch']}")
        # Refused before git starts, whatever its version (safe.bareRepository needs git 2.38): alpha/sub isn't configured.
        for answer in (result["fetch"], result["update"]):
            self.assertIn("configured repo", answer)
            self.assertNotIn("accepted", answer)
        self.assertNotIn("raised", result["diff_outside_repos"])  # answered without git, not refused
        self.assertIn('"head_content": ""', result["diff_outside_repos"])
        for cap_id, answer in result["preview"].items():
            with self.subTest(cap_id=cap_id):
                self.assertIn("A configured repo is required", answer)

    def test_machines_cannot_upload_into_a_repositorys_git_folder(self):
        """Failed before #142's upload gate (check 4): fs.upload wrote straight to disk, outside akasa's gate."""
        result = run_scenario("upload_git")
        self.assertEqual(result["changed"], [], f"No machine may upload into a git folder: {result['answers']}")
        self.assertTrue(result["ordinary_upload_landed"], "A person's ordinary upload still lands.")

    def test_machines_cannot_fetch_a_repositorys_git_folder(self):
        """Failed before #145's read gate: fs.fetch answered a machine with .git/config (a token in its remote URL)
        as text and as a download, and streamed files under .git/; preview.start served .git as a static folder."""
        result = run_scenario("fetch_git")
        self.assertEqual(result["leaked"], [], "No machine may read a repository's git folder.")
        self.assertEqual(result["ordinary"], {"routine": True, "agent": True, "mcp": True}, "Machines still fetch ordinary files.")
        self.assertTrue(result["person_reads"], "A person still can.")

    def test_machines_cannot_reach_human_only_actions(self):
        """Fails today: hooks.execute, system.reboot and system.workspaces.delete run for MCP and routine-origin
        calls (stubbed here, so nothing happens), and the security key routes don't exist."""
        result = run_scenario("human_only")
        self.assertEqual(result["reached"], [], "A human-only action must never run for a machine.")
        self.assertIn("security.key.reveal", result["registered"])
        self.assertIn("security.key.rotate", result["registered"])

    def test_every_mcp_method_runs_as_mcp(self):
        """Fails today: resources/read and prompts/get run with no origin at all, over HTTP and over stdio;
        only tools/call opens an 'mcp' frame."""
        result = run_scenario("mcp_methods")
        expected = {"resources/read": "mcp", "prompts/get": "mcp", "tools/call": "mcp"}
        self.assertEqual({k: result[k] for k in ("http", "stdio")}, {"http": expected, "stdio": expected})
        self.assertEqual(result["stdio_workspace"], ["authority_beta"],
                         "Neon high: the stdio frame named no workspace, so calls resolved the 'default' tenant.")

    def test_the_static_ban_list_is_gone_and_its_routes_declare_themselves(self):
        """Every review: the plan's Step 5 was not done. A static list of 27 names (four of them never routes) sat
        beside the declarations, the dead orchestrator copy still drove the exposure test, and the baseline overrode
        a route's own per-method audience."""
        result = run_scenario("former_baseline")
        self.assertEqual(result["static_lists_left"], [])
        self.assertEqual(result["machine_callable"], [], "Each former entry declares itself human-only, every method "
                         "(testing.run's GET included: it shares the capability id with starting a run).")
        self.assertGreater(len(result["registered"]), 25)

    def test_scenarios_leave_no_temporary_directories(self):
        """Carbon: the harness exits with os._exit and leaves its HOME and workspace in /tmp every run."""
        with tempfile.TemporaryDirectory() as tmp:  # its own: other runs put theirs in the machine's
            run_scenario("fields", env={"TMPDIR": tmp})
            self.assertEqual(list(Path(tmp).glob("authority_*")), [])

    def test_outside_edits_arrive_as_external(self):
        """Fails today: the watchdog emits outside edits with no origin, so reactions run as 'worker' and may
        write configuration."""
        result = run_scenario("watchdog")
        self.assertEqual(result["seen"], [{"origin": "external", "configuration": "refused"}])

    def test_app_boot_has_no_origin_less_writes(self):
        """Fails today: boot writes configuration with no origin (the VFS commit thread drops it)."""
        writes = run_scenario("boot_writes")["writes"]
        self.assertTrue(writes, "A boot that migrates settings must write configuration (the harness seeds a migration).")
        wrong = [w for w in writes if w["origin"] not in ("system", "cli")]
        self.assertEqual(wrong, [], "Every configuration write during boot carries 'system' (or 'cli').")

    def test_key_like_fields_are_secure(self):
        """Fails today: security.master_fernet_key is key-like and not secure."""
        result = run_scenario("fields")
        insecure = [f["field"] for f in result["key_like"] if not f["secure"] and f["field"] not in SECRET_FIELD_REVIEWED]
        self.assertEqual(insecure, [], "Key-like fields must be secure, or reviewed with a reason.")

    def test_threads_insetu_starts_keep_the_origin(self):
        """The rule lives in the fitness suite (THREAD_ORIGIN_MANDATE, tests/fitness/rules_threads.py): one-off
        threads carry their starter's context through start_thread/start_timer; long-lived loops start clean."""
        self.assertEqual(check_thread_context(REPO_ROOT), [])


class TestSettingsActionsInTheBrowser(unittest.TestCase):
    """The settings hub's action handler (ui_settings_actions.js), run in Node."""

    def _run(self, script, marker):
        if not shutil.which("node"):
            self.skipTest("Node.js binary is not installed in PATH")
        res = execute_binary(
            ["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", script],
            capture_output=True, text=True, timeout=30.0, cwd=REPO_ROOT.as_posix(),
        )
        self.assertEqual(res.returncode, 0, f"Node test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        self.assertIn(marker, res.stdout)

    PRELUDE = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/components/ui_system_settings.js');
window.inSetu.api = window.inSetu.api || {};
window.inSetu.ui = window.inSetu.ui || {};
const statuses = [];
const posts = [];
window.inSetu.ui.setGlobalStatus = (msg) => { statuses.push(String(msg)); };
function dispatchAction(field) {
    return new Promise((resolve, reject) => {
        window.dispatchEvent(new CustomEvent('sutram-settings-action', {
            detail: { extName: 'security', field, resolve, reject, originalEvent: null }
        }));
    });
}
"""

    def test_reveal_is_copied_not_rendered(self):
        """Fails today: the handler knows no reveal; it posts and shows the reply's message, and never copies."""
        script = self.PRELUDE + """
const KEY = 'PLANTED-KEY-0123456789abcdef0123456789abcdef=';
const copies = [];
window.inSetu.utils.copyTextFromPromise = async (factory) => {
    const text = await (typeof factory === 'function' ? factory() : factory);
    copies.push(text);
    return text;
};
window.inSetu.api.post = async (endpoint, body) => {
    posts.push(endpoint);
    return { ok: true, status: 200, json: async () => ({ value: KEY, fingerprint: 'sha256:abcd', message: 'Copied' }) };
};
const field = { id: 'master_key_reveal', type: 'action', reveal: true, endpoint: 'security/key/reveal' };
await dispatchAction(field).catch(() => {});
await new Promise(r => setTimeout(r, 50));
assert.deepEqual(posts, ['security/key/reveal']);
assert.deepEqual(copies, [KEY], 'the revealed key must go to the clipboard, through the gesture-safe helper');
assert.ok(!statuses.some(s => s.includes(KEY)), 'the key must never reach the status bar');
const body = (globalThis.document && document.body && document.body.innerHTML) || '';
assert.ok(!body.includes(KEY), 'the key must never be rendered');
console.log('REVEAL_COPIED_OK');
"""
        self._run(script, "REVEAL_COPIED_OK")

    def test_danger_action_asks_first(self):
        """Fails today: the handler posts a danger action at once, without asking."""
        script = self.PRELUDE + """
const asked = [];
globalThis.confirm = window.confirm = (text) => { asked.push(text); return false; };
window.inSetu.api.post = async (endpoint) => {
    posts.push(endpoint);
    return { ok: true, status: 200, json: async () => ({ message: 'Rotated' }) };
};
const field = { id: 'master_key_rotate', type: 'action', intent: 'danger',
                confirm: 'Rotate the master key?', endpoint: 'security/key/rotate' };
await dispatchAction(field).catch(() => {});
await new Promise(r => setTimeout(r, 50));
assert.deepEqual(asked, ['Rotate the master key?'], 'a danger action must ask first');
assert.deepEqual(posts, [], 'a declined danger action must make no request');
console.log('DANGER_ASKS_OK');
"""
        self._run(script, "DANGER_ASKS_OK")

    def test_an_action_event_without_detail_is_ignored(self):
        """Neon high, Carbon: an action event with no detail throws inside the async listener (an unhandled
        rejection, which ends a Node process)."""
        script = self.PRELUDE + """
window.dispatchEvent(new CustomEvent('sutram-settings-action', {}));
window.dispatchEvent(new CustomEvent('sutram-settings-action', { detail: { extName: 'security' } }));
await new Promise(r => setTimeout(r, 50));
console.log('NO_DETAIL_OK');
"""
        self._run(script, "NO_DETAIL_OK")

    def test_a_danger_action_uses_the_workbench_confirm_dialog(self):
        """Carbon (whole-change review): the handler called the browser's blocking window.confirm, where the
        workbench standard is window.inSetu.ui.confirmModal (window.confirm stays the fallback)."""
        script = self.PRELUDE + """
const asked = [];
globalThis.confirm = window.confirm = () => { throw new Error('native confirm used'); };
window.inSetu.ui.confirmModal = async (opts) => { asked.push(opts.message); return false; };
window.inSetu.api.post = async (endpoint) => { posts.push(endpoint); return { ok: true, status: 200, json: async () => ({}) }; };
await dispatchAction({ id: 'master_key_rotate', type: 'action', intent: 'danger', confirm: 'Rotate the master key?',
                       endpoint: 'security/key/rotate' }).catch(() => {});
await new Promise(r => setTimeout(r, 50));
assert.deepEqual(asked, ['Rotate the master key?']);
assert.deepEqual(posts, []);
console.log('CONFIRM_MODAL_OK');
"""
        self._run(script, "CONFIRM_MODAL_OK")
