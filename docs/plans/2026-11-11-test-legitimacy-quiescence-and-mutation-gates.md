---
tier: "sprint"
title: "Plan: Test Suite Legitimacy — Deadlock Timeouts, Worker Quiescence, DAG Execution Assertions & Targeted Mutation Gates"
description: "Hardens the inSetu unit and fitness test harness against silent worker deadlocks, cross-test thread/SQLite bleed, skipped-node false positives, and weak assertions in core state engines. Adds branch coverage floors and makes the mutation harness reusable by other repositories."
repo: insetu
domain: "Verification & Quality"
status: proposed
created_at: 2026-11-11T06:48:00
tags: [testing, verification, quiescence, mutation-testing, deadlock-defense, fitness]
models:
  - docs/models/agent_orchestrator_and_rag.md
  - docs/models/yomama_bridge.md
---

# Plan: Test Suite Legitimacy — Deadlock Timeouts, Worker Quiescence, DAG Assertions & Mutation Gates

**Revised 2026-11-12.** inSetu moves to pytest and the shared test kit (`docs/plans/2026-11-12-shared-test-kit.md`, roadmap P25). The watchdog uses `pytest-timeout`, mutation testing uses mutmut, and coverage floors come from the kit. The goals of every sprint stand; only the tools changed. These sprints land with the kit's Sprint 4 (inSetu's move).

## 1. Context & Problem Statement

While `inSetu` already verifies its static AST fitness rules with synthetic negative cases (`test_sdk_improvements.py`) and tests parallel Python/JS pairs with seeded differential fuzzing (`test_parallel_logic_parity.py`), four structural gaps remain in how we verify that our unit tests are legitimate and non-flaky:

1. **Silent Infinite Hangs on Lock / Worker Deadlocks:** A non-reentrant `threading.Lock()` self-deadlock or a starved `wait_for_jobs()` loop freezes `run_unit_tests.py` indefinitely without printing a stack trace until a human sends `SIGINT`.
2. **Cross-Test Daemon Thread & SQLite Bleed:** When a test boots the `Stateless Worker Metronome` or background thread pool and `tearDown()` deletes `self.temp_dir` without quiescing workers first, in-flight threads race against the next test's `workers.db` and volume mounts.
3. **Graceful-Skip False Positives in DAG Routine Tests:** Because `orchestrator.py` marks nodes whose `when:` condition fails as `{"status": "skipped"}` and still completes the routine, a test that only checks `result["status"] == "completed"` can pass even when key nodes were silently skipped.
4. **Unmeasured Assertion Strength on Core State Reducers:** Line coverage does not prove that assertions actually catch off-by-one anchor math, indentation deltas, or condition evaluation bugs in `bridge_fuzzy.py`, `bridge_ast.py`, and `expressions.py`.

---

## 2. Sprint 1: Hard Per-Test Watchdog Timeouts & Stack-Trace Dumping

- [ ] [S1.T1] Per-test timeouts through the shared test kit (`pytest-timeout`, default `15s`, configurable in `pyproject.toml`), dumping all thread stacks on expiry so a deadlocked lock or hung worker fails the test instead of freezing the run. `tests/run_unit_tests.py` becomes a thin wrapper around pytest. <!-- targets: vfs://insetu/tests/run_unit_tests.py, vfs://insetu/tests/conftest.py, test_contract: vfs://insetu/tests/unit/test_perf_check.py -->
- [ ] [S1.T2] Ensure `reset_kernel_state()` in `insetu/core/sdk/__init__.py` always calls `akasa.workers.reset()` (which invokes `_quiesce_background_workers()`) and `akasa.db.reset()` before `temp_dir.cleanup()` so zero worker threads or pooled SQLite handles survive across test boundaries <!-- targets: vfs://insetu/insetu/core/sdk/__init__.py, test_contract: vfs://insetu/tests/unit/test_sdk_improvements.py -->

### Observed Full-Suite Flake Log (2026-11-27 — `test_protected_changes.py`)

* **Failing Test:** `tests/unit/test_protected_changes.py::TestWritersSeeTheHold::test_a_persons_editor_save_is_checked_and_written_but_an_mcp_save_waits` (line 212).
* **Observed Symptom:** During a 476-test full-suite run, `self._fs_save(CHANGED)` succeeded (`body["status"] == "accepted"` and non-empty `body["base_hash"]`), but `self._cli_text()` immediately afterward (which calls `sync_vfs_barrier("default")` then `self.cli.read_text()`) still read `ORIGINAL` on disk. Re-running `test_protected_changes` alone and paired with `test_turn_settlement` passed cleanly.
* **Root Cause:**
  1. `insetu/core/protected_changes.py` (`_guarded_write`) enqueues `execute_confirmed_protected_write(...)` onto the async `_VFS_WRITE_QUEUE` and returns without calling `sync_vfs_barrier(workspace_id)`, then `_audit("editor_saved", ...)` immediately enqueues another write on the same queue.
  2. Under heavy full-suite CPU/queue load (especially when earlier tests call `akasa.reset_state(...)` directly instead of `reset_kernel_state()` and leave background VFS/worker activity draining), `sync_vfs_barrier("default")` can time out silently without raising, causing the test to fail with a misleading stale-content diff instead of a barrier timeout.
* **Remediation (Lane C + `akasa` + Test Harness):**
  1. **Flush protected writes (`vfs://insetu/insetu/core/protected_changes.py` — Lane C):** Call `sync_vfs_barrier(workspace_id)` at the end of `_guarded_write()` before returning so confirmed/editor writes to recovery files are durable on disk before `save_from_editor()` / `confirm()` returns (also closes a real production race when restarting right after confirming a `cli.py` edit).
  2. **Fail loudly on barrier timeout (`vfs://akasa/akasa/vfs.py` — `akasa`):** Add `raise_on_timeout=True` (or assert the boolean return in test helpers) so a stalled `_VFS_WRITE_QUEUE` raises `TimeoutError` with queue depth diagnostics instead of returning silently.
  3. **Uniform quiescence (`tests/unit/test_protected_changes.py` & older suites):** Route `setUp`/`tearDown` through `reset_kernel_state()` (covered by `S1.T2`) so background workers and `_VFS_WRITE_QUEUE` drain cleanly between tests.

## 3. Sprint 2: Anti-Tautology Fitness Rules & Explicit DAG Node Assertions

- [ ] [S2.T1] Add a test-hygiene check to `tests/fitness/rules_python.py` (`is_test=True`) that flags `test_*` methods in `tests/unit/test_*.py` that contain zero `self.assert*` / `assert` / `mock.assert_*` calls ("Line Tourism" tests) or bare `except Exception: pass` blocks around assertions <!-- targets: vfs://insetu/tests/fitness/rules_python.py, test_contract: vfs://insetu/tests/unit/test_sdk_improvements.py -->
- [ ] [S2.T2] Audit declarative routine unit tests in `tests/unit/test_agent_orchestrator_and_mcp.py` to assert explicit per-node `status == "completed"` (and `status != "skipped"`) on expected wavefront nodes in `envelope.execution_trace` / `envelope.nodes` <!-- targets: vfs://insetu/tests/unit/test_agent_orchestrator_and_mcp.py, test_contract: vfs://insetu/tests/unit/test_agent_orchestrator_and_mcp.py -->

## 4. Sprint 3: Mutation Testing on the Core Reducers (mutmut, through the kit)

- [ ] [S3.T1] List the pure reducers (`insetu/core/bridge/bridge_fuzzy.py`, `insetu/core/bridge/bridge_ast.py`, `insetu/core/agent/expressions.py`) as mutation targets in `pyproject.toml`, list the files tests read from the repository (`tests/parity/`, `tests/unit/js_loader.mjs`) for mutmut to copy, and run it through the kit weekly or on demand. A surviving mutant becomes a tracker ticket, not a CI failure. <!-- targets: vfs://insetu/pyproject.toml, test_contract: vfs://insetu/tests/unit/test_bridge_anchor_invariants.py -->

## 5. Sprint 4: Branch Coverage Floors (Through `kiemma`)

- [ ] [S4.T1] Branch coverage per module through the shared test kit (`kiemma` / `coverage.py`), with a checked-in floors file for the pure reducers (`bridge_fuzzy.py`, `bridge_ast.py`, `expressions.py`, and akasa's `merge.py` in akasa); a module below its floor fails, and a run above it raises the floor. <!-- targets: vfs://insetu/pyproject.toml -->
