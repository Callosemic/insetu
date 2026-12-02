# Follow-up for Gemini: Lane B (dogfooding)

Revised 2026-12-01. This lane runs through inSetu's own agent, so it is also the agent's test bed. Sections 1 and 2 keep only what is still open or still binding from the Nov 9 round; the rest is in the repository history.

The roadmap now has four goalposts: a) review ready, b) demo ready, c) 1.0, d) after 1.0. Your track's priorities, in order: hardening Claude hands you explicitly (this brief's section 2), then the tracker on md-db, then chat and agent. God-object waves fill the gaps between them, except where they touch the same files. Anything that gives the agent new powers still waits for S5, S7 and S9.

## 1. Rules that still bind from Claude's Nov 9 fixes

Claude's fixes to the Nov 9 round landed on 2026-11-10 and are part of the code. What they mean for your work:

- **Conflict files are never deleted by an agent.** `topology.audit_upkeep` only reports `conflict_files`. Deleting goes through the human-only `topology/clean_conflicts` route (POST, `mcp_expose=False`, in `ROUTINE_BANNED_CAPABILITIES`), which refuses any path that is not a `*.conflict_*` file. Keep it that way.
- **AI repair stays a dry-run step.** Confirm & Commit (`agent_staged_stacks.js`) sends `repair_mode` `'algorithmic'` (or `'off'`) and `auto_heal: false`, so healed code is always seen before it is written.
- **T9 staging.** A complete newer build is recorded as pending in the `sutram-meta` cache and promoted on the next navigation; staging requests carry `X-Sutram-Revalidate: 1` so the service worker passes them to the network. sutram's `tests/unit/js/sw_core_staging.mjs` covers it.
- **The build ID comes from the `/` response** (`compute_build_id` in `app.py`, the `X-InSetu-Build-ID` header and the meta tag). There is no `/api/system/build_id` route.
- **Telemetry context is compiled on demand** through `bridge.compile_telemetry`, never after every commit.

## 2. Hardening handed to you

Item numbers are kept because the Lane A brief refers to them (§2.1–2.4, §2.6).

1. *(Done: `compute_build_id` digests the whole frontend build manifest, vendored assets included.)*
2. *(Done: the 426 branch is gone from `api.js`.)*
3. **sutram backend adapter Sprint 1** (`docs/plans/2026-11-09-sutram-backend-adapter-and-akasa-transport-contract.md`): akasa stamps the build ID on every response and on the bootstrap envelope, so it no longer depends on `app.py` rendering the shell. Not in akasa as of 2026-12-01. Check `akasa/docs/` for its blind-substrate and DI contracts, and update them if its surface changes. Sprints 2 to 4 are at 1.0.
4. *(Done: sutram's `tests/unit/js/sw_core_staging.mjs` runs staging through the real service worker with fake caches: a newer server build is staged, an unmarked navigation is answered from the cache, an unreachable server leaves the active build alone.)*
5. *(Removed 2026-11-10: "Update ready" becomes an N1 notice from a browser-side source, in Claude's N1 Sprint 1.)*
6. **Pay back the last "Nov 9" size ceilings.** The bridge, LLM, agent and orchestrator splits are done. Still marked "Nov 9" in `MODULE_LINE_RATCHET` (`tests/fitness/rules_python.py`) as of 2026-12-01: `engine_topology.py` (2,202), `bridge_vfs.py` (1,617) and `utils_core.py` (1,495). They come down as those files are next touched. Split along the code's seams, never to fit the ceiling (decided 2026-11-12): no module should end a split within about 5% of its ceiling. Lower each ceiling to the new size in the same change.

## 3. P19: helper modes (chat and agent, small)

*Moved 2026-11-12: P19 is implemented in Lane A, Sprint A3 (`gemini_agent_harness_and_rag_lane.md`), because its files are Lane A's. The requirements below stand; this lane does not start it.*

Replace the single `helper_mode` choice with three: `deterministic`, `ai_assisted`, `custom`. `custom` shows one setting per helper:

- the context scout (`blast_radius` or `llm_scout`);
- history compaction (`deterministic` or `llm_compactor`);
- routine patch repair (`off`, `algorithmic` or `ai_assisted`), used by a routine's `bridge.sync` step.

The Yomama (Bridge) page's repair mode is a separate setting and stays separate: `helper_mode` must never change it, and the Bridge page must never read `helper_mode`. Read the three effective values in one place on the server (one helper that returns them, used by `orchestrator.py` and `engine_agent.py`), not with three `if helper_mode in (...)` fallbacks as now. The orchestrator currently falls back to `ai_assisted` while compaction falls back to empty; one function fixes that. The default is `ai_assisted` (decided 2026-11-09). With no API key or provider configured it must short-circuit to deterministic: put that in the same helper, so every caller gets it, and show it in the settings ("Deterministic: no API key") rather than leaving a silent difference between the setting and what runs. Add a test for the no-key case. A key that hits its quota or rate limit also falls back to deterministic for that turn, with a notice, instead of failing the turn.

## 3a. First test-first run: issue #41 (added 2026-11-27, revised 2026-12-01; before P20)

A small, safe first run of the review loop with tests first, run through the agent. It touches nothing the agent runs on, so a failed run costs nothing.

**How the loop reaches you.** The person pastes each step's prompt into the chat as the run goes: the start with the test plan, failing tests first, test triage after every patch round, the self-review, planning the fixes, the approval, and later a blind review in a fresh session. Follow the prompt in front of you; there is no separate loop document to look for. These rules hold for the whole run, whatever step you are on:

- Once the person approves the 1b tests, they are the spec: changing one needs a stated reason, and every report lists every such change.
- List separately, each with its reason: every change to a fitness rule or test, and every change to production code made only so a test passes.
- A cause goes in a doc as a cause only when you read the code or reproduced the failure; otherwise call it suspected and say what to capture next time.
- Inside a transaction, every failure raises; nothing returns an error value that lets the transaction commit.
- If you notice a mistake in a patch you have already written, stop and say so in one line, then re-emit the whole block for that file. Don't narrate the correction.

**The bug (#41).** `test_sutram_offline_kernel_has_zero_host_route_leaks` (`tests/unit/test_offline_resilience.py`) reads sutram's source when a sutram checkout sits beside insetu, and otherwise the vendored copy in `insetu/static/vendor/sutram/js/`. The vendored `sw-core.js` is minified, so its status list reads `[502,503,504,511]` and `assertIn("502, 503, 504", sw_src)` fails. Without the sibling checkout (an sdist, a contributor who cloned insetu alone, a fresh worktree) the suite has one red test that says nothing about the code.

**How to run it:**
- **Start.** Write the done-when below as a numbered checklist; every completeness question in the run is answered against it, with the test or code that satisfies each item.
- **1a.** Decide whether tests come first and say why (they do: this is a bug fix). The test plan names the behaviour to prove: the test checks the service worker's behaviour or names that survive minification, and passes against both the sibling source and the vendored minified copy. Those two sources are the inputs the test can meet: give each its own row.
- **1b.** Reproduce first: force the test onto the vendored copy (point it at the vendored file, or run it with no sibling checkout) and show it failing on the `502, 503, 504` assert. Then the fix. Prefer behaviour over text: run the vendored `sw-core.js` in Node, as the neighbouring tests already do through `js_loader.mjs`, and check that a 502, 503 or 504 response falls back to the cached copy. If a text check stays, make it whitespace-tolerant (`502,\s*503,\s*504`), and check the test's other string asserts against the minified copy too (`APP_SHELL_KEY` and the function names pass today only because the minifier keeps top-level names).
- **Keeping the 1b tests.** The person notes the message id of your 1b reply. Later steps, and Claude's review, compare the tests against `msg://<that id>` (raw); rewinds never delete it.
- **Done when:** the test passes with and without a sibling sutram checkout, and it fails if the 502–504 fallback is removed from `sw-core.js`.

**What to send back, besides the diff:** a short log of the loop as it actually ran. Whether 1a chose tests first, and what it said; the test's first failure and its message; the `msg://` id of the 1b reply; what the self-review and the blind review caught; every place a person had to step in or correct the agent; and which pasted prompts worked as written and which the person had to reword for the agent. That log is input for turning the loop into the `/code` routine.

## 4. P20: the tracker on md-db (first big item)

`docs/plans/2026-11-09-mddb-and-tracker-streamlining.md`, Sprints 1 to 4. Its "Roadmap placement" section was empty; Claude filled it (demo ready, first on your track). The minimum demo needs Sprints 1 to 3; Sprint 4's full verification suite can follow. The point: the tracker had fallen back to an after-the-fact change log, and a clear md-db contract should make it a daily tool again. Notes from the review:

- The migration keeps today's tracker entries readable: make it reversible, or keep reading the old layout for one release.
- Add the per-save event count to `tests/performance/` before Sprint 2 (see below), not after.
- **Notes and Tracker follow the global repo pin (decided 2026-11-19).** The pin is global (`AppStore.pinnedRepos`), and Lane A's Sprint U3 moves its only filter into the gear. Notes drops `NotesStore.pinnedRepos` and its `insetu-repo-filter` row, and reads the global pin. Tracker filters by the global pin only: retire `repo_strategy` (`schema`, `explicit`) and `_localPinnedRepos`, and drop its repo filter row. Its tag and bucket filters stay. The tracker is due for a full redesign, so do the least that achieves this rather than reworking the view now.

- `apply_declarative_schema`'s `__constraints__` only apply when a table is created; an existing table never gets them. Either say so in the schema docstring and plan, or add a migration path that rebuilds a table when its constraints change.
- `ctx://` and `ws://` mutations now enter `topology_resolved` as `ctx_events`. Keep compiled `ctx://contexts/` and `ctx://diffs/` out, and bound them with the per-save count (events per save, log lines per save).
- Sprint 4's verification suite should include the md-db parity entry if any md-db logic runs in the browser (the parallel-logic rule, `tests/parity/`).

## 5. P18: the agent sandbox and loop

There is now one plan for it: `docs/plans/2026-11-10-agent-loop-and-sandbox.md` (roadmap P1, P18 and P19). It replaces the separate design note this brief asked for earlier. Wait for the user to answer its OPEN questions before starting Sprint 1. Its Sprint 0 (git plumbing into `insetu/core/git/`, and the git extension renamed Bonsai with a one-release migration) comes first and does not depend on the open questions; start it after P20's Sprint 3. Claude reviews the core git interface before Sprint 1 builds on it. Wave 3.2 (splitting `orchestrator.py`) lands with Sprint 1, along the run's seams. Sprint 2's rebase waits for Claude's merge fix (issue #18).

Until Sprint 1 lands, a routine's `bridge.sync` step keeps its current behaviour (issue #19 in `claude/preexisting-issues.md`).

## 6. Then

P1's loop features that add no new powers (budgets, stop conditions, transcripts, resumable sessions); after that, the 1.0 steps on the Roadmap tab.

## What to send back

The diff per repository and a short summary as before, plus the output of a full unit and fitness run on the changed tree. The Nov 9 round shipped with an import error (`MarkdownLanguageProvider` lacked the abstract `call_sites`) that broke 25 test modules and put core into degraded mode at boot, and with module size ceilings set below the files' final sizes; a run before sending would have caught both. For P19 and P20, include the default you and the user picked, and the test names that prove each sprint's done-when.