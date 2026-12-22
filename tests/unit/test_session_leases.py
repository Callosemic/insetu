"""Round 3, insetu's part of the lease (write-rules model §3, approved 12-20 16:16 ET; ADR 0020 in akasa).

A session's read-only set is held under the session's lease: akasa's generic lease, taken by insetu for the session.
Only activity renews it (a turn, a step's registration, the session's own writes); after the idle timeout it lapses.
A finished turn releases it at once, unless work the turn started still holds it. The set counts only while its lease
instance is live. A session write whose lease instance has ended is refused, and never sooner. A session whose lease
lapsed takes a new instance on its next activity, re-registers its holds, and is told which held files changed while
it was away. Held upkeep is retried by the backgrounder about every minute (and when a lease ends), not on every
registration; a stale entry its workspace can no longer write is dropped and reported, never retried.
"""
import json
import os
import threading
import time
import unittest
from unittest.mock import patch

import akasa.leases as akasa_leases
import insetu.core.agent.engine_agent as engine_agent
from akasa.db import apply_declarative_schema, get_connection
from akasa.hooks import hooks
from akasa.extension import JobManager
from akasa.workers import register_callback, start_workers, submit_immediate_job, wait_for_jobs
import insetu.core.agent.session_housekeeping as hk
import insetu.core.session_writes as session_writes
import insetu.core.upkeep_stale as upkeep_stale
from insetu.core.sdk import (acquire_lease, carry_lease, current_leases, release_lease, execute_vfs_save, execution_frame, lease_info, lease_is_live,
                             sync_vfs_barrier)
from tests.unit.bridge_harness import BridgeCase

A = "vfs://alpha/a.py"
B = "vfs://alpha/b.py"
FREE = "vfs://alpha/free.py"
IDLE = 1800.0


_ENDED, _REPORTS, _REDONE = [], [], []


@hooks.on("lease_ended")
def _record_session_lease_end(**kw):
    _ENDED.append(kw.get("lease_id"))


@hooks.on("system_error")
def _record_session_lease_report(**kw):
    _REPORTS.append(kw.get("message") or "")


@hooks.on("lease_test_redo")
def _record_session_lease_redo(workspace_id=None, **_kw):
    _REDONE.append(workspace_id)
    upkeep_stale.clear(workspace_id or "default", A)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LeaseCase(BridgeCase):
    def setUp(self):
        super().setUp()
        self.clock = _Clock()
        akasa_leases._set_clock(self.clock)
        self.addCleanup(akasa_leases._set_clock, None)
        self.put("alpha/a.py", "a = 1\n")
        self.put("alpha/b.py", "b = 1\n")
        self.put("alpha/free.py", "free = 1\n")
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        for seen in (_ENDED, _REPORTS, _REDONE):
            seen.clear()

    def lease(self, sid="s1"):
        return session_writes.session_lease_id("default", sid)

    def machine_write(self, uri, text, sid="s1"):
        """A write by the session's machine work: inside the write session a person opened, origin 'routine'."""
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session(sid), \
                execution_frame(origin="routine", workspace_id="default"):
            execute_vfs_save("default", uri, text)
        sync_vfs_barrier("default")


class TestTheSetLivesUnderTheSessionsLease(LeaseCase):
    def test_registering_a_set_takes_the_sessions_lease(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        self.assertTrue(lid.startswith("default/session:s1#"), lid)
        self.assertTrue(lease_is_live(lid))
        self.assertTrue(session_writes.holds("default", session_writes._identity_of(A, "default")))

    def test_the_set_ends_when_the_lease_lapses_after_the_idle_timeout(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE - 1
        self.assertTrue(session_writes.holds("default", session_writes._identity_of(A, "default")))
        self.clock.now += 2
        self.assertFalse(session_writes.holds("default", session_writes._identity_of(A, "default")))
        self.assertIsNone(session_writes.session_readonly("default", "s1"))

    def test_registering_again_is_activity_and_renews_the_lease(self):
        session_writes.register_session_readonly("default", "s1", [A])
        first = self.lease()
        self.clock.now += 1000
        session_writes.register_session_readonly("default", "s1", [A, B])
        self.clock.now += 1000
        self.assertEqual(self.lease(), first, "a renewal keeps the instance")
        self.assertTrue(lease_is_live(first))

    def test_a_finished_turn_releases_its_set_at_once(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        session_writes.unregister_session_readonly("default", "s1")
        self.assertFalse(lease_is_live(lid))
        self.assertIsNone(session_writes.session_readonly("default", "s1"))

    def test_work_the_turn_started_keeps_the_set_until_it_ends(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        register_callback("bridge", "lease_turn_work", lambda **_kw: (started.set(), release.wait(10)))
        start_workers()
        session_writes.register_session_readonly("default", "s1", [A])
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"):
            self.assertIn(self.lease(), current_leases(), "the turn's work carries the session's lease")
            job = submit_immediate_job("lease_turn_work_1", "bridge", "lease_turn_work", "{}", workspace_id="default",
                                       job_category="system_background")
        self.assertTrue(started.wait(5))
        session_writes.unregister_session_readonly("default", "s1")  # the turn settles while its job still runs
        self.clock.now += IDLE + 10
        self.assertTrue(session_writes.holds("default", session_writes._identity_of(A, "default")),
                        "the job the turn started still holds the session's set")
        release.set()
        self.assertTrue(wait_for_jobs("default", job_id=job, timeout=5))
        deadline = time.time() + 5
        while time.time() < deadline and session_writes.session_readonly("default", "s1") is not None:
            time.sleep(0.02)
        self.assertIsNone(session_writes.session_readonly("default", "s1"))


class TestTheWriteDoor(LeaseCase):
    def test_a_live_sessions_write_goes_ahead_and_renews_its_lease(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        self.clock.now += 1000
        self.machine_write(FREE, "free = 2\n")
        self.assertEqual(self.text("alpha/free.py"), "free = 2\n")
        self.clock.now += 1000
        self.assertTrue(lease_is_live(lid), "the session's own write was activity")

    def test_a_write_inside_a_running_turn_renews_the_lease(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"), \
                execution_frame(origin="routine", workspace_id="default"):
            self.clock.now += 1000
            execute_vfs_save("default", FREE, "free = 7\n")  # the turn's own write, with no other activity
            sync_vfs_barrier("default")
            self.clock.now += 1000
        self.assertTrue(lease_is_live(lid), "the write renewed the lease")

    def test_work_of_an_ended_instance_is_refused_after_the_session_takes_a_new_one(self):
        session_writes.register_session_readonly("default", "s1", [A])
        first = self.lease()
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"):
            self.clock.now += IDLE + 1  # the old turn's work is still in hand; the person starts a new turn meanwhile
            session_writes.resume_session_lease("default", "s1")
            self.assertNotEqual(self.lease(), first)
            with execution_frame(origin="routine", workspace_id="default"), self.assertRaises(PermissionError) as refused:
                execute_vfs_save("default", FREE, "free = 8\n")
        self.assertIn(first, str(refused.exception), "the old work writes under the instance it carries")

    def test_a_session_write_once_its_lease_instance_has_ended_is_refused(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"):
            self.clock.now += IDLE + 1  # the session went idle with its turn's work still in hand
            with execution_frame(origin="routine", workspace_id="default"), self.assertRaises(PermissionError) as refused:
                execute_vfs_save("default", FREE, "free = 3\n")
        sync_vfs_barrier("default")
        self.assertIn("lease", str(refused.exception))
        self.assertIn(lid, str(refused.exception))
        self.assertEqual(self.text("alpha/free.py"), "free = 1\n")

    def test_a_host_thread_writing_for_an_ended_lease_is_refused(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE + 1
        with execution_frame(origin="routine", workspace_id="default", baggage={session_writes.WRITE_SESSION_KEY: "s1"}), \
                self.assertRaises(PermissionError) as refused:
            execute_vfs_save("default", FREE, "free = 4\n")
        self.assertIn("lease", str(refused.exception))

    def test_a_write_is_never_refused_sooner(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE - 1
        self.machine_write(FREE, "free = 5\n")
        self.assertEqual(self.text("alpha/free.py"), "free = 5\n")


class TestALapsedSessionResumes(LeaseCase):
    def test_it_takes_a_new_instance_re_registers_and_is_told_what_changed(self):
        session_writes.register_session_readonly("default", "s1", [A, B])
        first = self.lease()
        self.clock.now += IDLE + 1  # the turn paused for the person, and the session went idle
        self.put("alpha/a.py", "a = 2  # changed while the session was away\n")
        changed = session_writes.resume_session_lease("default", "s1")
        second = self.lease()
        self.assertNotEqual(second, first, "an ended instance never comes back")
        self.assertTrue(lease_is_live(second))
        self.assertEqual(changed, [A])
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))
        self.assertTrue(session_writes.holds("default", session_writes._identity_of(B, "default")))

    def test_a_live_session_is_told_nothing(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.put("alpha/a.py", "a = 3\n")
        self.assertEqual(session_writes.resume_session_lease("default", "s1"), [])

    def test_the_write_session_takes_the_new_instance(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE + 1
        self.machine_write(FREE, "free = 6\n")  # the person's next turn is activity: a new instance, carried
        self.assertEqual(self.text("alpha/free.py"), "free = 6\n")
        self.assertTrue(lease_is_live(self.lease()))


class TestTheBackgrounder(LeaseCase):
    def held_upkeep(self):
        """An upkeep write of a.py held by s1's set, recorded stale with a redo hook that clears it."""
        redone = _REDONE
        session_writes.register_session_readonly("default", "s1", [A])
        with execution_frame(origin="system", workspace_id="default"):
            self.assertFalse(upkeep_stale.upkeep_write("default", lambda: execute_vfs_save("default", A, "a = 9\n"),
                                                       redo="lease_test_redo", uri=A))
        self.assertIn(A, upkeep_stale.stale_entries("default"))
        return redone

    def test_registering_a_set_redoes_nothing(self):
        redone = self.held_upkeep()
        session_writes.register_session_readonly("default", "s1", [B])  # the step moved on: no redo storm
        hooks.sync_event_bus_barrier()
        self.assertEqual(redone, [])
        upkeep_stale.backgrounder_pass("default")  # the next minute's pass
        self.assertEqual(redone, ["default"])

    def test_a_lapse_found_by_the_backgrounder_frees_held_upkeep(self):
        redone = self.held_upkeep()
        self.clock.now += IDLE + 1
        upkeep_stale.backgrounder_pass("default")
        hooks.sync_event_bus_barrier()
        self.assertIn("default", redone)
        self.assertEqual(upkeep_stale.stale_entries("default"), {})

    def test_the_end_of_a_lease_held_by_work_frees_held_upkeep_when_it_is_announced(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        register_callback("bridge", "lease_upkeep_work", lambda **_kw: (started.set(), release.wait(10)))
        start_workers()
        redone = self.held_upkeep()
        with execution_frame(origin="ui", workspace_id="default"), session_writes.open_write_session("s1"):
            job = submit_immediate_job("lease_upkeep_work_1", "bridge", "lease_upkeep_work", "{}", workspace_id="default",
                                       job_category="system_background")
        self.assertTrue(started.wait(5))
        session_writes.unregister_session_readonly("default", "s1")  # the turn settles; its job still holds the lease
        self.assertEqual(redone, [])
        release.set()
        self.assertTrue(wait_for_jobs("default", job_id=job, timeout=5))
        deadline = time.time() + 5
        while time.time() < deadline and not redone:
            hooks.sync_event_bus_barrier()
            time.sleep(0.02)
        self.assertEqual(redone, ["default"], "the lease's end, once announced, redoes what it freed")

    def test_the_backgrounder_announces_ended_leases(self):
        ended = _ENDED
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        self.clock.now += IDLE + 1
        upkeep_stale.backgrounder_pass("default")
        hooks.sync_event_bus_barrier()
        self.assertIn(lid, ended)

    def test_a_stale_entry_its_workspace_can_no_longer_write_is_dropped_and_reported(self):
        redone, reports = _REDONE, _REPORTS
        upkeep_stale._record("default", ["vfs://gone/CODE_INDEX.md"], "s1", "lease_test_redo")
        upkeep_stale.backgrounder_pass("default")
        hooks.sync_event_bus_barrier()
        self.assertEqual(redone, [], "never retried")
        self.assertNotIn("vfs://gone/CODE_INDEX.md", upkeep_stale.stale_entries("default"))
        self.assertTrue(any("vfs://gone/CODE_INDEX.md" in m for m in reports), reports)



class TestTheAgentTurn(LeaseCase):
    def setUp(self):
        super().setUp()
        apply_declarative_schema("agent", engine_agent.AGENT_SCHEMA, "default")
        self.ctx = engine_agent.agent_bp.get_context("default")

    def run_turn(self, session_id):
        seen, unregistered = {}, []
        with patch.object(engine_agent, "execute_declarative_routine",
                          side_effect=lambda ctx, **kw: seen.update(kw) or {"status": "done"}), \
                patch.object(engine_agent, "settle_completed_turn", return_value={}), \
                patch.object(engine_agent, "unregister_session_readonly",
                             side_effect=lambda wid, sid, **_kw: unregistered.append(sid)):
            engine_agent._execute_agent_turn(self.ctx, session_id=session_id, user_prompt="carry on")
        return seen, unregistered

    def test_a_turn_after_a_lapse_tells_the_agent_which_held_files_changed(self):
        session_writes.register_session_readonly("default", "s1", [A, B])
        self.clock.now += IDLE + 1
        self.put("alpha/b.py", "b = 2\n")
        seen, _ = self.run_turn("s1")
        self.assertEqual(seen["inputs"].get("held_files_changed"), [B])
        self.assertIn(B, seen["user_prompt"])
        self.assertIn("may be stale", seen["user_prompt"])

    def test_the_idle_timeout_is_the_agents_setting(self):
        with execution_frame(origin="ui", workspace_id="default"):
            self.ctx.settings.set("session_lease_idle_minutes", 5)
        self.run_turn("s1")
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += 301
        self.assertFalse(lease_is_live(self.lease()))

    def test_a_turn_without_a_session_id_ends_the_hold_it_registered(self):
        _seen, unregistered = self.run_turn("")
        self.assertEqual(unregistered, ["default"], "the turn ran as session 'default'; its hold ends under that id")


class _TurnCase(LeaseCase):
    def setUp(self):
        super().setUp()
        apply_declarative_schema("agent", engine_agent.AGENT_SCHEMA, "default")
        self.ctx = engine_agent.agent_bp.get_context("default")

    def run_turn(self, session_id, status="done", registers=(A, B), raises=False, job="", meanwhile=None):
        """One turn through the engine, as job `job` (each turn its own job by default, so its sets are its own).
        `meanwhile` runs inside the routine after its step: what other turns do while this one is still running."""
        seen = {}
        self._jobs = getattr(self, "_jobs", 0) + 1

        def _routine(ctx, **kw):
            seen.update(kw)
            if registers:
                session_writes.register_session_readonly("default", kw["session_id"], list(registers))
            if meanwhile:
                meanwhile()
            if raises:
                raise RuntimeError("the routine failed")
            return {"status": status}

        with patch.object(engine_agent, "execute_declarative_routine", side_effect=_routine), \
                patch.object(engine_agent, "settle_completed_turn", return_value={}), \
                patch.object(engine_agent, "settle_paused_turn", return_value={}), \
                patch.object(self.ctx.jobs, "current_job_id", job or f"job_{self._jobs}"):
            try:
                engine_agent._execute_agent_turn(self.ctx, session_id=session_id, user_prompt="carry on")
            except RuntimeError:
                pass
        return seen


class TestRound3q(_TurnCase):
    """The 3p check's finds: a paused turn keeps its set; the turn's own run holds the session's lease; upkeep is never
    cut by a lease; an id-less failed turn ends 'default'; resume holds no lock while it looks at files, names a held
    folder's changes and never revives a finished turn's set; any session id takes a lease."""

    def test_a_paused_turn_keeps_its_set_and_the_next_turn_is_told_what_changed(self):
        self.run_turn("s1", status="paused_for_user")
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}), "paused: the set stays")
        self.clock.now += IDLE + 1
        self.put("alpha/b.py", "b = 3\n")
        seen = self.run_turn("s1")
        self.assertEqual(seen["inputs"].get("held_files_changed"), [B])
        self.assertIsNone(session_writes.session_readonly("default", "s1"), "a completed turn releases its set")

    def test_the_turn_job_carries_the_sessions_lease_under_a_turn_deadline(self):
        submitted = []

        def _submit(manager, task_name, **kwargs):
            submitted.append((task_name, current_leases(), kwargs.get("run_deadline")))
            return "job_turn_1"

        with execution_frame(origin="ui", workspace_id="default"):
            hk.settle_create_session(self.ctx, "s1", "t")
        with patch.object(JobManager, "submit", new=_submit), execution_frame(origin="ui", workspace_id="default"):
            self.ctx.call("agent.prompt", session_id="s1", prompt="hello", wait=True)
        turns = [s for s in submitted if s[0] == "agent_turn_task"]
        self.assertEqual(len(turns), 1, submitted)
        lid = session_writes.session_lease_id("default", "s1") or acquire_lease("session:s1", workspace_id="default")
        self.assertIn(lid, turns[0][1], "the turn's own run holds the session's lease")
        self.assertEqual(turns[0][2], engine_agent.TURN_RUN_DEADLINE_SECONDS)

    def test_a_turn_submitted_after_a_lapse_is_still_told_what_changed(self):
        self.run_turn("s1", status="paused_for_user")
        self.clock.now += IDLE + 1
        self.put("alpha/a.py", "a = 4\n")
        with execution_frame(origin="ui", workspace_id="default"), session_writes.turn_lease("default", "s1") as lid:
            self.assertTrue(lease_is_live(lid), "the submit carries a live instance")
        seen = self.run_turn("s1")
        self.assertEqual(seen["inputs"].get("held_files_changed"), [A])

    def test_host_upkeep_is_never_cut_by_an_ended_session_lease(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE + 1
        with execution_frame(origin="system", workspace_id="default", baggage={session_writes.WRITE_SESSION_KEY: "s1"}):
            execute_vfs_save("default", FREE, "free = 9\n")
        self.assertEqual(self.text("alpha/free.py"), "free = 9\n")

    def test_a_failed_turn_with_no_session_id_ends_the_default_hold(self):
        self.run_turn("", raises=True)
        self.assertIsNone(session_writes.session_readonly("default", "default"))

    def test_resume_looks_at_files_without_the_modules_lock(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE + 1
        locked = []
        real = session_writes._print
        with patch.object(session_writes, "_print", side_effect=lambda *a: (locked.append(session_writes._LOCK.locked()), real(*a))[1]):
            session_writes.resume_session_lease("default", "s1")
        self.assertTrue(locked)
        self.assertFalse(any(locked), "a file lookup can run hooks that write: never under the lock")

    def test_a_held_folders_changes_are_named(self):
        self.put("alpha/pkg/in.py", "x = 1\n")
        session_writes.register_session_readonly("default", "s1", ["vfs://alpha/pkg/"])
        self.clock.now += IDLE + 1
        self.put("alpha/pkg/in.py", "x = 22\n")
        self.assertEqual(session_writes.resume_session_lease("default", "s1"), ["vfs://alpha/pkg/"])

    def test_resume_never_revives_a_finished_turns_set(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        with session_writes._LOCK:  # the turn finished, and its lease ended before its end was announced
            session_writes._READONLY[("default", "s1")] = session_writes._READONLY[("default", "s1")]._replace(settled=True)
        announcer = akasa_leases._ANNOUNCER
        akasa_leases.set_lease_announcer(None)  # the end isn't announced yet (the bus delivers it later)
        self.addCleanup(akasa_leases.set_lease_announcer, announcer)
        release_lease(lid, wait_for_work=False)
        self.put("alpha/a.py", "a = 5\n")
        self.assertEqual(session_writes.resume_session_lease("default", "s1"), [])
        self.assertIsNone(session_writes.session_readonly("default", "s1"))

    def test_any_session_id_takes_a_lease(self):
        session_writes.register_session_readonly("default", "team/a#1", [A])
        self.assertTrue(lease_is_live(session_writes.session_lease_id("default", "team/a#1")))



class TestRound3r(_TurnCase):
    """The 3q check's finds: an unregister ends only what its own turn holds (a cancelled turn's late end leaves the
    next turn's set alone); only a write that carries the session's lease renews it; a held file is looked at once per
    hold, not on every step; and the guards the check's mutants showed untested."""

    def turn(self, turn_id):
        return session_writes.session_turn(turn_id)

    def test_a_cancelled_turns_late_end_leaves_the_next_turns_set_alone(self):
        with self.turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])
        session_writes.unregister_session_readonly("default", "s1")  # the person cancels turn 1
        with self.turn("t2"):
            session_writes.resume_session_lease("default", "s1")
            session_writes.register_session_readonly("default", "s1", [A, B])  # turn 2 runs a step, then pauses
        lid = self.lease()
        session_writes.unregister_session_readonly("default", "s1", turn="t1")  # turn 1's thread ends late
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))
        self.assertTrue(lease_is_live(lid), "turn 2's lease is not released by turn 1's end")
        self.clock.now += IDLE - 1
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))

    def test_a_turn_ends_the_set_it_took_over_from_a_paused_turn(self):
        with self.turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])  # turn 1 pauses with this set
        with self.turn("t2"):
            session_writes.resume_session_lease("default", "s1")  # turn 2 picks it up and finishes without a step
        lid = self.lease()
        session_writes.unregister_session_readonly("default", "s1", turn="t2")
        self.assertIsNone(session_writes.session_readonly("default", "s1"))
        self.assertFalse(lease_is_live(lid))

    def test_a_turn_ends_a_finished_turns_set_its_own_lease_took_back(self):
        with self.turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        work = akasa_leases.hold_for_work({akasa_leases.LEASES_KEY: [lid]}, "job", "turn 1's work")
        session_writes.unregister_session_readonly("default", "s1", turn="t1")  # turn 1 ends; its work runs on
        with self.turn("t2"):
            with session_writes.turn_lease("default", "s1") as taken:  # takes back the instance turn 1 released
                session_writes.resume_session_lease("default", "s1")
            self.assertEqual(taken, lid)
            akasa_leases.end_hold(work)
            session_writes.unregister_session_readonly("default", "s1", turn="t2")  # turn 2 ends without a step
        self.assertIsNone(session_writes.session_readonly("default", "s1"))
        self.assertFalse(lease_is_live(lid), "turn 2's end releases the instance it took back")

    def test_the_engine_ends_only_its_own_turns_set(self):
        self.run_turn("s1", status="paused_for_user")
        seen = {}

        def _routine(ctx, **kw):
            session_writes.register_session_readonly("default", kw["session_id"], [A, B])
            session_writes.unregister_session_readonly("default", "s1", turn="job_old")  # an older turn's late end
            seen["set"] = session_writes.session_readonly("default", "s1")
            return {"status": "paused_for_budget"}

        with patch.object(engine_agent, "execute_declarative_routine", side_effect=_routine), \
                patch.object(engine_agent, "settle_paused_turn", return_value={}), \
                patch.object(self.ctx.jobs, "current_job_id", "job_new"):
            engine_agent._execute_agent_turn(self.ctx, session_id="s1", user_prompt="go on")
        self.assertEqual(seen["set"], frozenset({A, B}))
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}), "paused for budget: kept")

    def test_a_turn_paused_for_budget_keeps_its_set(self):
        self.run_turn("s1", status="paused_for_budget")
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))

    def test_a_write_that_carries_no_lease_doesnt_renew_it(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        for _ in range(3):  # a recurring job a turn scheduled writes as the session, but carries no lease
            self.clock.now += IDLE - 60
            with execution_frame(origin="scheduled", workspace_id="default",
                                 baggage={session_writes.WRITE_SESSION_KEY: "s1"}):
                try:
                    execute_vfs_save("default", FREE, "free = 6\n")
                except PermissionError:
                    pass
        self.assertFalse(lease_is_live(lid), "only activity renews the lease, and a recurring job's run is not")

    def test_upkeep_writing_in_a_session_doesnt_renew_its_lease(self):
        session_writes.register_session_readonly("default", "s1", [A])
        lid = self.lease()
        with execution_frame(origin="system", workspace_id="default", baggage={session_writes.WRITE_SESSION_KEY: "s1"}), \
                carry_lease(lid):
            self.clock.now += IDLE - 60
            execute_vfs_save("default", FREE, "free = 10\n")
            sync_vfs_barrier("default")
        self.clock.now += 120
        self.assertFalse(lease_is_live(lid), "upkeep is not the session's activity")

    def test_resume_keeps_a_set_a_step_registered_meanwhile(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE + 1
        real = session_writes._print
        stepped = []

        def _print(uri, wid):
            if not stepped:  # a step registers while resume looks at the held files
                stepped.append(1)
                session_writes.register_session_readonly("default", "s1", [B])
            return real(uri, wid)

        with patch.object(session_writes, "_print", side_effect=_print):
            session_writes.resume_session_lease("default", "s1")
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({B}))

    def test_a_held_file_is_looked_at_once_per_hold_not_on_every_step(self):
        session_writes.register_session_readonly("default", "s1", ["vfs://alpha/"])
        looked = []
        real = session_writes._print
        with patch.object(session_writes, "_print", side_effect=lambda uri, wid: (looked.append(uri), real(uri, wid))[1]):
            for _ in range(3):
                session_writes.register_session_readonly("default", "s1", ["vfs://alpha/", A])
        self.assertEqual(looked, [A], "the held folder was looked at when it was first held")


    def test_a_new_instance_looks_at_its_held_files_again(self):
        session_writes.register_session_readonly("default", "s1", [A])
        self.clock.now += IDLE + 1
        self.put("alpha/a.py", "a = 11\n")
        session_writes.register_session_readonly("default", "s1", [A])  # a step after the lapse: a new hold
        self.clock.now += IDLE + 1
        self.assertEqual(session_writes.resume_session_lease("default", "s1"), [], "a.py is as the new hold saw it")



class TestRound3s(_TurnCase):
    """The 3r check's find: the engine's side of turn ownership, through `_execute_agent_turn` with job ids."""

    def next_turn_registers(self):
        session_writes.unregister_session_readonly("default", "s1")  # the person cancels this turn
        with session_writes.session_turn("job_next"):
            session_writes.resume_session_lease("default", "s1")
            session_writes.register_session_readonly("default", "s1", [A, B])  # the next turn runs a step

    def test_a_cancelled_turn_completing_late_leaves_the_next_turns_set(self):
        self.run_turn("s1", registers=(A,), meanwhile=self.next_turn_registers)
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))

    def test_a_cancelled_turn_failing_late_leaves_the_next_turns_set(self):
        self.run_turn("s1", registers=(A,), raises=True, meanwhile=self.next_turn_registers)
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))

    def test_a_turn_that_resumes_a_paused_set_and_fails_before_a_step_ends_it(self):
        self.run_turn("s1", status="paused_for_user", registers=(A,))
        self.run_turn("s1", registers=(), raises=True)
        self.assertIsNone(session_writes.session_readonly("default", "s1"))

    def test_a_turn_that_resumes_a_lapsed_paused_set_and_takes_no_step_ends_it(self):
        self.run_turn("s1", status="paused_for_user", registers=(A,))
        self.clock.now += IDLE + 1
        self.run_turn("s1", registers=())
        self.assertIsNone(session_writes.session_readonly("default", "s1"))

    def test_a_cancel_archive_or_delete_ends_a_turns_paused_set(self):
        self.run_turn("s1", status="paused_for_user", registers=(A,))
        session_writes.unregister_session_readonly("default", "s1")  # no turn: whatever the session holds ends
        self.assertIsNone(session_writes.session_readonly("default", "s1"))


class TestTheBackgrounderIsScheduled(LeaseCase):
    def test_the_upkeep_backgrounder_runs_about_every_minute(self):
        with execution_frame(origin="system", workspace_id="default"):
            hooks.emit("topology_boot_complete", workspace_id="default")
        row = get_connection("workers", workspace_id="default").execute(
            "SELECT ext_name, callback_name, interval_ms FROM jobs WHERE id='upkeep_backgrounder'").fetchone()
        self.assertIsNotNone(row, "no backgrounder schedule")
        self.assertEqual((row["ext_name"], row["callback_name"], row["interval_ms"]), ("agent", "upkeep_backgrounder_task", 60000))


class TestASubmitThatFails(_TurnCase):
    """The owner's pick (12-21): a prompt whose submit fails never ran, so it ends nothing the session holds: a paused
    turn's held files stay held under its lease (and lapse with it, as any paused set does)."""

    def test_a_failed_submit_keeps_a_paused_turns_held_files(self):
        with execution_frame(origin="ui", workspace_id="default"):
            hk.settle_create_session(self.ctx, "s1", "t")
        self.run_turn("s1", status="paused_for_user", registers=(A, B))

        def _submit(manager, task_name, **kwargs):
            if task_name == "agent_turn_task":
                raise RuntimeError("the queue refused the turn")
            return "job_other"

        with patch.object(JobManager, "submit", new=_submit), execution_frame(origin="ui", workspace_id="default"):
            try:
                self.ctx.call("agent.prompt", session_id="s1", prompt="go on", wait=True)
            except Exception:
                pass
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}))
        self.assertFalse(hk.session_ledger.get_session_row(self.ctx, "s1").get("active_job_id"),
                         "the failed submit frees the session for its next prompt")



class TestTheLateTurnEndRace(_TurnCase):
    """Bridge-cut find bc-r3r-O-01 (round 4): a turn's end decided "mine" under the lock but released the lease outside
    it, so a step registered in that gap renewed the same instance, which the release then ended."""

    def test_a_step_registered_while_a_turn_ends_keeps_its_set(self):
        with session_writes.session_turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])
        real_release = akasa_leases.release_lease
        next_step = threading.Thread(target=self.next_step)

        def release_with_a_step_in_the_gap(lease_id, **kw):
            next_step.start()
            next_step.join(timeout=0.5)  # without the fix the step registers here, under the instance being released
            real_release(lease_id, **kw)

        with patch.object(session_writes, "release_lease", release_with_a_step_in_the_gap):
            session_writes.unregister_session_readonly("default", "s1", turn="t1")
        next_step.join(timeout=5)
        self.assertFalse(next_step.is_alive())
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A, B}),
                         "the next step's set is held under a live instance")
        self.assertTrue(lease_is_live(self.lease()))

    def next_step(self):
        with session_writes.session_turn("t2"):
            session_writes.register_session_readonly("default", "s1", [A, B])

    def test_a_turn_end_waits_while_a_turn_resumes(self):
        with session_writes.session_turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])
        real_take, blocked = session_writes._take_lease, []
        ending = threading.Thread(target=session_writes.unregister_session_readonly, args=("default", "s1"), kwargs={"turn": "t1"})

        def take_with_an_end_in_the_gap(wid, sid):
            lease_id = real_take(wid, sid)
            if not ending.is_alive() and not blocked:
                ending.start()
                ending.join(timeout=0.3)
                blocked.append(ending.is_alive())
            return lease_id

        with patch.object(session_writes, "_take_lease", take_with_an_end_in_the_gap):
            session_writes.resume_session_lease("default", "s1", turn="t2")
        ending.join(timeout=5)
        self.assertEqual(blocked, [True], "a turn's end ran inside a resume's lease decision")

    def test_a_turn_end_waits_until_a_new_turns_submit_holds_the_lease(self):
        """The r4 check (Fable): turn_lease took its lease outside the session's lock, so a turn's end between the take
        and the submit's hold ended the instance the new turn then carried. The end now waits for the submit."""
        with session_writes.session_turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])
        ending = threading.Thread(target=session_writes.unregister_session_readonly, args=("default", "s1"), kwargs={"turn": "t1"})
        with session_writes.turn_lease("default", "s1"):
            ending.start()
            ending.join(timeout=0.3)
            self.assertTrue(ending.is_alive(), "the turn's end released the lease before the new turn's submit")
        ending.join(timeout=5)
        self.assertFalse(ending.is_alive())

    def test_a_turn_end_waits_until_an_opened_session_carries_its_lease(self):
        """The recheck (Fable 4): open_write_session resumed, then carried, outside the session's lock, so a turn's end
        in between released the instance and the turn's first write was refused. The end now waits for the carry, and
        not for the session's work."""
        with session_writes.session_turn("t1"):
            session_writes.register_session_readonly("default", "s1", [A])
        real_carry, blocked = session_writes.carry_lease, []
        ending = threading.Thread(target=session_writes.unregister_session_readonly, args=("default", "s1"), kwargs={"turn": "t1"})

        def carry_after_an_end_tries(lease_id):
            if not ending.is_alive() and not blocked:
                ending.start()
                ending.join(timeout=0.3)
                blocked.append(ending.is_alive())
            return real_carry(lease_id)

        with patch.object(session_writes, "carry_lease", carry_after_an_end_tries), execution_frame(origin="ui"):
            with session_writes.open_write_session("s1"):
                ending.join(timeout=5)
                self.assertFalse(ending.is_alive(), "the turn's end waited for the session's work")
        self.assertEqual(blocked, [True], "a turn's end ran between the resume and the carry")

if __name__ == "__main__":
    unittest.main()
