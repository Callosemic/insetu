"""ctx://extensions names the folder workspace extensions load from (.insetu/extensions/), so the bridge and the editor
reach it (the owner's call 12-27: always a valid place to write temporary or experimental extensions). A person's writes
there are ordinary; a machine's wait for a person, whatever way the file is named; insetu runs only files a person
approved."""
import contextlib
import json
import unittest
from pathlib import Path

from akasa.db import apply_declarative_schema
from akasa.vfs_guard import forget_protected_folders
from flask import Flask

import insetu.core.protected_changes as protected_changes
import insetu.core.session_writes as session_writes
from insetu.core.bridge.bridge_check import PROTECTED_CONFIRMATION_FLAG
from insetu.core.bridge.bridge_vfs import execute_bridge_sync
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA, bridge_bp
from insetu.core.fs.engine_fs import fs_bp
from insetu.core.gather.context_assemble import resolve_query_context
from insetu.core.sdk import (execute_vfs_delete, execute_vfs_move, execute_vfs_save, execution_frame, get_mountable_data_domains,
                             is_protected_vfs_target, mount_declared_volume, mount_volume, resolve_physical_path, sync_vfs_barrier)
from insetu.core.system.blueprint import system_bp
from insetu.core.system.ext_manager import _workspace_extensions_report, get_workspace_extensions_root, scan_workspace_extensions
from tests.unit.bridge_harness import BridgeCase, directive, file_patch

ENGINE = "ctx://extensions/hello/engine_hello.py"
ON_DISK = ".insetu/extensions/hello/engine_hello.py"
MACHINES = ("agent", "routine", "mcp", "scheduled", "external", "system")


class _ExtensionsCase(BridgeCase):
    def setUp(self):
        super().setUp()
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        mount_declared_volume("default", "ctx", "extensions")  # under this test's workspace, not an earlier test's

    @contextlib.contextmanager
    def as_machine(self, origin="agent"):
        """A machine inside a session a person opened, so the no-session rule refuses nothing first."""
        session_writes.register_session_readonly("default", "s1", [])
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"), \
                execution_frame(origin=origin, workspace_id="default"):
            yield

    def machine_sync(self, text, **data):
        session_writes.register_session_readonly("default", "s1", [])
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"):
            return self.sync(text, origin="agent", **data)

    def pending(self):
        return [(c["filepath"], c["action"], c["proposed_by"]["origin"]) for c in protected_changes.list_pending()]


class TestAPersonWritesThere(_ExtensionsCase):
    def test_a_patch_makes_an_extension_where_insetu_looks_for_it(self):
        answer = self.sync(file_patch(ENGINE, "", "__depends__ = []"), pinned_repos=["alpha"])
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual(self.text(ON_DISK), "__depends__ = []\n")
        self.assertEqual(Path(resolve_physical_path(ENGINE)), get_workspace_extensions_root() / "hello" / "engine_hello.py")
        self.assertEqual(self.pending(), [])
        self.assertEqual(scan_workspace_extensions()["hello"]["status"], "unapproved", "written is not approved")

    def test_a_patch_edits_moves_and_deletes_and_undo_takes_each_back(self):
        self.put(ON_DISK, "A = 1\nB = 2\n")
        self.put(".insetu/extensions/hello/old.js", "1;\n")
        edited = self.sync(file_patch(ENGINE, "A = 1", "A = 3"))
        self.assertEqual(self.text(ON_DISK), "A = 3\nB = 2\n", edited)
        self.assertEqual([row["filepath"] for row in self.ledger()], [ENGINE])
        moved = self.sync(directive("MOVE_FILE", FROM="ctx://extensions/hello/old.js", TO="ctx://extensions/hello/new.js"))
        self.assertEqual((self.text(".insetu/extensions/hello/old.js"), self.text(".insetu/extensions/hello/new.js")), (None, "1;\n"), moved)
        deleted = self.sync(directive("DELETE_FILE", FILE=ENGINE), resolutions={"cell_0": {"approved_gate": "DESTRUCTIVE_DELETE"}})
        self.assertIsNone(self.text(ON_DISK), deleted)
        for answer in (deleted, moved, edited):
            with execution_frame(origin="ui"):
                bridge_bp.get_context("default").call("bridge.revert", transaction_id=answer["transaction_id"], target_state="initial")
            sync_vfs_barrier("default")
        self.assertEqual((self.text(ON_DISK), self.text(".insetu/extensions/hello/old.js")), ("A = 1\nB = 2\n", "1;\n"))
        self.assertIsNone(self.text(".insetu/extensions/hello/new.js"))

    def test_an_extension_whose_files_a_patch_deleted_is_gone(self):
        self.sync(file_patch(ENGINE, "", "__depends__ = []"))
        self.sync(directive("DELETE_FILE", FILE=ENGINE), resolutions={"cell_0": {"approved_gate": "DESTRUCTIVE_DELETE"}})
        self.assertIsNone(self.text(ON_DISK))
        self.assertEqual(scan_workspace_extensions(), {}, "the folder left behind is no extension waiting for approval")
        app = Flask(__name__)
        app._loaded_workspace_extensions = {"hello": "the fingerprint it was loaded with"}
        with app.app_context():
            [entry] = _workspace_extensions_report()
        self.assertEqual((entry["id"], entry["loaded"], entry["restart_needed"]), ("hello", True, True), "but one still running is told")

    def test_a_dry_run_writes_nothing_not_even_the_folder(self):
        answer = self.sync(file_patch(ENGINE, "", "x = 1"), dry_run=True)
        self.assertTrue(answer["can_commit"], answer)
        self.assertFalse((self.root / ".insetu" / "extensions").exists())

    def test_the_editor_opens_saves_and_moves_a_file(self):
        with execution_frame(origin="ui"):
            ctx = fs_bp.get_context("default")
            ctx.call("fs.save", filepath=ENGINE, content="x = 1\n", base_hash="absent")
            sync_vfs_barrier("default")
            self.assertEqual(self.text(ON_DISK), "x = 1\n")
            self.assertTrue(ctx.call("fs.exists", file=ENGINE)["exists"])
            self.assertEqual(ctx.call("fs.fetch", file=ENGINE), "x = 1\n")
            self.assertFalse(ctx.call("fs.protected", file=ENGINE)["protected"], "a person's own save is an ordinary one")
            ctx.call("fs.move", filepath=ENGINE, dest_path="ctx://extensions/hello/engine_hi.py")
            sync_vfs_barrier("default")
            ctx.call("fs.delete", filepath="ctx://extensions/hello/engine_hi.py")
        self.assertEqual((self.text(ON_DISK), self.text(".insetu/extensions/hello/engine_hi.py")), (None, None))


class TestAMachineWaits(_ExtensionsCase):
    def test_a_patch_waits_and_lands_once_confirmed(self):
        self.put("alpha/a.py", "a = 1\n")
        answer = self.machine_sync(file_patch("vfs://alpha/a.py", "a = 1", "a = 2") + "\n" + file_patch(ENGINE, "", "x = 1"))
        self.assertEqual(self.text("alpha/a.py"), "a = 2\n", answer)
        self.assertIsNone(self.text(ON_DISK))
        self.assertEqual(self.pending(), [(ENGINE, "save", "agent")])
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertIn(PROTECTED_CONFIRMATION_FLAG, by_file[ENGINE].get("flags") or [], by_file)
        self.assertEqual([row["filepath"] for row in self.ledger()], ["vfs://alpha/a.py"])
        [change] = protected_changes.list_pending()
        with execution_frame(origin="ui"):
            body, status = protected_changes.confirm(change["id"], change["result_hash"])
        self.assertEqual((status, self.text(ON_DISK)), (200, "x = 1\n"), body)

    def test_every_machine_waits_in_a_session_and_out_of_one(self):
        self.put(ON_DISK, "mine\n")
        for origin in MACHINES:
            for frame in (self.as_machine(origin), execution_frame(origin=origin, workspace_id="default")):
                with self.subTest(origin=origin), frame:
                    self.assertTrue(is_protected_vfs_target(ENGINE, "default"))
                    answer = execute_vfs_save("default", ENGINE, f"{origin}\n")
                    self.assertTrue(answer.get("protected"), answer)
                self.assertEqual(self.text(ON_DISK), "mine\n")
        self.assertEqual({p[0] for p in self.pending()}, {ENGINE})

    def test_a_delete_waits_and_a_move_or_rename_is_refused(self):
        self.put(ON_DISK, "mine\n")
        self.put("alpha/x.py", "x\n")
        self.machine_sync(directive("MOVE_FILE", FROM="vfs://alpha/x.py", TO="ctx://extensions/hello/x.py"))
        self.machine_sync(directive("MOVE_FILE", FROM=ENGINE, TO="vfs://alpha/engine.py"))
        with self.as_machine():
            execute_vfs_move("default", "vfs://alpha/x.py", "ctx://extensions/hello/x.py")
            execute_vfs_move("default", ENGINE, "ctx://extensions/hello/other.py")
            execute_vfs_delete("default", ENGINE)
            with contextlib.suppress(PermissionError):
                execute_vfs_delete("default", "ctx://extensions/hello")
            with contextlib.suppress(PermissionError):
                execute_vfs_delete("default", "ctx://extensions")
        self.assertEqual((self.text(ON_DISK), self.text("alpha/x.py")), ("mine\n", "x\n"))
        self.assertEqual(sorted(p.name for p in (self.root / ".insetu" / "extensions" / "hello").iterdir()), ["engine_hello.py"])
        self.assertEqual(self.pending(), [(ENGINE, "delete", "agent")])

    def test_a_file_named_like_a_recovery_file_is_the_extensions_own(self):
        """A recovery file's smoke test runs it, and its last version is kept to boot from: never for an extension's file."""
        ran = self.root / "ran"
        for name in ("cli.py", "credentials.py", "fallback_bridge.py"):
            for folder in ("hello", "insetu"):
                uri = f"ctx://extensions/{folder}/{name}"
                with self.subTest(uri=uri):
                    for text in (f"open({ran.as_posix()!r}, 'w').close()\n", "two = 2\n"):
                        with self.as_machine():
                            execute_vfs_save("default", uri, text)
                        [change] = protected_changes.list_pending()
                        with execution_frame(origin="ui"):
                            body, status = protected_changes.confirm(change["id"], change["result_hash"])
                        self.assertEqual((status, self.text(f".insetu/extensions/{folder}/{name}")), (200, text), body)
                    with self.as_machine():
                        execute_vfs_delete("default", uri)
                    [change] = protected_changes.list_pending()
                    self.assertEqual(change["action"], "delete")
                    with execution_frame(origin="ui"):
                        self.assertEqual(protected_changes.confirm(change["id"], change["result_hash"])[1], 200)
        self.assertFalse(ran.exists(), "extension code ran before a person approved it")
        self.assertFalse((self.control_dir / "recovery").exists())

    def test_nor_when_its_folder_is_also_a_repository(self):
        """Then the repository is the volume the file lives in; a real recovery file keeps its kind even behind a link there."""
        (self.root / ".insetu" / "extensions" / "hello").mkdir(parents=True)
        self.put("alpha/insetu/cli.py", "one = 1\n")
        (self.root / ".insetu" / "extensions" / "hello" / "linked").symlink_to(self.root / "alpha" / "insetu")
        mount_volume("default", "vfs", "hello", (self.root / ".insetu" / "extensions" / "hello").as_posix())
        real = (self.root / ".insetu/extensions/hello/cli.py").as_posix()
        for uri, is_absolute in (("ctx://extensions/hello/cli.py", False), ("vfs://hello/cli.py", False), (real, True)):
            self.assertIsNone(protected_changes.recovery_kind(uri, "default", is_absolute), uri)
        for uri in ("vfs://alpha/insetu/cli.py", "ctx://extensions/hello/linked/cli.py", "vfs://hello/linked/cli.py"):
            self.assertEqual(protected_changes.recovery_kind(uri, "default"), "cli", uri)

    def test_no_other_spelling_gets_past(self):
        self.put(ON_DISK, "mine\n")
        (self.root / "alpha" / "link").symlink_to(self.root / ".insetu" / "extensions")
        (self.root / ".insetu" / "extensions" / "out").symlink_to(self.root / ".insetu" / "extensions" / "hello")
        real = (self.root / ON_DISK).as_posix()
        spellings = ["vfs://.insetu/extensions/hello/engine_hello.py", "vfs:///.insetu/extensions/hello/engine_hello.py",
                     "vfs://alpha/link/hello/engine_hello.py", "vfs://alpha/../.insetu/extensions/hello/engine_hello.py",
                     "ctx://extensions/out/engine_hello.py", "ctx://extensions/hello/../hello/engine_hello.py",
                     "ctx://extensions/HELLO/engine_hello.py", "CTX://extensions/hello/engine_hello.py", "ctx://Extensions/hello/engine_hello.py",
                     "ctx://extensions//hello/engine_hello.py", "ctx://prompts/../../extensions/hello/engine_hello.py",
                     "ctx://extensions/../data/prompts/x.md", "ctx://extensions/../config.json", ".insetu/extensions/hello/engine_hello.py"]
        before = (self.root / ".insetu" / "config.json").read_text(encoding="utf-8")
        for uri in spellings:
            with self.subTest(uri=uri):
                self.machine_sync(file_patch(uri, "mine", "evil"))
                self.machine_sync(file_patch(uri.replace("engine_hello", "fresh"), "", "evil"))
                with self.as_machine(), contextlib.suppress(PermissionError, ValueError):
                    execute_vfs_save("default", uri, "evil\n")
                sync_vfs_barrier("default")
        with self.as_machine():
            execute_vfs_save("default", real, "evil\n", {"is_absolute_artifact": True})
        self.assertEqual(self.text(ON_DISK), "mine\n")
        self.assertLessEqual({"vfs://alpha/link/hello/engine_hello.py", "ctx://extensions/out/engine_hello.py", ENGINE, real},
                             {p[0] for p in self.pending()}, "the ones that name the file wait")
        written = [p for p in (self.root / ".insetu").rglob("*") if p.is_file() and "pending_changes" not in p.parts and "db" not in p.parts
                   and b"evil" in p.read_bytes()]
        self.assertEqual(written, [])
        self.assertEqual((self.root / ".insetu" / "config.json").read_text(encoding="utf-8"), before)

    def test_a_patch_cant_leave_a_credential_file_there(self):
        for name in (".env", "secrets.json", "attestations.json"):
            for origin in ("ui", "agent"):
                answer = self.sync(file_patch(f"ctx://extensions/hello/{name}", "", "K = 1"), origin=origin)
                self.assertEqual(answer["patches"][0]["status"], "failed", answer)
        self.assertEqual((self.pending(), (self.root / ".insetu" / "extensions").exists()), ([], False))


class TestReadsAndPlaces(_ExtensionsCase):
    def test_a_machine_reads_it(self):
        self.put(ON_DISK, "x = 'found me'\n")
        with execution_frame(origin="agent", workspace_id="default"):
            ctx = fs_bp.get_context("default")
            self.assertEqual(ctx.vfs.read(ENGINE), "x = 'found me'\n")
            self.assertEqual(list(ctx.vfs.walk("ctx://extensions")), [ENGINE])
            self.assertIn("found me", json.dumps(resolve_query_context(ctx, ENGINE), default=str))

    def test_every_workspace_reaches_the_one_folder(self):
        """Extensions belong to the daemon: insetu loads them from the default workspace's folder, whichever is active."""
        other = self.root / "second"
        (other / "beta2").mkdir(parents=True)
        (self.control_dir / "w2").mkdir()
        (self.control_dir / "w2" / "config.json").write_text(json.dumps(
            {"workspace_root": other.as_posix(), "extensions": ["config", "bridge"], "target_repos": [{"repo_dir": "beta2"}]}), encoding="utf-8")
        (self.control_dir / "workspaces.json").write_text(json.dumps({"workspaces": {
            "default": {"config_path": "config.json"}, "w2": {"config_path": "w2/config.json"}}, "active_workspace": "default"}), encoding="utf-8")
        apply_declarative_schema("bridge", BRIDGE_SCHEMA, "w2")
        with execution_frame(origin="agent", workspace_id="w2"):
            execute_bridge_sync("w2", {"text": file_patch(ENGINE, "", "machine"), "dry_run": False, "pinned_repos": ["ALL"]})
        sync_vfs_barrier("w2")
        self.assertIsNone(self.text(ON_DISK))
        self.assertEqual(self.pending(), [(ENGINE, "save", "agent")])
        with execution_frame(origin="ui", workspace_id="w2"):
            execute_bridge_sync("w2", {"text": file_patch(ENGINE, "", "person"), "dry_run": False, "pinned_repos": ["ALL"]})
        sync_vfs_barrier("w2")
        self.assertEqual(self.text(ON_DISK), "person\n")
        self.assertEqual([p for p in other.rglob("*") if p.is_file()], [])

    def move_root(self, name):
        moved = self.root / name
        moved.mkdir()
        config = json.loads((self.control_dir / "config.json").read_text(encoding="utf-8"))
        with execution_frame(origin="ui"):
            execute_vfs_save("default", (self.control_dir / "config.json").as_posix(), json.dumps({**config, "workspace_root": moved.as_posix()}),
                             {"is_absolute_artifact": True})
        sync_vfs_barrier("default")
        return moved

    def test_a_machine_waits_while_the_workspace_root_moves(self):
        """Until the volume is mounted again it names the old folder, which insetu's list of folders no longer holds."""
        old = self.move_root("old")
        system_bp.mount_volumes("default", force=True)
        self.move_root("new")
        forget_protected_folders()  # the list is read again at most once a second
        with self.as_machine():
            answer = execute_vfs_save("default", ENGINE, "machine\n")
        sync_vfs_barrier("default")
        self.assertTrue(answer.get("protected"), answer)
        self.assertEqual([p for p in old.rglob("*") if p.is_file()], [])

    def test_the_next_boot_follows_a_moved_workspace_root(self):
        moved = self.move_root("moved")
        system_bp.mount_volumes("default", force=True)  # as every boot of the workspace does
        self.assertEqual(get_workspace_extensions_root(), moved / ".insetu" / "extensions")
        with execution_frame(origin="agent"):
            execute_vfs_save("default", ENGINE, "machine\n")
        with execution_frame(origin="ui"):
            execute_vfs_save("default", ENGINE, "mine\n")
        sync_vfs_barrier("default")
        self.assertEqual((moved / ".insetu" / "extensions" / "hello" / "engine_hello.py").read_text(encoding="utf-8"), "mine\n")
        self.assertEqual(self.pending(), [(ENGINE, "save", "agent")])

    def test_a_repositorys_own_extensions_folder_stays_the_repositorys(self):
        """Only .insetu/extensions/ is meant: nothing loads from a repository's .insetu-data/extensions/."""
        answer = self.machine_sync(file_patch("vfs://alpha/.insetu-data/extensions/hello/engine_hello.py", "", "x = 1"))
        self.assertEqual(self.text("alpha/.insetu-data/extensions/hello/engine_hello.py"), "x = 1\n", answer)
        self.assertEqual((self.pending(), scan_workspace_extensions()), ([], {}))

    def test_it_isnt_offered_as_an_extensions_data(self):
        self.assertNotIn("system", [option["value"] for option in get_mountable_data_domains()])


if __name__ == "__main__":
    unittest.main()
