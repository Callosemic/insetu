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
