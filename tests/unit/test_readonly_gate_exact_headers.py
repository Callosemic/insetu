"""The read-only gate and the bridge agree on the file a patch writes.

URIs point to files, so they can't be ambiguous: the gate refuses a header it can't resolve exactly, and the bridge
never redirects a header to another file on its own (a repository-less header or a scored path guess waits for the
person to choose). Without this, a header naming a non-existent file could land on a read-only file the gate never
checked (Decisions 2026-12-18).
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

import akasa
import akasa.utils as akasa_utils
from akasa.vfs import mount_volume
from insetu.core.agent.plan_ledger import check_patch_against_step_scope
from insetu.core.bridge.bridge_vfs import clear_bridge_eval_cache, process_sync_transaction
from insetu.core.bridge.parser import inexact_file_uri_reason

RO = "vfs://repo/core/agent/ro.py"
ORIG = "def guarded():\n    return 'original'\n\n\ndef other():\n    return 2\n"


class _DummyVFS:
    def __init__(self, files):
        self.files = dict(files)

    def read(self, fp):
        return self.files.get(fp)

    def save(self, fp, content):
        self.files[fp] = content

    def delete(self, fp):
        self.files.pop(fp, None)


class _StubCtx:
    """The bridge context, reduced to path candidates as the topology would score them."""

    def __init__(self, candidates):
        self.candidates = candidates

    def find_path_candidates(self, target, allowed_repos=None):
        return list(self.candidates)


def _patch(header):
    return (
        f"<<<<<<< FILE: {header}\n<<<<<<< SEARCH\ndef guarded():\n    return 'original'\n=======\n"
        "def guarded():\n    return 'machine wrote this'\n>>>>>>> REPLACE"
    )


class TestReadonlyGateExactHeaders(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root_path = Path(self.temp_dir.name).resolve()
        self.control_dir = self.root_path / ".insetu"
        (self.control_dir / "cache" / "db").mkdir(parents=True, exist_ok=True)
        self.orig_cwd = akasa_utils.get_daemon_cwd()
        self.orig_env_ctrl = os.environ.get("AKASA_CONTROL_DIR")
        akasa.reset_state(cwd=self.root_path.as_posix(), control_dir=".insetu")
        (self.control_dir / "host.json").write_text(json.dumps({"port": 5005}), encoding="utf-8")
        (self.control_dir / "workspaces.json").write_text(
            json.dumps({"workspaces": {"default": {"config_path": "config.json"}}, "active_workspace": "default"}),
            encoding="utf-8",
        )
        (self.control_dir / "config.json").write_text(
            json.dumps({"workspace_root": self.root_path.as_posix(), "extensions": ["config"]}), encoding="utf-8"
        )
        clear_bridge_eval_cache()
        # The bridge resolves every path to akasa's file identity, so the repository these patches name is mounted
        # (its files are served by the dummy VFS): a path in no mounted volume is refused.
        (self.root_path / "repo").mkdir(exist_ok=True)
        mount_volume("default", "vfs", "repo", (self.root_path / "repo").as_posix())

    def tearDown(self):
        akasa.reset_state(cwd=self.orig_cwd, control_dir=self.orig_env_ctrl or ".insetu")
        try:
            self.temp_dir.cleanup()
        except OSError:
            pass

    def _bridge(self, header, candidates=()):
        vfs = _DummyVFS({RO: ORIG})
        telemetry, _buffers, _deferred = process_sync_transaction(
            vfs,
            workspace_id="default",
            data={"text": _patch(header), "active_files": [], "dry_run": True, "pinned_repos": ["ALL"]},
            sister_repos=["repo"],
            ws_root=self.root_path.as_posix(),
            return_buffers=True,
            ctx=_StubCtx(candidates),
        )
        return telemetry, telemetry["patches"][0]

    # --- The bridge: no silent redirect to a file the header doesn't name ---

    def test_repo_less_header_is_refused_as_an_unknown_repository(self):
        """'scheme://' is the protocol and the root (Decisions 12-18 10:44): 'vfs://core/agent/ro.py' names a repository
        'core'. It is refused, never offered as a candidate; with one pinned repo holding that path, the refusal names it."""
        telemetry, patch_tel = self._bridge("vfs://core/agent/ro.py")
        self.assertEqual((patch_tel["status"], patch_tel["resolution_type"]), ("failed", "unknown_repository"))
        self.assertFalse(telemetry["can_commit"])
        self.assertEqual(patch_tel["candidates"], [])
        self.assertIn(f"did you mean '{RO}'", patch_tel["error_message"])

    def test_scored_path_guess_waits_for_the_person(self):
        """A header naming a missing file never lands on the one scored candidate without a confirmation."""
        telemetry, patch_tel = self._bridge("vfs://repo/core/ro.py", candidates=[{"filepath": RO, "score": 0.9}])
        self.assertEqual(patch_tel["status"], "needs_confirmation")
        self.assertFalse(telemetry["can_commit"])
        self.assertEqual([c["filepath"] for c in patch_tel["candidates"]], [RO])

    def test_exact_header_still_resolves_directly(self):
        telemetry, patch_tel = self._bridge(RO)
        self.assertEqual(patch_tel["status"], "resolved")
        self.assertEqual(patch_tel["resolution_type"], "direct_match")
        self.assertEqual(patch_tel["resolved_file"], RO)
        self.assertTrue(telemetry["can_commit"])

    def test_folder_form_header_is_refused_with_a_suggestion(self):
        """'.../ro.py/' resolves on disk to ro.py, while the gate would compare the slashed text: the bridge refuses it."""
        telemetry, patch_tel = self._bridge(RO + "/")
        self.assertEqual(patch_tel["status"], "failed")
        self.assertFalse(telemetry["can_commit"])
        self.assertIn(RO, patch_tel["error_message"])

    # --- The gate: an inexact header refuses the batch ---

    def test_gate_refuses_exact_readonly_header(self):
        refused, _warnings, err, _inexact = check_patch_against_step_scope(_patch(RO), readonly_files=[RO])
        self.assertEqual(refused, [RO])
        self.assertIn(RO, err)

    def test_gate_refuses_folder_form_header(self):
        refused, _warnings, err, inexact = check_patch_against_step_scope(_patch(RO + "/"), readonly_files=[RO])
        self.assertEqual((refused, inexact), ([], [RO + "/"]))
        self.assertIn(f"did you mean '{RO}'", err)

    def test_gate_refuses_a_header_it_cannot_resolve(self):
        """A header the strict plan URI rule rejects is refused, not compared as raw text."""
        refused, _warnings, err, inexact = check_patch_against_step_scope(_patch("virtual://repo/core/agent/ro.py"), readonly_files=[RO])
        self.assertEqual((refused, inexact), ([], ["virtual://repo/core/agent/ro.py"]))
        self.assertIn("virtual://repo/core/agent/ro.py", err)

    def test_gate_refuses_an_inexact_move_end(self):
        text = "<<<<<<< RELOCATE\nSYMBOL: guarded\nFROM: vfs://repo/core/agent/src.py\nTO: vfs://repo/core/agent/ro.py/\n>>>>>>> EXECUTE"
        refused, _warnings, err, inexact = check_patch_against_step_scope(text, readonly_files=[RO])
        self.assertEqual((refused, inexact), ([], [RO + "/"]))
        self.assertIn(f"did you mean '{RO}'", err)

    def test_gate_passes_exact_header_outside_readonly(self):
        refused, _warnings, err, _inexact = check_patch_against_step_scope(_patch("vfs://repo/core/agent/free.py"), readonly_files=[RO])
        self.assertEqual(refused, [])
        self.assertEqual(err, "")

    def test_gate_keeps_folder_scopes_for_rename(self):
        """A RENAME's SCOPE is a folder on purpose: the file-only rule doesn't refuse it (its coverage check still runs)."""
        text = "<<<<<<< RENAME\nTARGET: old_name\nREPLACE_WITH: new_name\nSCOPE: vfs://repo/lib/\n>>>>>>> EXECUTE"
        refused, _warnings, err, _inexact = check_patch_against_step_scope(text, readonly_files=[RO])
        self.assertEqual(refused, [])
        self.assertEqual(err, "")
        refused, _warnings, _err, _inexact = check_patch_against_step_scope(text.replace("vfs://repo/lib/", "vfs://repo/core/"), readonly_files=[RO])
        self.assertEqual(refused, [RO])

    def test_one_rule_for_file_uris(self):
        self.assertEqual(inexact_file_uri_reason(RO), "")
        self.assertIn(f"did you mean '{RO}'", inexact_file_uri_reason(RO + "/"))


if __name__ == "__main__":
    unittest.main()
