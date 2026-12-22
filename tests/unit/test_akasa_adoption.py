"""The rest of akasa 0.16's adoption (the bridge cut, phase 5): the lazy mount hook mounts only what is missing, the
workspace delete names its folder so akasa can find it, and InSetuContext.resolve_path follows akasa's rule (explicit
forms, nothing guessed)."""
import json
import os
import unittest
from unittest.mock import patch

import insetu.core.topology.engine_topology as engine_topology
from insetu.core.bridge.engine_bridge import bridge_bp
from akasa.vfs_router import _MOUNT_TABLE
from insetu.core.sdk import execution_frame, file_identity, get_registered_capabilities, sync_vfs_barrier
from insetu.core.system.engine_system import system_bp
from tests.unit.bridge_harness import BridgeCase


class TestTheLazyMountHook(BridgeCase):
    def setUp(self):
        super().setUp()
        for key in [k for k in _MOUNT_TABLE if k[0] == "default"]:  # forget the harness's mounts
            _MOUNT_TABLE.pop(key)

    def _mounts_made_by(self, uri):
        with patch.object(engine_topology, "mount_volume", wraps=engine_topology.mount_volume) as mount:
            try:
                file_identity(uri, "default")
            except ValueError:
                pass
        return [c.args for c in mount.call_args_list]

    def test_a_miss_mounts_only_the_missing_repository(self):
        self.assertEqual(self._mounts_made_by("vfs://alpha/a.py"), [("default", "vfs", "alpha", (self.root / "alpha").as_posix())])

    def test_an_undeclared_repository_mounts_nothing(self):
        self.assertEqual(self._mounts_made_by("vfs://core/a.py"), [])


class TestTheWorkspaceDelete(BridgeCase):
    def test_deleting_a_workspace_removes_its_folder(self):
        """#157: the folder is named by its real path, which akasa resolves (it no longer guesses a bare path)."""
        ws_dir = self.control_dir / "workspaces" / "scratch"
        (ws_dir / "data").mkdir(parents=True)
        (ws_dir / "data" / "note.txt").write_text("x\n", encoding="utf-8")
        index = self.control_dir / "workspaces.json"
        listing = json.loads(index.read_text(encoding="utf-8"))
        listing["workspaces"]["scratch"] = {"config_path": "workspaces/scratch/config.json"}
        index.write_text(json.dumps(listing), encoding="utf-8")
        [route] = [cap for name, cap in get_registered_capabilities().items() if name.startswith("system.workspaces") and name.endswith("delete")]
        with execution_frame(origin="ui", workspace_id="default"):
            answer = route["handler"](system_bp.get_context("default", payload={"id": "scratch"}))
        sync_vfs_barrier("default")
        self.assertEqual(answer.get("status"), "success", answer)
        self.assertFalse(ws_dir.exists())

    def test_a_refused_delete_answers_403_and_keeps_the_workspace(self):
        """A refusal is not a fault: a machine may not delete a control folder (akasa's configuration gate)."""
        ws_dir = self.control_dir / "workspaces" / "scratch"
        ws_dir.mkdir(parents=True)
        index = self.control_dir / "workspaces.json"
        listing = json.loads(index.read_text(encoding="utf-8"))
        listing["workspaces"]["scratch"] = {"config_path": "workspaces/scratch/config.json"}
        index.write_text(json.dumps(listing), encoding="utf-8")
        [route] = [cap for name, cap in get_registered_capabilities().items() if name.startswith("system.workspaces") and name.endswith("delete")]
        with execution_frame(origin="agent", workspace_id="default"):
            answer = route["handler"](system_bp.get_context("default", payload={"id": "scratch"}))
        sync_vfs_barrier("default")
        self.assertIsInstance(answer, tuple, answer)
        self.assertEqual(answer[1], 403, answer)
        self.assertIn("not deleted", answer[0]["error"])
        self.assertTrue(ws_dir.exists())
        self.assertIn("scratch", json.loads(index.read_text(encoding="utf-8"))["workspaces"])


class TestResolvePath(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "a = 1\n")
        self.ctx = bridge_bp.get_context("default")

    def test_a_canonical_uri_resolves(self):
        self.assertEqual(self.ctx.resolve_path("vfs://alpha/a.py"), (self.root / "alpha" / "a.py").as_posix())

    def test_a_real_path_resolves_only_when_it_says_so(self):
        real = (self.root / "alpha" / "a.py").as_posix()
        self.assertEqual(self.ctx.resolve_path(real, real_path=True), real)
        self.assertIsNone(self.ctx.resolve_path(real))
        self.assertIsNone(self.ctx.resolve_path("/etc/hostname", real_path=True))

    def test_a_bare_path_is_not_guessed(self):
        self.assertIsNone(self.ctx.resolve_path("alpha/a.py"))
        self.assertIsNone(self.ctx.resolve_path("alpha/a.py", must_exist=True))

    def test_must_exist(self):
        self.assertIsNone(self.ctx.resolve_path("vfs://alpha/missing.py", must_exist=True))
        self.assertEqual(self.ctx.resolve_path("vfs://alpha/a.py", must_exist=True), (self.root / "alpha" / "a.py").as_posix())

    def test_the_old_flag_is_gone(self):
        with self.assertRaises(TypeError):
            self.ctx.resolve_path("/x", is_absolute_artifact=True)


if __name__ == "__main__":
    unittest.main()
