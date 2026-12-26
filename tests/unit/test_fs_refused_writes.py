"""What the file routes answer when a write is refused (403 with the reason, nothing changed) and when it fails (500)."""
import errno
import io
import unittest
from unittest.mock import patch

from flask import Flask

from insetu.core import session_writes
from insetu.core.fs import engine_fs
from insetu.core.sdk import ExtensionContext, MissingOriginError, execution_frame, sync_vfs_barrier
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit import test_agent_orchestrator_and_mcp as _harness

RO = "vfs://alpha/core/ro.py"
FREE = "vfs://alpha/core/free.py"
GIT_CONFIG = "vfs://alpha/.git/config"
NEW = "vfs://alpha/core/new.py"
SID = "ses_fs_refused"
FILES = {RO: "VALUE = 'original'\n", FREE: "FREE = 1\n", GIT_CONFIG: "[core]\n\trepositoryformatversion = 0\n"}

# (name, file, session, origin, words of the reason)
REFUSALS = (
    ("read-only in the session", RO, SID, "routine", "is read-only in session"),
    ("a machine with no session", FREE, None, "agent", "only inside an agent session"),
    ("git's own files", GIT_CONFIG, SID, "routine", "'write config' needs a person"),
)

# Every route that writes, with the request that writes `uri`.
REQUESTS = {
    "save": lambda uri: {"filepath": uri, "content": "changed\n"},
    "delete": lambda uri: {"filepath": uri},
    "archive": lambda uri: {"filepath": uri},
    "move": lambda uri: {"filepath": uri, "dest_path": NEW},
    "bulk": lambda uri: {"operations": [{"action": "delete", "filepath": uri}]},
}


def upload_of(uri):
    """The form that uploads a file over `uri` (fs.upload takes no JSON)."""
    folder, _, name = uri.rpartition("/")
    return {"file": (io.BytesIO(b"changed\n"), name), "dest_dir": folder}


class TestFsRefusedWrites(unittest.TestCase):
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
        reported = patch.object(engine_fs.hooks, "emit_background", wraps=engine_fs.hooks.emit_background)
        self.reported = reported.start()
        self.addCleanup(reported.stop)

    def _path(self, uri):
        return self.repo_dir / uri.removeprefix("vfs://alpha/")

    def _tree(self):
        """Every file in the repository, Git's own aside from its config."""
        found = (p for p in self.repo_dir.rglob("*") if p.is_file())
        return {p.relative_to(self.repo_dir).as_posix() for p in found if ".git" not in p.parts or p.name == "config"}

    def _post(self, route, payload, *, sid=SID, origin="routine", form=False):
        baggage = {session_writes.WRITE_SESSION_KEY: sid} if sid else None
        with execution_frame(workspace_id="default", origin=origin, baggage=baggage):
            resp = self.client.post(f"/api/default/fs/{route}", **({"data": payload} if form else {"json": payload}))
        sync_vfs_barrier("default")
        return resp

    def _system_errors(self):
        return [c for c in self.reported.call_args_list if c.args[:1] == ("system_error",)]

    def _assert_refused(self, resp, reason):
        body = resp.get_json(silent=True) or {}
        self.assertEqual((resp.status_code, body.get("status")), (403, "error"), body)
        self.assertTrue(body["error"].startswith("403 Forbidden: "), "worded as fs.fetch words a refused read: " + body["error"])
        self.assertIn(reason, body["error"])
        self._assert_nothing_changed()

    def _assert_nothing_changed(self):
        self.assertEqual(self._system_errors(), [], "a refusal isn't reported as a fault")
        self.assertEqual({uri: self._path(uri).read_text(encoding="utf-8") for uri in FILES}, FILES)
        self.assertEqual(self._tree(), self.tree, "nothing was added or removed")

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

    def test_a_missing_origin_is_a_bug_and_not_a_refusal(self):
        self.client.application.testing = True  # Flask passes the exception on
        for route, request_for in REQUESTS.items():
            with self.subTest(route=route), self._raising(MissingOriginError("no origin")):
                with self.assertRaises(MissingOriginError):
                    self._post(route, request_for(FREE))


if __name__ == "__main__":
    unittest.main()
