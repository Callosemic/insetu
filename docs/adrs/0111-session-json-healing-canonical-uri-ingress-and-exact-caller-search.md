# ADR 0111: Session JSON Snapshot Healing & Quarantine, Canonical URI Ingress Unification, and Exact Caller Search

* **Status:** Accepted
* **Date:** 2026-12-16
* **Extends:** ADR 0106, ADR 0107
* **Sprint:** A2.8 Part 2a
* **Renamed:** `gather.caller_search` is `gather.text_search` since 2026-12-25, because it finds exact text and not calls.

## Context

Sprint A2.8 Part 1 reviews and dogfooding exposed four structural gaps before the Part 2b plan step could land:

1. **Silent Corrupt-JSON Reset & Transaction Swallowing:** Write-side settlements silently substituted empty dicts/lists when `chat_sessions` JSON columns were corrupt or wrong-typed, masking data loss; missing-session or invalid-action failures inside session transactions returned error dicts instead of raising to roll back.
2. **Fragmented URI Normalization & Legacy `InSetuURI.canonicalize()` Drift:** Plan ingress, routine frontmatter, and prompt references used separate ad-hoc calls to `InSetuURI.canonicalize()`, allowing scheme-less paths to silently resolve to unexpected schemes.
3. **Cross-Domain Plan State Mutation:** `insetu/core/gather/` mutated `envelope.active_plan` directly during context expansion and `QUERY_CONTEXT` resolution, coupling Gather to Agent plan state.
4. **No Deterministic Exact Caller Search:** Planning and audit steps lacked a read-only, separator-normalized exact search across pinned repositories (including vendored copies) bounded by model context budgets.

## Decision

### 1. D1 Corrupt Session JSON Healing, Quarantine, and One-Way Session Layering
* Add `session_json_quarantine` to `AGENT_SCHEMA`, governed by `SESSION_TABLE_SINGLE_WRITER` and `SESSION_TABLE_SINGLE_READER` in `session_ledger.py` and deleted atomically with the session in `delete_session_record`.
* Inside write transactions (`session_heal.py`), corrupt or wrong-type `chat_sessions` JSON columns (`working_set_json`, `active_plan_json`, `web_chat_state_json`) restore from the newest parseable assistant-turn `__envelope__` snapshot (respecting explicit `active_plan=None`), quarantine raw bytes in `session_json_quarantine` in the same transaction, and append a `role="event"` (`event_kind="repair"`) notice rendered as a warning banner in `agent_staged_stacks.js`. `token_ledger_json` and derived `compacted_view_json` reset cleanly with a notice and zero LLM calls.
* Read-only paths (`session_views.py`, turn-start pre-reads, handoff builders) heal lazily in memory via `session_json.py` with zero DB writes and zero extra snapshot queries on clean rows.
* Failures inside session transactions (`SessionNotFoundError`, `SessionActionError`, `SessionRewindError`) raise to guarantee atomic rollback.
* Session modules import one way, with no cycles: `session_errors` and `session_json` are leaves; `session_ledger` imports only `session_errors`; `session_heal` and `session_views` import `session_ledger` and `session_json`; `session_rewind` imports `session_ledger`, `session_errors` and `session_heal`; `session_housekeeping` imports `session_ledger` and `session_heal`; `turn_settlement` composes them. `session_ledger` never imports `session_views` (tested).

### 2. Unified Canonical URI Ingress (D2 / D3) & `LEGACY_URI_CANONICALIZE_BAN`
* Plan URI ingress normalizes through `normalize_plan_uri` / `normalize_plan_uris` (`InSetuURI.from_external_input(..., default_scheme="vfs")`), enforcing strict `list`/`tuple` of `str` at ingress (`strict=True`) and tolerant reads on stored rows (`strict=False`).
* `LEGACY_URI_CANONICALIZE_BAN` confines `InSetuURI.canonicalize()` to the four pre-A2 legacy-row readers (`extract_manifest_files`, `reconcile_working_set_ttl`, `_canonicalize_manifest_entry`, `_ensure_favorites_hydrated`).
* **D2 (Routine Frontmatter):** Pure routine grammar moves to `routine_grammar.py`. Routines with scheme-less frontmatter URIs are refused at load/save while remaining listed (`refused=True`) with unambiguous `proposed_fix` findings; fixes apply only via human-only `POST agent/routines/approve_uri_fix` (`audience="human"`, `risk="ui_only"`, `mcp_expose=False`) after verifying `expected_hash`, rejecting control characters, and recomputing the proposal before committing through `bridge.sync`.
* **D3 (Prompt References):** Typed prompt slots resolve through `insetu/core/prompts/prompt_uri.py::resolve_prompt_uri`, refusing traversal, absolute paths, and unsupported schemes.

### 3. Read-Only Gather Plan Discovery & Shared Run-Pin Mounting
* `expand_scouted_working_set_targets` and `resolve_envelope_query_directives` never mutate `envelope.active_plan`; they return structured plan/read discoveries applied by `plan_ledger.apply_gather_plan_discoveries` and `plan_ledger.record_query_context_reads`.
* `working_set.mount_run_pins_on_envelope` is the single helper mounting `ctx://` and `vfs://` run pins across turn-start seeding and scout expansion; `run_pin` artifacts are exempt from soft-ceiling slicing.

### 4. Deterministic Exact Caller Search (`gather.caller_search`, D4)
* `POST gather/caller_search` (`risk="read"`) performs deterministic exact search across pinned repositories with `.`/`/`/`_` separator normalization, VFS-only reads, post-scrub secret-oracle protection, centered 240-char previews, token-budget trimming (5% of `llm.resolve_target`'s `context_length`, preserving at least 1 hit per matching term so paging advances), and offset paging.
* **Recorded Temporary Exception (D4):** `_walk_vendor_files` performs a bounded second walk over `vendor/` directories (respecting `.gitignore` and a 2 MB file cap) because `topology_ledger` currently excludes vendored files. This walk retires once `engine_topology.py` is split and classifies vendored files natively.

## Consequences

* Corrupt session state no longer locks a session or silently wipes plans/working sets, and raw corrupt bytes remain inspectable in `session_json_quarantine`.
* New code cannot accidentally reintroduce `InSetuURI.canonicalize()` or cross-domain plan mutations from Gather.
* Deferred follow-ups (tracked in close notes and P30/URI-boundary plans): consolidating the four URI validators, moving `caller_search` off the request thread into a job before Part 2b, retiring `_walk_vendor_files` after the topology split, and extending D1 to `checkpoint_json` and stale `compacted_into_id` markers.
