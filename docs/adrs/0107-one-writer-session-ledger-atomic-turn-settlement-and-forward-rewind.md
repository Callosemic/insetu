# ADR 0107: One Writer per Session Table, Atomic Turn Settlement, and Forward Rewind

* **Status:** Accepted
* **Date:** 2026-11-27
* **Deciders:** The Architect
* **Related plans:** `docs/plans/2026-11-14-greenfield-agent-compute-contract-and-envelope-unification.md` (Sprint 7), `docs/plans/agent-briefs/gemini_agent_harness_and_rag_lane.md` (Sprints A2.9 and A2.10)
* **Refines:** ADR 0105 (dual-track session ledger) and ADR 0106 (conversation rewind)

## Context

Before Sprint A2.9, `chat_sessions` and `chat_messages` were written from `engine_agent.py`, `plan_ledger.py` and `session_ledger.py`. One completed turn committed up to three separate transactions, so a failure between them left the plan, the message log and the session row disagreeing. `next_session_seq` read a number and wrote it back, so two appends at once could share a `seq`. Rewinding deleted every message from the target onward, which broke the message-log rule that a `message_id` and a `seq` each mean one message for life.

## Decision

1. **Layers.** `engine_agent.py` (routes and workers) calls `turn_settlement.py` (one function per outcome, no SQL), which composes `session_ledger.py` (the only SQL writer of the two tables) and `plan_ledger.py` (plan reductions and plan-file projections, no SQL); both use `working_set.py` (pure helpers).
2. **One transaction per settlement, one owner of commits.** `session_ledger.session_transaction(ctx)` runs `BEGIN IMMEDIATE`, commits on success and rolls back on error. It raises if the connection already has an open transaction rather than committing or rolling back someone else's work, and settlements never nest a second `BEGIN`. Every writer inside it uses `ctx.db.execute()`: the `ctx.db` wrapper's `delete`, `update` and `insert_or_replace` commit internally and would end the transaction early.
3. **Sequence numbers** are allocated in one `UPDATE` inside the settlement; reads order by `seq`.
4. **Across stores.** A plan file is a projection: ticks run after the commit, with `active_plan_json` authoritative, and a failed tick is re-applied by the next settlement. Creating a plan file writes the file before committing the pointer. A bridge commit (disk and `bridge.db`) is authoritative and comes first; the session records it in one agent-database transaction; affinity edges follow as best-effort; a session that missed a bridge commit settles it on its next load. Until `bridge_ledger` rows carry the session's id, that recovery matches by the active step's files and can claim a commit made outside the session (logged as the next follow-up).
5. **Forward rewind.** Deleting a message, or rewinding to it, brings the session back to its state before that message as the newest entry in the ledger: the messages from there on are marked superseded and stay addressable by `msg://`; no message row is deleted except when a whole session is deleted. A rewind also restores the composer; a delete does not. Files on disk are never reverted by either. A2.9 shipped an interim delete (remove the row, keep the state); A2.10 replaces it with this rule before any release.
6. **Enforcement.** `SESSION_TABLE_SINGLE_WRITER` (writes to the two tables only in `session_ledger.py`, including f-strings, concatenations and wrapper calls) and `SESSION_COMMIT_SINGLE_OWNER` (no agent-database commit, and no committing wrapper call, outside `session_transaction`). A2.10 adds the read half: reads of `chat_messages` only through `session_ledger.py`.

## Consequences

- Every turn outcome (completed, paused, ingested reply, undo, committed transaction, plan action, prompt submission, delete) is atomic within `agent.db`.
- Concurrent appends to one session get distinct, consecutive `seq` numbers.
- The ledger only grows: a rewind or a delete never destroys conversation history, so memory built on the ledger (`docs/plans/2026-11-12-memory-and-conversation-ledger.md`) can rely on it.
- Follow-ups: `bridge_ledger.session_id` for exact missed-commit recovery; lifting `session_transaction` into akasa as a ring-1 transaction primitive; moving LLM compaction off the turn's start.
