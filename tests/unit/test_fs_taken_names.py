"""A move or an archive only adds: a name that is already taken is refused, and both files stay as they were."""
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from akasa import vfs, vfs_guard, vfs_identity

from insetu.core import protected_changes
from insetu.core.fs import taken_names
from insetu.core.sdk import ExtensionContext, VFSTransaction, execution_frame
from insetu.core.utils_core import InSetuURI
from tests.unit.test_fs_refused_writes import PROTECTED, RefusedWriteCase

ONE, TWO = "vfs://alpha/one/same.md", "vfs://alpha/two/same.md"
TAKEN = "vfs://alpha/three/same.md"
ARCHIVED = "vfs://alpha/one/archived/same.md"
MOUNTED = "ws://default/shared/same.md"
PICTURE = b"\x89PNG\xff\x00"  # not text, so the VFS can't show it before it is on disk


def move(src, dest):
    return {"action": "move", "filepath": src, "dest_path": dest}


class TestATakenNameIsRefused(RefusedWriteCase):
    def _write(self, **files):
        """Files by folder, each with its text, all named same.md."""
        for folder, content in files.items():
            path = self.repo_dir / folder.replace("__", "/") / "same.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.tree = self._tree()

    def _found(self):
        return {p.relative_to(self.repo_dir).as_posix(): p.read_bytes().decode("latin-1") for p in self.repo_dir.rglob("same.md")}

    def _send(self, route, payload, origin="ui"):
        return self._post(route, payload, sid=None, origin=origin)

    def test_nothing_is_replaced_by_any_route(self):
        self._write(one="new", three="old", one__archived="old archive")
        before = self._found()
        for name, route, payload, taken in (
            ("a move", "move", {"filepath": ONE, "dest_path": TAKEN}, TAKEN),
            ("an archive", "archive", {"filepath": ONE}, ARCHIVED),
            ("a bulk move", "bulk", {"operations": [move(ONE, TAKEN)]}, TAKEN),
            ("a bulk archive", "bulk", {"operations": [{"action": "archive", "filepath": ONE}]}, ARCHIVED),
        ):
            with self.subTest(name):
                self._assert_refused(self._send(route, payload), f"'{ONE}' was not moved: '{taken}' already exists")
                self.assertEqual(self._found(), before)

    def test_a_folders_name_is_taken_too(self):
        """The VFS would put the file or folder inside it, under a name nobody asked for."""
        self._write(one="new", three__one="old")
        for name, src in (("a file", ONE), ("a folder", "vfs://alpha/one")):
            with self.subTest(name):
                self._assert_refused(self._send("move", {"filepath": src, "dest_path": "vfs://alpha/three/one"}), "already exists")
                self.assertEqual(self._found(), {"one/same.md": "new", "three/one/same.md": "old"})

    def test_a_folder_that_holds_protected_files_is_taken_for_a_machine_too(self):
        """akasa calls such a folder protected when a machine asks, and yet lets it move a file inside."""
        self._write(one="first", two="second", three__kept="held")
        self.addCleanup(vfs_guard.forget_protected_folders)
        with patch.object(protected_changes, "_package_modules", lambda: (self.repo_dir / "three" / "kept",)):
            self._protect()
            vfs_guard.forget_protected_folders()
            resp = self._post("bulk", {"operations": [move(ONE, "vfs://alpha/three"), move(TWO, TAKEN)]})
        self.assertIn(f"'{ONE}' was not moved: 'vfs://alpha/three' already exists", resp.get_json()["message"])
        self.assertEqual(self._found(), {"one/same.md": "first", "three/same.md": "second", "three/kept/same.md": "held"})

    def test_two_files_with_one_name_the_first_moves_and_the_second_is_named(self):
        self._write(one="first", two="second")
        resp = self._send("bulk", {"operations": [move(ONE, TAKEN), move(TWO, TAKEN)]})
        body = resp.get_json()
        self.assertEqual(resp.status_code, 202, body)
        self.assertIn(f"Not done: '{TWO}' was not moved: '{TAKEN}' already exists", body["message"])
        self.assertEqual([m["filepath"] for m in body["mutations"]], [ONE, TAKEN])
        self.assertEqual(self._found(), {"three/same.md": "first", "two/same.md": "second"})

    def test_a_name_that_another_item_of_the_batch_leaves_is_still_taken(self):
        """That item may be refused later, and its file would be lost."""
        self._write(one="new", one__archived="old")
        resp = self._send("bulk", {"operations": [{"action": "archive", "filepath": uri} for uri in (ARCHIVED, ONE)]})
        self.assertIn(f"'{ONE}' was not moved", resp.get_json()["message"])
        self.assertEqual(self._found(), {"one/same.md": "new", "one/archived/archived/same.md": "old"})

    def test_a_batch_that_moves_and_deletes_is_refused_whole(self):
        """A move that isn't done leaves its file where it was, and the delete could be of that file."""
        self._write(one="mine", two="doomed")
        delete = {"action": "delete", "filepath": TWO}
        for name, operations in (
            ("a move first", [move(ONE, TAKEN), delete]),
            ("an archive last", [delete, {"action": "archive", "filepath": ONE}]),
            ("in other letters", [move(ONE, TAKEN), {**delete, "action": " Delete "}]),
            ("a move onto itself", [move(ONE, ONE), delete]),
            ("an action it doesn't know", [{**move(ONE, TAKEN), "action": "rename"}, delete]),
        ):
            with self.subTest(name):
                self._assert_refused(self._send("bulk", {"operations": operations}), "Send the deletes on their own", status=400)

    def test_a_move_through_a_file_that_the_batch_puts_there_is_refused(self):
        self._write(one="first", two="second")
        resp = self._send("bulk", {"operations": [move(TWO, "vfs://alpha/four"), move(ONE, "vfs://alpha/four/same.md")]})
        self.assertEqual([r["filepath"] for r in resp.get_json()["refused"]], [ONE])
        self.assertEqual(((self.repo_dir / "four").read_text(), self._found()), ("second", {"one/same.md": "first"}))

    def test_a_batch_of_deletes_waits_for_nothing(self):
        self._write(one="mine")
        with taken_names.MOVES, patch.object(ExtensionContext, "sync_vfs_barrier", side_effect=TimeoutError):
            resp = self._send("bulk", {"operations": [{"action": "delete", "filepath": ONE}]})
        self.assertEqual(resp.status_code, 202, resp.get_json())

    def test_a_folder_moved_by_the_batch_brings_the_names_in_it(self):
        self._write(one="first", two="second")
        (self.repo_dir / "two" / "other.md").write_text("third")
        resp = self._send("bulk", {"operations": [
            move("vfs://alpha/one", "vfs://alpha/three"), move(TWO, TAKEN), move("vfs://alpha/two/other.md", "vfs://alpha/three/other.md")]})
        self.assertEqual([r["filepath"] for r in resp.get_json()["refused"]], [TWO])
        self.assertEqual(self._found(), {"three/same.md": "first", "two/same.md": "second"})
        self.assertEqual((self.repo_dir / "three" / "other.md").read_text(), "third")

    def test_a_folder_moved_into_itself_is_named_and_the_rest_goes_on(self):
        """The VFS accepts it, and then skips it with everything that follows it in the batch."""
        self._write(one="first", two="second", archived="old")
        self._assert_refused(self._send("archive", {"filepath": "vfs://alpha/archived"}), "'vfs://alpha/archived/archived' is inside it")
        resp = self._send("bulk", {"operations": [move("vfs://alpha/one", "vfs://alpha/one/deep"), move("vfs://alpha/two", "vfs://alpha/two2/deep")]})
        self.assertIn("'vfs://alpha/one' was not moved: 'vfs://alpha/one/deep' is inside it", resp.get_json()["message"])
        self.assertEqual(self._found(), {"one/same.md": "first", "two2/deep/same.md": "second", "archived/same.md": "old"})

    def test_a_folder_moved_twice_by_the_batch_still_brings_the_names_in_it(self):
        self._write(one="first", two="second")
        resp = self._send("bulk", {"operations": [
            move("vfs://alpha/one", "vfs://alpha/three"), move("vfs://alpha/three", "vfs://alpha/four"), move(TWO, "vfs://alpha/four/same.md")]})
        self.assertEqual([r["filepath"] for r in resp.get_json()["refused"]], [TWO])
        self.assertEqual(self._found(), {"four/same.md": "first", "two/same.md": "second"})

    def test_a_folder_that_the_batch_makes_is_not_a_free_name(self):
        self._write(one="first", two="second")
        resp = self._send("bulk", {"operations": [move(ONE, "vfs://alpha/three/deep/same.md"), move(TWO, "vfs://alpha/three")]})
        self.assertIn(f"'{TWO}' was not moved: 'vfs://alpha/three' already exists", resp.get_json()["message"])

    def test_a_change_of_case_is_allowed_where_the_volume_ignores_case(self):
        self._write(one="mine")
        vfs_identity.set_case_probe(lambda _path: True)
        self.addCleanup(vfs_identity.set_case_probe, None)
        resp = self._send("move", {"filepath": ONE, "dest_path": "vfs://alpha/one/Same.md"})
        self.assertEqual(resp.status_code, 202, resp.get_json())
        self.assertEqual([p.name for p in (self.repo_dir / "one").iterdir()], ["Same.md"])

    def test_two_files_that_differ_in_case_stay_two(self):
        """Where akasa can't tell whether the volume ignores case, it takes both names for one."""
        self._write(one="mine")
        (self.repo_dir / "one" / "Same.md").write_text("another")
        self.tree = self._tree()
        vfs_identity.set_case_probe(lambda _path: None)
        self.addCleanup(vfs_identity.set_case_probe, None)
        self._assert_refused(self._send("move", {"filepath": ONE, "dest_path": "vfs://alpha/one/Same.md"}), "already exists")

    def test_a_name_a_queued_move_is_about_to_take_is_refused(self):
        self._write(one=PICTURE, two="second")
        with self._queued(lambda vfs: vfs.move(ONE, TAKEN)):
            resp = self._send("move", {"filepath": TWO, "dest_path": TAKEN})
        self.assertEqual(resp.status_code, 403, resp.get_json())
        self.assertEqual(self._found(), {"three/same.md": PICTURE.decode("latin-1"), "two/same.md": "second"})

    def test_a_name_a_save_takes_while_the_move_waits_is_refused(self):
        self._write(two="second")
        wait, commit = ExtensionContext.sync_vfs_barrier, vfs._commit_save

        def wait_then_save(ctx):
            wait(ctx)
            VFSTransaction("default").save(TAKEN, "saved")
        with patch.object(vfs, "_commit_save", lambda *args, **more: (time.sleep(0.3), commit(*args, **more))[1]), \
                patch.object(ExtensionContext, "sync_vfs_barrier", wait_then_save):
            resp = self._send("move", {"filepath": TWO, "dest_path": TAKEN})
        self.assertEqual(resp.status_code, 403, resp.get_json())
        self.assertEqual(self._found(), {"three/same.md": "saved", "two/same.md": "second"})

    def test_a_name_a_queued_delete_is_about_to_free_can_be_used(self):
        self._write(one="kept", two="second", three="old")
        with self._queued(lambda vfs: (vfs.move(ONE, ARCHIVED), vfs.delete(TAKEN))):
            resp = self._send("move", {"filepath": TWO, "dest_path": TAKEN})
        self.assertEqual(resp.status_code, 202, resp.get_json())
        self.assertEqual(self._found()["three/same.md"], "second")

    def test_a_move_that_waits_too_long_for_earlier_writes_can_be_tried_again(self):
        self._write(one="new")
        with patch.object(ExtensionContext, "sync_vfs_barrier", side_effect=TimeoutError):
            self._assert_refused(self._send("move", {"filepath": ONE, "dest_path": TAKEN}), "Try again in a moment", status=429)
            nothing = self._send("bulk", {"operations": [move(ONE, ONE)]})
        self.assertEqual(nothing.status_code, 400, "with nothing to move it doesn't wait")

    def test_two_requests_at_once_cannot_both_take_a_name(self):
        identity = taken_names.file_identity

        def slow_look(*args):
            found = identity(*args)
            time.sleep(0.05)
            return found
        for route, request_for in (("move", lambda src: {"filepath": src, "dest_path": TAKEN}),
                                   ("bulk", lambda src: {"operations": [move(src, TAKEN)]})):
            with self.subTest(route), patch.object(taken_names, "file_identity", slow_look):
                self._path(TAKEN).unlink(missing_ok=True)
                self._write(one="first", two="second")
                codes = []
                threads = [threading.Thread(target=lambda src=src: codes.append(self._send(route, request_for(src)).status_code)) for src in (ONE, TWO)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                self.assertEqual(sorted(codes), [202, 403])
                self.assertEqual(sorted(self._found().values()), ["first", "second"])

    def test_a_write_the_vfs_refuses_keeps_its_reason(self):
        """And says nothing of what exists there."""
        self._write(one="new", three="old")
        self._protect()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        Path(outside.name, "same.md").write_text("on the host")
        self._path("vfs://alpha/out").symlink_to(outside.name)
        mounted = Path(InSetuURI(MOUNTED).resolve("default"))
        mounted.parent.mkdir(parents=True, exist_ok=True)
        mounted.write_text("another workspace's")
        self.tree = self._tree()
        for name, dest, origin, reason in (
            ("a public visitor", TAKEN, "public", "Public routes are strictly read-only"),
            ("a machine with no session", TAKEN, "agent", "only inside an agent session"),
            ("another workspace's mount", MOUNTED, "ui", "strictly read-only"),
            ("a link out of the repository", "vfs://alpha/out/same.md", "ui", "leads out of its volume"),
            ("a protected file", PROTECTED, "ui", "Protected files cannot be moved"),
            ("a repository that isn't mounted", "vfs://nowhere/same.md", "ui", "does not resolve"),
        ):
            for route, payload in (("move", {"filepath": ONE, "dest_path": dest}), ("bulk", {"operations": [move(ONE, dest)]})):
                with self.subTest(name, route=route):
                    body = self._send(route, payload, origin=origin).get_json()
                    self.assertIn(reason, body.get("error") or body["message"])
                    self._assert_nothing_changed()
        body = self._send("move", {"filepath": PROTECTED, "dest_path": TAKEN}).get_json()
        self.assertIn("Protected files cannot be moved", body["error"], "a protected file that would be moved")

    @contextmanager
    def _queued(self, writes):
        """`writes` are queued, and not yet on disk: each move takes a moment."""
        carry_out = vfs_guard.move_as_checked
        with patch.object(vfs_guard, "move_as_checked", lambda *args: (time.sleep(0.3), carry_out(*args))[1]):
            with execution_frame(workspace_id="default", origin="ui"):
                writes(VFSTransaction("default"))
            yield
