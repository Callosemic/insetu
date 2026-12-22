"""A machine's writes to ctx://prompts and ctx://routines wait for a person's confirmation (the owner's call 12-22
04:46 ET); a person's own writes there are ordinary writes. The two folders are inSetu's own configuration: a prompt or
a routine steers what a machine does next, so a machine only proposes changes to them, like the agent directive docs.
"""
import contextlib
import unittest
from unittest import mock
from pathlib import Path

import insetu.core.agent as agent_pkg
import insetu.core.protected_changes as protected_changes
import insetu.core.session_writes as session_writes
from insetu.core.sdk import (execute_vfs_delete, execute_vfs_move, execute_vfs_save, execution_frame,
                             get_tenant_control_dir, mount_declared_volume, path_identity, sync_vfs_barrier)
from insetu.core.bridge.bridge_check import PROTECTED_CONFIRMATION_FLAG
from tests.unit.bridge_harness import BridgeCase, file_patch


class _ConfigCase(BridgeCase):
    def setUp(self):
        super().setUp()
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        for volume in ("prompts", "routines"):  # mounted under this test's workspace, not an earlier test's
            mount_declared_volume("default", "ctx", volume)
        self.data = Path(get_tenant_control_dir("default")) / "data"
        self.prompt = self.data / "prompts" / "guide.md"
        self.prompt.parent.mkdir(parents=True, exist_ok=True)
        self.prompt.write_text("g\n", encoding="utf-8")

    def _in_session(self, origin, write):
        session_writes.register_session_readonly("default", "s1", [])
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"), execution_frame(origin=origin):
            answer = write()
        sync_vfs_barrier("default")
        return answer[0] if isinstance(answer, tuple) else answer

    def pending(self):
        return [(c["filepath"], c["action"], c["proposed_by"]["origin"]) for c in protected_changes.list_pending()]


class TestAMachineProposes(_ConfigCase):
    def test_an_agent_edit_of_a_prompt_waits(self):
        answer = self._in_session("agent", lambda: execute_vfs_save("default", "ctx://prompts/guide.md", "changed\n"))
        self.assertTrue(answer.get("protected"), answer)
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "g\n")
        self.assertEqual(self.pending(), [("ctx://prompts/guide.md", "save", "agent")])

    def test_a_new_prompt_from_a_routine_waits(self):
        self._in_session("routine", lambda: execute_vfs_save("default", "ctx://prompts/new.md", "n\n"))
        self.assertFalse((self.data / "prompts" / "new.md").exists())
        self.assertEqual(self.pending(), [("ctx://prompts/new.md", "save", "routine")])

    def test_a_routine_written_with_no_session_open_waits(self):
        """The control folder skips the no-session rule; that no longer lets a machine write a routine directly."""
        with execution_frame(origin="agent"):
            execute_vfs_save("default", "ctx://routines/nightly.md", "r\n")
        sync_vfs_barrier("default")
        self.assertEqual(list(Path(get_tenant_control_dir("default")).rglob("nightly.md")), [])
        self.assertEqual(self.pending(), [("ctx://routines/nightly.md", "save", "agent")])

    def test_an_agent_delete_of_a_prompt_waits(self):
        self._in_session("agent", lambda: execute_vfs_delete("default", "ctx://prompts/guide.md"))
        self.assertTrue(self.prompt.exists())
        self.assertEqual(self.pending(), [("ctx://prompts/guide.md", "delete", "agent")])

    def test_a_machine_move_into_the_prompts_folder_does_not_land(self):
        self.put("alpha/x.md", "x\n")
        self._in_session("agent", lambda: execute_vfs_move("default", "vfs://alpha/x.md", "ctx://prompts/x.md"))
        self.assertFalse((self.data / "prompts" / "x.md").exists())
        self.assertEqual(self.text("alpha/x.md"), "x\n")

    def test_a_machine_move_out_of_the_prompts_folder_does_not_land(self):
        self._in_session("agent", lambda: execute_vfs_move("default", "ctx://prompts/guide.md", "vfs://alpha/guide.md"))
        self.assertTrue(self.prompt.exists())
        self.assertIsNone(self.text("alpha/guide.md"))

    def test_any_spelling_of_the_folder_is_covered(self):
        """Matched by the file's volume, not by its name: the real path of a prompt is the same file."""
        with execution_frame(origin="agent", workspace_id="default"):
            execute_vfs_save("default", self.prompt.as_posix(), "changed\n", {"is_absolute_artifact": True})
        sync_vfs_barrier("default")
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "g\n")

    def test_upkeep_proposes_too(self):
        with execution_frame(origin="system"):
            execute_vfs_save("default", "ctx://prompts/guide.md", "u\n")
        sync_vfs_barrier("default")
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "g\n")


class TestTheFoldersBehindTheVolumes(_ConfigCase):
    """The r4 checks (Fable, Opus): the loaders read prompts and routines from more than the two volumes: the user
    templates, the legacy folders a mount migrates, and the modules' built-in templates. A machine's write to any of
    them must not land either."""

    def machine_write(self, path, uri=False):
        """An agent's write inside a session a person opened (so the no-session rule hides nothing), with and without."""
        session_writes.register_session_readonly("default", "s1", [])
        for in_session in (True, False):
            with contextlib.ExitStack() as stack:
                if in_session:
                    stack.enter_context(execution_frame(origin="ui", workspace_id="default"))
                    stack.enter_context(session_writes.open_write_session("s1"))
                stack.enter_context(execution_frame(origin="agent", workspace_id="default"))
                try:
                    if uri:
                        execute_vfs_save("default", path, "evil\n")
                    else:
                        execute_vfs_save("default", Path(path).as_posix(), "evil\n", {"is_absolute_artifact": True})
                except PermissionError:
                    pass
            sync_vfs_barrier("default")

    def assertNotWritten(self, real):
        real = Path(real)
        self.addCleanup(lambda: real.unlink() if real.exists() and real.read_text(encoding="utf-8") == "evil\n" else None)
        self.assertFalse(real.exists() and real.read_text(encoding="utf-8") == "evil\n", real)

    def test_the_user_templates(self):
        for name in ("prompts", "routines"):
            self.machine_write(f"ctx://{name}/.templates/user/evil.md", uri=True)
            self.assertNotWritten(Path(get_tenant_control_dir("default")) / "data" / name / ".templates" / "user" / "evil.md")

    def test_the_legacy_folders(self):
        control = Path(get_tenant_control_dir("default"))
        for rel in ("prompts/evil.md", "ext/prompts/data/evil.md", "routines/evil.md", "data/agent/routines/evil.md"):
            (control / rel).parent.mkdir(parents=True, exist_ok=True)
            self.machine_write(control / rel)
            self.assertNotWritten(control / rel)

    def test_a_modules_built_in_templates(self):
        self.machine_write("ctx://routines/.templates/agent/zz_r4_probe.md", uri=True)
        self.assertNotWritten(Path(agent_pkg.__path__[0]) / "routines" / "zz_r4_probe.md")

    def test_a_modules_folder_in_the_workspace_that_doesnt_exist_yet(self):
        """The recheck (Opus A, Fable 2): the loader falls back to <control>/extensions/<module>/routines for any module
        whose package lacks the folder, so the folder counts before it exists."""
        control = Path(get_tenant_control_dir("default"))
        for sub in ("routines", "prompts"):
            target = control / "extensions" / "bridge" / sub / "evil.md"
            self.assertFalse(target.parent.exists())
            self.machine_write(target)
            self.assertNotWritten(target)

    def test_a_machine_cant_delete_a_folder_that_holds_one(self):
        """The recheck (Fable 1): deleting the parent of a protected folder takes the folder with it."""
        control = Path(get_tenant_control_dir("default"))
        kept = control / "ext" / "prompts" / "data" / "kept.md"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text("kept\n", encoding="utf-8")
        session_writes.register_session_readonly("default", "s1", [])
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"), \
                execution_frame(origin="agent", workspace_id="default"):
            try:
                answer = execute_vfs_save("default", (control / "ext" / "prompts").as_posix(), "", {"action": "delete", "is_absolute_artifact": True})
            except PermissionError:
                answer = None
        sync_vfs_barrier("default")
        self.assertEqual(kept.read_text(encoding="utf-8"), "kept\n")
        body = answer[0] if isinstance(answer, tuple) else answer
        self.assertIn("only a person deletes or moves it", str(body))  # not "does not exist" (the second recheck)

    def test_a_core_module_with_no_package_folder(self):
        """The second recheck (Fable 1): auth, workers and security are core modules with no folder in the package, so
        the loader reads their templates from the workspace's extensions folder."""
        control = Path(get_tenant_control_dir("default"))
        for mod in ("auth", "workers", "security"):
            for sub in ("routines", "prompts"):
                target = control / "extensions" / mod / sub / "evil.md"
                self.machine_write(target)
                self.assertNotWritten(target)

    def test_every_workspaces_folders_count(self):
        """The third recheck (Fable 1): a machine in one workspace wrote another's prompts and routines by an absolute
        path, since only the writing workspace's folders were listed."""
        other = Path(get_tenant_control_dir("default")).parent / "w2_control"
        real_control = protected_changes.get_tenant_control_dir
        with mock.patch.object(protected_changes, "_workspace_ids", return_value=["default", "w2"]), \
                mock.patch.object(protected_changes, "get_tenant_control_dir",
                                  side_effect=lambda wid: other.as_posix() if wid == "w2" else real_control(wid)):
            from_default = protected_changes.configuration_folders("default")
            from_w2 = protected_changes.configuration_folders("w2")
        mine = Path(real_control("default"))
        for folders in (from_default, from_w2):
            for folder in (other / "data" / "prompts", other / "data" / "agent", other / "extensions",
                           mine / "data" / "prompts", mine / "data" / "agent"):
                self.assertIn(folder.as_posix(), folders)

    def test_a_workspace_removed_meanwhile_is_skipped_and_never_made(self):
        """The fourth recheck (Opus 1, 2): listing resolved each workspace's volumes, which mounted them and made their
        folders again, and a workspace that no longer resolves raised on every machine write."""
        gone = Path(get_tenant_control_dir("default")).parent / "gone_control"
        real_control = protected_changes.get_tenant_control_dir

        def control_of(wid):
            if wid == "vanished":
                raise KeyError(wid)
            return gone.as_posix() if wid == "gone" else real_control(wid)

        with mock.patch.object(protected_changes, "_workspace_ids", return_value=["default", "gone", "vanished"]), \
                mock.patch.object(protected_changes, "get_tenant_control_dir", side_effect=control_of), \
                mock.patch.object(protected_changes, "resolve_physical_path", side_effect=AssertionError("resolved a volume")):
            folders = protected_changes.configuration_folders("default")
        self.assertIn((gone / "data" / "prompts").as_posix(), folders)
        self.assertFalse(gone.exists())

    def test_extension_code_in_the_workspace_waits_for_a_person(self):
        """The owner's call 12-22: a machine's write anywhere in the workspace's extensions folder waits for a person's
        confirmation, like prompts and routines (its code is loaded); a person's own writes are ordinary."""
        control = Path(get_tenant_control_dir("default"))
        for rel in ("extensions/localx/engine_localx.py", "extensions/bridge/engine_bridge.py", "extensions/newmod/x.json"):
            self.machine_write(control / rel)
            self.assertNotWritten(control / rel)
        mine = control / "extensions" / "localx" / "engine_localx.py"
        with execution_frame(origin="ui", workspace_id="default"):
            execute_vfs_save("default", mine.as_posix(), "mine\n", {"is_absolute_artifact": True})
        sync_vfs_barrier("default")
        self.assertEqual(mine.read_text(encoding="utf-8"), "mine\n")

    def test_no_machine_sets_off_the_fire_drill(self):
        """The owner's call 12-22: the fire drill's flag lives in the control folder as a control store, so no machine
        can create it (in the workspace root, any machine could, and the next boot would panic)."""
        lock = Path(get_tenant_control_dir("default")) / ".panic_lock"
        self.machine_write(lock)
        self.assertNotWritten(lock)

    def test_the_loaders_own_spelling_of_the_extensions_folder(self):
        """The fifth check (Opus 2): the loader reads <workspace_root>/.insetu/extensions, which differs from the control
        folder's when a config moves workspace_root."""
        elsewhere = Path(get_tenant_control_dir("default")).parent / "moved_root"
        with mock.patch.object(protected_changes, "get_workspace_physics", return_value=({}, elsewhere.as_posix())):
            folders = protected_changes.configuration_folders("default")
        self.assertIn((elsewhere / ".insetu" / "extensions").as_posix(), folders)

    def test_a_persons_other_dot_files_in_the_control_folder_are_ordinary(self):
        """The fifth check (Opus 1): `.panic_lock` as a control store made every `.insetu/.<name>` a protected file."""
        mine = Path(get_tenant_control_dir("default")) / ".gitignore_r4"
        with execution_frame(origin="ui", workspace_id="default"):
            execute_vfs_save("default", mine.as_posix(), "*\n", {"is_absolute_artifact": True})
        sync_vfs_barrier("default")
        self.addCleanup(lambda: mine.unlink() if mine.exists() else None)
        self.assertEqual(mine.read_text(encoding="utf-8"), "*\n")

    def test_a_person_still_writes_a_user_template(self):
        with execution_frame(origin="ui"):
            execute_vfs_save("default", "ctx://prompts/.templates/user/mine.md", "mine\n")
        sync_vfs_barrier("default")
        mine = Path(get_tenant_control_dir("default")) / "data" / "prompts" / ".templates" / "user" / "mine.md"
        self.assertEqual(mine.read_text(encoding="utf-8"), "mine\n")


class TestAPersonWritesDirectly(_ConfigCase):
    def test_a_person_edits_a_prompt_at_once(self):
        with execution_frame(origin="ui"):
            answer = execute_vfs_save("default", "ctx://prompts/guide.md", "mine\n")
        sync_vfs_barrier("default")
        self.assertFalse(answer.get("protected"), answer)
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "mine\n")
        self.assertEqual(self.pending(), [])

    def test_a_person_renames_and_deletes_a_routine(self):
        with execution_frame(origin="ui"):
            execute_vfs_save("default", "ctx://routines/a.md", "a\n")
            sync_vfs_barrier("default")
            execute_vfs_move("default", "ctx://routines/a.md", "ctx://routines/b.md")
            sync_vfs_barrier("default")
            execute_vfs_delete("default", "ctx://routines/b.md")
        sync_vfs_barrier("default")
        self.assertEqual(list(Path(get_tenant_control_dir("default")).rglob("[ab].md")), [])
        self.assertEqual(self.pending(), [])

    def test_a_confirmed_proposal_lands(self):
        self._in_session("agent", lambda: execute_vfs_save("default", "ctx://prompts/guide.md", "changed\n"))
        [change] = protected_changes.list_pending()
        with execution_frame(origin="ui"):
            body, status = protected_changes.confirm(change["id"], change["result_hash"])
        sync_vfs_barrier("default")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "changed\n")


class TestAnAgentsPatch(_ConfigCase):
    def test_the_prompt_waits_and_the_rest_of_the_patch_lands(self):
        """The bridge sorts a batch by is_protected_vfs_target: a prompt in an agent's patch must go to the handler, or
        akasa would refuse the whole batch (a batch is not split for the handler)."""
        self.put("alpha/a.py", "a = 1\n")
        text = file_patch("vfs://alpha/a.py", "a = 1", "a = 2") + "\n" + file_patch("ctx://prompts/guide.md", "g", "agent's")
        session_writes.register_session_readonly("default", "s1", [])
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"):
            answer = self.sync(text, origin="agent")
        self.assertEqual(self.text("alpha/a.py"), "a = 2\n", answer)
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "g\n")
        self.assertEqual(self.pending(), [("ctx://prompts/guide.md", "save", "agent")])
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertIn(PROTECTED_CONFIRMATION_FLAG, by_file["ctx://prompts/guide.md"].get("flags") or [], by_file)
        self.assertEqual([row["filepath"] for row in self.ledger()], ["vfs://alpha/a.py"], "a proposal is not recorded as landed")

    def test_a_persons_patch_writes_the_prompt(self):
        answer = self.sync(file_patch_text := "<<<<<<< FILE: ctx://prompts/guide.md\n<<<<<<< SEARCH\ng\n=======\nmine\n>>>>>>> REPLACE")
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), "mine\n", (answer, file_patch_text))
        self.assertEqual(self.pending(), [])


class TestTheRestOfTheControlFolder(_ConfigCase):
    def test_an_agent_still_writes_its_cache_directly(self):
        target = Path(get_tenant_control_dir("default")) / "cache" / "note.txt"
        with execution_frame(origin="agent", workspace_id="default"):
            session_writes.authorize_session_write(path_identity(target.as_posix(), "default"))


if __name__ == "__main__":
    unittest.main()
