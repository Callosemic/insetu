# ADR 0112: Session-Scoped Machine Writes, Read-Only MCP, and Exact Bridge URIs

**Status:** Accepted
**Date:** 2026-12-19
**Context:** Decisions 2026-12-18 (Q1) & Exact-Header / Read-Only Gate Hardening

## Context

Three coupled gaps allowed machine-originated writes to bypass a session's read-only boundaries:
1. **Ambiguous bridge resolution:** Silent path redirects (`resolve_pinned_shortcut`, single-candidate `scored_path_auto`), folder-form headers/ends (`file.py/`), and non-canonical URI spellings allowed a patch header to resolve on disk to a read-only file that differed lexically from what the step-scope gate checked. Machine callers could also supply `confirmed_candidates` or `resolutions[...].selected_uri` to redirect a header.
2. **Pre-gate bypasses at write time:** Patch healer outputs, generic routine `exec` calls (`fs.save`, `bridge.ast_rename`, `bridge.ast_relocate`, `bridge.revert`), and session-less machine calls could write workspace files without passing through `check_patch_against_step_scope`.
3. **Unscoped MCP write exposure:** MCP exposed write capabilities (`bridge.sync`, `fs.save`, etc.) with no active human agent session or read-only set.

## Decision

1. **Session-Scoped Machine Write Gate (`insetu/core/session_writes.py`):**
   * Read-only file sets belong to the agent session (`register_session_readonly`, `session_readonly`).
   * Only a human-originated turn (`origin_class == "human"`) may open a write session (`open_write_session`, propagated via execution-frame baggage).
   * At daemon boot (`insetu/app.py`), `session_writes.install()` chains `authorize_session_write` onto Akasa's VFS write gate (`set_vfs_write_authorizer`) after `require_config_write_permission`. Every machine write (including missing origins) to a workspace file outside the control directory is refused (`SessionWriteRefused`) unless a write session is open, its read-only set is registered, and the physical target neither matches nor encloses a read-only path.
   * Pre-ledger writers (`bridge.sync` via `confirmations.refuse_session_writes` and `bridge.revert` via `session_write_refusal`) run the same check before recording ledger rows.
   * **Leases (write-rules model §3, approved 2026-12-20 16:16 ET; the lease is akasa's, its ADR 0020):** a session's read-only set is held under the session's lease (`session:<id>` in its workspace, a '/' or '#' in the id percent-encoded). Only activity renews it: a person's prompt (the turn is submitted carrying the lease, so the turn's own run holds it, under a turn deadline of 6 hours, a placeholder), opening the session's writes (`open_write_session`, which also carries it, so the jobs, background hooks and queued writes the turn starts hold it until they end), a step's registration, and the session's own allowed machine writes made by work that carries the lease (a recurring job carries none, so its writes never keep the lease alive). It lapses after the agent's `session_lease_idle_minutes` setting (default 30). A set counts only while its lease instance is live. A finished turn (`unregister_session_readonly`) releases the lease at once unless work it started still holds it; the set ends with the lease. A paused turn keeps its set under its lease, the safety net: it lapses if the session stays idle. A prompt whose submit fails never ran, so it ends nothing the session holds (a paused turn keeps its set). A machine write whose lease instance has ended (the one the writer carries, else the one its session's set is held under) is refused, and never sooner; the host's upkeep ('system') is stopped by read-only alone, never by a lease. A paused session whose lease lapsed takes a new instance on its next turn (`resume_session_lease`), its set is held again under it, and the agent is told which held files (or files in a held folder) changed meanwhile; a finished turn's set whose lease ended is never held again (one whose work still holds the lease stays held until the next turn's first step replaces it, or, when that turn takes no step, until the lease lapses, on the safe side). A set belongs to the turn that registered it (`session_turn`; a later turn takes over a paused turn's set): a turn's end ends only its own set, or a finished turn's set its lease took back, so a cancelled turn whose thread ends late leaves the next turn's set alone. A held file is looked at once per lease instance, not on every step. Held upkeep (`upkeep_stale`) is redone by the backgrounder (the agent's `upkeep_backgrounder_task`, every minute: it sweeps ended leases, then redoes what is due) and when a lease's end is announced, never on a step's registration; a stale entry whose file no longer resolves is dropped and reported (`StaleUpkeepDropped`), never retried.
2. **Read-Only MCP Gateway (`insetu/core/mcp/engine_mcp.py`):**
   * `mcp_may_call(cap_id, method)` restricts MCP `tools/list` and `tools/call` to machine-callable routes declared `risk="read"` or `GET`. Untyped calls to dual-method tools default to `GET`; write calls return JSON-RPC `-32601`.
3. **Exact Bridge URIs, Person-Only Confirmations & Unified `RENAME` Scope Matching (`parser.py`, `confirmations.py`, `bridge_vfs.py`, `bridge_ast.py`, `plan_ledger.py`):**
   * Removed `resolve_pinned_shortcut` and single-candidate `scored_path_auto`; added `resolve_unknown_repository` (refusing unmounted repo names) and required `needs_confirmation` for all scored candidates.
   * `confirmations.machine_confirmation_refusal` refuses `confirmed_candidates` and `resolutions[...].selected_uri` from non-human origins.
   * `parser.inexact_file_uri_reason` and `parser.group_folder_form_reason` enforce canonical file URIs on headers and non-`RENAME` directive ends, surfacing `inexact_uri` refusals separately from `refused_readonly` across `plan_ledger.py`, `orchestrator.py`, and `turn_settlement.py`.
   * `parser.scope_matcher` is the single predicate shared by `bridge_ast.resolve_scope_files` and `plan_ledger._rename_scope_hits`.

## Consequences

* **Positive:** Every VFS writer (including new routes, bridge healers, AST refactors, and reverts) enforces session read-only boundaries at the physical write gate with zero ledger pollution on refusal.
* **Trade-off:** External MCP clients cannot mutate workspace files until a dedicated session-bound MCP write contract is introduced; unit tests writing workspace files directly must establish an explicit human (`cli`/`ui`) or `system` execution frame.
