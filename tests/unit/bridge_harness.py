"""A real kernel for bridge tests: a temporary workspace with mounted repositories, the bridge's and the topology's
tables, and the protected-change handler. Transactions run through execute_bridge_sync, so a test sees what a person
or a machine would: the telemetry, the files on disk and the ledger rows."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import akasa.utils as akasa_utils
from akasa.context import _REGISTERED_CACHES
from akasa.db import apply_declarative_schema
from akasa.utils import load_config
from akasa.workers import _init_worker_schema
import insetu.core.protected_changes as protected_changes
from insetu.core.bridge.bridge_vfs import clear_bridge_eval_cache, execute_bridge_sync
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA, bridge_bp
from insetu.core.sdk import execution_frame, reset_kernel_state, set_protected_write_handler, sync_vfs_barrier
from insetu.core.topology.engine_topology import TOPOLOGY_SCHEMA, mount_topology_volumes_dynamically

MARK = "<" * 7
END = ">" * 7


def file_patch(uri, search, replace, comment=""):
    """One FILE header with one SEARCH/REPLACE block (an empty search is a new file)."""
    head = [f"{MARK} FILE: {uri}"]
    if comment:
        head += [f"{MARK} COMMENT", comment, f"{END} COMMENT"]
    return "\n".join(head + [f"{MARK} SEARCH", search, "=" * 7, replace, f"{END} REPLACE"])


def directive(kind, **fields):
    """A directive block (MOVE_FILE, ARCHIVE_FILE, DELETE_FILE, RELOCATE, RENAME) with its KEY: value lines."""
    return "\n".join([f"{MARK} {kind}"] + [f"{k}: {v}" for k, v in fields.items()] + [f"{END} EXECUTE"])


def bridge_cache(name):
    """A bridge cache by its registered name ('bridge_file_eval' is tier 1, 'bridge_patch_eval' tier 2)."""
    return _REGISTERED_CACHES[name]


def full(room=0):
    """The store of waiting protected changes takes `room` more: the handler refuses the rest."""
    return patch.object(protected_changes, "MAX_PENDING", room)


class BridgeCase(unittest.TestCase):
    """Repositories 'alpha' and 'beta' mounted under a temporary workspace; files written with `put`."""

    REPOS = ("alpha", "beta")

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()
        self.control_dir = self.root / ".insetu"
        (self.control_dir / "cache" / "db").mkdir(parents=True)
        for repo in self.REPOS:
            (self.root / repo).mkdir()
        self._key_env = patch.dict(os.environ, {"INSETU_INSTALL_KEY_DIR": (self.root / "install-key").as_posix()})
        self._key_env.start()
        self.addCleanup(self._key_env.stop)
        self.orig_cwd = akasa_utils.get_daemon_cwd()
        self.orig_env_ctrl = os.environ.get("AKASA_CONTROL_DIR")
        reset_kernel_state(cwd=self.root.as_posix(), control_dir=".insetu")
        (self.control_dir / "host.json").write_text(json.dumps({"port": 5005}), encoding="utf-8")
        (self.control_dir / "workspaces.json").write_text(
            json.dumps({"workspaces": {"default": {"config_path": "config.json"}}, "active_workspace": "default"}), encoding="utf-8"
        )
        (self.control_dir / "config.json").write_text(json.dumps({
            "workspace_root": self.root.as_posix(),
            "extensions": ["config", "bridge"],
            "target_repos": [{"repo_dir": r, "title": r, "exts": [".py", ".json", ".md", ".txt"]} for r in self.REPOS],
        }), encoding="utf-8")
        _init_worker_schema("default")
        apply_declarative_schema("topology", TOPOLOGY_SCHEMA, "default")
        apply_declarative_schema("bridge", BRIDGE_SCHEMA, "default")
        mount_topology_volumes_dynamically(load_config("default"), workspace_id="default")
        protected_changes.install()
        clear_bridge_eval_cache()

    def tearDown(self):
        sync_vfs_barrier("default")
        set_protected_write_handler(None)
        clear_bridge_eval_cache()
        reset_kernel_state(cwd=self.orig_cwd, control_dir=self.orig_env_ctrl or ".insetu")
        try:
            self.temp_dir.cleanup()
        except OSError:
            pass

    # --- files ---
    def path(self, rel):
        return self.root / rel

    def put(self, rel, text):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def text(self, rel):
        sync_vfs_barrier("default")
        p = self.path(rel)
        return p.read_text(encoding="utf-8") if p.exists() else None

    # --- the bridge ---
    def sync(self, text, origin="ui", **data):
        """Runs one transaction (live unless dry_run=True) under `origin` and returns its telemetry."""
        payload = {"text": text, "dry_run": False, "pinned_repos": ["ALL"], **data}
        with execution_frame(origin=origin):
            answer = json.loads(execute_bridge_sync("default", payload))
        sync_vfs_barrier("default")
        return answer

    def ledger(self, filepath=None):
        db = bridge_bp.get_context("default").db
        if filepath:
            rows = db.execute("SELECT * FROM bridge_ledger WHERE filepath=? ORDER BY timestamp", (filepath,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM bridge_ledger ORDER BY timestamp").fetchall()
        return [dict(r) for r in rows]
