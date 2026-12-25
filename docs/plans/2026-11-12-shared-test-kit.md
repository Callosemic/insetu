---
title: "Plan: kiemma, the Shared Test Kit"
description: "One small Apache 2.0 package and pytest plugin that every Callosemic repository tests with: the fitness rule engine, the fixture-suite runner, test tiers, timeouts, coverage floors, mutation testing through mutmut, and one JSON report. akasa adopts it first, then Axoneme, sutram and inSetu."
status: "draft"
created: "2026-11-12"
roadmap: "P25"
models:
  - "vfs://insetu/docs/plans/2026-11-11-test-legitimacy-quiescence-and-mutation-gates.md"
---

# Plan: kiemma, the Shared Test Kit

Draft by Claude, 2026-11-12, from your direction in chat. Questions marked **OPEN** are yours.

## Decisions (2026-11-12)

1. **pytest is the test engine in every repository.** Existing `unittest.TestCase` tests run unchanged under it. Each repository keeps `tests/run_unit_tests.py` as the command a person types; it becomes a thin wrapper around pytest.
2. **The kit is its own package, named `kiemma`** (Vietnamese *kiểm mã*, "check the code"; decided 2026-11-12), Apache 2.0, published to PyPI like akasa and inSetu with the `Framework :: Pytest` classifier. It is not part of akasa, because sutram and Axoneme must not need the kernel to run their tests.
3. **The kit imports none of the repositories that use it.** akasa depends on the kit, never the other way round.
4. **Adoption order:** akasa, then Axoneme (whose test suite is built on the kit from the start), then sutram, then inSetu.
5. **Version 0.x, pinned exactly by every consumer**, until all four use it; then 1.0.
6. **Standard tools inside, custom code only where none exists:** pytest, `pytest-timeout`, `coverage.py`, mutmut. The kit's own code is the fitness engine, the fixture-suite runner, tiers, coverage floors and the report.

## What the kit holds

| Part | What it does |
| --- | --- |
| pytest plugin | Registered through the `pytest11` entry point, so installing the kit is enough. Reads its settings from `[tool.kiemma]` in the repository's `pyproject.toml`. |
| Tiers | Markers for `fitness`, `unit`, `contract`, `fixtures`, `scenario`, `performance`, `eval`. The default run is everything except `performance` and `eval`. A test with no marker counts as `unit`. |
| Timeouts | A default per-test timeout through `pytest-timeout` (15 s unless the repository sets another), with all thread stacks dumped on expiry. |
| Fitness engine | Rules as data, collected as pytest items: one item per rule, one failure line per violation (`RULE-ID path:line message`). |
| Fixture suites | One helper turns a folder of JSON cases into parametrized tests against any implementation. |
| Coverage floors | Branch coverage per module, compared with a checked-in floors file; a module below its floor fails, a module above it raises the floor. |
| Mutation | A thin wrapper that runs mutmut on the modules a repository lists, and writes surviving mutants to the report. Weekly or on demand, never a per-commit gate. |
| Report | One JSON file per run: results per tier, fitness violations, coverage per module, mutation survivors. Baselines and ratchets read it. |

## What stays in each repository

- Its `conftest.py` with its own reset fixtures: `akasa.reset_state()`, inSetu's kernel reset, Axoneme's in-memory drivers.
- Its fitness rules (the kit runs them; the repository writes them).
- Its fixture folders (`tests/parity/`, a repository's own domain corpus, contract conformance cases).
- Its performance checks against a running app (inSetu's `tests/performance/perf_check.py` stays as it is).
- Its JavaScript test harness, for now (sutram's Node shim; see OPEN).

## The fitness engine

A rule is a small object:

| Field | Meaning |
| --- | --- |
| `id` | Stable, upper snake case (`KERNEL_RING_DAG_MANDATE`). Never reused for a different rule. |
| `scope` | Path globs the rule applies to. |
| `check` | A function given one parsed file (Python AST, or text for other languages) that returns violations. |
| `why` | One sentence naming the standard or principle it enforces. |
| `examples` | At least one snippet the rule must flag and one it must allow. The kit turns these into tests, so every rule proves it works (akasa standards §7). |

**Exemptions sit at the line, never in file-name lists:** `# fitness: allow RULE_ID because <reason>` on the line or the one above. An exemption without a reason is itself a violation. Existing whitelists (for example inSetu's `VFS_WRITE_WHITELIST`) are converted to line exemptions during each repository's move.

**Counted debt ratchets:** a rule may declare a baseline count instead of zero. The report records the count; a run above the baseline fails, a run below it lowers the baseline.

## Fixture suites

A suite is a folder of JSON files, each `{"cases": [{"name", "input", "expected"}]}`. A repository binds a suite to one or more implementations; every case runs against every implementation as its own test. This is how Python and JavaScript parity, the lens contract, sarga conformance and the Morningstar round trips are all tested the same way.

## Sprints

### Sprint 0: v0.1, the slice Lane A's Sprint A2.12 needs (decided 2026-12-03)
Built and released ahead of Sprint 1, for insetu's background test runner, whose contract with a repository is a declared command that writes JUnit XML (insetu needs no kiemma; kiemma is how Callosemic's repositories meet that contract). Departs from decision 4 for this slice only: akasa and insetu adopt it together.
- [ ] The package, the `pytest11` plugin, `[tool.kiemma]` with two neutral keys, `env` (variables set before collection; insetu sets `AKASA_TEST_MODE`, which answers the test-mode question below for now) and `paths` (directories put on `sys.path`, such as `../akasa`), and the default per-test timeout.
- [ ] akasa's and insetu's `tests/run_unit_tests.py` as thin pytest wrappers (pytest's `--lf` and `-k` replace the custom ones); insetu's fitness suite as one pytest item in its own `conftest.py`, until the fitness engine.
- Done when: both suites pass under pytest with the kit and the old runners' test counts; kiemma 0.1.0 is on PyPI.
- **The report builds on JUnit XML** (decided 2026-12-03): pytest's XML is the per-test record, and the kit's JSON report, when it comes, adds what XML cannot carry (tiers, coverage, mutation survivors) beside it. Comparing two runs belongs to insetu's runner, which every insetu user needs, so the kit has no `compare` command.

### Sprint 1: v0.2, built with akasa's move
- [ ] Package skeleton, the plugin, settings, tiers, timeouts, the report. **Gemini** builds from this brief; **Claude** reviews.
- [ ] The fitness engine; port akasa's rules (`KERNEL_RING_DAG_MANDATE`, `KERNEL_TRANSPORT_ISOLATION`, `STRICT_TOP_LEVEL_IMPORTS_MANDATE`, `FORWARDED_HEADER_MEMBRANE`, `CREDENTIALS_STDLIB_ONLY` and the rest) with their examples. Expand `SINGLE_TEST_RUNNER_MANDATE` (variables, f-strings, subprocess, JS template literals) and `PYTEST_DISCOVERY_MANDATE` (methods, `argvalues=`, subfolders, indirect `TestCase` bases).
- [ ] akasa's `conftest.py` with an autouse `reset_state()` fixture.
- [ ] **`paths` always gives the declared order** (decided 2026-12-25), also when a folder is on `sys.path` already, and applies before the first `conftest.py` loads. In 0.1.0 a folder already there stays where it is and the others go in front of it: with inSetu on the path, `../akasa` hid inSetu's `tests` package. insetu's runner puts both in order itself until then.
- [ ] **Full runs in parallel** (decided 2026-12-25): from insetu's `tests/run_unit_tests.py`, the check that a run is a full one, one worker per core, and one process where `pytest-xdist` isn't installed.
- [ ] **One runner for every repository** (decided 2026-12-25). Each keeps `tests/run_unit_tests.py` as the command a person types, and it only calls the kit's. insetu's fixtures for its own parts (topology's wait, preview ports, the write gate, file events) stay in insetu.
- [ ] akasa's existing `TestCase` files move to pytest functions, fixtures and `parametrize` (the user's decision, 2026-12-04: one test pattern in every repository on kiemma; until then a file converts when it is substantially rewritten).
- Done when: akasa's full suite passes under pytest with the kit, the test count matches the old runner, every fitness rule has passing examples, and the report is written.

### Sprint 2: v0.3, Axoneme
- [ ] Axoneme's test suite on the kit: its standards as fitness rules, its domain corpus as fixture suites, contract tests as a tier.
- [ ] Fold in whatever Axoneme needed that akasa did not.

### Sprint 3: v0.4, sutram
Where sutram stands (12-12, pre-existing issue #116): `tests/run_unit_tests.py` runs unittest discovery and ignores the `{tests}` and `--junitxml` that its `.insetu-data/settings/testing.md` passes, so insetu's Tests tab records the whole suite as one result and cannot run a subset. pytest already collects every case unchanged (36 test cases in the JUnit file, 12-12).
- [ ] The kit's plugin and `[tool.kiemma]` in sutram's `pyproject.toml`; `tests/run_unit_tests.py` as a thin pytest wrapper, as akasa's and insetu's are, writing per-test JUnit XML and honouring `{tests}`.
- [ ] `testing.md`'s template runs that wrapper (or pytest) so the Tests tab sees each test and can run a subset; a changed template needs a fresh approval.
- [ ] sutram's fitness rules and consumer linter on the engine, the fitness suite reporting as pytest items.
- [ ] sutram's existing `TestCase` files move to pytest functions, fixtures and `parametrize` (the user's decision, 2026-12-04); the Node cases keep one process per case.
- [ ] Decide the JavaScript side (the OPEN question below), once the move shows what is shared.
- Done when: sutram's suite passes under pytest with the kit at the old runner's test count, a Tests tab run of sutram lists every test, and a subset run runs only the subset.

### Sprint 4: v0.5, inSetu
- [ ] inSetu's runner, fitness rules (whitelists converted to exemptions), parity fixtures as fixture suites, coverage floors and mutation on the pure reducers (the 11-11 test plan's Sprints 3 and 4).
- [ ] Retire what Sprint 0 left as stopgaps in insetu: the fitness item in `tests/conftest.py` (`FitnessItem`, `FitnessFile` and the rootdir branch only its own test uses) gives way to the kit's fitness engine, and `tests/run_unit_tests.py`'s legacy argument translation (`--failed`, bare filter words, the table of options that take a value) goes, leaving the wrapper that pins the repository root.
- [ ] insetu's existing `TestCase` files move to pytest functions, fixtures and `parametrize` (the user's decision, 2026-12-04); split `test_testing_runner.py` by concern and replace wall-clock sleeps in `test_run_returns_202_and_streams_log_by_offset`.
- Done when: all four repositories use the same kit version; then 1.0.

## Open questions


- **OPEN:** its repository: a new public repository in the Callosemic organisation? Suggestion: yes, so it has its own releases and CI.
- **OPEN:** should the kit later carry a JavaScript side (a shared Node shim), or does sutram keep owning that? Suggestion: decide at Sprint 3, once sutram's move shows what is shared.
- **OPEN:** should the kit also carry the shared first principles document and its check? (See the governance discussion of 2026-11-12.)
- **OPEN (2026-12-03):** should test management be the kit's job? Tie each test to the promise it proves (a sprint's done-when item or a plan step), so "which tests prove this?" and "which tests can retire?" have answers; find tests that overlap across files; flag test files nearing the module ceiling. Context: Lane A's Sprint A2.11 added about 40 test cases under the review loop's rules (a row per target kind, guards listed, a test before every bug fix), one test file reached 732 of 800 lines, and an older telemetry test now asserts nearly what a new one does.
- **OPEN (2026-12-03):** test mode: production code asks akasa's `is_test_mode()` (added in A2.11), and the test side turns it on (today insetu's runner sets `AKASA_TEST_MODE=1`). Suggestion: the kit's runner and fixtures become the one place that turns it on in every repository, and the check stays in akasa, because production code cannot import a test kit.
