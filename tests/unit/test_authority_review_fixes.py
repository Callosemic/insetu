"""The blind reviews of 'What machines may do' Phase 1, insetu side: each test pins one finding, and fails on the
reviewed snapshot for the reason its docstring gives. App-level checks run in the authority harness
(test_machine_authority.py); these run in-process.
"""
import builtins
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.fitness.rules_threads import check_thread_context  # before insetu.cli, which puts ../akasa on sys.path
from tests.unit.test_topology_manifest_freshness import _WorkspaceCase
from tests.unit.test_preview_exposure import _PreviewCase
import insetu.cli as cli
from akasa.context import execution_frame
from insetu.core.agent.routine_check import _check_exec_response_field_refs
import insetu.core.testing.engine_testing  # noqa: F401  (registers testing.run)
import insetu.core.topology.engine_topology as engine_topology
from insetu.core.sdk import InSetuExtension, extract_template_variables, is_machine_callable, is_read_only_safe_capability, is_routine_banned_capability
import akasa.auth as akasa_auth
import insetu.core.utils_core as utils_core
import insetu.core.mcp.engine_mcp as engine_mcp
import insetu.core.llm.engine_llm  # noqa: F401  (registers llm.profiles)
import insetu.core.system.engine_system  # noqa: F401  (registers system.*)
import insetu.core.system.engine_system as engine_system
import insetu.extensions.hooks.engine_hooks  # noqa: F401  (registers hooks.*)
import insetu.core.agent.engine_agent  # noqa: F401  (registers agent.messages)
import insetu.core.attestations  # noqa: F401  (registers install.key as a secret file)
import akasa.state as akasa_state
from insetu.extensions.preview.engine_preview import start_repo_server
import insetu.extensions.preview.engine_preview as engine_preview
import insetu.core.sdk as insetu_sdk
import insetu.core.gather.engine_gather  # noqa: F401  (registers gather.context.assemble)

UNIT_DIR = Path(__file__).resolve().parent
REPO_ROOT = UNIT_DIR.parents[1]


class _Ctx:
    def __init__(self, caps):
        self._caps = caps

    def get_registered_capabilities(self):
        return self._caps


class TestRoutineCheckReviewFixes(unittest.TestCase):

    def test_an_unknown_capability_is_reported_as_unknown(self):
        """Neon high, Carbon: an unregistered name is now machine-uncallable, so routine_check reports a typo as
        'restricted (human-only)'."""
        routine = {"nodes": [{"id": "step", "type": "exec", "capability": "topologyy.overveiw"}]}
        with execution_frame(workspace_id="default", origin="cli"):
            findings = _check_exec_response_field_refs(_Ctx({"topology.overview": {"id": "topology.overview"}}), routine)
        self.assertEqual([f["code"] for f in findings], ["unknown_capability"])
        self.assertIn("topologyy.overveiw", findings[0]["message"])


class TestCliReviewFixes(unittest.TestCase):

    def test_cli_commands_still_run_when_the_sdk_cannot_be_imported(self):
        """Carbon: _as_cli imports insetu.core.sdk before running recovery-adjacent commands ('service'), so a
        broken install can't run them."""
        real_import = builtins.__import__

        def _broken_sdk(name, *args, **kwargs):
            if name == "insetu.core.sdk":
                raise ImportError("simulated broken install")
            return real_import(name, *args, **kwargs)

        with patch.object(builtins, "__import__", side_effect=_broken_sdk):
            self.assertEqual(cli._as_cli(lambda: "ran"), "ran")


class TestThreadRuleReviewFixes(unittest.TestCase):

    def _violations(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in files.items():
                path = Path(tmp) / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            with patch("tests.fitness.rules_threads.THREAD_SITES_REVIEWED", {
                    "insetu/loop.py::start": ("loop", "fixture"), "insetu/bridge.py::reboot": ("stdlib_only", "fixture")}):
                return [v.split(" — ")[0].split("] ")[1] for v in check_thread_context(Path(tmp))]

    def test_the_thread_rule_tells_one_off_work_from_loops(self):
        """All five: the blanket copy-context rule made long-lived loops keep their first caller's frame, missed
        'from threading import Thread', and sat in the unit tests rather than the fitness suite."""
        violations = self._violations({
            "insetu/one_off.py": "import threading\ndef go():\n    threading.Thread(target=print).start()\n",
            "insetu/aliased.py": "from threading import Thread as T\ndef go():\n    T(target=print).start()\n",
            "insetu/copied.py": "import contextvars, threading\ndef go():\n    threading.Thread(target=contextvars.copy_context().run, args=(print,)).start()\n",
            "insetu/fine.py": "from insetu.core.sdk import start_thread, start_timer\ndef go():\n    start_thread(print)\n    start_timer(1, print)\n",
            "insetu/loop.py": "import contextvars, threading\ndef start():\n    threading.Thread(target=contextvars.copy_context().run, args=(print,)).start()\n",
            "insetu/bridge.py": "import contextvars, threading\ndef reboot():\n    threading.Thread(target=contextvars.copy_context().run, args=(print,)).start()\n",
        })
        self.assertEqual(sorted(violations), ["insetu/aliased.py:3", "insetu/copied.py:3", "insetu/loop.py:3", "insetu/one_off.py:3"],
                         "A reviewed loop must start clean (contextvars.Context().run); everything else uses the helpers.")
        self.assertEqual(self._violations({"insetu/empty.py": "x = 1\n"}),
                         ["insetu/bridge.py:1", "insetu/loop.py:1"], "A stale reviewed entry is reported.")




class TestFixReviewFindings(unittest.TestCase):
    """The review of the fixes (Neon high, 12-08)."""

    def test_a_human_only_read_is_not_safe_for_ask_mode(self):
        """Dropping audience='human' from the route() check sent a route with risk='read' and audience='human'
        (testing.run's GET) into the /ask read-only set."""
        ext = InSetuExtension("fixreview_probe", __name__)

        @ext.route("detail/<item_id>", methods=["GET"], risk="read", audience="human")
        def _detail(ctx, item_id):
            return {}

        self.assertFalse(is_read_only_safe_capability("fixreview_probe.detail"))
        self.assertFalse(is_read_only_safe_capability("testing.run"))

    def test_the_slew_loop_keeps_the_order_of_writers(self):
        """Grouping a slew batch by (workspace, origin) folded one writer's events ahead of another's, so save,
        delete, save of one file was recorded as save, save, delete."""
        pending = [("default", "ui", {}, {"filepath": "vfs://alpha/a.py", "operation": "save"}),
                   ("default", "mcp", {}, {"filepath": "vfs://alpha/a.py", "operation": "delete"}),
                   ("default", "ui", {}, {"filepath": "vfs://alpha/a.py", "operation": "save"}),
                   ("beta", "ui", {}, {"filepath": "vfs://beta/b.py", "operation": "save"})]
        runs = [(ws, origin, [e["operation"] for e in events]) for ws, origin, _bag, events in engine_topology._writer_runs(pending)]
        self.assertEqual(runs, [("default", "ui", ["save"]), ("default", "mcp", ["delete"]),
                                ("default", "ui", ["save"]), ("beta", "ui", ["save"])])


class TestCumulativeReviewFindings(unittest.TestCase):
    """Carbon medium's review of the whole change (12-08)."""

    def setUp(self):
        self.ctx = SimpleNamespace(workspace_id="default")

    def test_mcp_calls_only_the_routines_it_lists(self):
        """tools/list showed only routines declaring mcp_expose: true, but tools/call ran any routine by name; and a
        run's reply crashed serializing its envelope after the routine had already acted."""
        ran = []
        routines = [{"id": "hidden", "title": "Hidden"}, {"id": "shown", "title": "Shown", "mcp_expose": True}]

        def _run(ctx, routine_id=None, **kw):
            ran.append(routine_id)
            return {"status": "ok", "envelope": object()}

        with patch.object(engine_mcp, "list_available_routines", return_value=routines), \
                patch.object(engine_mcp, "execute_declarative_routine", side_effect=_run):
            hidden = engine_mcp.handle_mcp_jsonrpc(self.ctx, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                              "params": {"name": "routine.hidden", "arguments": {}}})
            shown = engine_mcp.handle_mcp_jsonrpc(self.ctx, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                             "params": {"name": "routine.shown", "arguments": {}}})
        self.assertEqual(ran, ["shown"])
        self.assertEqual(hidden["error"]["code"], -32601)
        self.assertFalse(shown["result"]["isError"], shown)

    def test_mcp_offers_the_schema_of_the_method_a_machine_may_call(self):
        """llm.profiles and system.config were listed with their human-only POST schema."""
        with patch.object(engine_mcp, "list_available_routines", return_value=[]), \
                patch.object(engine_mcp, "is_extension_enabled", return_value=True):
            tools = {t["name"]: t for t in engine_mcp._build_mcp_tools_list(self.ctx)}
        for cap_id, write_field in (("llm.profiles", "active_profile_id"), ("system.config", "extensions")):
            with self.subTest(capability=cap_id):
                self.assertIn(cap_id, tools)
                self.assertNotIn(write_field, tools[cap_id]["inputSchema"].get("properties", {}))

    def test_workspace_writes_and_the_host_folder_browser_are_human_only(self):
        """The old list named them as system.CreateWorkspace and system.SwitchWorkspace (never routes), so creating
        or switching workspaces, and browsing the host's folders, stayed open to machines."""
        self.assertFalse(is_machine_callable("system.workspaces.create"))
        self.assertFalse(is_machine_callable("system.workspaces", "POST"))
        self.assertTrue(is_machine_callable("system.workspaces", "GET"))
        self.assertFalse(is_machine_callable("system.fs.list_local"))

    def test_a_per_method_human_read_is_not_safe_for_ask_mode(self):
        """Only audience='human' as a string kept a risk='read' route out of /ask mode; a dict did not."""
        ext = InSetuExtension("cumulative_probe", __name__)

        @ext.route("view", methods=["GET"], risk="read", audience={"GET": "human"})
        def _view(ctx):
            return {}

        self.assertFalse(is_read_only_safe_capability("cumulative_probe.view"))

    def test_the_slew_loop_keeps_baggage_and_one_run_per_writer_per_workspace(self):
        """Queued items dropped the writer's baggage, and interleaved workspaces split one writer's run in two."""
        pending = [("a", "ui", {"session_id": "s1"}, {"filepath": "vfs://a/1", "operation": "save"}),
                   ("b", "ui", {}, {"filepath": "vfs://b/1", "operation": "save"}),
                   ("a", "ui", {"session_id": "s1"}, {"filepath": "vfs://a/2", "operation": "save"})]
        runs = [(ws, origin, baggage, len(events)) for ws, origin, baggage, events in engine_topology._writer_runs(pending)]
        self.assertEqual(runs, [("a", "ui", {"session_id": "s1"}, 2), ("b", "ui", {}, 1)])

    def test_repeater_secrets_hold_the_vault_lock(self):
        """insetu's repeater secret writer took no lock, so a rotation could re-encrypt a vault it was writing."""
        self.assertIs(utils_core.SECRET_VAULT_LOCK, akasa_auth.SECRET_VAULT_LOCK)
        entered = []

        class _Recorder:
            def __enter__(self):
                entered.append(True)

            def __exit__(self, *exc):
                return False

        with patch.object(utils_core, "SECRET_VAULT_LOCK", _Recorder()), \
                patch.object(utils_core, "save_json_config"), patch.object(utils_core, "encrypt_secret", return_value="v1:x"), \
                patch.object(utils_core, "load_json_config", return_value={}), \
                patch.object(utils_core, "get_tenant_control_dir", return_value="/tmp/ctl"), \
                execution_frame(workspace_id="default", origin="ui"):
            utils_core.set_repeater_secret("llm", "default", "compute_endpoints", "e1", "api_key", "sk-x", scope="workspace")
        self.assertEqual(entered, [True])

    def test_the_thread_rule_sees_aliases_and_subclasses(self):
        """'import threading as _threading' (the house style for inline imports) and a Thread subclass slipped past."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "insetu").mkdir()
            (Path(tmp) / "insetu" / "a.py").write_text(
                "import threading as _threading\ndef go():\n    _threading.Timer(1, print).start()\n"
                "class Worker(_threading.Thread):\n    pass\n", encoding="utf-8")
            with patch("tests.fitness.rules_threads.THREAD_SITES_REVIEWED", {}):
                found = sorted(v.split(" — ")[0].split("] ")[1] for v in check_thread_context(Path(tmp)))
        self.assertEqual(found, ["insetu/a.py:3", "insetu/a.py:4"])


class TestBlindWholeReviewFindings(unittest.TestCase):
    """Carbon medium's blind review of the whole change (12-08). Each fails on the third round of fixes for the reason given."""

    def setUp(self):
        self.ctx = SimpleNamespace(workspace_id="default")

    def test_a_workspace_read_never_switches_workspaces(self):
        """api_workspaces took a payload naming a workspace as a switch, whatever the method, so a machine's GET
        with active_workspace shut the active workspace down."""
        read = SimpleNamespace(method="GET", payload={"active_workspace": "other"}, workspace_id="default")
        with patch.object(engine_system, "load_json_config", return_value={"workspaces": {"default": {}, "other": {}}}), \
                patch.object(engine_system, "sniff_tenant_id", return_value="default"), \
                patch.object(engine_system.hooks, "emit") as emit:
            result = engine_system.api_workspaces.__wrapped__(read)
        emit.assert_not_called()
        self.assertIn("workspaces", result)

    def test_deleting_a_hook_is_for_people(self):
        """hooks.save, toggle, approve and execute were human-only; hooks.delete was open to MCP and routines."""
        self.assertFalse(is_machine_callable("hooks.delete"))

    def test_the_install_key_is_a_secret_file(self):
        """The install key signs a person's approvals and sits beside the master key, but the gate did not know it."""
        self.assertIn("install.key", akasa_state._REGISTERED_SECRET_FILE_NAMES)

    def test_a_routine_reply_leaves_out_the_envelope(self):
        """A routine run's reply serialized its internal envelope (working set, prompts) into the MCP answer."""
        routines = [{"id": "shown", "title": "Shown", "mcp_expose": True}]
        with patch.object(engine_mcp, "list_available_routines", return_value=routines), \
                patch.object(engine_mcp, "execute_declarative_routine",
                             return_value={"status": "ok", "envelope": "INTERNAL-STATE"}):
            reply = engine_mcp.handle_mcp_jsonrpc(self.ctx, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                             "params": {"name": "routine.shown", "arguments": {}}})
        text = reply["result"]["content"][0]["text"]
        self.assertNotIn("INTERNAL-STATE", text)
        self.assertIn('"status": "ok"', text)

    def test_a_tool_asks_only_for_its_own_path_parameters(self):
        """agent.messages' machine GET (messages/<session_id>) was told it also needed the human-only DELETE's
        message_id."""
        with patch.object(engine_mcp, "list_available_routines", return_value=[]), \
                patch.object(engine_mcp, "is_extension_enabled", return_value=True):
            tools = {t["name"]: t for t in engine_mcp._build_mcp_tools_list(self.ctx)}
        self.assertEqual(tools["agent.messages"]["inputSchema"]["required"], ["session_id"])
        self.assertNotIn("message_id", tools["agent.messages"]["inputSchema"]["properties"])


class TestTopologyBufferByOrigin(_WorkspaceCase):
    """Carbon medium's blind review: a person's and a machine's resolve jobs (two job ids) ran at once and each took
    every buffered row, so one drained the other's rows under the wrong origin."""

    def _fold(self, origin, rel):
        with patch.object(engine_topology.topology_bp, "get_context") as get_ctx, \
                patch.object(engine_topology, "start_timer"):
            get_ctx.return_value = SimpleNamespace(jobs=SimpleNamespace(submit=lambda *a, **k: None))
            engine_topology._resolve_folded_events("default", origin, [{"filepath": f"vfs://alpha/{rel}", "operation": "save"}])

    def _buffered(self):
        return [r["filepath"] for r in self._db().execute("SELECT filepath FROM topology_event_buffer").fetchall()]

    def test_a_resolve_job_takes_only_its_own_writers_rows(self):
        self._fold("ui", "pkg/a.py")
        self._fold("mcp", "pkg/b.py")
        # Only this test's two rows are asserted: other tests' writes can reach the shared buffer from the slew loop.
        drained = [e["filepath"] for e in engine_topology.resolve_topology_buffer("default", writer_class="machine")]
        self.assertIn("vfs://alpha/pkg/b.py", drained)
        self.assertNotIn("vfs://alpha/pkg/a.py", drained)
        self.assertIn("vfs://alpha/pkg/a.py", self._buffered())
        self.assertIn("vfs://alpha/pkg/a.py", [e["filepath"] for e in engine_topology.resolve_topology_buffer("default")])

    def test_the_resolve_worker_drains_its_own_class(self):
        self._fold("ui", "pkg/a.py")
        self._fold("mcp", "pkg/b.py")
        with patch.object(engine_topology.time, "sleep"), execution_frame(workspace_id="default", origin="mcp"):
            engine_topology._background_resolve_topology("default")
        self.assertIn("vfs://alpha/pkg/a.py", self._buffered())
        self.assertNotIn("vfs://alpha/pkg/b.py", self._buffered())


class TestMachinePreviewStart(_PreviewCase):
    """Carbon medium's blind review: preview.start is open to machines and lists its overrides, but saved them as
    settings, so a machine's start with any override failed. The standard says a machine's start keeps nothing."""

    def test_a_machine_start_uses_its_overrides_for_that_run_only(self):
        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        with execution_frame(workspace_id="default", origin="mcp"):
            snap = start_repo_server(self.ctx, "demo_app", overrides={"port": port})
        self.assertEqual(snap["port"], port)
        self.assertNotEqual(int(self.ctx.settings.get("port", repo="demo_app") or 0), port)

    def test_a_machine_may_not_widen_exposure_even_for_one_run(self):
        for override in ({"bind_host": "0.0.0.0"}, {"static_cors": True}, {"tailscale_https": True}):
            with self.subTest(override=override), execution_frame(workspace_id="default", origin="mcp"):
                with self.assertRaises(PermissionError):
                    start_repo_server(self.ctx, "demo_app", overrides=override)


class TestSecondBlindWholeReviewFindings(unittest.TestCase):
    """Carbon medium's second blind review of the whole change (12-08). Each fails on round 4 for the reason given."""

    def test_routines_may_still_use_context_assemble(self):
        """context.assemble is the orchestrator's own alias for gather.context.assemble, not a registered route, so
        the one predicate called it unknown: routines using it were refused, in /ask mode too."""
        self.assertFalse(is_routine_banned_capability("context.assemble"))
        self.assertTrue(is_read_only_safe_capability("context.assemble"))

    def test_the_read_only_list_names_only_real_routes(self):
        """cartographer.verify_plan_targets was a stale name (the route is topology.verify_plan_targets)."""
        self.assertNotIn("cartographer.verify_plan_targets", insetu_sdk._DYNAMIC_READ_ONLY_SAFE_CAPABILITIES)

    def test_insetu_registers_its_template_words(self):
        """akasa no longer knows insetu's template words; insetu names them, so nothing changes for its templates."""
        names = [v["name"] for v in extract_template_variables(
            "{{ wordcount_all }} {{ system_prompt }} {{ nodes.a }} {{ include_prompt:x }} {{ topic }}")]
        self.assertEqual(names, ["topic"])

    def test_a_refused_repeater_secret_creates_no_key(self):
        """set_repeater_secret encrypted (creating the master key) before the save checked the caller's permission."""
        with patch.object(utils_core, "encrypt_secret") as encrypt, patch.object(utils_core, "save_json_config"), \
                patch.object(utils_core, "load_json_config", return_value={}), \
                patch.object(utils_core, "get_tenant_control_dir", return_value="/tmp/ctl"), \
                execution_frame(workspace_id="default", origin="mcp"):
            with self.assertRaises(PermissionError):
                utils_core.set_repeater_secret("llm", "default", "compute_endpoints", "e1", "api_key", "sk-x", scope="workspace")
        encrypt.assert_not_called()


class TestMachinePreviewExposure(_PreviewCase):
    """Carbon medium's second blind review: a machine's run kept a person's saved Tailscale and CORS settings, so
    pointing serve_dir at the repository root served it over the tailnet."""

    def test_a_machine_run_does_not_inherit_saved_exposure(self):
        self.ctx.settings.update({"tailscale_https": True, "static_cors": True}, repo="demo_app")
        seen = {}
        real_build = engine_preview._build_launch_command

        def _spy(**kw):
            seen["static_cors"] = kw.get("static_cors")
            return real_build(**kw)

        with patch.object(engine_preview, "_bind_tailscale_https") as bind, \
                patch.object(engine_preview, "_build_launch_command", side_effect=_spy), \
                execution_frame(workspace_id="default", origin="mcp"):
            start_repo_server(self.ctx, "demo_app", overrides={"serve_dir": "."})
        self.assertFalse(any(c.args[1] for c in bind.call_args_list), bind.call_args_list)
        self.assertIs(seen.get("static_cors"), False)

    def test_a_machine_may_not_change_auto_start(self):
        """auto_start was on the run-only list, where it did nothing; asking to change it is a settings change."""
        with execution_frame(workspace_id="default", origin="mcp"):
            with self.assertRaises(PermissionError):
                start_repo_server(self.ctx, "demo_app", overrides={"auto_start": True})


class TestThirdBlindWholeReviewFindings(unittest.TestCase):
    """Carbon medium's third blind review of the whole change (12-08). Each fails on round 5 for the reason given."""

    def test_mcp_lists_the_schema_of_a_machine_method_that_has_one(self):
        """With GET and POST both open to machines and a schema for POST only, MCP took GET's (none)."""
        from typing import TypedDict as _TypedDict

        class _Body(_TypedDict):
            topic: str

        ext = InSetuExtension("third_probe", __name__)

        @ext.route("both", methods=["GET", "POST"], request_schema={"POST": _Body}, risk="read")  # MCP calls reads only (12-18 Q1)
        def _both(ctx):
            return {}

        with patch.object(engine_mcp, "list_available_routines", return_value=[]), \
                patch.object(engine_mcp, "is_extension_enabled", return_value=True):
            tools = {t["name"]: t for t in engine_mcp._build_mcp_tools_list(SimpleNamespace(workspace_id="default"))}
        self.assertIn("topic", tools["third_probe.both"]["inputSchema"].get("properties", {}))


class TestTopologyLedgerFollowsTheDisk(_WorkspaceCase):
    """Carbon medium's third blind review: a person's delete and a machine's save of the same file go to two resolve
    jobs; if the machine's ran first, the person's older delete then evicted a file that is on disk."""

    def _buffer(self, rel, op, writer_class):
        conn = self._db()
        conn.execute("INSERT INTO topology_event_buffer (filepath, mutation_type, timestamp, origin_class) VALUES (?, ?, ?, ?)",
                     (f"vfs://alpha/{rel}", op, 1.0, writer_class))
        conn.commit()

    def test_an_older_delete_never_evicts_a_file_on_disk(self):
        engine_topology.force_topology_scan(workspace_id="default")
        self.assertIn("vfs://alpha/pkg/mod.py", self._ledgered())
        self._buffer("pkg/mod.py", "delete", "human")
        self._buffer("pkg/", "delete", "human")
        engine_topology.resolve_topology_buffer("default", writer_class="human")
        self.assertIn("vfs://alpha/pkg/mod.py", self._ledgered())

    def test_a_file_that_is_gone_is_still_evicted(self):
        engine_topology.force_topology_scan(workspace_id="default")
        (self.repo_dir / "pkg" / "mod.py").unlink()
        self._buffer("pkg/mod.py", "delete", "machine")
        engine_topology.resolve_topology_buffer("default", writer_class="machine")
        self.assertNotIn("vfs://alpha/pkg/mod.py", self._ledgered())


class TestMachinePreviewExternalPort(_PreviewCase):
    """Carbon medium's third blind review: a machine's start on a port another process already serves reported the
    saved port, since a machine's port is not saved."""

    def test_an_adopted_port_is_the_port_reported(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            port = sock.getsockname()[1]
            with execution_frame(workspace_id="default", origin="mcp"):
                snap = start_repo_server(self.ctx, "demo_app", overrides={"port": port})
        self.assertEqual(snap["status"], "external")
        self.assertEqual(snap["port"], port)


if __name__ == "__main__":
    unittest.main()
