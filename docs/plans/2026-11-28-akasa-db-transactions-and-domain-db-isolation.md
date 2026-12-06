---
tier: "epic"
title: "Plan: Ring-1 akasa.db Transactions, Declarative Views & Generalized Domain DB Isolation"
description: "Lifts session_transaction into akasa.db.DatabaseWrapper.transaction(), retires auto-committing DB wrappers, stamps ExecutionFrame session_id onto bridge_ledger, and replaces per-table agent fitness rules with generalized DOMAIN_DB_ISOLATION, BARE_DB_COMMIT_RATCHET, and NO_INTRA_PACKAGE_IMPORT_CYCLES."
status: "planned"
repo: insetu
created_at: "2026-11-28"
coordinates_with:
  - "2026-11-14-greenfield-agent-compute-contract-and-envelope-unification.md"
  - "2026-11-12-memory-and-conversation-ledger.md"
  - "2026-11-09-mddb-and-tracker-streamlining.md"
tags: [plan, akasa, db, transactions, isolation, bridge, fitness, tech-debt]
---

# Plan: Ring-1 `akasa.db` Transactions, Declarative Views & Generalized Domain DB Isolation

## 1. Context & Why This Plan Exists

Sprints A2.9 and A2.10 (ADR 0107) proved out atomic single-transaction settlements and single-owner SQL access on `agent.db` (`session_ledger.py` + `turn_settlement.py`), but doing so inside Ring 3 surfaced four substrate gaps that span `akasa`, Lane A (`agent`, `gather`, `llm`), and Lane B (`bridge`):

1. **`session_ledger.session_transaction` belongs in Ring 1 (`akasa/db.py`):** Reaching into `ctx.db.conn` to run `BEGIN IMMEDIATE` and checking `raw_conn.in_transaction` is kernel plumbing. Every stateful engine (`bridge`, `mddb`, `agent`) needs the same non-nesting transaction context manager with post-commit `on_commit` callbacks (so `ctx.jobs.submit` and VFS projections never race uncommitted rows).
2. **Auto-committing CRUD wrappers are a transaction hazard:** `DatabaseWrapper.delete()`, `.update()`, and `.insert_or_replace()` commit internally, silently ending an enclosing `BEGIN IMMEDIATE` transaction if called by mistake.
3. **Cross-DB reaches leak table schemas across domains:** `session_ledger.find_unsettled_bridge_commit` queries `bridge.db` directly by active-plan filepaths because `bridge_ledger` does not yet record `session_id` from `ExecutionFrame` baggage, and `msg_lens.py` queries `llm.db`'s `llm_telemetry` directly.
4. **Bespoke per-table fitness rules should generalize:** `SESSION_TABLE_SINGLE_WRITER`, `SESSION_TABLE_SINGLE_READER`, and `SESSION_COMMIT_SINGLE_OWNER` enforce the right architecture for `agent.db`, but should collapse into universal `DOMAIN_DB_ISOLATION` and `BARE_DB_COMMIT_RATCHET` rules covering all databases.

---

## 2. What Gets Deleted

* `session_ledger.session_transaction` and `_get_agent_raw_conn` in `insetu/core/agent/session_ledger.py` (replaced by `ctx.db.transaction(mode="IMMEDIATE", on_commit=...)`).
* `session_ledger.find_unsettled_bridge_commit` (`ctx.get_db("bridge")`) and `get_latest_live_user_message_id` in `session_ledger.py` (replaced by a read-only `bridge` query helper keyed on `bridge_ledger.session_id` and explicit `turn_msg_id` baggage binding).
* Bespoke `SESSION_TABLE_SINGLE_WRITER`, `SESSION_TABLE_SINGLE_READER`, and `SESSION_COMMIT_SINGLE_OWNER` rules in `tests/fitness/rules_python.py` once subsumed by `DOMAIN_DB_ISOLATION` and `BARE_DB_COMMIT_RATCHET`.

---

## 3. Phased Sprints

### Sprint 1: Ring-1 `akasa.db` Transaction Context Manager & Declarative Views (`vfs://akasa/akasa/db.py`)
- [ ] **[S1.T1]** Add `DatabaseWrapper.transaction(mode="IMMEDIATE", on_commit=None)` in `akasa/db.py` and `AkasaHTTPError(status_code, message, payload)` in `akasa/extension.py`:
  - Raises `RuntimeError` if `conn.in_transaction` is already true (refusing silent nesting or implicit commits).
  - Executes `BEGIN <mode>`, commits on clean exit, rolls back on exception, and fires `on_commit` callbacks strictly after `conn.commit()` succeeds.
  - `@bp.route` and `ctx.call` marshal `AkasaHTTPError` at the outer boundary so transactional functions always `raise` on 4xx validation/lookup errors (guaranteeing automatic `ROLLBACK` instead of `(dict, 4xx)` status tuples causing `COMMIT`).
- [ ] **[S1.T2]** Guard `DatabaseWrapper.insert_or_replace()`, `.update()`, and `.delete()` so calling them inside an open transaction does not commit prematurely (or retire their implicit commit in favor of `with db.transaction():`).
- [ ] **[S1.T3]** Extend `apply_declarative_schema` in `akasa/db.py` with `"__views__": [...]` (`CREATE VIEW IF NOT EXISTS ...`) alongside `__constraints__` and `__indexes__`, enabling append-only ledgers (such as `live_chat_messages`) to enforce live-row filtering at the SQLite layer.
- **Verification:** Unit tests in `akasa/tests/` covering `transaction()` commit/rollback, `AkasaHTTPError` rollback + HTTP marshaling, nested `in_transaction` refusal, `on_commit` ordering (not firing on rollback), and idempotent `__views__` migration.

### Sprint 2: Cross-DB Isolation & `bridge_ledger.session_id` Attribution (`insetu` Lane A + Lane B)
- [x] **[S2.T1]** Stamp `session_id` from `get_current_baggage().get("session_id")` onto `bridge_ledger` rows in `insetu/core/bridge/engine_bridge.py` and `bridge_vfs.py` (matching `llm_telemetry.py`).
  - **Done in Lane A's Sprint A2.11 (2026-12-03):** every `bridge_ledger` and `bridge_heal_audit` writer reads `session_id` from the frame's baggage (`get_active_telemetry_session_id`). The column is `TEXT DEFAULT ''`, and akasa's new `_schema_migrations` table records when it was added (or first seen).
- [ ] **[S2.T2]** Expose read-only query helpers on `bridge` (`list_unsettled_session_commits(ctx, session_id, excluded_tx_ids)` — excluding `transaction_id`s recorded on *superseded* `chat_messages` rows so forward-rewinding a committed turn never re-claims `tx_k` onto the restored plan step) and `llm_telemetry` (`list_session_llm_calls(ctx, session_id, ...)`), removing `ctx.get_db("bridge")` from `session_ledger.py`, raw `llm_telemetry` SQL from `msg_lens.py` / `bridge_telemetry.py`, and the legacy `get_latest_live_user_message_id` fallback in `llm_telemetry.py`.
  - **Partly done in Sprint A2.11 (2026-12-03):** the bridge-side reader exists as `bridge_telemetry.find_unsettled_bridge_commit`. It filters by session in SQL, takes untagged rows only when they predate the `_schema_migrations` marker, and fails closed without one, so `session_ledger.py` no longer queries `bridge.db`; heal reads go through `select_session_bridge_heals`. `session_ledger.find_unsettled_bridge_commit` stays as a pass-through until S2.T4.
  - **Still open, do not tick S2.T2 yet:** the exclusion of transactions recorded on superseded `chat_messages` rows. Today the exclusion set is each session's `last_transaction_id` plus the active plan's task ids; whether a rewind resets `last_transaction_id` is not traced (pre-existing issue #60, suspected). Trace it, then a test first: commit a turn, rewind past it, load the session, and assert no `pending_commit_tx` names that commit.
- [ ] **[S2.T3]** Migrate `turn_settlement.py` onto `ctx.db.transaction(mode="IMMEDIATE", on_commit=...)` and delete `session_ledger.session_transaction` and `_get_agent_raw_conn`.
- [ ] **[S2.T4]** Split `bridge_telemetry.py` into a pure bridge leaf (`bridge_ledger_queries.py`: `log_bridge_heal_audit`, `select_session_bridge_heals`, `find_unsettled_bridge_commit`, importing nothing from `agent` or `gather`; `validate_session_id` now lives in `insetu.core.sdk`), and move the session dossier and zip assembly (`build_session_telemetry_files_map`, `compile_ai_telemetry_context`, `build_session_telemetry_zip_payload`) up into the agent (or gather) domain, consuming the leaf, `llm_telemetry` and `session_ledger` downward. This removes the `bridge_telemetry` ↔ `session_ledger` cycle that a function-level import hides today, and the `session_ledger` pass-through goes with it. (From Sprint A2.11's review, 2026-12-03.)
- [ ] **[S2.T5]** Close `testing.db` transaction gap and `testing.run` partial-group hazard (from Sprint A2.12 Part 3, 2026-12-06): migrate `insetu/core/testing/run_ledger.py` onto `ctx.db.transaction(mode="IMMEDIATE")` and handle partial multi-repo `testing.run` groups where a later repository fails after earlier jobs have already started.

### Sprint 3: Generalized Fitness Ratchets (`vfs://insetu/tests/fitness/rules_python.py`)
- [ ] **[S3.T1]** Replace `SESSION_TABLE_SINGLE_WRITER`, `SESSION_TABLE_SINGLE_READER`, and `SESSION_COMMIT_SINGLE_OWNER` with:
  - `DOMAIN_DB_ISOLATION`: SQL targeting `<domain>` tables (and `ctx.get_db("<domain>")` outside `<domain>`) is confined to the owning domain's ledger module.
  - `BARE_DB_COMMIT_RATCHET`: shrinking baseline tracking raw `.commit()` calls outside `DatabaseWrapper.transaction()`, ratcheting down to 0.
  - `NO_INTRA_PACKAGE_IMPORT_CYCLES`: validates acyclic module layering within `insetu/core/*` and `insetu/extensions/*` via `resolve_dag_wavefronts`.
  - `CORE_LAYER_DAG_ISOLATION`: `insetu/core/bridge/*` never imports `insetu.core.agent.*`, the layer direction S2.T4 establishes. Its test plants every import form (from-import, module import, function-level import, alias). (From Sprint A2.11's review, 2026-12-03.)
  - `DOMAIN_DB_ISOLATION` covers `bridge_ledger` and `bridge_heal_audit`, reads included, as `TELEMETRY_DB_DOMAIN_ISOLATION` does for `llm_telemetry`; today nothing stops a raw read of them outside the bridge domain. (Blind review of Sprint A2.11, 2026-12-03.)
- **Done when:** `akasa/db.py` owns transactions and views, zero cross-domain `ctx.get_db(...)` SQL reads remain in `agent/` or `gather/`, all three generalized fitness rules pass with negative unit tests, and the full unit suite is green.
