"""Round 3, the bridge cut's remaining c2 items (HANDOFF round 3, items 2 and 4; the owner's calls 12-19 15:11):
a pinned `SCOPE: *` RENAME renames in the pinned repositories, skips the rest and reports what it skipped; a refusal
of the second akasa call (the protected changes) records the plain writes that landed; a landing timeout is reported,
not raised; the workspace delete waits for its ticket; and tests with teeth for the c2 checks' surviving mutants."""
import json
import os
from unittest.mock import patch

import akasa.vfs as akasa_vfs
from akasa.hooks import hooks as akasa_hooks
import insetu.core.bridge.bridge_commit as bridge_commit
import insetu.core.protected_changes as protected_changes
import insetu.core.session_writes as session_writes
import insetu.core.system.engine_system as engine_system
import insetu.core.upkeep_stale as upkeep_stale
from insetu.core.cartographer.cartographer import cartographer_bp, map_repositories
from insetu.core.sdk import execution_frame, get_registered_capabilities, sync_vfs_barrier
from insetu.core.system.engine_system import system_bp
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit.bridge_harness import BridgeCase, directive, file_patch

INDEX = "vfs://alpha/CODE_INDEX.md"


class TestAPinnedRenameOverEverything(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("beta/b.py", "def g():\n    return 2\n")

    def test_it_renames_in_the_pinned_repository_and_reports_what_it_skipped(self):
        for dry in (True, False):
            with self.subTest(dry_run=dry):
                answer = self.sync(directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg"), dry_run=dry, pinned_repos=["alpha"])
                [patch_tel] = answer["patches"]
                self.assertTrue(answer["can_commit"], answer)
                self.assertEqual(patch_tel["status"], "resolved", patch_tel)
                self.assertEqual(patch_tel.get("skipped_unpinned"), ["vfs://beta/b.py"])
                self.assertIn("skipped_unpinned", patch_tel.get("flags") or [], "shown as a warning tag")
                self.assertFalse(patch_tel.get("error_message"), "a resolved RENAME carries no error line (drawn as danger)")
        self.assertEqual(self.text("alpha/n.py"), "def gg():\n    return 1\n")
        self.assertEqual(self.text("beta/b.py"), "def g():\n    return 2\n")

    def test_when_only_unpinned_files_hold_it_nothing_is_renamed_and_the_skip_is_reported(self):
        self.put("alpha/n.py", "X = 1\n")
        answer = self.sync(directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg"), dry_run=True, pinned_repos=["alpha"])
        [patch_tel] = answer["patches"]
        self.assertEqual(patch_tel["status"], "auto_skipped", patch_tel)
        self.assertEqual(patch_tel.get("skipped_unpinned"), ["vfs://beta/b.py"])
        self.assertIn("Skipped in repositories not pinned: vfs://beta/b.py", patch_tel["error_message"])

    def test_the_skipped_list_names_only_files_the_rename_would_change(self):
        """The c2r check (both): the list used a substring test, so it named files without the symbol, and it read
        and named banned files. It now uses the rename's own test, and never reads a banned file."""
        self.put("beta/c.py", "bag = 'g'\n")
        self.put("beta/.env.py", "TOKEN = 'g'\ng = 1\n")
        answer = self.sync(directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg"), dry_run=True, pinned_repos=["alpha"])
        [patch_tel] = answer["patches"]
        self.assertEqual(patch_tel.get("skipped_unpinned"), ["vfs://beta/b.py"], patch_tel)

    def test_a_banned_file_in_the_scope_still_refuses_it_whole(self):
        self.put("alpha/.env.py", "g = 1\n")
        answer = self.sync(directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg"), dry_run=True, pinned_repos=["alpha"])
        self.assertEqual(answer["patches"][0]["status"], "failed", answer)


class TestTheSkippedListThroughALink(BridgeCase):
    """The c2b check (both): a link in an unpinned repository to a credential file was read and named; the list now
    judges each file by what it names, as the pinned side does."""

    def test_a_link_to_a_credential_file_is_not_read(self):
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("beta/.env", "g = 1\n")
        os.symlink(self.root / "beta" / ".env", self.root / "beta" / "settings.py")
        answer = self.sync(directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg"), dry_run=True, pinned_repos=["alpha"])
        [patch_tel] = answer["patches"]
        self.assertFalse(patch_tel.get("skipped_unpinned"), patch_tel)

    def test_a_link_into_the_control_folder_is_not_read(self):
        """The c2c check (both): a link to the control folder lands outside every repository (refused as unresolvable,
        not banned), and was still read and named."""
        self.put("alpha/n.py", "def g():\n    return 1\n")
        self.put("beta/b.py", "g = 2\n")
        (self.root / ".insetu").mkdir(exist_ok=True)
        (self.root / ".insetu" / "master_key.txt").write_text("g = 1\n", encoding="utf-8")
        os.symlink(self.root / ".insetu" / "master_key.txt", self.root / "beta" / "k.py")
        answer = self.sync(directive("RENAME", SCOPE="*", TARGET="g", REPLACE_WITH="gg"), dry_run=True, pinned_repos=["alpha"])
        [patch_tel] = answer["patches"]
        self.assertEqual(patch_tel.get("skipped_unpinned"), ["vfs://beta/b.py"], patch_tel)


class TestTheSecondAkasaCall(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "a = 1\n")
        self.put("alpha/pyproject.toml", "[project]\nname = 'a'\n")

    def text_both(self):
        return file_patch("vfs://alpha/a.py", "a = 1", "a = 2") + "\n" + file_patch("vfs://alpha/pyproject.toml", "name = 'a'", "name = 'b'")

    def test_a_refusal_of_the_protected_call_records_the_plain_writes_that_landed(self):
        class _Refusing:
            def __init__(self, *_a, **_k):
                pass

            def __enter__(self):
                raise PermissionError("the session's set changed between the calls")

            def __exit__(self, *_a):
                return False

        with patch.object(bridge_commit, "VFSTransaction", _Refusing):
            answer = self.sync(self.text_both())
        self.assertEqual(answer["status"], "failed", answer)
        self.assertIn("vfs://alpha/pyproject.toml", answer["message"])
        self.assertIn("Refused", answer["message"])
        self.assertEqual(self.text("alpha/a.py"), "a = 2\n")
        self.assertEqual([r["filepath"] for r in self.ledger()], ["vfs://alpha/a.py"], "what landed is recorded, for undo")

    def test_a_refusal_fails_only_the_patches_whose_writes_did_not_land(self):
        """The c2r check (both): after a refused second call, a RENAME over two files whose writes all landed was
        marked failed (its resolved file is the scope); the new file's COMMENT never reached the Cartographer."""
        self.put("alpha/n.py", "from a import g\ng()\n")
        self.put("alpha/a.py", "def g():\n    return 1\n")
        text = "\n".join([directive("RENAME", SCOPE="vfs://alpha/", TARGET="g", REPLACE_WITH="gg"),
                          file_patch("vfs://alpha/new.py", "", "X = 1", comment="the new module"),
                          file_patch("vfs://alpha/pyproject.toml", "name = 'a'", "name = 'b'")])
        created = []
        real_emit = akasa_hooks.emit

        def _emit(name, *a, **kw):
            if name == "bridge_files_created":
                created.append(kw.get("descriptions"))
            return real_emit(name, *a, **kw)

        class _Refusing:
            def __init__(self, *_a, **_k):
                pass

            def __enter__(self):
                raise PermissionError("the session's set changed between the calls")

            def __exit__(self, *_a):
                return False

        with patch.object(bridge_commit, "VFSTransaction", _Refusing), patch.object(akasa_hooks, "emit", _emit):
            answer = self.sync(text)
        self.assertEqual(answer["status"], "failed", answer)
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertEqual(by_file["vfs://alpha/pyproject.toml"]["status"], "failed")
        self.assertIn("Refused", by_file["vfs://alpha/pyproject.toml"]["error_message"], "the patch names the refusal")
        others = [p for p in answer["patches"] if p.get("resolved_file") != "vfs://alpha/pyproject.toml"]
        self.assertTrue(others and all(p["status"] == "resolved" for p in others), answer["patches"])
        self.assertEqual(self.text("alpha/new.py"), "X = 1\n")
        self.assertTrue(any("vfs://alpha/new.py" in (d or {}) for d in created), created)

    def test_a_plain_failure_fails_a_rename_with_one_unlanded_file_and_names_akasas_error(self):
        """The c2b check (Fable, surviving mutants): a RENAME is failed when any of its files didn't land, the patch
        names akasa's error, and a patch that wasn't resolved keeps its status."""
        self.put("alpha/n.py", "from a import g\ng()\n")
        self.put("alpha/a.py", "def g():\n    return 1\n")
        self.put("alpha/m.py", "M = 1\n")
        self.put("alpha/k.py", "K = 2\n")
        real = akasa_vfs._execute_single_vfs_op
        renamed = []  # the RENAME's two files, in the order akasa runs them (the scope's file order isn't fixed)

        def boom(workspace_id, op_type, filepath, *rest, **kw):
            if str(filepath).endswith(("/a.py", "/n.py")):
                renamed.append(str(filepath))
                if len(renamed) == 2:  # the second one fails, so exactly one of the RENAME's files lands
                    raise OSError("disk full")
            return real(workspace_id, op_type, filepath, *rest, **kw)

        text = "\n".join([directive("RENAME", SCOPE="vfs://alpha/", TARGET="g", REPLACE_WITH="gg"),
                          file_patch("vfs://alpha/m.py", "M = 1", "M = 2"),
                          file_patch("vfs://alpha/k.py", "K = 1", "K = 2")])  # already applied: auto-skipped
        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom):
            answer = self.sync(text)
        rename = next(p for p in answer["patches"] if p.get("resolution_type") == "ast_rename")
        self.assertEqual(rename["status"], "failed", answer["patches"])
        self.assertIn("disk full", rename["error_message"])
        by_file = {p.get("resolved_file"): p["status"] for p in answer["patches"] if p is not rename}
        self.assertEqual(by_file["vfs://alpha/k.py"], "auto_skipped", answer["patches"])
        landed = {r["filepath"] for r in self.ledger()}
        self.assertEqual(len(renamed), 2, renamed)
        self.assertIn(renamed[0], landed, "one of the RENAME's files landed: the RENAME is still failed")
        self.assertNotIn(renamed[1], landed)
        self.assertEqual(by_file["vfs://alpha/m.py"], "resolved" if "vfs://alpha/m.py" in landed else "failed")

    def test_edits_that_cancel_out_stay_resolved(self):
        """The c2b check (both): edits that leave a file as it was wrote nothing, so a refusal elsewhere fails none of them."""
        self.put("alpha/m.py", "M = 1\n")
        text = "\n".join([file_patch("vfs://alpha/m.py", "M = 1", "M = 2"), file_patch("vfs://alpha/m.py", "M = 2", "M = 1"),
                          file_patch("vfs://alpha/pyproject.toml", "name = 'a'", "name = 'b'")])

        class _Refusing:
            def __init__(self, *_a, **_k):
                pass

            def __enter__(self):
                raise PermissionError("the session's set changed between the calls")

            def __exit__(self, *_a):
                return False

        with patch.object(bridge_commit, "VFSTransaction", _Refusing):
            answer = self.sync(text)
        mine = [p for p in answer["patches"] if p.get("resolved_file") == "vfs://alpha/m.py"]
        self.assertEqual([p["status"] for p in mine], ["resolved", "resolved"], answer["patches"])

    def test_a_landing_timeout_is_reported_not_raised(self):
        """The owner's call (12-21, option 1): writes akasa doesn't confirm in time are reported as sent but not
        confirmed (they may still land), never as failed or committed; nothing goes in the ledger."""
        def _late(*_a, **_k):
            raise TimeoutError("barrier timeout")

        with patch.object(bridge_commit, "sync_vfs_barrier", _late):
            answer = self.sync(file_patch("vfs://alpha/a.py", "a = 1", "a = 3"))
        self.assertNotIn("System processing fault", answer["message"])
        self.assertFalse(answer["can_commit"])
        self.assertNotEqual(answer["status"], "committed")
        self.assertIn("not confirmed", answer["message"].lower())
        self.assertIn("may still land", answer["message"])
        self.assertNotIn("did not land", answer["message"])
        self.assertEqual(answer.get("unconfirmed_files"), ["vfs://alpha/a.py"], answer)
        self.assertEqual(self.ledger(), [], "nothing is recorded: Undo can't know what landed")
        [patch_tel] = answer["patches"]
        self.assertEqual(patch_tel["status"], "resolved", "the patch resolved; only its landing is unknown")
        self.assertIn("not_confirmed", patch_tel.get("flags") or [], patch_tel)
        self.assertFalse(patch_tel.get("error_message"))

    def test_every_patch_and_both_names_of_a_move_are_reported_not_confirmed(self):
        """The g3 check (Fable): only the first patch flagged, a move's destination dropped, a skipped patch flagged, or
        the batch counted failed all went unnoticed."""
        self.put("alpha/m.py", "M = 1\n")
        self.put("alpha/k.py", "K = 2\n")
        text = "\n".join([directive("MOVE_FILE", FROM="vfs://alpha/m.py", TO="vfs://alpha/m2.py"),
                          file_patch("vfs://alpha/a.py", "a = 1", "a = 2"),
                          file_patch("vfs://alpha/a.py", "a = 2", "a = 3"),
                          file_patch("vfs://alpha/k.py", "K = 1", "K = 2")])  # already applied: auto-skipped

        def _late(*_a, **_k):
            raise TimeoutError("barrier timeout")

        with patch.object(bridge_commit, "sync_vfs_barrier", _late):
            answer = self.sync(text)
        self.assertEqual(answer.get("unconfirmed_files"), ["vfs://alpha/a.py", "vfs://alpha/m.py", "vfs://alpha/m2.py"])
        flagged = [("not_confirmed" in (p.get("flags") or []), p["status"]) for p in answer["patches"]]
        self.assertEqual(sorted(flagged), [(False, "auto_skipped"), (True, "resolved"), (True, "resolved"), (True, "resolved")],
                         answer["patches"])
        self.assertEqual(answer["summary"]["failed"], 0)
        self.assertEqual(answer.get("error"), answer["message"])

    def test_no_protected_change_is_proposed_when_the_plain_writes_are_not_confirmed(self):
        def _late(*_a, **_k):
            raise TimeoutError("barrier timeout")

        with patch.object(bridge_commit, "sync_vfs_barrier", _late):
            answer = self.sync(self.text_both())
        self.assertIn("not confirmed", answer["message"].lower())
        self.assertFalse(answer.get("pending_protected_changes"))
        self.assertEqual(protected_changes.count_pending(), 0)
        by_file = {p.get("resolved_file"): p for p in answer["patches"]}
        self.assertIn("not_confirmed", by_file["vfs://alpha/a.py"].get("flags") or [])
        self.assertNotIn("not_confirmed", by_file["vfs://alpha/pyproject.toml"].get("flags") or [],
                         "the protected change was never sent")

    def test_no_protected_change_is_proposed_after_a_plain_failure(self):
        real = akasa_vfs._execute_single_vfs_op

        def boom(workspace_id, op_type, filepath, *rest, **kw):
            if str(filepath).endswith("a.py"):
                raise OSError("disk full")
            return real(workspace_id, op_type, filepath, *rest, **kw)

        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom):
            answer = self.sync(self.text_both())
        self.assertEqual(answer["status"], "failed", answer)
        self.assertFalse(answer.get("pending_protected_changes"))
        self.assertEqual(protected_changes.count_pending(), 0, "no change is proposed when the plain writes failed")
        self.assertEqual(self.text("alpha/pyproject.toml"), "[project]\nname = 'a'\n")


class TestTheWorkspaceDelete(BridgeCase):
    def test_a_delete_that_fails_in_the_worker_keeps_the_workspace_and_says_so(self):
        ws_dir = self.control_dir / "workspaces" / "scratch"
        ws_dir.mkdir(parents=True)
        index = self.control_dir / "workspaces.json"
        listing = json.loads(index.read_text(encoding="utf-8"))
        listing["workspaces"]["scratch"] = {"config_path": "workspaces/scratch/config.json"}
        index.write_text(json.dumps(listing), encoding="utf-8")
        [route] = [cap for name, cap in get_registered_capabilities().items() if name.startswith("system.workspaces") and name.endswith("delete")]

        def boom(*_a, **_k):
            raise OSError("in use")

        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom), execution_frame(origin="ui", workspace_id="default"):
            answer = route["handler"](system_bp.get_context("default", payload={"id": "scratch"}))
        sync_vfs_barrier("default")
        self.assertIsInstance(answer, tuple, answer)
        self.assertIn("not deleted", answer[0]["error"])
        self.assertIn("scratch", json.loads(index.read_text(encoding="utf-8"))["workspaces"])


class TestTheWorkspaceDeleteAnswers(BridgeCase):
    """The c2r check (both): a delete slower than the wait answered "not deleted", then the folder went. The answer
    now says it is still being deleted (the index keeps the workspace until a later delete finds the folder gone);
    the shutdown hook fires once the delete is accepted, before the wait; a worker's failure is a 500."""

    def setUp(self):
        super().setUp()
        self.ws_dir = self.control_dir / "workspaces" / "scratch"
        self.ws_dir.mkdir(parents=True)
        self.index = self.control_dir / "workspaces.json"
        listing = json.loads(self.index.read_text(encoding="utf-8"))
        listing["workspaces"]["scratch"] = {"config_path": "workspaces/scratch/config.json"}
        self.index.write_text(json.dumps(listing), encoding="utf-8")
        [self.route] = [cap for name, cap in get_registered_capabilities().items() if name.startswith("system.workspaces") and name.endswith("delete")]
        self.events = []
        real_emit = engine_system.hooks.emit

        def _emit(name, *a, **kw):
            self.events.append(name)
            return real_emit(name, *a, **kw)

        patcher = patch.object(engine_system.hooks, "emit", _emit)
        patcher.start()
        self.addCleanup(patcher.stop)

    def delete(self):
        with execution_frame(origin="ui", workspace_id="default"):
            return self.route["handler"](system_bp.get_context("default", payload={"id": "scratch"}))

    def listed(self):
        sync_vfs_barrier("default")
        return "scratch" in json.loads(self.index.read_text(encoding="utf-8"))["workspaces"]

    def test_a_delete_that_lands_drops_the_workspace(self):
        answer = self.delete()
        self.assertEqual(answer.get("status") if isinstance(answer, dict) else answer, "success")
        self.assertFalse(self.ws_dir.exists())
        self.assertFalse(self.listed())
        self.assertEqual(self.events.count("workspace_shutdown"), 1)

    def test_a_worker_failure_is_a_500_and_the_hook_fired_before_the_wait(self):
        order = []

        def boom(*_a, **_k):
            order.append("worker")
            raise OSError("in use")

        self.events = order
        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom):
            answer = self.delete()
        sync_vfs_barrier("default")
        self.assertEqual(answer[1], 500, answer)
        self.assertTrue(self.listed())
        self.assertIn("workspace_shutdown", order)

    def test_a_slow_delete_says_it_is_still_running_not_that_it_failed(self):
        def _late(*_a, **_k):
            raise TimeoutError("VFS Barrier Timeout")

        with patch.object(engine_system, "sync_vfs_barrier", _late):
            answer = self.delete()
        sync_vfs_barrier("default")
        self.assertIsInstance(answer, tuple, answer)
        self.assertNotIn("not deleted", answer[0]["error"])
        self.assertIn("still being deleted", answer[0]["error"])
        self.assertEqual(answer[1], 504)
        self.assertTrue(self.listed(), "listed until a later delete finds the folder gone")
        again = self.delete()
        self.assertEqual(again.get("status") if isinstance(again, dict) else again, "success")
        self.assertFalse(self.listed())
        self.assertEqual(self.events.count("workspace_shutdown"), 2, "the later delete (folder gone) shuts it down too")

    def test_the_wait_is_the_bridges_landing_time(self):
        seen = {}

        def _record(*_a, **kw):
            seen.update(kw)

        with patch.object(engine_system, "sync_vfs_barrier", _record):
            self.delete()
        self.assertEqual(seen.get("timeout"), engine_system.DELETE_LANDING_TIMEOUT_SECONDS)
        self.assertGreaterEqual(engine_system.DELETE_LANDING_TIMEOUT_SECONDS, 30.0)


class TestTheC2Survivors(BridgeCase):
    def test_a_relocate_destination_reusing_a_moved_away_name_makes_a_new_file(self):
        self.put("alpha/n.py", "N = 1\n")
        self.put("alpha/o.py", "def g():\n    return 1\n")
        answer = self.sync("\n".join([directive("MOVE_FILE", FROM="vfs://alpha/n.py", TO="vfs://alpha/n1.py"),
                                      directive("RELOCATE", FROM="vfs://alpha/o.py", TO="vfs://alpha/n.py", SYMBOL="g")]))
        self.assertTrue(answer["can_commit"], answer)
        self.assertIn("def g", self.text("alpha/n.py"))
        self.assertEqual(self.text("alpha/n1.py"), "N = 1\n")

    def held_index(self):
        self.put("alpha/a.py", "def f():\n    return 1\n")
        force_topology_scan(workspace_id="default")
        with execution_frame(origin="system", workspace_id="default"):
            map_repositories("default")
        sync_vfs_barrier("default")
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        session_writes.register_session_readonly("default", "s1", [INDEX])
        self.put("alpha/b.py", "def g():\n    return 2\n")
        force_topology_scan(workspace_id="default")

    def test_a_persons_claim_of_the_index_is_their_own_write_not_upkeep(self):
        self.held_index()
        [route] = [cap for name, cap in get_registered_capabilities().items() if name == "cartographer.claim_index"]
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"):
            route["handler"](cartographer_bp.get_context("default", payload={"repo": "alpha"}))
        sync_vfs_barrier("default")
        self.assertIn("b.py", self.text("alpha/CODE_INDEX.md"))
        self.assertEqual(upkeep_stale.stale_entries("default"), {})

    def test_a_map_that_finds_the_index_current_clears_its_stale_entry(self):
        self.put("alpha/a.py", "def f():\n    return 1\n")
        force_topology_scan(workspace_id="default")
        with execution_frame(origin="system", workspace_id="default"):
            map_repositories("default")
        sync_vfs_barrier("default")
        upkeep_stale._record("default", [INDEX], "s1", "ensure_cartography_fresh")
        with execution_frame(origin="system", workspace_id="default"):
            map_repositories("default")  # nothing changed: the signature cache says current
        sync_vfs_barrier("default")
        self.assertEqual(upkeep_stale.stale_entries("default"), {})
