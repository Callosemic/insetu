"""
Unit tests for the migration writes that log and carry on (after akasa 0.15.0, save_json_config raises when a write
didn't land): the legacy boot migration's config tidy and watermark, and the config-load hook's settings and port moves,
after which the hook must still hydrate the config. Each failure is reported to system_error (the documented central
error path): what failed and the error message, never the data.
"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import akasa
from akasa.hooks import hooks as kernel_hooks

import insetu.core.system.config_cascade as config_cascade
import insetu.core.system.legacy as legacy


class TestLegacyMigrationWriteFailures(unittest.TestCase):

    def test_a_refused_migration_write_is_logged_not_swallowed(self):
        """Fails before this change: the config.json and watermark writes sat in `except Exception: pass`, so a write
        that didn't land (now raised by save_json_config) left no trace."""
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp) / ".insetu"
            control.mkdir()
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"managed_dirs": [".tracker"]}), encoding="utf-8")
            refused = akasa.VFSWriteRefused({"status": "error", "message": "refused for the test"}, status_code=403)
            out = io.StringIO()
            with patch.object(legacy, "get_all_workspace_ids", return_value=["w"]), \
                    patch.object(legacy, "get_tenant_control_dir", return_value=control.as_posix()), \
                    patch.object(legacy, "get_workspace_physics", return_value=(cfg_path.as_posix(), tmp)), \
                    patch.object(legacy, "load_json_config",
                                 side_effect=lambda path, default=None: json.loads(Path(path).read_text()) if Path(path).exists() else (default or {})), \
                    patch.object(legacy, "save_json_config", side_effect=refused), \
                    patch.object(legacy, "recover_corrupt_databases"), \
                    patch.object(legacy, "StoreManager"), \
                    patch.object(kernel_hooks, "emit_system_error") as reported, \
                    contextlib.redirect_stdout(out), self.assertLogs("insetu.core.system", "WARNING") as logged:
                legacy.migrate_physical_sandboxes()
            self.assertEqual(out.getvalue(), "", "stdout is the MCP stdio channel; reports go to the logger")
            log = " ".join(r.getMessage() for r in logged.records)
            self.assertIn("config.json", log)
            self.assertIn("migration_state.json", log)
            self.assertIn("refused for the test", log)
            self.assertEqual(reported.call_count, 2)  # each reaches system_error (the Dev dashboard), path and message only
            for call in reported.call_args_list:
                self.assertEqual(call.kwargs["error_type"], "VFSWriteRefused")
                self.assertNotIn("payload", call.kwargs)


class _Settings:
    def __init__(self, *args, **kwargs):
        pass

    def _resolve_filepath(self, scope):
        return f"/nowhere/{scope}.settings.json"

    def get(self, key, default=None):
        return default


class TestConfigLoadMigrationWriteFailures(unittest.TestCase):

    def test_a_refused_migration_write_on_load_is_logged_and_the_config_still_hydrated(self):
        """Fails before this change: the config-load hook saved its migrated settings before
        hydrating the config, so a refused save raised out of the hook (the event bus logs and carries on) and
        load_config returned the config without the 'config' extension or the port."""
        cfg = {"extensions": ["agent", "tracker"], "port": 5005, "instance_title": "Mine"}
        refused = akasa.VFSWriteRefused({"status": "error", "message": "refused for the test"}, status_code=403)
        out = io.StringIO()
        with patch.object(config_cascade, "SettingsManager", _Settings), \
                patch.object(config_cascade, "load_json_config", return_value={}), \
                patch.object(config_cascade, "save_json_config", side_effect=refused), \
                patch.object(kernel_hooks, "emit_system_error") as reported, \
                contextlib.redirect_stdout(out), self.assertLogs("insetu.core.system", "WARNING") as logged:
            config_cascade.hydrate_and_migrate_cascade_settings(cfg, workspace_id="w")
        self.assertEqual(cfg["extensions"], ["config", "agent", "tracker"])
        self.assertEqual(cfg["port"], 5005)
        self.assertEqual(out.getvalue(), "", "stdout is the MCP stdio channel; reports go to the logger")
        self.assertIn("refused for the test", " ".join(r.getMessage() for r in logged.records))
        self.assertEqual(reported.call_count, 2)  # the settings and the port move, each to system_error
        self.assertTrue(all(c.kwargs["workspace_id"] == "w" and "payload" not in c.kwargs for c in reported.call_args_list))


if __name__ == "__main__":
    unittest.main()
