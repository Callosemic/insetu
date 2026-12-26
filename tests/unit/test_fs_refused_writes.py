"""What the file routes answer when a write is refused (403 with the reason, nothing changed) and when it fails (500)."""
import errno
import io
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

from insetu.core import protected_changes, session_writes
from insetu.core.fs import engine_fs
from insetu.core.sdk import (ExtensionContext, MissingOriginError, VFSWriteRefused, apply_declarative_schema, execution_frame,
                             set_protected_write_handler, sync_vfs_barrier)
from insetu.core.topology.engine_topology import force_topology_scan
from insetu.extensions.skills import engine_skills
from insetu.extensions.tracker import engine_tracker
from tests.unit import test_agent_orchestrator_and_mcp as _harness

RO = "vfs://alpha/core/ro.py"
FREE = "vfs://alpha/core/free.py"
GIT_CONFIG = "vfs://alpha/.git/config"
NEW = "vfs://alpha/core/new.py"
PROTECTED = "vfs://alpha/pyproject.toml"
SID = "ses_fs_refused"
FILES = {RO: "VALUE = 'original'\n", FREE: "FREE = 1\n", GIT_CONFIG: "[core]\n\trepositoryformatversion = 0\n"}

# (name, file, session, origin, words of the reason)
REFUSALS = (
    ("read-only in the session", RO, SID, "routine", "is read-only in session"),
    ("a machine with no session", FREE, None, "agent", "only inside an agent session"),
    ("git's own files", GIT_CONFIG, SID, "routine", "'write config' needs a person"),
)

# (name, file, status, words of the reason): refusals the VFS returns instead of raising, whoever asks
RETURNED = (
    ("another workspace's mount", "ws://default/alpha/core/x.py", 403, "strictly read-only"),
    ("a repository that isn't mounted", "vfs://nowhere/x.py", 400, "does not resolve"),
    ("outside its repository", "vfs://alpha/../../x.py", 400, "does not resolve"),
    ("a file used as a folder", RO + "/x.py", 400, "does not resolve"),
    ("a link out of its repository", "vfs://alpha/out/x.py", 403, "leads out of its volume"),
)

# Every route that writes, with the request that writes `uri`.
REQUESTS = {
    "save": lambda uri: {"filepath": uri, "content": "changed\n"},
    "delete": lambda uri: {"filepath": uri},
    "archive": lambda uri: {"filepath": uri},
    "move": lambda uri: {"filepath": uri, "dest_path": NEW},
    "bulk": lambda uri: {"operations": [{"action": "delete", "filepath": uri}]},
}


def upload_of(*uris):
    """The form that uploads a file over each of `uris`, in the first one's folder (fs.upload takes no JSON)."""
    folder = uris[0].rpartition("/")[0]
    return {"file": [(io.BytesIO(b"changed\n"), uri.rpartition("/")[2]) for uri in uris], "dest_dir": folder}


class RefusedWriteCase(unittest.TestCase):
    """A repository with a file read-only in a session, and the file routes over HTTP."""

    def setUp(self):
        _harness.TestAgentOrchestratorAndMcp.setUp(self)
        self.addCleanup(_harness.TestAgentOrchestratorAndMcp.tearDown, self)
        self._path(RO).parent.mkdir()
        force_topology_scan(workspace_id="default")
        self._path(GIT_CONFIG).parent.mkdir(exist_ok=True)
        for uri, text in FILES.items():  # after the scan: its `git init` adds lines to .git/config
            self._path(uri).write_text(text, encoding="utf-8")
        self.tree = self._tree()
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        session_writes.register_session_readonly("default", SID, [RO])
        app = Flask(__name__)
        app.register_blueprint(engine_fs.fs_bp.bp)
        self.client = app.test_client()
        self.addCleanup(set_protected_write_handler, None)
        reported = patch.object(engine_fs.hooks, "emit_background", wraps=engine_fs.hooks.emit_background)
        self.reported = reported.start()
        self.addCleanup(reported.stop)

    def _path(self, uri):
        return self.repo_dir / uri.removeprefix("vfs://alpha/")

    def _tree(self):
        """Every file in the repository, Git's own aside from its config."""
        found = (p for p in self.repo_dir.rglob("*") if p.is_file())
        return {p.relative_to(self.repo_dir).as_posix() for p in found if ".git" not in p.parts or p.name == "config"}

    def _post(self, route, payload, *, sid=SID, origin="routine", form=False, ext="fs"):
        baggage = {session_writes.WRITE_SESSION_KEY: sid} if sid else None
        with execution_frame(workspace_id="default", origin=origin, baggage=baggage):
            resp = self.client.post(f"/api/default/{ext}/{route}", **({"data": payload} if form else {"json": payload}))
        sync_vfs_barrier("default")
        return resp

    def _system_errors(self):
        return [c for c in self.reported.call_args_list if c.args[:1] == ("system_error",)]

    def _assert_refused(self, resp, reason, status=403):
        body = resp.get_json(silent=True) or {}
        self.assertEqual((resp.status_code, body.get("status")), (status, "error"), body)
        words = "403 Forbidden: " if status == 403 else f"{status} Refused: "
        self.assertTrue(body["error"].startswith(words), "worded as fs.fetch words a refused read: " + body["error"])
        self.assertNotIn("mutations", body, "nothing was written")
        self.assertIn(reason, body["error"])
        self._assert_nothing_changed()

    def _assert_nothing_changed(self):
        self.assertEqual(self._system_errors(), [], "a refusal isn't reported as a fault")
        self.assertEqual({uri: self._path(uri).read_text(encoding="utf-8") for uri in FILES}, FILES)
        self.assertEqual(self._tree(), self.tree, "nothing was added or removed")

    def _protect(self):
        """The host's protected-file handling, as at boot, and a protected file to try it on."""
        protected_changes.install()
        self._path(PROTECTED).write_text("[project]\n", encoding="utf-8")
        self.tree = self._tree()


class TestFsRefusedWrites(RefusedWriteCase):
    def test_a_refused_write_answers_403_with_the_reason_and_changes_nothing(self):
        for route, request_for in REQUESTS.items():
            for name, uri, sid, origin, reason in REFUSALS:
                if route == "save" and uri == GIT_CONFIG:
                    reason = "'read config' needs a person"  # a save reads the file first, and that is refused already
                with self.subTest(route=route, refusal=name):
                    self._assert_refused(self._post(route, request_for(uri), sid=sid, origin=origin), reason)

    def test_a_refused_upload_answers_403_with_the_reason_and_changes_nothing(self):
        for name, uri, sid, origin, reason in REFUSALS:
            with self.subTest(refusal=name):
                self._assert_refused(self._post("upload", upload_of(uri), sid=sid, origin=origin, form=True), reason)

    def test_a_refused_capability_call_raises_the_refusal(self):
        """The way a routine reaches these routes: ctx.call runs the handler with no route wrapper around it."""
        for route, request_for in REQUESTS.items():
            with self.subTest(route=route), execution_frame(workspace_id="default", origin="routine",
                                                            baggage={session_writes.WRITE_SESSION_KEY: SID}):
                with self.assertRaisesRegex(session_writes.SessionWriteRefused, "is read-only in session"):
                    ExtensionContext("fs", "default").call(f"fs.{route}", **request_for(RO))
                sync_vfs_barrier("default")
                self._assert_nothing_changed()

    def test_a_move_onto_a_refused_file_is_refused(self):
        self._assert_refused(self._post("move", {"filepath": FREE, "dest_path": RO}), "is read-only in session")

    def test_a_batch_with_one_refused_file_changes_none_of_them(self):
        batch = {"operations": [{"action": "delete", "filepath": FREE}, {"action": "delete", "filepath": RO}]}
        self._assert_refused(self._post("bulk", batch), "is read-only in session")

    def _link_out(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        self._path("vfs://alpha/out").symlink_to(outside.name)

    def test_a_refusal_the_vfs_returns_is_answered_like_one_it_raises(self):
        self._link_out()
        for name, uri, status, reason in RETURNED:
            for route in (*REQUESTS, "upload"):
                with self.subTest(route=route, refusal=name):
                    form = route == "upload"
                    request = upload_of(uri) if form else REQUESTS[route](uri)
                    self._assert_refused(self._post(route, request, sid=None, origin="ui", form=form), reason, status)
        strays = [p for p in self.root_path.rglob("x.py")]
        self.assertEqual(strays, [], "an upload to ws:// wrote into that workspace's data folder")

    def test_a_returned_refusal_reaches_a_capability_call_with_its_reason(self):
        self._link_out()
        for name, uri, status, reason in RETURNED:
            for route, request_for in REQUESTS.items():
                with self.subTest(route=route, refusal=name), execution_frame(workspace_id="default", origin="ui"):
                    with self.assertRaisesRegex(VFSWriteRefused, reason) as caught:
                        ExtensionContext("fs", "default").call(f"fs.{route}", **request_for(uri))
                    self.assertEqual(caught.exception.status_code, status)

    def test_a_batch_reports_only_the_changes_it_queued(self):
        gone, template = "vfs://nowhere/x.py", "vfs://alpha/core/.templates/x.py"
        batch = {"operations": [{"action": "delete", "filepath": uri} for uri in (gone, FREE, template)]}
        resp = self._post("bulk", batch, sid=None, origin="ui")
        body = resp.get_json()
        self.assertEqual(resp.status_code, 202, body)
        self.assertEqual(body["mutations"], [{"filepath": FREE, "operation": "delete"}])
        self.assertEqual({r["filepath"] for r in body["refused"]}, {gone, template})
        self.assertIn("(1 item(s)) queued. Not done: ", body["message"])
        self.assertIn(f"'{gone}' does not resolve", body["message"])
        self.assertFalse(self._path(FREE).exists())

    def test_a_batch_of_templates_only_is_refused_with_the_reason(self):
        template = "vfs://alpha/core/.templates/x.py"
        for operation in ({"action": "delete", "filepath": template}, {"action": "move", "filepath": FREE, "dest_path": template}):
            with self.subTest(action=operation["action"]):
                self._assert_refused(self._post("bulk", {"operations": [operation]}, sid=None, origin="ui"), f"'{template}': built-in")

    def test_a_change_held_for_a_person_is_not_reported_as_made(self):
        self._protect()
        for route in ("delete", "bulk"):
            with self.subTest(route=route):
                resp = self._post(route, REQUESTS[route](PROTECTED))
                body = resp.get_json()
                self.assertEqual(resp.status_code, 202, body)
                self.assertEqual(body.get("mutations", []), [])
                self.assertIn("waits for a person to confirm it", body["message"])
                self._assert_nothing_changed()

    def test_a_batch_with_a_change_held_and_one_refused_names_both(self):
        self._protect()
        batch = {"operations": [{"action": "delete", "filepath": uri} for uri in (PROTECTED, "vfs://nowhere/x.py")]}
        resp = self._post("bulk", batch, sid=None, origin="ui")
        self.assertEqual(resp.status_code, 202, "a change waits for a person")
        self.assertRegex(resp.get_json()["message"], "Not done: .*does not resolve.*waits for a person to confirm it")

    def test_a_protected_file_keeps_the_code_it_is_refused_with(self):
        self._protect()
        resp = self._post("delete", {"filepath": "vfs://alpha/tests/conftest.py"}, sid=None, origin="ui")
        self.assertEqual((resp.status_code, resp.get_json()["error"]), (404, "'vfs://alpha/tests/conftest.py' does not exist."))

    def test_a_protected_file_keeps_the_reason_it_is_refused_for(self):
        self._protect()
        for route in ("move", "archive", "bulk"):
            with self.subTest(route=route):
                request = {"operations": [{"action": "archive", "filepath": PROTECTED}]} if route == "bulk" else REQUESTS[route](PROTECTED)
                resp = self._post(route, request)
                body = resp.get_json()
                self.assertEqual(resp.status_code, 403, body)
                self.assertIn("Protected files cannot be moved", body["error"])
                self.assertNotIn("queued", body.get("message", ""))
                self._assert_nothing_changed()

    def test_an_upload_onto_a_protected_file_is_refused_for_everyone(self):
        self._protect()
        for sid, origin in ((SID, "routine"), (None, "ui")):
            with self.subTest(origin=origin):
                resp = self._post("upload", upload_of("vfs://alpha/first.py", PROTECTED), sid=sid, origin=origin, form=True)
                self._assert_refused(resp, "Change it in the editor")
                self.assertEqual(self._path(PROTECTED).read_text(encoding="utf-8"), "[project]\n")

    def test_an_upload_with_one_refused_file_stores_none_of_them(self):
        resp = self._post("upload", upload_of("vfs://alpha/core/first.py", RO), form=True)
        self._assert_refused(resp, "is read-only in session")

    def test_a_public_upload_is_refused(self):
        resp = self._post("upload", upload_of("ctx://skills/x.md"), sid=None, origin="public", form=True)
        self._assert_refused(resp, "Public routes are strictly read-only")

    def test_an_upload_into_the_built_in_templates_is_refused(self):
        resp = self._post("upload", upload_of("vfs://alpha/core/.templates/x.py"), sid=None, origin="ui", form=True)
        self._assert_refused(resp, "templates are read-only")

    def test_a_write_onto_a_folder_is_refused(self):
        for uri in ("vfs://alpha/core", "vfs://alpha/", "vfs://alpha"):
            with self.subTest(route="save", uri=uri):
                self._assert_refused(self._post("save", REQUESTS["save"](uri), sid=None, origin="ui"), "is a folder", 400)
        resp = self._post("upload", upload_of("vfs://alpha/core"), sid=None, origin="ui", form=True)
        self._assert_refused(resp, "is a folder", 400)

    def test_a_save_replaces_a_folder_whose_delete_is_queued(self):
        self._path("vfs://alpha/core/inner").mkdir()
        with patch("akasa.vfs._enqueue_vfs_write"):  # staged, and never carried out: the folders are still on disk at the save
            for route, uri in (("delete", "vfs://alpha/core"), ("save", "vfs://alpha/core/inner"), ("save", "vfs://alpha/core")):
                with self.subTest(route=route, uri=uri):
                    resp = self._post(route, REQUESTS[route](uri), sid=None, origin="ui")
                    self.assertLess(resp.status_code, 300, resp.get_json())

    def test_a_stale_save_a_machine_may_not_make_leaves_no_copy(self):
        """The refusal comes before the conflict copy that an old base_hash asks for."""
        for name, uri, sid, origin, reason in REFUSALS[:2]:
            with self.subTest(refusal=name):
                resp = self._post("save", {**REQUESTS["save"](uri), "base_hash": "0" * 64}, sid=sid, origin=origin)
                self._assert_refused(resp, reason)

    def test_a_stale_save_says_where_the_changes_went(self):
        self._protect()
        resp = self._post("save", {**REQUESTS["save"](FREE), "base_hash": "0" * 64}, sid=None, origin="ui")
        self.assertEqual(resp.status_code, 409)
        copy = resp.get_json()["error"].rpartition("Changes saved to ")[2]
        self.assertEqual(self._path(f"vfs://alpha/core/{copy}").read_text(encoding="utf-8"), "changed\n")
        self.tree = self._tree()
        resp = self._post("save", {**REQUESTS["save"](PROTECTED), "base_hash": "0" * 64})
        self.assertEqual(resp.status_code, 409)
        self.assertRegex(resp.get_json()["error"], "^OCC Conflict: .* Changes not saved: .* waits for a person to confirm it")
        self._assert_nothing_changed()

    def test_a_person_may_still_write_the_same_files(self):
        for route, request_for in REQUESTS.items():
            with self.subTest(route=route):
                self._path(RO).write_text(FILES[RO], encoding="utf-8")
                self._path(NEW).unlink(missing_ok=True)
                resp = self._post(route, request_for(RO), sid=None, origin="ui")
                self.assertLess(resp.status_code, 300, resp.get_json(silent=True))
                self.assertFalse(self._path(RO).exists() and self._path(RO).read_text(encoding="utf-8") == FILES[RO])

    def _raising(self, exc):
        """Makes every route meet `exc` where it reads the path it was given."""
        return patch.object(engine_fs.InSetuURI, "from_external_input", side_effect=exc)

    def test_a_fault_stays_500_and_is_reported(self):
        faults = (RuntimeError("broken"), PermissionError(errno.EACCES, "Permission denied"))
        for route, request_for in REQUESTS.items():
            for fault in faults:
                with self.subTest(route=route, fault=type(fault).__name__), self._raising(fault):
                    self.reported.reset_mock()
                    resp = self._post(route, request_for(FREE))
                    self.assertEqual(resp.status_code, 500, resp.get_json(silent=True))
                    self.assertEqual([c.kwargs["error_type"] for c in self._system_errors()], [type(fault).__name__])

    def test_an_upload_the_disk_refuses_is_a_reported_fault(self):
        with patch("werkzeug.datastructures.FileStorage.save", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            resp = self._post("upload", upload_of(FREE), sid=None, origin="ui", form=True)
        self.assertEqual(resp.status_code, 500)
        self.assertIn("No space left on device", resp.get_json()["error"])
        self.assertEqual([(c.kwargs["source"], c.kwargs["error_type"]) for c in self._system_errors()], [("VFS:Upload", "OSError")])

    def test_a_missing_origin_is_a_bug_and_not_a_refusal(self):
        self.client.application.testing = True  # Flask passes the exception on
        for route, request_for in REQUESTS.items():
            with self.subTest(route=route), self._raising(MissingOriginError("no origin")):
                with self.assertRaises(MissingOriginError):
                    self._post(route, request_for(FREE))


class TestTicketAndSkillRefusedWrites(RefusedWriteCase):
    """The tracker's and skills' routes answer every Exception with a 500, a refusal aside."""

    def setUp(self):
        super().setUp()
        enabled = patch("akasa.extension.is_extension_enabled", return_value=True)
        enabled.start()
        self.addCleanup(enabled.stop)
        self.client.application.register_blueprint(engine_tracker.tracker_bp.bp)
        self.client.application.register_blueprint(engine_skills.skills_bp.bp)
        apply_declarative_schema("tracker", engine_tracker.TRACKER_SCHEMA, "default")
        apply_declarative_schema("skills", engine_skills.SKILLS_SCHEMA, "default")

    def test_a_refused_ticket_write_answers_403(self):
        ticket = "vfs://alpha/.insetu-data/tracker/task/open/T1.md"
        self._path(ticket).parent.mkdir(parents=True)
        self._path(ticket).write_text("---\nid: T1\ntype: task\nstatus: open\n---\n", encoding="utf-8")
        self.tree = self._tree()
        requests = {"new": {"repo": "alpha", "type": "task", "status": "open", "title": "T", "description": "d"},
                    "transition": {"repo": "alpha", "filepath": ticket, "new_status": "closed"}}
        for route, request in requests.items():
            with self.subTest(route=route):
                self._assert_refused(self._post(route, request, sid=None, origin="agent", ext="tracker"), "only inside an agent session")

    def test_a_refused_skill_write_answers_403(self):
        skill = "ctx://skills/scales.md"
        made = self._post("create", {"name": "Scales"}, sid=None, origin="ui", ext="skills")
        self.assertEqual((made.status_code, made.get_json().get("filepath")), (200, skill), made.get_json())
        session_writes.register_session_readonly("default", SID, [skill])
        requests = {"create": {"name": "Scales"}, "log": {"filepath": skill, "score": 3}, "update": {"filepath": skill, "tags": "t"},
                    "delete": {"filepath": skill}}
        for route, request in requests.items():
            with self.subTest(route=route):
                self._assert_refused(self._post(route, request, ext="skills"), "is read-only in session")


if __name__ == "__main__":
    unittest.main()
