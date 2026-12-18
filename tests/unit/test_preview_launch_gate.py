"""#148 stopgap (owner's call, 12-17): a machine may start a preview only in static mode.

Every other mode runs the repository's own code (a Vite config, a Flask app, MkDocs hooks...), which a machine can
write. Until the full preview design, a mode that runs repository code waits for a person to start it. Machines keep
status, logs and stop; a server a person starts is unchanged.
"""
import sys
from unittest.mock import patch

import insetu.core.attestations as _attestations
from insetu.core.sdk import execution_frame, get_current_origin, get_registered_capabilities
from insetu.extensions.preview import engine_preview
from insetu.extensions.preview.preview_launch_gate import PreviewPersonRequired, require_person_for_repo_code
from tests.unit import test_preview_exposure as _exposure


class TestMachinesStartStaticPreviewsOnly(_exposure._PreviewCase):

    def _as(self, origin, fn, *args, **kwargs):
        with execution_frame(workspace_id="default", origin=origin):
            return fn(*args, **kwargs)

    def test_a_machine_may_start_a_static_preview(self):
        self._as("agent", engine_preview.start_repo_server, self.ctx, "demo_app")
        self.assertIn(("default", "demo_app"), engine_preview._PROCESS_REGISTRY)

    def test_a_machine_may_not_start_a_mode_that_runs_repository_code(self):
        (self.repo_path / "vite.config.js").write_text("export default {}\n", encoding="utf-8")
        (self.repo_path / "package.json").write_text('{"devDependencies": {"vite": "5"}}\n', encoding="utf-8")
        with self.assertRaises(PreviewPersonRequired):
            self._as("agent", engine_preview.start_repo_server, self.ctx, "demo_app")
        self.assertNotIn(("default", "demo_app"), engine_preview._PROCESS_REGISTRY, "nothing was launched")

    def test_a_machine_may_not_pick_a_code_running_mode_itself(self):
        for origin in ("agent", "mcp", "routine"):
            with self.assertRaises(PreviewPersonRequired):
                self._as(origin, engine_preview.start_repo_server, self.ctx, "demo_app", overrides={"server_mode": "flask"})

    def test_a_missing_origin_counts_as_a_machine(self):
        with patch("insetu.extensions.preview.preview_launch_gate.get_current_origin", lambda: None):
            with self.assertRaises(PreviewPersonRequired):
                require_person_for_repo_code("demo_app", "vite")

    def test_a_person_passes_the_gate_and_upkeep_passes_for_a_saved_mode(self):
        for origin in ("ui", "cli"):
            self._as(origin, require_person_for_repo_code, "demo_app", "django")
        self._as("system", require_person_for_repo_code, "demo_app", "django", "django")
        with self.assertRaises(PreviewPersonRequired):
            self._as("system", require_person_for_repo_code, "demo_app", "django", "auto")

    def _route(self, origin, name, **payload):
        handler = get_registered_capabilities()[name]["handler"]
        return self._as(origin, handler, engine_preview.preview_bp.get_context("default", payload=payload))

    def _vite(self):
        (self.repo_path / "vite.config.js").write_text("export default {}\n", encoding="utf-8")
        (self.repo_path / "package.json").write_text('{"devDependencies": {"vite": "5"}}\n', encoding="utf-8")

    def test_the_start_route_answers_403_needs_person(self):
        self._vite()
        body, code = self._route("mcp", "preview.start", repo="demo_app")
        self.assertEqual((code, body["status"]), (403, "needs_person"))
        self.assertIn("a person must start it", body["error"])

    def test_a_refused_machine_start_leaves_a_persons_server_and_lease_alone(self):
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        self._as("ui", engine_preview.start_repo_server, self.ctx, "demo_app", lan_lease="run")
        pid = engine_preview._PROCESS_REGISTRY[("default", "demo_app")]["proc"].pid
        self._vite()
        with self.assertRaises(PreviewPersonRequired):
            self._as("agent", engine_preview.start_repo_server, self.ctx, "demo_app")
        self.assertIsNotNone(_attestations.get_attestation("lan_lease", engine_preview._lease_subject("default", "demo_app")))
        self.assertEqual(engine_preview._PROCESS_REGISTRY[("default", "demo_app")]["proc"].pid, pid)

    def test_a_machine_closing_the_lan_on_repository_code_stops_the_server(self):
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        self._as("ui", engine_preview.start_repo_server, self.ctx, "demo_app", lan_lease="run")
        self._vite()
        body = self._route("mcp", "preview.close_lan", repo="demo_app")
        self.assertEqual(body["status"], "success")
        self.assertNotIn(("default", "demo_app"), engine_preview._PROCESS_REGISTRY, "exposure closed by stopping it")
        self.assertIsNone(_attestations.get_attestation("lan_lease", engine_preview._lease_subject("default", "demo_app")))

    def test_a_lease_expiring_relaunches_only_the_mode_that_was_running(self):
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        self._as("ui", engine_preview.start_repo_server, self.ctx, "demo_app", lan_lease="15m")
        entry = engine_preview._PROCESS_REGISTRY[("default", "demo_app")]
        self._vite()  # a machine changed what the repository looks like meanwhile
        self._as("ui", engine_preview._expire_lan_lease, "default", "demo_app", entry)
        self.assertNotIn(("default", "demo_app"), engine_preview._PROCESS_REGISTRY, "stopped, not relaunched as vite")

    def test_static_runs_insetus_own_python_without_site(self):
        venv_bin = self.repo_path / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "python").write_text("#!/bin/sh\n", encoding="utf-8")
        cmd, _cwd, _env = engine_preview._build_launch_command(self.ctx, "demo_app", str(self.repo_path), "static", ".", 5150, "127.0.0.1", "")
        self.assertEqual(cmd[:4], [sys.executable, "-I", "-S", "-c"])

    def test_boot_starts_a_mode_a_person_saved_but_not_one_detected_from_files(self):
        self._vite()
        with self.assertRaises(PreviewPersonRequired):
            self._as("system", engine_preview.start_repo_server, self.ctx, "demo_app")
        self.ctx.settings.update({"server_mode": "vite"}, repo="demo_app")
        launched = []
        with patch.object(engine_preview, "_build_launch_command", lambda *a, **k: launched.append(get_current_origin()) or (_ for _ in ()).throw(RuntimeError("stop before spawning"))):
            with self.assertRaises(RuntimeError):
                self._as("system", engine_preview.start_repo_server, self.ctx, "demo_app")
        self.assertEqual(launched, ["system"])

    def test_a_machine_closing_the_lan_on_a_loopback_server_is_refused_not_stopped(self):
        self._as("ui", engine_preview.start_repo_server, self.ctx, "demo_app")
        self._vite()
        body, code = self._route("mcp", "preview.close_lan", repo="demo_app")
        self.assertEqual((code, body["status"]), (403, "needs_person"))
        self.assertIn(("default", "demo_app"), engine_preview._PROCESS_REGISTRY, "a person's loopback server keeps running")

    def test_the_refusal_copies_and_reads_well(self):
        import copy as _copy
        err = PreviewPersonRequired("demo_app", "vite")
        self.assertIn("a person must start it", str(_copy.copy(err)))
