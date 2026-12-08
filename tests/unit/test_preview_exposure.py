"""S2: preview servers bind loopback, open to the LAN only on a person's lease, and run custom commands only once approved."""
import json
import os
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import akasa
import akasa.utils as akasa_utils
from akasa.vfs import mount_volume
import insetu.core.attestations as _attestations
from insetu.core.sdk import execution_frame, get_registered_capabilities, is_routine_banned_capability
from insetu.core.system.security_io import approve_command, is_command_approved
from insetu.extensions.preview import engine_preview
from insetu.extensions.preview.engine_preview import (
    PreviewApprovalRequired,
    _build_launch_command,
    _get_repo_status_snapshot,
    auto_boot_pinned_preview_servers,
    cleanup_all_preview_servers,
    preview_bp,
    start_repo_server,
)

HUMAN_ONLY_CAPABILITIES = ("preview.open_lan", "preview.approve_command")


class _PreviewCase(unittest.TestCase):
    """A throwaway workspace with one static repository mounted as 'demo_app'."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.ws_root = Path(self.temp_dir.name).resolve() / "workspace"
        control_dir = self.ws_root / ".insetu"
        self.repo_path = self.ws_root / "demo_app"
        control_dir.mkdir(parents=True)
        self.repo_path.mkdir()
        (self.repo_path / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")
        config = {
            "workspace_root": self.ws_root.as_posix(),
            "extensions": ["config", "preview"],
            "target_repos": [{"repo_dir": "demo_app", "title": "Demo", "domain": "Workspaces", "exts": [".html"]}],
        }
        config_file = control_dir / "config.json"
        config_file.write_text(json.dumps(config), encoding="utf-8")
        self.orig_cwd = akasa_utils.get_daemon_cwd()
        self.env_patch = patch.dict(os.environ, {"AKASA_CONFIG": config_file.as_posix()})
        self.env_patch.start()
        akasa.reset_state(cwd=self.ws_root.as_posix(), control_dir=".insetu")
        mount_volume("default", "vfs", "", self.ws_root.as_posix())
        mount_volume("default", "vfs", "demo_app", self.repo_path.as_posix())
        self.ctx = preview_bp.get_context("default")
        # These tests act as the person at the command line: starting a preview with settings changes them.
        person = execution_frame(workspace_id="default", origin="cli")
        person.__enter__()
        self.addCleanup(person.__exit__, None, None, None)

    def tearDown(self):
        cleanup_all_preview_servers()
        self.env_patch.stop()
        akasa.reset_state(cwd=self.orig_cwd, control_dir=".insetu")
        try:
            self.temp_dir.cleanup()
        except OSError:
            pass

    def _fetch(self, port, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=3) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers


class TestLoopbackByDefault(_PreviewCase):
    """Nothing binds beyond loopback unless a person opens it, and auto-start never does."""

    def test_default_bind_is_loopback(self):
        snap = start_repo_server(self.ctx, "demo_app")
        self.assertEqual(snap["effective_bind_host"], "127.0.0.1")
        self.assertEqual(snap["exposure"], "loopback")
        self.assertFalse(snap["lan_allowed"])

    def test_a_lan_setting_alone_does_not_bind_the_lan(self):
        snap = start_repo_server(self.ctx, "demo_app", overrides={"bind_host": "0.0.0.0"})
        self.assertTrue(snap["lan_allowed"])
        self.assertEqual(snap["effective_bind_host"], "127.0.0.1")

    def test_auto_start_stays_on_loopback(self):
        self.ctx.settings.update({"auto_start": True, "bind_host": "0.0.0.0"}, repo="demo_app")
        auto_boot_pinned_preview_servers(workspace_id="default")
        snap = _get_repo_status_snapshot(self.ctx, "demo_app")
        self.assertEqual(snap["status"], "running")
        self.assertEqual(snap["effective_bind_host"], "127.0.0.1")

    def test_rejects_unlisted_bind_hosts_and_modes(self):
        for overrides in ({"bind_host": "192.168.1.5"}, {"bind_host": "::"}, {"server_mode": "shell"}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                start_repo_server(self.ctx, "demo_app", overrides=overrides)


class TestLanLease(_PreviewCase):
    """A LAN lease needs the repository's permission, and a timed lease falls back to loopback by itself."""

    def test_lease_refused_while_the_repo_is_loopback_only(self):
        with self.assertRaises(ValueError):
            start_repo_server(self.ctx, "demo_app", lan_lease="run")

    def test_lease_rejects_unknown_durations(self):
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        with self.assertRaises(ValueError):
            start_repo_server(self.ctx, "demo_app", lan_lease="forever")

    def test_run_lease_binds_the_lan_until_restart(self):
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        with execution_frame(origin="ui"):
            snap = start_repo_server(self.ctx, "demo_app", lan_lease="run")
        self.assertEqual(snap["effective_bind_host"], "0.0.0.0")
        self.assertEqual(snap["exposure"], "lan")
        self.assertIsNone(snap["lan_lease_until"])
        snap = start_repo_server(self.ctx, "demo_app")
        self.assertEqual(snap["exposure"], "loopback", "A plain restart ends the lease.")

    def test_timed_lease_expires_back_to_loopback(self):
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        with patch.dict(engine_preview.LAN_LEASE_DURATIONS, {"test": 1}):
            with execution_frame(origin="ui"):
                snap = start_repo_server(self.ctx, "demo_app", lan_lease="test")
            self.assertEqual(snap["exposure"], "lan")
            self.assertIsNotNone(snap["lan_lease_until"])
            deadline = time.time() + 8
            while time.time() < deadline:
                snap = _get_repo_status_snapshot(self.ctx, "demo_app")
                # The expiry note is added just after the loopback restart registers, so wait for both.
                if snap["status"] == "running" and snap["exposure"] == "loopback" and any("expired" in line for line in snap["logs"]):
                    break
                time.sleep(0.2)
        self.assertEqual(snap["status"], "running")
        self.assertEqual(snap["effective_bind_host"], "127.0.0.1")
        self.assertTrue(any("expired" in line for line in snap["logs"]))


class TestLanLeaseInTheAttestationStore(_PreviewCase):
    """S8: leases live in the attestation store, survive a daemon restart when timed, and lapse when the server changes."""

    def setUp(self):
        super().setUp()
        self.ctx.settings.update({"bind_host": "0.0.0.0"}, repo="demo_app")
        self.subject = engine_preview._lease_subject("default", "demo_app")

    def test_a_timed_lease_survives_a_daemon_restart(self):
        with execution_frame(origin="ui"):
            start_repo_server(self.ctx, "demo_app", lan_lease="15m")
        record = _attestations.get_attestation("lan_lease", self.subject)
        self.assertEqual(record["detail"]["duration"], "15m")
        cleanup_all_preview_servers()  # what system_shutdown does
        snap = start_repo_server(self.ctx, "demo_app")
        self.assertEqual(snap["exposure"], "lan")
        self.assertAlmostEqual(snap["lan_lease_until"], record["expires_at"], delta=1)
        self.assertTrue(any("lease granted earlier" in line for line in snap["logs"]))

    def test_a_run_lease_ends_with_the_daemon_run(self):
        with execution_frame(origin="ui"):
            start_repo_server(self.ctx, "demo_app", lan_lease="run")
        self.assertIsNotNone(_attestations.get_attestation("lan_lease", self.subject))
        with patch.object(_attestations, "DAEMON_RUN_ID", "a-later-run"):
            self.assertIsNone(_attestations.get_attestation("lan_lease", self.subject))
            cleanup_all_preview_servers()
            self.assertEqual(start_repo_server(self.ctx, "demo_app")["exposure"], "loopback")

    def test_a_lease_lapses_when_the_launch_configuration_changes(self):
        with execution_frame(origin="ui"):
            snap = start_repo_server(self.ctx, "demo_app", lan_lease="1h")
        new_port = snap["port"] + 1
        snap = start_repo_server(self.ctx, "demo_app", overrides={"port": new_port})
        self.assertEqual(snap["exposure"], "loopback")
        self.assertIsNone(_attestations.get_attestation("lan_lease", self.subject))

    def test_close_lan_and_stop_end_leases(self):
        with execution_frame(origin="ui"):
            start_repo_server(self.ctx, "demo_app", lan_lease="1h")
        get_registered_capabilities()["preview.close_lan"]["handler"](preview_bp.get_context("default", payload={"repo": "demo_app"}))
        self.assertIsNone(_attestations.get_attestation("lan_lease", self.subject))
        with execution_frame(origin="ui"):
            start_repo_server(self.ctx, "demo_app", lan_lease="run")
        engine_preview.stop_repo_server(self.ctx, "demo_app")
        self.assertIsNone(_attestations.get_attestation("lan_lease", self.subject))

    def test_a_routine_cannot_grant_a_lease(self):
        with execution_frame(origin="routine"), self.assertRaises(_attestations.AttestationRefused):
            start_repo_server(self.ctx, "demo_app", lan_lease="15m")
        self.assertIsNone(_attestations.get_attestation("lan_lease", self.subject))


class TestCustomCommandApproval(_PreviewCase):
    """Custom commands run only after a person approves that exact command for that repository."""

    def test_custom_command_waits_for_approval(self):
        cmd = "python3 -m http.server {port} --bind {host}"
        with self.assertRaises(PreviewApprovalRequired) as caught:
            start_repo_server(self.ctx, "demo_app", overrides={"server_mode": "custom", "entry_target": cmd})
        self.assertEqual(caught.exception.command, cmd)
        self.assertFalse(is_command_approved("default", "preview", "demo_app", cmd), "Refusing must not approve.")
        with execution_frame(origin="ui"):
            approve_command("default", "preview", "demo_app", cmd)
        snap = start_repo_server(self.ctx, "demo_app")
        self.assertIn(snap["status"], ("running", "crashed"))

    def test_preview_and_test_approvals_are_separate(self):
        with execution_frame(origin="ui"):
            approve_command("default", "test", "demo_app", "make serve")
        self.assertFalse(is_command_approved("default", "preview", "demo_app", "make serve"))

    def test_refusal_tells_the_ui_what_to_approve(self):
        with self.assertRaises(PreviewApprovalRequired) as caught:
            start_repo_server(self.ctx, "demo_app", overrides={"server_mode": "custom", "entry_target": "make serve"})
        body, status = engine_preview._approval_required_response(caught.exception)
        self.assertEqual(status, 403)
        self.assertEqual((body["status"], body["repo"], body["command"]), ("needs_approval", "demo_app", "make serve"))

    def test_approval_and_lan_routes_are_human_only(self):
        caps = get_registered_capabilities()
        for name in HUMAN_ONLY_CAPABILITIES:
            with self.subTest(capability=name):
                self.assertIsNotNone(caps.get(name), f"{name} is not registered")
                self.assertIs(caps[name].get("mcp_expose"), False)
                self.assertTrue(is_routine_banned_capability(name), name)


class TestServerHardening(_PreviewCase):
    """The static server hides dotfiles and symlink escapes, sends CORS only on request, and marimo always has a token."""

    def setUp(self):
        super().setUp()
        (self.repo_path / ".git").mkdir()
        (self.repo_path / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        (self.repo_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
        outside = self.ws_root.parent / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("outside\n", encoding="utf-8")
        os.symlink(outside, self.repo_path / "escape")

    def test_static_server_refuses_dotfiles_and_escapes(self):
        port = start_repo_server(self.ctx, "demo_app")["port"]
        for path in ("/.git/config", "/.env", "/%2Egit/config", "/escape/secret.txt"):
            with self.subTest(path=path):
                status, body, _ = self._fetch(port, path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"outside", body)
                self.assertNotIn(b"SECRET", body)
        status, body, headers = self._fetch(port, "/")
        self.assertEqual(status, 200)
        self.assertNotIn(b".git", body)
        self.assertNotIn(b".env", body)
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_static_cors_is_opt_in(self):
        port = start_repo_server(self.ctx, "demo_app", overrides={"static_cors": True})["port"]
        _, _, headers = self._fetch(port, "/index.html")
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")

    def test_marimo_always_runs_with_a_token(self):
        cmd, _, _ = _build_launch_command(
            self.ctx, "demo_app", self.repo_path.as_posix(), "marimo", ".", 5199, "127.0.0.1", "nb.py", access_token="tok123"
        )
        self.assertNotIn("--no-token", cmd)
        self.assertEqual(cmd[cmd.index("--token-password") + 1], "tok123")


if __name__ == "__main__":
    unittest.main()
