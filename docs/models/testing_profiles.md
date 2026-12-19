---
title: "Mental Model: Testing Profiles"
description: "A testing profile is a named way to run a repository's tests. Granularity grows with the repository, approval follows the code it approves, and failure is the signal that keeps the test map honest."
domain: "Testing"
tags: [mental-model, testing, profiles, approval, sandbox, test-map, coverage, mutation, hebbian]
---

# Mental Model: Testing Profiles

A **testing profile** is a named way to run a repository's tests: a small scoped run, the full suite, the suite across environments, a check of the tests' own quality. inSetu lets a person (or, within limits, a machine) switch between them quickly, and from a phone as easily as from a terminal. It is a **user feature of inSetu**, agnostic about language, runner and environment. *(Settled 2026-12-18.)*

**kiemma is not part of it.** kiemma stays Callosemic's own: cross-repository tooling for our repositories' layout (ring maps, ratchets, membranes, sibling checks, our ideal environments). Our release check is, to inSetu, just one more declared profile whose command happens to be ours.

---

## 1. Who it serves

- **Callosemic's own repositories**, first.
- **People building from scratch:** the payoff is a testing architecture built up around their project without their directing it.
- **People with existing tests:** the payoff is driving what they have from a mobile interface instead of the terminal.

## 2. Granularity grows with the repository

Nobody picks a level of detail up front. Underneath there are always the same two knobs, **which tests** and **where they run**; inSetu surfaces each knob when the repository grows into it.
- **From scratch:** no choices shown; always run everything (it takes seconds). inSetu's job is setup: detect the language, offer the standard runner, write a `testing.md` whose command already writes JUnit and coverage; the agent writes first tests alongside the work.
- **Middle (a sizeable repository with few or weak tests):** "quick" appears once the full suite is slow enough to be worth skipping; the coverage map shows what nothing tests, ranked by risk; tests follow the work (touching untested code first pins its current behaviour); "check my tests' quality" is on demand. Nudges, never walls: no coverage threshold blocks anything.
- **Big repositories:** adopt, don't replace. Their own splits (unit, integration, markers) become the profiles; their own environment setup is reused.

## 3. What a profile is

To inSetu a profile is: **a name; a kind** (scoped, full, environments, mutation); **its approved command; what it writes** (JUnit always; coverage; a mutation report); **what it needs** (a database, the network, Docker, an environment variable); and **its permission scope**.

inSetu does not model environments or mutation. It knows only that a repository declares different test environments for different cases (the repository, the person or an agent builds them, committed to the repository), and that a mutation profile is mutation testing with a command and a report.

**Mutation results are read in Stryker's mutation-testing report schema: it is to mutation what JUnit is to test results.** It is an open JSON Schema (Apache 2.0) meant to be shared across tools. A tool that doesn't write it gets an adapter, as coverage does. Where tools stand (checked 2026-12-18): the Stryker family and R's muttest write it natively; PIT through a third-party plugin; cargo-mutants writes its own `outcomes.json` (an adapter); mutmut not yet checked.

## 4. Approval

- Approving is **patching `testing.md`**: a command template, the set of coverage flags acceptable for the repository, a profile. The same act approves all of it, once; a changed template needs a new approval (ADR 0108).
- **Repository defaults, local overrides:** a person's local changes modify the repository's base as a delta, not as a whole separate configuration (whole separate configurations suit prompts and UI settings).

### 4.1 Approving what a profile installs

Two ideas hold together:
- **An approved step approves its code all the way through.** Allowing a profile to install package X tacitly approves X's code, however many times it runs. Guard rails bound that approval, on the host and in a sandbox alike:
  - **Same code:** the approval holds for the same artifacts only, pinned by the hashes a lockfile records; another version, or another build of one, is other code. The person may explicitly accept the risk of approving several versions.
  - **The whole tree:** approving X approves X and every dependency it resolves to, pinned; a changed lockfile needs a new approval.
  - **Known origin,** including the registry or index each package comes from.
  - **Revocable:** an approval is withdrawn when an advisory lands against an approved version; a known-vulnerability check runs at approval and on a schedule.
- **Sandboxing has levels.** A `.venv` and a throwaway directory is one level, acceptable as long as the guard rails hold. At that level the approval is the guard, not the sandbox: when an LLM writes the code anyway, approval is the only guard rail, since the LLM otherwise owns the underlying architecture. A deep sandbox (a genuine virtual environment with network blocks) is needed where containment is a necessary condition of the work.
- **An approved test command runs approved packages, but the tests and code under test are new every change;** a run on machine-written code needs a sandbox deep enough for unapproved code, or a person.

So the agent may start a profile that installs packages when what it installs is already approved under these rules; installing anything not yet approved is setup, which the agent proposes and doesn't run (#148).

## 5. Who may start a run

Each profile carries a **permission scope**:
- **manual:** runs only when a person starts it;
- **request:** a machine (the agent, a moment such as save, commit or Bump) may ask, and a person approves;
- **auto:** runs when it's needed, without asking.

**Defaults:** scoped and full are auto; environments and mutation are request. Until P18 lands (agents starting test runs themselves, through a run route machines may call), auto acts as request for a machine.

**Yolo** pre-approves: it lifts request to pre-approved auto for its run or session. It never lifts manual to auto. (Leaning, not settled: it may lift manual to request.) Yolo is the person's yes given in advance, so it can stand in for the person a run on machine-written code would otherwise need. **The aim is that yolo runs in a contained sandbox.** Until that sandbox is built, switching on yolo says plainly that it isn't, and where the guard rails actually fall in the current code: machine-written tests and code run as the person, on the host, at the sandbox level the profile has.

**Local overrides are two things:**
- **what runs** (skip tests this machine can't run, by their declared needs): free to change locally; skipped tests are reported as skipped for this machine, never as passed;
- **who may start a profile:** a local override may loosen or tighten it; it is the person's own machine. When a loosening lets the agent start a profile that installs packages, inSetu says so plainly.

Teams always run **linked inSetu instances**, never one shared instance; any admin policy travels between linked instances (later).

## 6. Results and measurement

- **Results are JUnit XML** (already inSetu's one testing requirement).
- **Coverage uses the standard tools** (coverage.py, Istanbul or c8, cargo-llvm-cov; Cobertura and lcov). inSetu never builds its own instrumentation.
- The standard coverage formats give totals, not which test ran which line, so per-test links come through **an adapter per runner** (coverage.py's per-test contexts first, Jest's related tests, nextest for Rust).
- **Language scope:** neutral in shape; Python and JavaScript fully developed first, Rust after (it leans on the static fallback longest).
- Where a repository already selects tests itself (testmon, Jest's related tests, Bazel or Nx), inSetu reads their answer.
- **CI is its own universe** for now: inSetu trusts only runs it started.

## 7. The test map

The map links code to the tests that exercise it, and is what lets a scoped run pick the tests for a change.

- **Per test, keyed by its JUnit name:** what it touched; what that was recorded against; pass, fail and duration history; its declared needs; and how each link is known (measured, static, declared).
- **Lines and symbols both.** Lines are stable at a given version, so each touched line is recorded twice: as the file line at that file's content hash, and as the symbol plus the line within it, with the symbol body's hash. An edit elsewhere in the file leaves an unchanged symbol's entries valid.
- **Cumulative.** Entries for unchanged symbols hold however old they are; a partial run re-records only the tests it ran. Upkeep scales with churn, not with the codebase.
- **Where it lives:** per repository in `.insetu-data`, not committed by default. Declared needs are committed (they are decisions).
- **Parts, not repositories.** A symbol is keyed by its part and its path in it. Linked repositories are parts in separate checkouts; a monorepo's packages are parts in one checkout. Selection follows links across parts. A cross-part link records the other part's version or content hash, and counts only when the version under test matches. Profiles and scopes can be set per part.
- **Three sources:** measured coverage; inSetu's own static fallback from topology and the cartographer (weaker; also a cross-check: a static link that coverage never confirms is worth flagging); declarations by a person or the agent.

## 8. Failure is the signal

A core inSetu pattern.
- **Weights (Hebbian):** each symbol-to-test link carries a weight, from the shared Hebbian mechanism that several subsystems plug into (being rethought). Measured entries are keyed by content hash, so they can't carry over to different code; weights follow the symbol's continuity, not its path and name, so a new file at an old path starts fresh and a moved or renamed symbol keeps its history. Measured coverage sets a baseline; static links start weak; a failure in a test after a change to a symbol strengthens that link strongly. A scoped run takes the links above a threshold.
- **No decay for selection.** Links never fade out of the scoped run. A test that runs some code but never fails however often that code changes may be testing nothing; inSetu flags it, and a mutation run on just those lines is the natural check.
- **A scoped pass carries a confidence label** (for example "likely safe", against "verified by a full run"), from the map's freshness, whether every changed symbol has measured links, and their weights.
- **Misses repair the map:** when a full run fails a test the scoped run skipped, inSetu ties the failure back, records the miss and strengthens the link.

## 9. Flaky and environmental failures

- **Flakiness:** strongest signal, the whole codebase unchanged and the test flipping; weaker, the code it is linked to unchanged and the test flipping (which may also mean a missing link, so it feeds map repair).
- **Neither flaky failures nor environmental ones** (connection refused, missing variable, no Docker, out of disk) strengthen links.
- **Flaky tests keep running, marked**, as an option, since the flake is often in a fixture nobody has found yet; quarantine stays available. A marked test is a work item for finding the flake (isolated re-runs, shuffled order, fixed seeds, timing), which the agent may propose.
- **Deterministic first, the agent where rules run out:** inSetu sorts failures by their messages; when it can't tell, the agent proposes needs and setup notes into the declared layer, as a change the person approves. It proposes setup but doesn't run it (#148).

## 10. Already in inSetu

*Kept here until it has a place in a real plan, then moved there.*

`testing.md` already declares named commands in two tiers (shared `.insetu-data/settings/testing.md`, local `settings.local/testing.md`); each template is approved once; `testing.run` is human-only and `testing.request` lets agents, routines and MCP ask for a run (today's manual and request); runs parse JUnit, compare against a pinned baseline and keep logs. Profiles extend this rather than replacing it.

## 11. Open

- Yolo lifting manual to request.
- Which sandbox level a profile needs.
- **Package-approval tiers for yolo:** approving packages carries levels of risk, so yolo can auto-approve at some tiers and not others (a standard source yes; a third party from an unknown source no). Thresholds are open. Lead (researched 2026-12-18): signals inSetu could check against, all free: deps.dev (one API, no key, over dependencies, licences, advisories and health signals, with the resolved dependency tree); OSV (known advisories, also for revocation); OpenSSF Scorecard (the source project's practices; process, not behaviour); provenance attestations (PyPI's PEP 740 and npm provenance, binding each file's digest to its source repository: "known origin" made checkable); GuardDog (open source malicious-package detection, risk scoring since 3.0). A sketch of tiers: auto under yolo for a standard registry, a valid attestation, no advisories, a clean scan and a minimum release age (most real attacks are a new release of a trusted package); ask for no attestation, a low score or a young package; never automatic for an unknown or private index, typosquat flags, any malicious-package risk or a known advisory. The signals are heuristics with false negatives: tiers keep the approval honest about risk, but don't replace a deep sandbox.
- Whether inSetu can usefully prefer prebuilt packages and skip install scripts (`--ignore-scripts`), since install-time code runs before any test.
- What mutmut writes, and so whether Python's first mutation profile needs an adapter.
- Admin policy across linked instances.
- How a profile's kind and scope are written in `testing.md` (fields beside `template` and `timeout`).
