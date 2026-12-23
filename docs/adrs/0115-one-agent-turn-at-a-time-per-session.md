# ADR 0115: One Agent Turn at a Time per Session

* **Status:** Accepted
* **Date:** 2026-12-22
* **Extends:** ADR 0112 (session-scoped machine writes) and ADR 0114 (one lock per session's lease decisions).

## Context

A session's read-only set, lease and chat all assume one turn at a time. Nothing enforced it. A stop was a mark on the
session, and the next prompt cleared it: a stopped turn still inside a model call lost its stop, ran on beside the new
turn, and could answer the new prompt with the old turn's reply. A prompt sent while a turn ran started a second turn
beside it, stop or no stop.

People also send new observations while a turn works. Refusing them, or stopping the turn for each one, loses either the
words or the work.

## Decision

1. **A turn is its job.** `session_turns.py` keeps each session's live turn in memory, keyed by the job's id, which is
   chosen before the job is queued. The turn is live until its worker has finished with the session, or until akasa has
   no thread for its job. The job's row says nothing about it: a stop closes the row at once, while the thread may still
   wait on a model. A restart leaves no session busy.
2. **A stop belongs to its turn.** Nothing sent later lifts it. A stopped turn is void, as a rewound one is: what it
   still finishes is not recorded on the session. Files it committed before the stop stay in the bridge's history. A
   rewind stops the live turn whose prompt it removed.
3. **A prompt sent during a turn waits.** It is kept in `waiting_prompts`, outside the chat, and can be removed until it
   goes in. When the turn completes, everything waiting goes in together as one message and one turn, with the newest
   prompt's files and settings. Its message and the waiting rows it takes in change in one transaction, so no failure
   loses a prompt or runs it twice. A person's stop hands the waiting prompts back to the composer; a prompt sent after
   the stop waits for the stopped turn to end, and then runs.
4. **Where they don't go in by themselves.** After a turn that failed or paused, waiting prompts stay and go with the
   person's next prompt, because sending them could replace a paused handoff. Prompts sent under different commands are
   different turns: only those right behind the first one, under its command, join it, and a command sent alone adds no
   words. An answer to a paused turn can't
   wait behind another turn, so it is refused while one is live.
5. **Only a person's prompts wait.** A machine's prompt is refused while a turn is live or a person's prompts wait, so it
   never joins them or runs with a person's authority, and a machine's stop leaves them waiting. Only a person can read
   or remove them: they haven't been said yet.
6. **One decision at a time.** Whether a prompt starts, waits, is handed back or follows a turn's end, and what a stop
   writes, is settled under one lock per session, so prompts sent at the same moment can't both start, and a stop's
   last write never lands on the next turn.
7. **The page asks the server.** `GET agent/waiting` says which turn is live, what waits and when it goes in. The chat
   follows the live turn, whichever page started it, and the turn after it, and asks again when an answer is lost.

## Consequences

* A prompt no longer always starts a job: `POST agent/prompt` answers 202 with a `job_id`, or 200 with
  `status: "waiting"`.
* A stop is noticed at the turn's next check, not inside a model call, so a prompt sent after it can wait for that call.
* A next turn that can't be queued leaves its message in the chat unanswered, as any prompt does, and reports a system
  error.
* Reading new messages between a turn's steps is not part of this. It belongs to the agent loop's design.
