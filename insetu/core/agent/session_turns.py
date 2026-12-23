"""
insetu.core.agent.session_turns
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
A session runs one agent turn at a time (ADR 0115). This module knows which turns a session has, and holds the prompts
a person sends while one is running until it ends.

**A turn** is one `agent_turn_task` job, known by its job's id. It is live from when its prompt is admitted until its
worker is done with the session (`finish_turn`), or akasa's thread is done with its job if the worker never ran it. Its
row says nothing about that: a stopped turn's row is closed at once, while its thread is still inside a model call.
All of it is kept in memory, so a restart never leaves a session busy.

**A stop** belongs to a turn, never to its session: nothing sent later lifts it. A stopped turn ends at its next check
and is void: whatever it still finishes is not recorded on the session (`turn_is_void`), as for a rewound prompt.

**A waiting prompt** is one a person sent while a turn was live. It is kept in the agent database, outside the chat,
until its own turn records it. When a turn completes, the waiting prompts sent under the first one's command go in
together, as one message and one turn. A turn that failed or paused starts nothing: they stay waiting, and go with the
person's next prompt. A person's stop hands them back; what is sent after the stop waits for the stopped turn to end,
and then runs. A machine's prompt never waits and never joins a person's, so it never runs with a person's authority:
it is refused while a turn is live or a person's prompts wait.
"""

import contextlib
import itertools
import json
import threading
import time
import traceback
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from insetu.core.agent import session_ledger
from insetu.core.agent.session_errors import SessionActionError
from insetu.core.sdk import execution_frame, get_current_origin, hooks, job_thread_runs, origin_class, register_state_reset

_LOCK = threading.Lock()


@dataclass
class _Turn:
    job_id: str
    queued: bool = False  # akasa has its job; until then it is live by its admission
    message_id: str = ""  # the prompt it answers
    finished: bool = False
    stopped: bool = False
    asked_after_stop: bool = False  # the person sent a prompt since the stop: it runs once this turn has ended


_TURNS: Dict[Tuple[str, str], _Turn] = {}  # each (workspace, session)'s latest turn, until it is seen to have ended
_ADMISSIONS: Dict[Tuple[str, str], "threading.RLock"] = {}


def _reset_state() -> None:
    with _LOCK:
        _TURNS.clear()
        _ADMISSIONS.clear()


register_state_reset(_reset_state)


def admission(workspace_id: str, session_id: str) -> "threading.RLock":
    """The session's admission lock: whether a prompt starts, waits, is handed back or follows a turn's end is decided
    under it, one prompt, stop or turn end at a time."""
    with _LOCK:
        return _ADMISSIONS.setdefault((workspace_id, session_id), threading.RLock())


def _live(workspace_id: str, session_id: str) -> Optional[_Turn]:
    """The session's live turn, if it has one. Called under _LOCK."""
    turn = _TURNS.get((workspace_id, session_id))
    if turn is not None and (turn.finished or (turn.queued and not job_thread_runs(workspace_id, turn.job_id))):
        del _TURNS[(workspace_id, session_id)]
        return None
    return turn


@contextlib.contextmanager
def start_turn(workspace_id: str, session_id: str, job_id: str) -> Iterator[_Turn]:
    """Around the recording and the submit of a turn: it is the session's from here, so a stop reaches it before a
    thread has it. One that fails to start has no job, so it is over at once."""
    turn = _Turn(job_id)
    with _LOCK:
        _TURNS[(workspace_id, session_id)] = turn
    try:
        yield turn
    finally:
        turn.queued = True


def stop_rewound_turns(ctx, session_id: str) -> None:
    """After a rewind: a live turn whose prompt it superseded has nothing left to do, so it is stopped."""
    with _LOCK:
        turn = _live(ctx.workspace_id, session_id)
    if turn is not None and session_ledger.is_message_superseded(ctx, turn.message_id):
        turn.stopped = True


def turn_stopped(workspace_id: str, job_id: str) -> bool:
    """Whether that turn was stopped (False for a job that is no session's live turn)."""
    with _LOCK:
        return any(turn.stopped for (wid, _sid), turn in _TURNS.items() if wid == workspace_id and turn.job_id == job_id)


def turn_is_void(ctx, turn_message_id: str) -> bool:
    """Whether the turn this runs in may record nothing on its session: it was stopped, or its prompt was rewound. Read
    inside the settlement's transaction, so a prompt recorded after a stop never gets the stopped turn's answer."""
    return turn_stopped(ctx.workspace_id, str(ctx.jobs.current_job_id or "")) or session_ledger.is_message_superseded(ctx, turn_message_id)


# --- Waiting prompts ---

def _sent(row: Dict[str, Any]) -> str:
    """A waiting prompt as it was sent, its slash command included."""
    return str(json.loads(row["payload_json"]).get("prompt") or "").strip()


def waiting_prompts(ctx, session_id: str) -> List[Dict[str, Any]]:
    """The session's waiting prompts, oldest first: each one's words (a command sent alone: its name), and the command it
    runs under."""
    rows = [(r, json.loads(r["command_json"])) for r in session_ledger.list_waiting_prompts(ctx, session_id)]
    return [{"waiting_id": r["waiting_id"], "prompt": r["words"] or _sent(r) or f"/{command['routine_id']}", "mode": command["mode"], "routine_id": command["routine_id"],
             "scope": command["scope"], "sent_at": r["sent_at"]} for r, command in rows]


def turn_state(ctx, session_id: str) -> Dict[str, Any]:
    """What the page follows: the job of the session's live turn ("" when none, or only a stopped one), the prompts that
    wait, and when they go in: `after_turn`, `after_stop` (once the stopped turn has ended) or `with_next` (the
    person's next prompt). Never read between one turn's end and the next one's start."""
    with admission(ctx.workspace_id, session_id):
        with _LOCK:
            turn = _live(ctx.workspace_id, session_id)
        running = turn is not None and not turn.stopped
        goes_in = "after_turn" if running else "after_stop" if turn is not None and turn.asked_after_stop else "with_next"
        return {"live_job_id": turn.job_id if running else "", "goes_in": goes_in, "waiting": waiting_prompts(ctx, session_id)}


def take_back(ctx, session_id: str, waiting_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Hands waiting prompts back to the person (one, or all of them): they wait no longer, and are returned."""
    with admission(ctx.workspace_id, session_id):
        taken = [p for p in waiting_prompts(ctx, session_id) if waiting_id is None or p["waiting_id"] == waiting_id]
        if taken:
            with session_ledger.session_transaction(ctx):
                session_ledger.delete_waiting_prompts(ctx, session_id, [p["waiting_id"] for p in taken])
        return taken


def stop_session(ctx, session_id: str, settle: Callable[[str], None]) -> List[Dict[str, Any]]:
    """Stops the session's live turn, which ends at its next check. `settle(job_id)` records the stop ("" when no turn is
    live) before another turn can start. Returns a person's waiting prompts to them, last, so an error before it leaves
    them waiting; a machine's stop leaves them too."""
    with admission(ctx.workspace_id, session_id):
        with _LOCK:
            turn = _live(ctx.workspace_id, session_id)
            if turn is not None:
                turn.stopped = True
        settle(turn.job_id if turn is not None else "")
        return take_back(ctx, session_id) if origin_class(get_current_origin()) == "human" else []


# How a turn starts: the prompt's payload, and the waiting prompts its message takes in (deleted as it is recorded).
Start = Callable[[Dict[str, Any], List[str]], Dict[str, Any]]


def admit(ctx, session_id: str, words: str, command: Dict[str, Any], payload: Dict[str, Any], *, resumes: bool, start: Start) -> Dict[str, Any]:
    """A prompt arrives: it starts its turn (`start`, whose answer is returned) or waits for the live one. `words` are
    what it says besides `command`, which it runs under; `resumes`: it answers a paused turn, so it can't wait for another."""
    with admission(ctx.workspace_id, session_id):
        with _LOCK:
            live = _live(ctx.workspace_id, session_id)
        held = session_ledger.list_waiting_prompts(ctx, session_id)
        if live is not None and resumes:
            raise SessionActionError("This session is still running a turn. Send this again once it has ended.", status_code=409)
        if (live is not None or held) and origin_class(get_current_origin()) != "human":
            raise SessionActionError("This session is running a turn, or a person's messages wait on it. Only a person's message can wait.", status_code=409)
        if resumes or not (live or held):
            return start(payload, [])
        waiting_id = f"wait_{uuid.uuid4().hex[:12]}"
        with session_ledger.session_transaction(ctx):
            session_ledger.add_waiting_prompt(ctx, session_id, waiting_id, words, json.dumps(command, sort_keys=True),
                                              json.dumps(payload), str(get_current_origin() or ""), time.time())
        if live is not None:
            stopped = live.stopped or session_ledger.is_message_superseded(ctx, live.message_id)  # a rewind stops it next
            live.asked_after_stop = live.asked_after_stop or stopped
            return {"status": "waiting", "waiting_id": waiting_id, **turn_state(ctx, session_id)}
        try:
            return _start_waiting(ctx, session_id, start)
        except Exception:
            with session_ledger.session_transaction(ctx):  # refused with its error, so it doesn't wait as well
                session_ledger.delete_waiting_prompts(ctx, session_id, [waiting_id])
            raise


def _start_waiting(ctx, session_id: str, start: Start) -> Dict[str, Any]:
    """Starts the next waiting turn: the first prompt, and those right behind it sent under the same command, as one
    message with the newest one's files and settings. Under the admission lock, with no turn live and a prompt waiting."""
    rows = session_ledger.list_waiting_prompts(ctx, session_id)
    group = list(itertools.takewhile(lambda r: r["command_json"] == rows[0]["command_json"], rows))
    first, newest = json.loads(group[0]["payload_json"]), json.loads(group[-1]["payload_json"])
    # The first one spells the command they share, in its fields or its slash command; then come everyone's words.
    spelled = {key: first.get(key) for key in json.loads(rows[0]["command_json"])}
    slash = _sent(group[0]).partition(" ")[0] if _sent(group[0]) != group[0]["words"] else ""
    words = "\n\n".join(r["words"] for r in group if r["words"])
    payload = {**newest, **spelled, "prompt": f"{slash} {words}".strip()}
    with execution_frame(origin=group[0]["origin"]):  # whoever sent them, not whoever started the turn that just ended
        return start(payload, [r["waiting_id"] for r in group])


def finish_turn(ctx, session_id: str, job_id: str, *, completed: bool, start: Start) -> None:
    """The turn's worker is done with the session. Starts the next waiting turn when this one completed, or was stopped
    and the person has sent a prompt since."""
    with admission(ctx.workspace_id, session_id):
        with _LOCK:
            turn = _TURNS.get((ctx.workspace_id, session_id))
            if turn is not None and turn.job_id == job_id:
                turn.finished = True
                completed = turn.asked_after_stop or (completed and not turn.stopped)
            goes_on = completed and _live(ctx.workspace_id, session_id) is None
        try:
            if goes_on and session_ledger.list_waiting_prompts(ctx, session_id):
                _start_waiting(ctx, session_id, start)
        except Exception as exc:  # this turn ended all the same: its own result stands
            hooks.emit_system_error(source="Agent:waiting_prompts", error_type=type(exc).__name__, workspace_id=ctx.workspace_id,
                                    message=f"The messages waiting on session '{session_id}' couldn't start their turn: {exc}. Those not in the chat yet go with your next message.",
                                    traceback=traceback.format_exc(), payload=json.dumps({"session_id": session_id}))
