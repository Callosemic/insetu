"""One inSetu session runs one agent turn at a time (Decisions 12-21 05:42; round 3r's find).

Before this fix the stop mark belonged to the session: the next prompt cleared it, so a stopped turn still inside a
model call ran on beside the new one, and a prompt sent while a turn ran started a second one. These run real turns on
akasa's workers; only the routine's body is a stand-in, which stays "inside a model call" until the test lets it out and
then checks for a stop, as the orchestrator does before each node.
"""
import threading
import time
from unittest.mock import patch

import insetu.core.agent.engine_agent as engine_agent
import insetu.core.agent.prompt_entry as prompt_entry
import insetu.core.agent.session_housekeeping as hk
import insetu.core.agent.session_turns as session_turns
import insetu.core.session_writes as session_writes
from akasa.db import apply_declarative_schema
from akasa.leases import lease_is_live
from akasa.workers import start_workers, wait_for_jobs
from insetu.core.llm.engine_llm import LLM_SCHEMA
from insetu.core.sdk import execution_frame, get_current_origin
from tests.unit.bridge_harness import BridgeCase

A = "vfs://alpha/a.py"
B = "vfs://alpha/b.py"
WAIT = 5.0


class _Turns:
    """Stands in for the routine: every run is recorded, and stays in its "model call" until `let_out`."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running, self.most_at_once = {}, {}
        self.started, self.gates, self.stopped_seen, self.ran_as, self.ended = {}, {}, {}, {}, []

    def gate(self, prompt):
        with self.lock:
            return self.gates.setdefault(prompt, threading.Event())

    def start_of(self, prompt):
        with self.lock:
            return self.started.setdefault(prompt, threading.Event())

    def let_out(self, *prompts):
        for prompt in prompts:
            self.gate(prompt).set()

    def let_everyone_out(self):
        with self.lock:
            gates = list(self.gates.values())
        for gate in gates:
            gate.set()

    def __call__(self, ctx, session_id="", user_prompt="", is_cancelled_fn=None, **kw):
        with self.lock:
            self.ran_as[user_prompt] = {"origin": get_current_origin(), **kw}
            self.running[session_id] = self.running.get(session_id, 0) + 1
            self.most_at_once[session_id] = max(self.most_at_once.get(session_id, 0), self.running[session_id])
        self.start_of(user_prompt).set()
        try:
            session_writes.register_session_readonly(ctx.workspace_id, session_id, [A])  # its first step
            self.gate(user_prompt).wait(WAIT * 2)
            time.sleep(0.05)  # no turn is instant, so turns let out together still overlap if they may
            self.stopped_seen[user_prompt] = is_cancelled_fn()
            if self.stopped_seen[user_prompt]:
                raise RuntimeError("Agent turn cancelled by user.")
            session_writes.register_session_readonly(ctx.workspace_id, session_id, [A, B])  # its next step
            return {"status": "done", "response": f"answer to {user_prompt}", "raw_response": f"answer to {user_prompt}"}
        finally:
            with self.lock:
                self.running[session_id] -= 1
                self.ended.append(user_prompt)


class TurnCase(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/a.py", "a = 1\n")
        self.put("alpha/b.py", "b = 1\n")
        session_writes.install()
        self.addCleanup(session_writes.uninstall)
        apply_declarative_schema("agent", engine_agent.AGENT_SCHEMA, "default")
        apply_declarative_schema("llm", LLM_SCHEMA, "default")
        self.ctx = engine_agent.agent_bp.get_context("default")
        for sid in ("s1", "s2"):
            hk.settle_create_session(self.ctx, sid, f"title {sid}")
        self.turns = _Turns()
        routine = patch.object(engine_agent, "execute_declarative_routine", side_effect=self.turns)
        routine.start()
        self.addCleanup(routine.stop)
        start_workers()

    def tearDown(self):
        self.turns.let_everyone_out()  # before the kernel's reset, which waits for its workers
        wait_for_jobs("default", prefix="age_", timeout=WAIT)
        super().tearDown()

    def answer(self, prompt, sid="s1", origin="ui", **payload):
        with execution_frame(origin=origin, workspace_id="default"):
            return self.ctx.call("agent.prompt", session_id=sid, prompt=prompt, wait=False, **payload)

    def send(self, prompt, sid="s1", **payload):
        """The person's prompt: its job's id, or None when it waits or was refused."""
        try:
            return self.answer(prompt, sid, **payload).get("job_id")
        except RuntimeError:
            return None

    def waiting(self, sid="s1"):
        return [p["prompt"] for p in self.state(sid)["waiting"]]

    def state(self, sid="s1"):
        with execution_frame(origin="ui", workspace_id="default"):
            return self.ctx.call("agent.waiting", _method="GET", session_id=sid)

    def stop(self, sid="s1"):
        with execution_frame(origin="ui", workspace_id="default"):
            return self.ctx.call("agent.cancel", session_id=sid)

    def row(self, sid="s1"):
        return hk.session_ledger.get_session_row(self.ctx, sid)

    def said(self, sid="s1"):
        return [(m["role"], m["content"]) for m in hk.session_ledger.list_live_session_messages(self.ctx, sid)]

    def assert_starts(self, prompt):
        self.assertTrue(self.turns.start_of(prompt).wait(WAIT), f"the turn for {prompt!r} never ran")

    def quiet(self):
        """Every turn has ended, the ones that waited included."""
        deadline = time.time() + WAIT
        while time.time() < deadline and any(self.row(sid)["active_job_id"] for sid in ("s1", "s2")):
            time.sleep(0.02)
        self.assertTrue(wait_for_jobs("default", prefix="age_", timeout=WAIT))

    def finish(self, job):
        self.assertTrue(wait_for_jobs("default", job_id=job, timeout=WAIT), "the turn's job never ended")

    def then_send(self, prompt, first, sid="s1"):
        """A prompt sent while `first`'s turn is live waits for it, and starts once it has ended. Returns its job."""
        self.assertEqual(self.answer(prompt, sid)["status"], "waiting")
        time.sleep(0.3)  # long enough for a second turn to start beside the first
        self.assertFalse(self.turns.started.get(prompt, threading.Event()).is_set(),
                         f"{prompt!r} started while the turn for {first!r} was still running")
        self.turns.let_out(first)
        self.assert_starts(prompt)
        return self.row(sid)["active_job_id"]


class TestTwoTurnsNeverOverlap(TurnCase):
    def test_a_prompt_after_a_stop_never_runs_beside_the_stopped_turn(self):
        self.send("first")
        self.assert_starts("first")
        self.stop()
        job = self.then_send("second", "first")
        self.turns.let_out("second")
        self.finish(job)
        self.assertEqual(self.turns.most_at_once["s1"], 1)
        self.assertTrue(self.turns.stopped_seen["first"], "the stopped turn stops at its next check")
        self.assertFalse(self.turns.stopped_seen["second"], "the new turn was never stopped")

    def test_a_prompt_while_a_turn_runs_never_starts_a_second_one(self):
        self.send("first")
        self.assert_starts("first")
        job = self.then_send("second", "first")
        self.turns.let_out("second")
        self.finish(job)
        self.assertEqual(self.turns.most_at_once["s1"], 1)
        self.assertFalse(self.turns.stopped_seen["first"], "nobody stopped the first turn")

    def test_a_prompt_after_a_rewind_never_runs_beside_the_rewound_turn(self):
        self.send("first")
        self.assert_starts("first")
        with execution_frame(origin="ui", workspace_id="default"):
            self.ctx.call("agent.rewind", session_id="s1")
        job = self.then_send("second", "first")
        self.turns.let_out("second")
        self.finish(job)
        self.assertEqual(self.turns.most_at_once["s1"], 1)
        self.assertTrue(self.turns.stopped_seen["first"], "a rewound turn has nothing left to do: it stops")

    def test_prompts_sent_at_the_same_moment_run_one_at_a_time(self):
        prompts = [f"p{n}" for n in range(4)]
        ready = threading.Barrier(len(prompts))

        def _send(prompt):
            ready.wait(WAIT)
            self.send(prompt)

        senders = [threading.Thread(target=_send, args=(p,)) for p in prompts]
        for t in senders:
            t.start()
        for t in senders:
            t.join(WAIT)
        first = self.said()[0][1]
        self.assertEqual(sorted(self.waiting()), sorted(p for p in prompts if p != first))
        rest = "\n\n".join(self.waiting())
        self.turns.let_out(first, rest)
        self.assert_starts(rest)
        self.quiet()
        self.assertEqual(self.turns.most_at_once["s1"], 1)
        self.assertEqual([c for r, c in self.said() if r == "assistant"], [f"answer to {first}", f"answer to {rest}"])


class TestAStoppedTurnStaysStopped(TurnCase):
    def test_a_new_prompt_doesnt_lift_an_older_turns_stop(self):
        self.send("first")
        self.assert_starts("first")
        self.stop()
        self.send("second")
        self.turns.let_out("first", "second")
        self.assertTrue(wait_for_jobs("default", prefix="age_", timeout=WAIT))
        self.assertTrue(self.turns.stopped_seen["first"])

    def test_a_stopped_turns_end_leaves_the_next_turn_alone(self):
        self.send("first")
        self.assert_starts("first")
        self.stop()
        job = self.then_send("second", "first")
        self.assertEqual(self.row()["active_job_id"], job, "the session's live turn is the new one")
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset({A}), "with its own held files")
        self.turns.let_out("second")
        self.finish(job)
        self.assertEqual([m for m in self.said() if m[0] == "assistant"], [("assistant", "answer to second")])
        self.assertIsNone(self.row()["active_job_id"])

    def test_a_stop_with_nothing_running_doesnt_stop_the_next_turn(self):
        self.stop()
        job = self.send("first")
        self.assert_starts("first")
        self.turns.let_out("first")
        self.finish(job)
        self.assertFalse(self.turns.stopped_seen["first"])

    def test_a_stop_reaches_a_turn_that_is_still_queued(self):
        real_record = engine_agent.settle_prompt_submission

        def _stopped_before_its_job(ctx, **kw):
            answer = real_record(ctx, **kw)
            self.stop()  # the prompt is recorded, its job isn't queued yet
            return answer

        with patch.object(engine_agent, "settle_prompt_submission", side_effect=_stopped_before_its_job):
            job = self.send("first")
        self.turns.let_out("first")
        self.finish(job)
        self.assertNotIn("first", self.turns.stopped_seen, "it never runs")
        self.assertIsNone(self.row()["active_job_id"], "and leaves the session free")


class TestTheSessionIsFreeAgain(TurnCase):
    """What must keep working: the rule may never lock a session."""

    def run_one(self, prompt, sid="s1"):
        job = self.send(prompt, sid)
        self.assertIsNotNone(job, f"{prompt!r} was refused, though no turn is live")
        self.assert_starts(prompt)
        self.turns.let_out(prompt)
        self.finish(job)

    def test_after_a_turn_that_finished(self):
        self.run_one("first")
        self.run_one("second")
        self.assertEqual([c for r, c in self.said() if r == "assistant"], ["answer to first", "answer to second"])

    def test_after_a_turn_that_failed(self):
        with patch.object(engine_agent, "execute_declarative_routine", side_effect=RuntimeError("the model is down")):
            self.finish(self.send("first"))
        self.run_one("second")

    def test_after_a_submit_that_failed(self):
        with patch.object(type(self.ctx.jobs), "submit", side_effect=RuntimeError("the queue refused the turn")):
            self.assertIsNone(self.send("first"))
        self.run_one("second")

    def test_after_a_turn_whose_worker_never_called_it(self):
        with patch("akasa.workers.is_extension_enabled", return_value=False):  # dropped by the worker, never started
            self.finish(self.send("first"))
        self.run_one("second")

    def test_after_a_restart_that_left_the_session_marked_busy(self):
        with hk.session_ledger.session_transaction(self.ctx):
            hk.session_ledger.set_session_active_job(self.ctx, "s1", "age_before_the_restart")
        self.run_one("first")

    def test_after_a_paused_turn_the_answer_resumes_it(self):
        paused = {"status": "paused_for_budget", "checkpoint": {"routine_id": "workspace_turn", "user_prompt": "first"}}
        with patch.object(engine_agent, "execute_declarative_routine", return_value=paused):
            self.finish(self.send("first"))
        job = self.send("Resume from budget checkpoint", resume_checkpoint=True)
        self.assertIsNotNone(job, "a paused turn isn't a live one")
        self.assert_starts("first")
        self.turns.let_out("first")
        self.finish(job)

    def test_another_session_runs_beside_it(self):
        self.send("one", "s1")
        self.assert_starts("one")
        other = self.send("two", "s2")
        self.assertIsNotNone(other)
        self.assert_starts("two")
        self.turns.let_out("two", "one")
        self.finish(other)


class TestWaitingPrompts(TurnCase):
    """Decisions 12-22 16:58 ET: what a person sends while a turn runs waits, and goes in as one next turn."""

    def start_first(self):
        job = self.send("first")
        self.assert_starts("first")
        return job

    def test_everything_waiting_goes_in_together_as_one_next_turn(self):
        self.start_first()
        for text in ("one", "two", "three"):
            self.assertEqual(self.answer(text)["status"], "waiting")
        self.assertEqual(self.waiting(), ["one", "two", "three"])
        self.assertEqual(self.said(), [("user", "first")], "a waiting prompt isn't in the chat yet")
        self.turns.let_out("first", "one\n\ntwo\n\nthree")
        self.assert_starts("one\n\ntwo\n\nthree")
        self.quiet()
        self.assertEqual(self.said(), [("user", "first"), ("assistant", "answer to first"), ("user", "one\n\ntwo\n\nthree"),
                                       ("assistant", "answer to one\n\ntwo\n\nthree")])
        self.assertEqual(self.waiting(), [])

    def test_the_turn_that_follows_holds_the_sessions_files_and_lets_go_of_them(self):
        self.start_first()
        self.answer("second")
        self.turns.let_out("first")
        self.assert_starts("second")
        deadline = time.time() + WAIT
        while time.time() < deadline and session_writes.session_readonly("default", "s1") != frozenset([A]):
            time.sleep(0.02)  # until its first step has registered its own set
        self.assertEqual(session_writes.session_readonly("default", "s1"), frozenset([A]))
        lease = session_writes.session_lease_id("default", "s1")
        self.assertTrue(lease_is_live(lease))
        self.turns.let_out("second")
        self.quiet()
        self.assertIsNone(session_writes.session_readonly("default", "s1"))
        self.assertFalse(lease_is_live(lease))

    def test_the_page_can_follow_each_turn(self):
        job = self.start_first()
        self.assertEqual(self.answer("second")["live_job_id"], job)
        self.turns.let_out("first")
        self.finish(job)  # once a turn's job has ended, the one that follows is already the live one
        following = self.state()
        self.assertEqual(following["waiting"], [])
        self.assertNotIn(following["live_job_id"], ("", job))
        self.assert_starts("second")
        self.stop()
        self.assertEqual(self.state(), {"live_job_id": "", "goes_in": "with_next", "waiting": []})
        self.answer("third")
        self.assertEqual({**self.state(), "waiting": self.waiting()}, {"live_job_id": "", "goes_in": "after_stop", "waiting": ["third"]})
        self.stop()
        self.turns.let_out("second")
        self.finish(following["live_job_id"])
        self.assertEqual(self.state(), {"live_job_id": "", "goes_in": "with_next", "waiting": []})

    def test_a_start_that_fails_keeps_the_prompts_waiting_and_the_finished_turns_answer(self):
        job = self.start_first()
        self.answer("second")
        with patch.object(engine_agent, "settle_prompt_submission", side_effect=RuntimeError("the database is locked")):
            self.turns.let_out("first")
            self.finish(job)
        self.assertEqual(self.ctx.jobs.get_status(job)["status"], "completed")
        self.assertEqual(self.said(), [("user", "first"), ("assistant", "answer to first")])
        self.assertEqual(self.waiting(), ["second"])

    def test_a_waiting_prompt_can_be_removed(self):
        self.start_first()
        self.answer("one")
        two = self.answer("two")["waiting_id"]
        with execution_frame(origin="ui", workspace_id="default"):
            answer = self.ctx.call("agent.waiting.remove", session_id="s1", waiting_id=two)
        self.assertEqual([p["prompt"] for p in answer["returned"]], ["two"])
        self.turns.let_out("first", "one")
        self.assert_starts("one")
        self.quiet()
        self.assertNotIn("two", " ".join(c for _r, c in self.said()))

    def test_a_stop_hands_the_waiting_prompts_back_and_what_follows_runs_next(self):
        self.start_first()
        self.answer("one")
        self.answer("two")
        self.assertEqual([p["prompt"] for p in self.stop()["returned"]], ["one", "two"])
        self.assertEqual(self.waiting(), [])
        self.answer("after the stop")
        self.turns.let_out("first", "after the stop")
        self.assert_starts("after the stop")
        self.quiet()
        self.assertEqual(self.said(), [("user", "first"), ("user", "after the stop"), ("assistant", "answer to after the stop")])

    def test_a_stop_alone_starts_nothing(self):
        job = self.start_first()
        self.answer("one")
        self.stop()
        self.turns.let_out("first", "one")
        self.finish(job)
        self.quiet()
        self.assertEqual(self.said(), [("user", "first")])

    def test_a_stopped_turns_late_answer_is_dropped(self):
        """It was past its last check when the person pressed Stop, so it runs to its end."""
        def _past_its_last_check(ctx, **kw):
            return self.turns(ctx, **{**kw, "is_cancelled_fn": lambda: kw["user_prompt"] != "first" and kw["is_cancelled_fn"]()})

        with patch.object(engine_agent, "execute_declarative_routine", side_effect=_past_its_last_check):
            job = self.start_first()
            self.stop()
            self.answer("second")
            self.turns.let_out("first", "second")
            self.finish(job)
            self.assertTrue(self.ctx.jobs.get_status(job)["artifact"]["superseded"])
            self.assert_starts("second")
            self.quiet()
        self.assertEqual(self.said(), [("user", "first"), ("user", "second"), ("assistant", "answer to second")])

    def test_waiting_prompts_end_with_a_deleted_session(self):
        self.start_first()
        self.answer("one")
        with execution_frame(origin="ui", workspace_id="default"):
            self.ctx.call("agent.sessions", _method="DELETE", session_id="s1")
        self.turns.let_out("first", "one")
        self.assertTrue(wait_for_jobs("default", prefix="age_", timeout=WAIT))
        self.assertEqual(hk.session_ledger.list_waiting_prompts(self.ctx, "s1"), [])
        self.assertNotIn("one", self.turns.started)

    def test_the_newest_prompts_files_and_settings_are_used(self):
        self.start_first()
        self.answer("one", attached_files=[A], profile_id="old")
        self.answer("two", attached_files=[B], profile_id="new")
        self.turns.let_out("first", "one\n\ntwo")
        self.assert_starts("one\n\ntwo")
        self.quiet()
        ran = self.turns.ran_as["one\n\ntwo"]
        self.assertEqual((ran["attached_files"], ran["inputs"]["profile_id"]), ([B], "new"))


class TestWhereWaitingPromptsDontGoInByThemselves(TurnCase):
    """The three rules put to the owner on 12-22 16:59 ET."""

    def run_out(self, *prompts):
        self.turns.let_out(*prompts)
        for prompt in prompts:
            self.assert_starts(prompt)
        self.quiet()

    def hold(self, *prompts, ends=None):
        """A first turn that fails (or ends as `ends`) while these prompts wait. They still wait after it."""
        inside, leave = threading.Event(), threading.Event()

        def _first(*_a, **_kw):
            inside.set()
            leave.wait(WAIT)
            if ends is None:
                raise RuntimeError("the model is down")
            return ends

        with patch.object(engine_agent, "execute_declarative_routine", side_effect=_first):
            job = self.send("first")
            self.assertTrue(inside.wait(WAIT))
            for prompt in prompts:
                self.assertEqual(self.answer(prompt)["status"], "waiting")
            leave.set()
            self.finish(job)
        self.assertEqual(self.waiting(), list(prompts))
        self.assertEqual(self.state()["goes_in"], "with_next")

    # 1. A turn that fails or pauses starts nothing.

    def test_after_a_failed_turn_they_go_with_the_next_prompt(self):
        self.hold("one", "two")
        self.assertIsNotNone(self.send("three"))
        self.run_out("one\n\ntwo\n\nthree")
        self.assertEqual(self.waiting(), [])

    def test_after_a_paused_turn_its_answer_goes_first(self):
        self.hold("one", ends={"status": "paused_for_budget", "checkpoint": {"routine_id": "workspace_turn", "user_prompt": "first"}})
        self.assertIsNotNone(self.send("Resume from budget checkpoint", resume_checkpoint=True))
        self.assert_starts("first")
        self.assertEqual(self.waiting(), ["one"])
        self.run_out("first", "one")

    def test_an_answer_to_a_paused_turn_never_waits(self):
        self.send("first")
        self.assert_starts("first")
        with self.assertRaisesRegex(RuntimeError, "still running a turn"):
            self.answer("Resume from budget checkpoint", resume_checkpoint=True)
        self.assertEqual(self.waiting(), [])

    # 2. Prompts sent under different commands are different turns.

    def test_each_command_gets_its_own_turn(self):
        self.send("first")
        self.assert_starts("first")
        for text, mode in (("one", "auto"), ("two", "auto"), ("three", "plan"), ("four", "auto")):
            self.answer(text, mode=mode)
        self.run_out("first", "one\n\ntwo", "three", "four")
        self.assertEqual([self.turns.ran_as[p]["mode"] for p in ("one\n\ntwo", "three", "four")], ["auto", "plan", "auto"])

    def test_one_command_spelled_two_ways_is_one_command(self):
        for first, second in (("/plan one", "two"), ("one", "/plan two")):
            with self.subTest(first=first):
                self.turns.started.clear(), self.turns.gates.clear()
                self.send("first")
                self.assert_starts("first")
                self.answer(first, mode="auto" if first.startswith("/") else "plan")
                self.answer(second, mode="auto" if second.startswith("/") else "plan")
                self.assertEqual([(p["prompt"], p["mode"]) for p in self.state()["waiting"]], [("one", "plan"), ("two", "plan")])
                self.run_out("first", "one\n\ntwo")
                self.assertEqual(self.turns.ran_as["one\n\ntwo"]["mode"], "plan")

    def test_a_message_that_only_looks_like_a_command_is_a_message(self):
        self.send("first")
        self.assert_starts("first")
        for text in ("look at this", "/etc/nginx/nginx.conf", "/deploy-now"):
            self.answer(text)
        self.run_out("first", "look at this\n\n/etc/nginx/nginx.conf\n\n/deploy-now")

    def test_a_command_sent_alone_adds_no_words(self):
        page = {"mode": "user", "routine_id": "test"}  # as the chat sends a picked routine
        for sent, shown, mode, ran in (
            ([("/plan", {}), ("/plan do it", {})], ["/plan", "do it"], "plan", "do it"),
            ([("one", {"mode": "plan"}), ("/plan", {})], ["one", "/plan"], "plan", "one"),
            ([("/test", page), ("only the fast ones", page)], ["/test", "only the fast ones"], "user", "only the fast ones"),
            ([("/test", page), ("/test", page)], ["/test", "/test"], "user", "test"),
            ([("/plan", {"mode": "plan"}), ("do it", {"mode": "plan"})], ["/plan", "do it"], "plan", "do it"),
            ([("", page), ("quickly", page)], ["/test", "quickly"], "user", "quickly"),
        ):
            with self.subTest(sent=sent):
                self.turns.started.clear(), self.turns.gates.clear()
                self.send("first")
                self.assert_starts("first")
                for text, fields in sent:
                    self.answer(text, **fields)
                self.assertEqual([(p["prompt"], p["mode"]) for p in self.state()["waiting"]], [(text, mode) for text in shown])
                self.run_out("first", ran)
                self.assertEqual(self.turns.ran_as[ran]["routine_id"], "test" if mode == "user" else "workspace_turn")
                if mode == "plan":
                    self.assertEqual(self.turns.ran_as[ran]["mode"], "plan")

    def test_a_routine_typed_by_its_slash_name_is_the_one_picked_by_its_id(self):
        self.send("first")
        self.assert_starts("first")
        self.answer("/scout one")
        self.answer("two", mode="user", routine_id="scout_context")
        self.run_out("first", "one\n\ntwo")

    def test_unknown_commands_are_kept_apart(self):
        self.send("first")
        self.assert_starts("first")
        self.answer("/user:nosuch")
        self.answer("/user:other")
        self.run_out("first", "nosuch", "other")

    def test_a_routines_own_modes_are_different_commands(self):
        real = prompt_entry.load_routine_definition

        def _with_modes(ctx, routine_id):
            return {**real(ctx, routine_id), "modes": {"fast": {}, "slow": {}}}

        self.send("first")
        self.assert_starts("first")
        with patch.object(prompt_entry, "load_routine_definition", side_effect=_with_modes):
            self.answer("/slow one", routine_id="test")
            self.answer("/fast two", routine_id="test")
            self.assertEqual([p["mode"] for p in self.state()["waiting"]], ["slow", "fast"])
            self.run_out("first", "one", "two")

    def test_a_scoped_command_keeps_its_scope(self):
        self.send("first")
        self.assert_starts("first")
        self.answer("/test:fast one")
        self.answer("/test:fast two")
        self.run_out("first", "one\n\ntwo")
        self.assertEqual(self.turns.ran_as["one\n\ntwo"]["inputs"]["target"], "fast")

    # 3. Only a person's prompts wait.

    def test_only_a_person_can_read_or_remove_them(self):
        self.hold("one")
        for origin in ("mcp", "routine", "system"):
            for call in (lambda: self.ctx.call("agent.waiting", _method="GET", session_id="s1"),
                         lambda: self.ctx.call("agent.waiting.remove", session_id="s1", waiting_id=self.waiting_id)):
                self.waiting_id = self.state()["waiting"][0]["waiting_id"]
                with self.subTest(origin=origin), self.assertRaises(Exception), execution_frame(origin=origin, workspace_id="default"):
                    call()
        self.assertEqual(self.waiting(), ["one"])

    def test_a_machines_prompt_to_a_busy_session_is_refused(self):
        self.send("first")
        self.assert_starts("first")
        for origin in ("mcp", "routine", "system"):
            with self.subTest(origin=origin), self.assertRaisesRegex(RuntimeError, "Only a person's message can wait"):
                self.answer("from a machine", origin=origin)
        self.assertEqual(self.waiting(), [])

    def test_a_machines_prompt_never_joins_a_persons(self):
        self.hold("one")
        for mode in ("auto", "plan"):
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, "Only a person's message can wait"):
                self.answer("from a machine", origin="routine", mode=mode)
        self.assertEqual(self.waiting(), ["one"])

    def test_a_machines_prompt_to_a_free_session_runs_as_the_machine(self):
        job = self.answer("from a machine", origin="routine")["job_id"]
        self.assert_starts("from a machine")
        self.answer("from the person")
        self.run_out("from a machine", "from the person")
        self.finish(job)
        self.assertEqual([self.turns.ran_as[p]["origin"] for p in ("from a machine", "from the person")], ["routine", "ui"])

    def test_a_machines_stop_leaves_them_waiting(self):
        job = self.send("first")
        self.assert_starts("first")
        self.answer("one")
        with execution_frame(origin="routine", workspace_id="default"):
            self.assertEqual(self.ctx.call("agent.cancel", session_id="s1")["returned"], [])
        self.turns.let_out("first")
        self.finish(job)
        self.assertEqual((self.waiting(), self.state()["goes_in"]), (["one"], "with_next"))


class TestNothingIsLostOrRunTwice(TurnCase):
    """One write fails, at each point where a prompt changes hands."""

    LOCKED = RuntimeError("the database is locked")

    def start_with_waiting(self, *prompts):
        job = self.send("first")
        self.assert_starts("first")
        for prompt in prompts:
            self.answer(prompt)
        return job

    def test_a_prompt_stops_waiting_as_it_is_recorded(self):
        """Its message and its waiting row change in one transaction: with either write failing, it only waits."""
        for write in ("delete_waiting_prompts", "append_session_message"):
            with self.subTest(write=write):
                sid = "s1" if write.startswith("delete") else "s2"
                job = self.send("first", sid)
                self.assert_starts("first")
                self.answer("second", sid)
                real, failed = getattr(hk.session_ledger, write), []

                def _fails_once(ctx, session_id, *args, **kw):
                    if not failed and (write.startswith("delete") or "second" in args):
                        failed.append(write)
                        raise self.LOCKED
                    return real(ctx, session_id, *args, **kw)

                with patch.object(hk.session_ledger, write, side_effect=_fails_once):
                    self.turns.let_out("first")
                    self.finish(job)
                self.assertEqual(failed, [write])
                self.assertEqual((self.waiting(sid), [c for r, c in self.said(sid) if r == "user"]), (["second"], ["first"]))
                self.turns.let_out("second\n\nthird")
                self.send("third", sid)
                self.assert_starts("second\n\nthird")
                self.quiet()
                self.assertEqual([c for r, c in self.said(sid) if r == "user"], ["first", "second\n\nthird"])
                self.turns.started.clear(), self.turns.gates.clear()

    def test_a_turn_that_cant_be_queued_leaves_its_prompt_in_the_chat(self):
        for queue in ({"side_effect": RuntimeError("refused")}, {"return_value": False}):  # False: inSetu is shutting down
            with self.subTest(queue=queue):
                self.turns.started.clear(), self.turns.gates.clear()
                before = len(self.said())
                job = self.start_with_waiting("second")
                with patch.object(type(self.ctx.jobs), "submit", **queue):
                    self.turns.let_out("first")
                    self.finish(job)
                self.assertEqual(self.ctx.jobs.get_status(job)["status"], "completed")
                self.assertEqual([c for _r, c in self.said()][before:], ["first", "answer to first", "second"])
                self.assertEqual(self.state(), {"live_job_id": "", "goes_in": "with_next", "waiting": []})

    def test_a_finished_turn_stays_finished_when_what_waits_cant_be_read(self):
        job = self.start_with_waiting("second")
        with patch("insetu.core.agent.session_turns.session_ledger.list_waiting_prompts", side_effect=self.LOCKED):
            self.turns.let_out("first")
            self.finish(job)
        self.assertEqual(self.ctx.jobs.get_status(job)["status"], "completed")
        self.assertEqual(self.waiting(), ["second"])

    def test_a_stop_that_fails_keeps_them_waiting(self):
        self.start_with_waiting("second")
        with patch.object(engine_agent, "settle_cancel_turn", side_effect=self.LOCKED), self.assertRaises(RuntimeError):
            self.stop()
        self.assertEqual(self.waiting(), ["second"])
        self.assertEqual([p["prompt"] for p in self.stop()["returned"]], ["second"])

    def test_a_stop_settles_before_the_next_turn_can_start(self):
        """Else its last write would clear what the next turn has set."""
        self.start_with_waiting()
        settling, go_on = threading.Event(), threading.Event()
        real = engine_agent.settle_cancel_turn

        def _slow(ctx, session_id):
            settling.set()
            go_on.wait(WAIT)
            real(ctx, session_id)

        with patch.object(engine_agent, "settle_cancel_turn", side_effect=_slow):
            stop = threading.Thread(target=self.stop)
            stop.start()
            self.assertTrue(settling.wait(WAIT))
            self.turns.let_out("first")
            sent = threading.Thread(target=self.answer, args=("second",))
            sent.start()
            self.assertFalse(self.turns.start_of("second").wait(0.3), "the next turn started before the stop had settled")
            go_on.set()
            stop.join(WAIT)
            sent.join(WAIT)
        self.assert_starts("second")
        self.assertEqual(self.row()["active_job_id"], self.state()["live_job_id"])

    def test_a_look_never_falls_between_two_turns(self):
        """While the next turn is starting, nothing is live and its prompt still waits: the page would stop following."""
        self.start_with_waiting("second")
        starting, go_on, looks = threading.Event(), threading.Event(), []
        real = engine_agent.settle_prompt_submission

        def _slow(*args, **kw):
            starting.set()
            go_on.wait(WAIT)
            return real(*args, **kw)

        with patch.object(engine_agent, "settle_prompt_submission", side_effect=_slow):
            self.turns.let_out("first")
            self.assertTrue(starting.wait(WAIT))
            look = threading.Thread(target=lambda: looks.append(self.state()))
            look.start()
            look.join(0.3)
            go_on.set()
            look.join(WAIT)
        self.assertTrue(looks[0]["live_job_id"])
        self.assertEqual(looks[0]["waiting"], [])

    def test_a_prompt_between_a_rewind_and_its_stop_runs_next(self):
        self.start_with_waiting()
        self.turns.let_out("second")
        for ends_first in (False, True):
            with self.subTest(ends_first=ends_first):
                self.rewind_with_a_prompt_in_between(ends_first)

    def rewind_with_a_prompt_in_between(self, ends_first):
        if ends_first:
            self.quiet()
            self.turns.started.clear(), self.turns.gates.clear()
            self.start_with_waiting()
        real = engine_agent.stop_rewound_turns

        def _sent_first(ctx, session_id):
            job = self.state()["live_job_id"]
            self.answer("second")
            if ends_first:
                self.turns.let_out("first")
                self.finish(job)
            real(ctx, session_id)

        with patch.object(engine_agent, "stop_rewound_turns", side_effect=_sent_first), execution_frame(origin="ui", workspace_id="default"):
            self.ctx.call("agent.rewind", session_id="s1")
        self.turns.let_out("first", "second")
        self.assert_starts("second")

    def test_a_prompt_refused_behind_what_waits_doesnt_wait_too(self):
        with hk.session_ledger.session_transaction(self.ctx):
            hk.session_ledger.add_waiting_prompt(self.ctx, "s1", "w1", "held", '{"mode": "auto", "routine_id": "workspace_turn", "scope": ""}', '{"session_id": "s1", "prompt": "held"}', "ui", 1.0)
        with patch.object(engine_agent, "settle_prompt_submission", side_effect=self.LOCKED), self.assertRaises(RuntimeError):
            self.answer("mine")
        self.assertEqual(self.waiting(), ["held"])

    def test_a_deleted_sessions_next_turn_never_starts(self):
        """A delete waits for a turn that is starting, and a prompt to a deleted session is refused as not found."""
        self.start_with_waiting()
        deleted = threading.Event()

        def _delete():
            with execution_frame(origin="ui", workspace_id="default"):
                self.ctx.call("agent.sessions", _method="DELETE", session_id="s1")
            deleted.set()

        with session_turns.admission("default", "s1"):
            thread = threading.Thread(target=_delete)
            thread.start()
            self.assertFalse(deleted.wait(0.3))
        thread.join(WAIT)
        with self.assertRaisesRegex(RuntimeError, "not found"):
            self.answer("second")
