# ADR 0108: Unified Background Test Runner, JUnit XML Contract, and Human-Gated Execution

* **Status:** Accepted
* **Date:** 2026-12-05
* **Supersedes (in part):** ADR 0094 (Post-Commit Test Diagnostic Gate — synchronous `bridge.test` execution)

## Context

Previously, `bridge/test` and `agent/run_test` executed repository test commands synchronously via `insetu/core/bridge/bridge_test.py`, guessed default commands without human approval, joined caller-supplied `target` strings directly into command arguments, and offered no way to stream logs, cancel a running suite, or test an uncommitted Yomama patch without mutating the live working tree.

## Decision

1. **Dedicated Tier 2 Core Domain (`insetu/core/testing/`):**
   * All test execution routes through `testing_bp` (`engine_testing.py`, `run_ledger.py`, `runner.py`) backed by a single-writer SQLite ledger (`testing.db:test_runs`) and `ctx://test_runs/` for pinned baselines.
   * Retired `bridge_test.py`, `bridge/test`, `bridge/test/approve`, `agent/resolve_test_command`, `agent/run_test`, and `is_test_command_approved`. Enforced via `SINGLE_TEST_RUNNER_MANDATE`.
2. **Declared Commands & Human-Only Approvals:**
   * Repositories declare test command templates (with `{tests}` and `{junit_xml}` placeholders) in `.insetu-data/settings/testing.md` (and `.insetu-data/settings.local/testing.md`).
   * Templates require explicit human approval via `POST testing/approve` (`risk="ui_only"`, `mcp_expose=False`). Approved entry scripts are dynamically registered as protected VFS targets, alongside `conftest.py`, `tests/run_unit_tests.py`, `pyproject.toml`, and `testing.md`.
3. **Human-Gated Execution (`testing.run` vs `testing.request`):**
   * `POST testing/run` (`risk="exec"`) is restricted to `HUMAN_ORIGINS` (`ui`, `cli`), returns `202 Accepted` immediately, streams output to `.insetu/cache/test_runs/<run_id>/output.log` under `child_env("repo_code")`, supports cancellation (`POST testing/stop`) via `ctx.jobs.cancel_immediate`, and coalesces identical in-flight runs.
   * Agents, routines, and MCP clients call `POST testing/request`, which records a `requested` run (and persists + SHA-256-digests any `patch_text`) without spawning a process until a person starts it. Until P18 stages agent writes, `strict_test_enforcement` refuses live routine commits before writing.
4. **Strict Selection Confinement & Scratch Patch Runs:**
   * `{tests}` selections are validated per item against `repo_root` confinement, pytest filename patterns, and known test IDs from prior XML reports; flags (`-...`), absolute paths, `..`, and escaping symlinks are refused before spawning.
   * `target="patch"` evaluates patches in-memory via `process_sync_transaction(..., dry_run=True, repair_mode="off", auto_heal=False)`, materializes affected repositories into a job-owned scratch directory (`create_scratch_dir`), and removes the scratch directory on completion, failure, or cancellation.
5. **Protected UI Tool Writes (`protected_changes.save_from_ui_tool`):**
   * Trusted UI-originated extension writes to protected files (such as `engine_update.py` bumping `pyproject.toml`) route through `save_from_ui_tool` / `save_from_ui_tool_or_raise`, preserving human-origin checks and audit logging while holding non-UI writes for confirmation.

## Consequences

* Test runs survive UI reloads and never block the HTTP event loop. Request text never reaches a command's arguments, and no command runs without a person's approval.
* The approved command itself still runs with the user's full access: containing the test process (no network, nothing writable outside the repository and scratch folder) is a separate hardening item.
* `insetu/core/testing/` currently depends on `insetu/core/agent/schemas/diagnostics.py` for `TestDiagnosticSchema` and `parse_junit_xml`; relocating those schemas into `insetu/core/testing/` is tracked as an A2.12 follow-up.
