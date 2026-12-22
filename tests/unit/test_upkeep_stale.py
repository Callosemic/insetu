"""An upkeep write a session's read-only set holds is not lost (owner's call 12-19 13:41; stands in for the write-rules
model's §3 stale list and lease backgrounder): it is recorded as "stale, rebuild pending" in the control folder, shown
in the cartographer's status, redone on the next trigger once no read-only set holds the file, and never reported done
while it is stale."""
import json
import unittest
from unittest.mock import patch
from pathlib import Path

from akasa.db import apply_declarative_schema
from insetu.core.agent import session_housekeeping as hk
from insetu.core.agent.engine_agent import AGENT_SCHEMA, agent_bp
import akasa.vfs as akasa_vfs
import insetu.core.session_writes as session_writes
import insetu.core.upkeep_stale as upkeep_stale
import insetu.core.cartographer.cartographer as cartographer_module
from insetu.core.cartographer.cartographer import cartographer_bp, map_repositories
from insetu.core.topology.engine_topology import force_topology_scan
from insetu.core.sdk import execute_vfs_save, execution_frame, get_registered_capabilities, get_tenant_control_dir, sync_vfs_barrier
from tests.unit.bridge_harness import BridgeCase

INDEX = "vfs://alpha/CODE_INDEX.md"


class TestUpkeepHeldByReadOnly(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "def f():\n    return 1\n")
        force_topology_scan(workspace_id="default")
        self._map()
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        session_writes.register_session_readonly("default", "s1", [INDEX])
        self.put("alpha/b.py", "def g():\n    return 2\n")
        force_topology_scan(workspace_id="default")  # the Cartographer maps what the topology knows

    def _map(self):
        with execution_frame(origin="system", workspace_id="default"):
            map_repositories("default")
        sync_vfs_barrier("default")

    def _map_in_session(self):
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"), execution_frame(origin="system", workspace_id="default"):
            pending = map_repositories("default")
        sync_vfs_barrier("default")
        return pending

    def _index_has_b(self):
        return "b.py" in self.text("alpha/CODE_INDEX.md")

    def _persisted(self):
        path = Path(get_tenant_control_dir("default")) / "cache" / "upkeep_stale.json"
        return json.loads(path.read_text(encoding="utf-8")).get("stale", {}) if path.exists() else {}

    def _pending_in_status(self):
        [route] = [cap for name, cap in get_registered_capabilities().items() if name == "cartographer.markers"]
        with execution_frame(origin="ui", workspace_id="default"):
            return route["handler"](cartographer_bp.get_context("default", payload={}))["pending_rebuild"]

    def test_a_refused_upkeep_write_leaves_a_stale_record(self):
        self._map_in_session()
        self.assertFalse(self._index_has_b())
        self.assertIn(INDEX, upkeep_stale.stale_entries("default"))
        self.assertIn(INDEX, self._persisted())
        self.assertTrue(upkeep_stale.is_stale("default", INDEX))
        self.assertEqual(self._pending_in_status(), [INDEX])

    def test_it_is_never_reported_done_while_stale(self):
        self.assertEqual(self._map_in_session(), [INDEX])  # the run says what it couldn't do
        self.assertEqual(self._map_in_session(), [INDEX])  # a second trigger while the hold lasts: still refused, still pending
        self.assertFalse(self._index_has_b())
        self.assertEqual(self._pending_in_status(), [INDEX])
        self.assertEqual(upkeep_stale.release_due("default"), [])  # still held: nothing released

    def test_it_is_redone_once_the_hold_is_released(self):
        self._map_in_session()
        session_writes.register_session_readonly("default", "s1", ["vfs://alpha/other.md"])  # the step moved on
        self.assertFalse(self._index_has_b(), "a registration redoes nothing (no redo storm)")
        upkeep_stale.backgrounder_pass("default")  # the backgrounder's next pass, about a minute later
        sync_vfs_barrier("default")
        self.assertTrue(self._index_has_b())
        self.assertEqual((upkeep_stale.stale_entries("default"), self._persisted(), self._pending_in_status()), ({}, {}, []))

    def test_a_persons_write_is_not_recorded(self):
        """A mapping that is the person's own action (claiming the index) is theirs, not upkeep: it writes."""
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"):
            map_repositories("default", as_upkeep=False)
        sync_vfs_barrier("default")
        self.assertTrue(self._index_has_b())
        self.assertEqual(upkeep_stale.stale_entries("default"), {})



BETA = "vfs://beta/CODE_INDEX.md"


class TestEveryHold(BridgeCase):
    """Round 2 (Opus 1, 2): upkeep respects every registered hold, whoever triggered it, with or without a session of
    its own; a partial run releases only what it rebuilt; a hold ends with its session."""

    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "def f():\n    return 1\n")
        self.put("beta/c.py", "def h():\n    return 3\n")
        force_topology_scan(workspace_id="default")
        with execution_frame(origin="system", workspace_id="default"):
            map_repositories("default")
        sync_vfs_barrier("default")
        session_writes.install()
        self.addCleanup(session_writes.uninstall)

    def _map(self, session=None, **kwargs):
        if session:
            with execution_frame(origin="ui"), session_writes.open_write_session(session), execution_frame(origin="system", workspace_id="default"):
                pending = map_repositories("default", **kwargs)
        else:
            with execution_frame(origin="system", workspace_id="default"):
                pending = map_repositories("default", **kwargs)
        sync_vfs_barrier("default")
        return pending

    def _add(self, rel, text):
        self.put(rel, text)
        force_topology_scan(workspace_id="default")

    def test_upkeep_without_a_session_respects_a_held_file(self):
        self.put("alpha/ro.py", "r = 1\n")
        session_writes.register_session_readonly("default", "s1", ["vfs://alpha/ro.py"])
        with execution_frame(origin="system", workspace_id="default"), self.assertRaises(PermissionError):
            execute_vfs_save("default", "vfs://alpha/ro.py", "r = 2\n")
        self.assertEqual(self.text("alpha/ro.py"), "r = 1\n")

    def test_scheduled_cartography_without_a_session_respects_the_hold(self):
        session_writes.register_session_readonly("default", "s1", [INDEX])
        self._add("alpha/b.py", "def g():\n    return 2\n")
        self.assertEqual(self._map(), [INDEX])
        self.assertNotIn("b.py", self.text("alpha/CODE_INDEX.md"))

    def test_a_run_in_another_session_respects_the_hold(self):
        session_writes.register_session_readonly("default", "s1", [INDEX])
        session_writes.register_session_readonly("default", "s2", ["vfs://alpha/a.py"])
        self._add("alpha/b.py", "def g():\n    return 2\n")
        self.assertEqual(self._map("s2"), [INDEX])
        self.assertNotIn("b.py", self.text("alpha/CODE_INDEX.md"))

    def test_a_partial_run_keeps_the_other_repositories_stale(self):
        session_writes.register_session_readonly("default", "s1", [BETA])
        self._add("beta/d.py", "def k():\n    return 4\n")
        self.assertEqual(self._map("s1"), [BETA])
        session_writes._reset_state()  # the hold is gone without a register (a restart)
        self._add("alpha/e.py", "def m():\n    return 5\n")
        self.assertEqual(self._map(target_repos=["alpha"]), [BETA])  # an alpha-only run rebuilds nothing of beta's
        self.assertIn(BETA, upkeep_stale.stale_entries("default"))
        self.assertNotIn("d.py", self.text("beta/CODE_INDEX.md"))
        self.assertEqual(self._map(), [])
        self.assertIn("d.py", self.text("beta/CODE_INDEX.md"))
        self.assertEqual(upkeep_stale.stale_entries("default"), {})

    def test_ending_a_session_ends_its_hold_and_redoes_the_rebuild(self):
        session_writes.register_session_readonly("default", "s1", [INDEX])
        session_writes.register_session_readonly("default", "s2", ["vfs://alpha/a.py"])
        self._add("alpha/b.py", "def g():\n    return 2\n")
        self.assertEqual(self._map("s2"), [INDEX])
        session_writes.unregister_session_readonly("default", "s1")
        sync_vfs_barrier("default")
        self.assertIsNone(session_writes.session_readonly("default", "s1"))
        self.assertIn("b.py", self.text("alpha/CODE_INDEX.md"))
        self.assertEqual(upkeep_stale.stale_entries("default"), {})
        self.assertEqual(self._map("s2"), [])  # reported done once s1's set is gone


class TestASettledSessionReleasesItsHold(BridgeCase):
    def setUp(self):
        super().setUp()
        apply_declarative_schema("agent", AGENT_SCHEMA, "default")
        self.ctx = agent_bp.get_context("default")

    def test_ending_or_settling_a_session_unregisters_its_set(self):
        settles = {
            "cancel": lambda sid: hk.settle_cancel_turn(self.ctx, sid),
            "error": lambda sid: hk.settle_worker_error(self.ctx, sid),
            "archive": lambda sid: hk.settle_archive_session(self.ctx, sid, archived=True),
            "delete": lambda sid: hk.settle_delete_session(self.ctx, sid),
        }
        for name, settle in settles.items():
            sid = f"s_{name}"
            with execution_frame(origin="ui", workspace_id="default"):
                hk.settle_create_session(self.ctx, sid, "t")
                session_writes.register_session_readonly("default", sid, [INDEX])
                settle(sid)
            self.assertIsNone(session_writes.session_readonly("default", sid), name)


class TestTheRedo(BridgeCase):
    """Round 2 (Fable 2, 3): the record survives until the rebuild landed; cartography is upkeep, run as 'system'."""

    def setUp(self):
        super().setUp()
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

    def _held_run(self, origin="system"):
        with execution_frame(origin="ui"), session_writes.open_write_session("s1"), execution_frame(origin=origin, workspace_id="default"):
            pending = map_repositories("default")
        sync_vfs_barrier("default")
        return pending

    def test_a_redo_that_fails_keeps_the_record(self):
        self._held_run()
        with patch.object(cartographer_module, "map_repositories", side_effect=OSError("disk full during redo")):
            session_writes.unregister_session_readonly("default", "s1")
        self.assertIn(INDEX, upkeep_stale.stale_entries("default"))
        self.assertTrue(upkeep_stale.is_stale("default", INDEX))

    def test_a_redo_that_is_skipped_keeps_the_record(self):
        self._held_run()
        with patch.object(cartographer_module, "map_repositories", return_value=[]):
            session_writes.unregister_session_readonly("default", "s1")
        self.assertIn(INDEX, upkeep_stale.stale_entries("default"))

    def test_cartography_triggered_by_an_agent_runs_as_upkeep(self):
        self.assertEqual(self._held_run(origin="agent"), [INDEX])  # held and recorded, not a SessionWriteRefused
        self.assertIn(INDEX, upkeep_stale.stale_entries("default"))


class TestARebuildThatDidNotLand(BridgeCase):
    def test_an_index_write_that_failed_at_commit_is_recorded_stale(self):
        self.put("alpha/a.py", "def f():\n    return 1\n")
        force_topology_scan(workspace_id="default")
        real = akasa_vfs._execute_single_vfs_op

        def boom(ws, op_type, fp, *a, **k):
            if str(fp).endswith("CODE_INDEX.md"):
                raise OSError("disk full")
            return real(ws, op_type, fp, *a, **k)

        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom), execution_frame(origin="system", workspace_id="default"):
            pending = map_repositories("default")
        self.assertIn(INDEX, pending)  # (beta's first index fails the same way: both repositories are mapped)
        self.assertIn(INDEX, upkeep_stale.stale_entries("default"))
        with execution_frame(origin="system", workspace_id="default"):
            self.assertEqual(map_repositories("default"), [])  # the next run lands it and clears the record
        self.assertEqual(upkeep_stale.stale_entries("default"), {})

    def test_an_index_write_not_confirmed_in_time_is_recorded_stale(self):
        """Gemini's insetu close: a landing timeout escaped upkeep_write; not confirmed is not done, so it is redone."""
        self.put("alpha/a.py", "def f():\n    return 1\n")
        force_topology_scan(workspace_id="default")

        def _late(*_a, **_k):
            raise TimeoutError("not confirmed within the timeout")

        with patch.object(upkeep_stale, "sync_vfs_barrier", _late), execution_frame(origin="system", workspace_id="default"):
            pending = map_repositories("default")
        self.assertIn(INDEX, pending)
        self.assertIn(INDEX, upkeep_stale.stale_entries("default"))
        sync_vfs_barrier("default")
        with execution_frame(origin="system", workspace_id="default"):
            self.assertEqual(map_repositories("default"), [])  # the redo finds it current, or lands it, and clears it
        self.assertEqual(upkeep_stale.stale_entries("default"), {})


if __name__ == "__main__":
    unittest.main()
