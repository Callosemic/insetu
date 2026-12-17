---
title: "Plan: Agent Loop and Sandbox"
description: "One plan for what 'the agent works' means: a run takes a task and returns a staged Yomama stack, a transcript and a result; edits stage in a sandbox and are tested in a scratch worktree; nothing is written until a person approves. Brings together roadmap P1, P18 and P19."
status: "draft"
created: "2026-11-10"
models:
  - "vfs://insetu/docs/models/agent_orchestrator_and_rag.md"
  - "vfs://insetu/docs/models/yomama_bridge.md"
---

# Plan: Agent Loop and Sandbox

Draft by Claude, 2026-11-10. Questions marked **OPEN** are yours to answer; dictate the answers and delete the markers.

## Roadmap placement (2026-11-10)

- **b) Demo ready (minimum):** Sprints 0 to 3. Stage and approve only; no unattended mode.
- **c) 1.0:** Sprint 4 (unattended runs to a run branch, merge on a yes, after S5; tests needing the terminal after S7) and Sprint 5 (golden tasks in CI).
- **Prerequisites:** Sprint 0 (git in core) before the `Run` record's base commit and Sprint 2; the rest of Sprint 1, including staged buffers and approval, does not wait for it (decided 2026-11-13). The merge fix (issue #18, released 2026-11-13) before Sprint 2's rebase. Wave 3.2 (splitting `orchestrator.py`) lands with Sprint 1.
- **Replaces:** the separate P18 design note asked for in Gemini's Nov 9 brief, and issue #19.

## Principle and layers

inSetu's sophistication lives in its data shapes, routines and orchestration. The agent is nothing fancier than a person in the loop who is not in the loop as often. (Decisions, 2026-11-09.)

| Layer | Owns | Who picks the next step |
| --- | --- | --- |
| Yomama | The write path: apply, dry run, repair, protected changes, undo. Knows nothing about models. | Nobody; it executes. |
| Chat | A conversation; each turn is a one-step run ending in a staged stack. | The person. |
| Agent | A run that continues across steps until its contract says stop. | The model, inside the contract. |

Every writer (a person, chat, an agent, Gemini through the web) goes through Yomama. An agent can write nothing a person could not review, approve and undo through the same path.

**Routines and agents are one thing.** A routine is steps a person declared. An agent is a routine with one loop step whose next action the model picks, ending at the routine's `until:`, which is the done test. This builds on the routine grammar (Vector A of the routine compiler stub) rather than adding a second system. Chat is the same machinery with a loop of one.

### The run contract

Approved by the person before the run edits anything:

1. **Goal:** what to change, in words. The only field the person must write.
2. **Done test:** what proves it is finished: named tests that should pass, or a short checklist the run reports against. This defines success; budgets only bound the attempt.
3. **Scope:** the repositories and paths it may touch, and the capabilities it may use (S5's risk classes).
4. **Budgets:** steps, tokens, wall time, test runs, all with defaults. Running out stops the run with a request for more, which is a checkpoint the person answers; a run never extends itself.
5. **Checkpoints:** where it must stop for the person: always before commit, and on any protected file or banned capability.

The run proposes the done test and scope in its plan step; the person approves or edits the contract, then editing starts. The person approves intent before code.

### Standing contracts (decided 2026-11-09)

A routine may carry a standing contract, approved once, so a scheduled or hook-started run needs no approval at start. A standing contract can never include anything executable:

- **Allowed:** reading, gathering and searching; writing non-code outputs through Yomama (reports, `ctx://` contexts, tracker records, sorting or moving documents and data files); reviewing the code base periodically for a stated reason; **staging** code changes for later approval.
- **Never:** committing a change to code; running commands, tests, hooks or previews; any capability outside S5's read-only and non-code classes.
- **Code means** anything the topology classifies as source, configuration, scripts or hook rules (the languages registry decides), plus every protected file. Everything else is non-code.

Staged code from a standing run waits in the run manager for a person's yes, like any other stack.

**OPEN:** sorting non-code files still writes to disk unattended. Should each standing run's non-code writes also wait for approval the first time a routine runs, until you trust it, or commit straight away (undoable through Yomama)?

### The run manager

Where runs live, like a CI runs page rather than a separate product: runs that are running, staged, stopped or failed, each with its contract, budget used, transcript and stack, and the actions approve, resume, extend and cancel. Unattended runs started by a schedule or a hook appear here too. It grows out of Routine Studio and the chat's Staged Patch Stacks.

## 1. What a run is

A **run** takes a task and returns three things:

1. **A staged stack:** every edit the run wants, as Yomama cells grouped by file, shown in the chat's Staged Patch Stacks. Nothing is on disk until a person approves.
2. **A transcript:** one file per run with each step's prompt (scrubbed), the reply, the tool calls, test output and repairs. It's enough to understand or resume the run.
3. **A result:** `staged` (ready for approval), `stopped` (a budget or stop condition, with the reason) or `failed` (with the error).

A chat turn that proposes patches is a run of one step. A routine is a run whose steps are declared. An agent task is a run whose steps the model chooses. All three share this one mechanism.

**OPEN:** does a run belong to a chat session (one run per turn) or can it span turns ("keep going")?

## 2. The loop

Steps, each recorded in the transcript (with each task $T_k$ reducing dynamically to $\text{StepState}(T_k) = (\text{EpistemicMode}, \text{Scope}, \text{ActiveDomains}(B_{\text{data}}))$ per `agent_orchestrator_and_rag.md` §4.3):

1. **Plan (`plan`):** restate the task, list the resources to read and the target artifacts to change, and name the verification contract (`test_contract`: unit/behavioral tests for `code`, schema/link/upkeep checks for `mddb` and `prose`). Non-blocking scope ambiguities on the fast tier attach as `clarifications` pills on `active_plan`.
2. **Gather (`explore` / `fetch_context`):** the six-bucket envelope and retrieval units (six-bucket plan Sprints 2 and 3), scoped to `Scope` (`step` during `T1..TN` execution; automatically widening to `plan` cumulative `bridge.turn_diff` when all steps are `[x]` complete for `audit` / `explain`, or `backlog` for *"what's next?"*). Requests for missing files (`<<<<<<< QUERY_CONTEXT`) are clamped to the topology, and genuine architectural/product forks pause via `<<<<<<< ASK_USER` (`<insetu-agent-decision-card>`).
3. **Execute (`edit` / `audit` / `explain`):** the prompt compiler projects only the **Domain Craft Lenses** matching `ActiveDomains(B_data)` (`code`, `mddb`, `prose`); for `edit` steps, the model emits Yomama cells (`SEARCH/REPLACE`, `TEXTEDIT`, `JSON_PATCH`, `RELOCATE`, `RENAME`) which apply to the sandbox, not the disk (section 3).
4. **Verify (`verify`):** run the domain sensors matching `ActiveDomains(B_data)` — named tests + fitness ratchets in the scratch worktree for `code`, `ctx.mddb.audit_upkeep` for `mddb`, and link/citation/heading checks for `prose`.
5. **Triage and fix:** on sensor failure, feed back the failure into `Bucket 5: telemetry`, then edit again. Repairs (section 4) happen here.
6. **Stop:** when the done test / sensors pass, a budget runs out, or a stop condition hits.

**Budgets** (per run; defaults in agent settings, overridable per routine): steps, tokens, wall time, test runs. Six-bucket Sprint 5's loop circuit breakers are the mechanism: one set of limits, not two.

**Stop conditions:**
- the same failure twice after a fix;
- an edit to a protected file (it stages as a protected change, and the run stops for the person);
- a request for a capability the run may not use (S5 risk classes, `ROUTINE_BANNED_CAPABILITIES`);
- the person cancels.

**OPEN:** default budgets. Suggestion: 25 steps, 120k tokens, 15 minutes, 5 test runs, matching today's `DEFAULT_STEP_BUDGET` and `DEFAULT_TOKEN_BUDGET`.

**Decided 2026-11-16 (Interleaved `(scout_targets -> plan_tasks)` convergence loop [up to 3 cycles] & continuous thinking-loop plan evaluation, `agent_orchestrator_and_rag.md` §4.1–4.2):**
- **Interleaved `(scout_targets -> plan_tasks)` Fast Loop (`scout_and_plan_loop`, `max_iterations: 3`):** Each cycle alternates between `scout_targets` (focused solely on discovering `requested_files`, `global_files`, and unread `inspect_files`) and `plan_tasks` (focused solely on mapping requested items into `tasks` with step-pinned `targets` and flagging any missing context in `missing_context_notes` / `inspect_files`). If Cycle 1's `plan_tasks` flags an unread linked plan or missing target file (`status: "need_context"`), Cycle 2's `scout_targets` reads the gap notes and newly loaded docs to fetch the missing targets before Cycle 2's `plan_tasks` locks in the plan (`status: "ready"`).
- **Continuous Plan Evaluation in the Thinking Loop (`generate_patch` + `<<<<<<< TASK_MANAGE`):** The first thinking step edits/refines the plan via `<<<<<<< TASK_MANAGE` (`UPDATE` / `ADD` / `DROP` / `COMPLETE` / `ACTIVE`) if necessary and implements the active step (`[T1]`). Subsequent turns continue evaluating and editing the plan (checking off steps, updating targets, or breaking complex steps into sub-steps) until all steps are complete.
- Ephemeral plans live in `chat_sessions.active_plan_json` without rewriting narrative briefs on disk, and offer a 1-click **Upgrade to Plan File** (`docs/plans/*.md`) when complexity crosses $\ge 4$ tasks or $\ge 6$ target files.
- Each turn scopes `Bucket 4: data` strictly to the active step's `targets` (`full`) and 1-hop blast-radius neighbours (`slice`), while `Bucket 3: meta` projects the active step at `full` lens and deferred steps at `outline` lens.
- Committing a step's staged stack (`Confirm & Commit`) records `transaction_id` on the active `PlanTask` and either shows a 1-click **"Mark [ID] Done & Start Next Step"** button in `<insetu-agent-plan-stepper>` (default) or auto-advances (`auto_complete_plan_tasks=True`) into the next step's turn/handoff.

## 3. The sandbox

- **Staged buffers.** Each applied cell updates an in-memory buffer per file, the same post-valid buffers the bridge dry run already keeps. Later steps read the staged version of a file, not the disk version.
- **Scratch worktree for tests.** Before a test step, materialise the stack in a `git worktree` of the repository at the run's base commit plus uncommitted disk state, write the staged buffers into it, and run the tests there. Real files and real runners; deleted when the run ends. Decided 2026-11-09 (not a VFS overlay).
- **Stale stacks.** If the disk changes under a staged file before approval, rebase that file's cells onto the new disk with the three-way merge. A conflict shows on the cell and needs the person. This waits for issue #18.
- **Approval.** Per stack, per file or per patch, from the Staged Patch Stacks. Approval commits through the normal bridge path (protected changes, attestations, undo). The commit applies exactly what was staged, using only deterministic repair (as Confirm & Commit does since the Nov 9 audit).
- **Surviving a reboot.** The stack, buffers and transcript are saved under the session (`.insetu/data/agent/runs/<run_id>/`), so a run reloads as `staged` after a restart. The worktree is rebuilt on demand.

**OPEN:** should the worktree also hold the repository's untracked files (for example a local `.env`), or only tracked files plus staged edits? Suggestion: tracked files plus staged edits only; a test that needs local config says so in the stop reason.

**OPEN:** with several repositories in one run, is it one worktree per repository, run together?

## 4. Repair inside the sandbox

- Deterministic repair (anchoring, re-indenting, the sandwich fuzzy anchor) and AI repair run as micro-steps when a cell fails to apply. Their output replaces the cell in the stack, and the cell is marked "repaired" with the original kept, so the person sees what changed.
- AI repair is never applied at commit time, only inside the run.
- Each repair is recorded in `bridge_heal_audit` and the transcript.

## 5. Helper modes (P19)

`helper_mode` is `ai_assisted` (default), `deterministic` or `custom`. Custom sets each helper on its own:

| Helper | Where it plugs in | Deterministic | AI-assisted |
| --- | --- | --- | --- |
| Context scout | Gather (step 2) | blast radius | LLM scout |
| History compaction | Between runs in a session | micro-receipts | LLM compactor |
| Patch repair | Edit and fix (steps 3 and 5) | algorithmic | AI repair |

- One server function returns the effective three. With no API key, or when the key hits its quota or rate limit, it returns deterministic for that turn and posts a notice.
- The Yomama (Bridge) page's repair mode is separate and never reads `helper_mode`.

## 6. Modes, the standard way, and unattended runs

An agent has to work the way people expect agents to work; security is how inSetu does it, not a reason to do less (Decisions, 2026-11-09). The common modes, and inSetu's version of each:

| Mode | What people expect | inSetu |
| --- | --- | --- |
| Ask | Each change shown for approval | The default: the run stages; the person approves per stack, file or patch. |
| Accept edits | Edits land in the working tree; commands still ask; git undoes | **OPEN:** offer it? It would apply staged code to the working tree without a yes (undoable through Yomama and git), which goes past "no code without a yes". Suggestion: offer it only for a run the person started and is watching, never for standing contracts. |
| Background | The agent works on its own branch and hands back a reviewable result | Unattended runs: commits go to the run's own branch; merging into your branch needs a yes. |

### Unattended runs (1.0, after S5)

"Unattended" means the work happens without the person; it never means code reaches the person's branch without them. Five layers:

1. **Commit is not merge.** An unattended run commits to its own branch (`insetu/run/<id>`), never the branch being worked on. The person gets a notice and the diff; merging needs a yes. Merging without a yes, for very narrow classes, is a later option, not a default.
2. **Contained execution** (Sprint 2; applies to attended runs too, since tests run staged code before approval): the strictest `child_env` class with no secrets; no network by default; timeouts and process-tree kills; later, its own user or a container so it cannot read the home directory.
3. **The run cannot grade itself.** It may not edit the tests that make up its done test, and any test change it makes is flagged. Beyond the named tests, the full unit and fitness suites and a secret scan must pass. An independent review pass (a fresh context without the run's reasoning, and a different model from the author's: the independence setting, orchestrator model §14) reads the diff against the contract and must agree. An unattended run needs a declared test setup; without one it is refused (decided 2026-12-09).
4. **Narrow scope.** Paths from the contract's allowlist only; never protected files, dependency manifests, CI, hooks, build scripts or anything that runs at install or build time; no new dependencies; a cap on diff size (files and lines).
5. **Trust per routine.** A routine starts attended. After N runs approved without changes it may run unattended within the same scope; any rejection or revert resets the count. Trust belongs to "this routine on this repository", never to "the agent".

Standing contracts stay as decided: they run nothing executable, including tests, so they only stage code and never reach a run branch on their own (section above).

**OPEN:** N, the number of clean approvals before a routine may run unattended. Suggestion: 5.

**OPEN:** the diff size cap. Suggestion: 10 files and 400 changed lines.

## 7. Sprints

### Sprint 0: Git in core, and the extension renamed Bonsai (before Sprint 1's run record and Sprint 2)
Decided 2026-11-09: runs need base commits, worktrees, run branches, merge and revert, so git plumbing moves into core and the extension keeps the workflow.
- [ ] `insetu/core/git/`: one `run_git` on `child_env` and `execute_binary`, plus typed operations. What core uses today: status, `HEAD:` blob, `ls-files`, `check-ignore`, repository root. What runs need: worktree add and remove, base commit, commit to a run branch, merge, revert.
- [ ] Move the six direct `git` calls in core (the cartographer, `engine_fs.py`, topology) onto it; a fitness rule bans the `git` binary anywhere else.
- [ ] Git becomes a stated requirement: `insetu serve` checks for it at startup; runs refuse a workspace that is not a git repository, with a clear message.
- [ ] Topology no longer runs `git init` silently on a mounted folder (issue #20): it offers to, or posts a notice. Then the `EXEC_ROUTE_REVIEWED` entries whose reason starts `#20:` go stale and come off (#129, Decisions 12-12 23:46); `system.config.test_bucketing`, a settings dry run on a caller-chosen path, can still create a repository until then.
- [ ] Rename the git extension to Bonsai (the panel, sweep, push, pull, remotes, checkout, diff compilation, session routines and prompts) and rebuild it on the core module.
- [ ] The rename carries a migration, with the old names kept as aliases for one release: the extension id in `config.json`, its settings scope, the `git.*` capability ids (including the orchestrator's allowlists and MCP tool names), and prompt URIs under `ctx://prompts/.templates/git/` (25 routines point at `close_session_protocol.md` there).
- Done when: no core module calls `git` directly, Bonsai works from an existing workspace with no manual edits, and Claude has reviewed the core module's interface (the agent's safety rests on it).

**Name (decided 2026-11-09):** the extension becomes **Bonsai** (id `bonsai`; shaping branches). Its UI label is "Bonsai · Source Control", and the README and REVIEWING.md introduce it once as "Bonsai, the source-control extension", so the front door stays plain (R6). If it ever ships as its own package, check PyPI and npm for the name first.

### Sprint 1: Runs, the `RoutineEnvelope` working-set state machine, and the staged stack (with Wave 3.2)
- [ ] A `Run` record (id, contract, status, budgets used, base commit) and its folder under `.insetu/data/agent/runs/`, paired with the unified `RoutineEnvelope` (`insetu/core/agent/envelope.py`, shared with Six-Bucket Sprint 2 `S2.T1`):
  - Partitioned namespaces (`sys`, `inputs`, `nodes[node_id]`, `trace[node_id]`, `holding[branch_id]`) so node IDs never collide with reserved top-level keys.
  - Single working-set state machine (`apply_working_set_delta(add=..., drop=..., lens=..., source=...)`) tracking `{uri, lens, source, tokens}` across hops and wavefronts (protecting `user_pinned` files while allowing Hop 2 or `QUERY_CONTEXT` probes to drop tentative `scout_hop1` suggestions, and evicting non-promoted branch files when `1 -> N` / `map_over` wavefronts settle), exposing read-only `editable_files`, `readonly_files`, and `all_context_files` properties so `orchestrator.py` never maintains parallel mutable file lists or drops `inputs` across `envelope.fork_sub_routine(handoff_routine)` hops.
- [ ] Server-authoritative checkpoint resumption for `web_chat` handoffs, epistemic probes (`<<<<<<< QUERY_CONTEXT`), and budget pauses:
  - Persist the `Run` / `RoutineEnvelope` checkpoint on the server (`.insetu/data/agent/runs/<run_id>/` and `chat_sessions.checkpoint_json`) whenever a step pauses (`paused_for_user` or `paused_for_budget`).
  - Resuming a handoff sends only `{session_id, run_id, handoff_responses}` from the browser—eliminating client-echoed `prior_chain_context` payloads, `"Resume Routine Handoff"` prompt clobbering, and duplicate `pre_supplied_handoff` vs. API probe branches.
- [ ] Single context-compilation seam (`gather.context.assemble`) & Day-0 Genesis Target Handling:
  - Register `turn_<hash>_context.txt` in `manifest_ledger` inside `assemble_context_payload` (`context_assemble.py`)—projecting Tier 0 Constitution (`governance`), Blast-Radius `CODE_INDEX.md` subtrees (`hierarchy` at `outline` lens), 1-hop AST interfaces (`data` at `slice` lens), focal edit targets (`data` at `full` lens), and net-new uncreated file targets (`data` at `genesis` lens)—and retire the duplicate `gather.pack_selection` special-case branch in `orchestrator.py` (closing Post-Diff Audit Wave 1.2).
  - Harden routines (`/plan`, `/code`, `/implement`) for empty / Day-0 repositories: when a target `vfs://<repo>/<path>` does not exist in `topology_ledger` yet (or when a repository is newly initialized with 0 code files), `clamp_rag_files_to_topology` preserves valid repo-scoped paths as `genesis` targets (`[NEW FILE TO CREATE: vfs://<repo>/<path>]`) and short-circuits redundant `scout_targets` LLM calls on empty indexes.
- [ ] Per-session, per-tier token and cost attribution (`llm_telemetry.py` & HUD Section 2):
  - Record `session_id` (and `run_id`) on `llm_telemetry` rows (extracted into `insetu/core/llm/llm_telemetry.py` per God-Objects §2.6), including token estimates for manual `web_chat` handoff steps, feeding the Two-Part Context Budget HUD and Collapsible Execution Trace (`agent_staged_stacks.js`).
- [ ] CQRS $O(1)$ Session Loading, Catalog Separation & UDF Composer State (`agent_store.js`, `agent.js`, `engine_agent.py`):
  - **Catalog vs. Session Separation:** Decouple boot-time catalog hydration (`hydrateCatalog`: `agent/routines`, `llm/profiles`, `agent/settings`) from session switching (`selectSession`, `createSession`). `POST agent/sessions` returns the ready session envelope in 1 request, and `GET agent/messages/<session_id>` is a pure $O(1)$ SQLite read of `chat_messages` and `chat_sessions` (`working_set_json`, `token_ledger_json`, `checkpoint_json`) with zero synchronous `vfs.read()`, AST slicing, or `model_catalog.json` disk parsing on the HTTP read path.
  - **UDF Composer & Sticky Mode Contract:** Eliminate imperative shadow-DOM clearing (`_clearComposerDomValue`) in `agent.js`. Route `@sutram-composer-submit` through a pure `AgentStore` action that parses leading `/command:scope:stage` tokens synchronously, preserves sticky conversational modes (`/code`, `/plan`, `/ask`, `/yolo` per `agent_orchestrator_and_rag.md` §11.1) across turns while resetting one-shot task routines (`/test`, `/wrap`, `/upkeep`) to the prior mode, and refuses to insert blank `assistant` rows into `chat_messages` if a routine yields empty output.
- [ ] The working set speaks only the lens contract (`docs/plans/2026-11-12-lens-contract.md`, P25 Sprint 1): `apply_working_set_delta` stores what `project` returned, including `served_lens` and tokens, and neither `orchestrator.py` nor `envelope.py` imports a lens implementation directly.
- [ ] **Shared-engine constraints (decided 2026-11-12).** The parts of the run that a second consumer of the routine engine will share are built domain-neutral now, so nothing has to be undone later; everything else in this plan (worktrees, Bonsai, the run manager, Staged Patch Stacks) is inSetu's own and is built freely:
  - **Run state is data.** A step takes a routine and the serialized run state and returns the next state and the nodes now ready; nothing a later step needs lives only in a thread or a local variable. The server checkpoint above is this state.
  - **Domain work goes through capabilities.** The orchestrator's inline patch, test and heal sequence (`bridge.sync`, then the test diagnostic, then the heal call, then `bridge.revert`) becomes routine nodes or a capability with the `verify.stage` and `sensor.run` shape, not orchestrator code.
  - **The routine grammar carries no code-specific fields.** Anything code-specific is a capability argument or a node's `action`.
  - **One set of model tier names**, mapped once to providers; the mapping is configuration, not code. The models call them tier roles (orchestrator model §14, decided 2026-12-09): what checks a step's output sets its floor; effort (a reasoning budget per node) and independence (a fresh context and a different model from the author's) are settings of their own, built with the provider layer (P4) and the review nodes (P27).
  - **Output validation is one mechanism:** schema check, then an isolated repair pass on the failing part, then fail. The same shape serves Pydantic models and JSON Schemas.
- [x] The unified `active_plan` stepper (`schemas/plan.py`, `session_ledger.py`, `<insetu-agent-plan-stepper>` in `agent_staged_stacks.js`): normalizes multi-step requests and briefs into `PlanTask` batches (`explore | edit | verify`) with fast-tier coverage verification, scopes each turn's working set to the active step, and advances step-by-step on Bridge commit (with optional 1-click promotion of complex ephemeral plans to `docs/plans/*.md`). Full run-contract gating for unattended runs lands with Sprint 3/4.
- [ ] Agent and routine `bridge.sync` steps apply to staged buffers; nothing reaches disk before approval.
- [ ] The Staged Patch Stacks (`agent_staged_stacks.js`) show the run's stack; approval commits through the bridge.
- [ ] The transcript file.
- [ ] Undo follows the run: a stack committed with Confirm & Commit records its transaction on the run and session, so `/undo` reverts it (today `agent.undo` only knows turns that committed themselves).
- [ ] Wave 3.2: split `orchestrator.py` along the run's seams (`routine_loader.py`, `expressions.py`, `envelope.py`, `orchestrator.py`) with zero backward-compatibility re-export shims (per God-Objects §1.2 Rule B), rewiring `engine_agent.py`, `engine_mcp.py`, `routine_check.py`, and unit tests directly to the canonical modules.
- Done when: a chat turn and a routine both end as a staged stack that commits on approval, resuming a `web_chat` handoff or `QUERY_CONTEXT` probe restores state strictly from the server checkpoint, and the transcript and execution trace explain each step.

### Sprint 2: The scratch worktree and stale stacks
- [ ] Materialise the stack in a `git worktree`; run named tests there; clean up.
- [ ] Contained test runs: the strictest `child_env` class (no secrets), no network by default, timeouts and process-tree kills.
- [ ] Rebase stale files with the three-way merge (after #18); conflicts shown on the cell.
- [ ] Reload `staged` runs after a restart.
- Done when: a test that fails on disk and passes with the staged edits is reported as passing, the disk is unchanged until approval, and a disk edit during the wait rebases or shows a conflict.

### Sprint 3: The loop
- [ ] Plan, test, triage and fix steps; budgets and stop conditions (six-bucket Sprint 5's breakers).
- [ ] **Continuous & Exploratory Plan Amendments via `<<<<<<< TASK_MANAGE` (`ADD`, `UPDATE`, `DROP`, `COMPLETE`, `ACTIVE`):** `kind: "explore"` and `edit` steps across both automated API turns and `web_chat` reply ingestion (`agent/ingest_reply`) use the single canonical `<<<<<<< TASK_MANAGE` directive (upgraded in Sprint A2.7 with `UPDATE:` and in-place `ADD:` upserts/sub-step insertion) to add, split, refine, or drop unchecked `PlanTask` items (`id`, `kind`, `description`, `targets`, `test_contract`) in `chat_sessions.active_plan_json` while preserving completed `[x]` tasks and their `transaction_id` receipts (retiring the separate `ctx://plan/active_plan.md` `JSON_PATCH` mechanism).
- [ ] **Semi-Deterministic Normalization of Unstructured Plans (`agent.normalize_plan` — In-Place Staged Rewrite & Companion File Promotion):** When a user references an unstructured or headingless `.md`/`.txt` document as a plan (`parse_plan_markdown == False` and $\ge 2$ scouted tasks), Turn 1 proceeds immediately using the ephemeral `active_plan` while `<insetu-agent-plan-stepper>` offers two 1-click actions: (a) **Rewrite In-Place (Stage Diff)**, which preserves all non-task background prose under `## Context & Invariants`, formats work items into topology-clamped `- [ ] [ID] ... <!-- targets: ..., test_contract: ... -->` checklists, and stages the rewrite in `BridgeStore` for human approval; and (b) **Save as Companion Plan (`docs/plans/*.md`)**, which leaves the source brief untouched and writes the canonical plan file with `source_uri` provenance.
- [ ] Repairs as marked micro-steps (section 4); P19's helper resolution.
- [ ] The agent as a routine: a loop step whose next action the model picks, ending at `until:` (the done test), on the Vector A grammar.
- [ ] The run manager: runs by status with contract, budget used, transcript and stack; approve, resume, extend, cancel.
- Done when: the golden tasks (Sprint 5) pass locally against a live model.

### Sprint 4: Unattended runs (1.0, after S5)
- [ ] Run branches (`insetu/run/<id>`), a notice with the diff, and merge on a yes.
- [ ] The self-grading guards: protected done-test files, the full suites and a secret scan, and the independent review pass.
- [ ] Scope checks (path allowlist, no manifests, CI, hooks or build scripts, no new dependencies, diff cap) and the per-routine trust count.
- Done when: a golden task runs unattended to a branch, passes every guard, and merges only on a yes; a task that edits its own done test is refused.

### Sprint 5: Golden tasks in CI
- [ ] A fixture repository with six fixed tasks: a Day-0 genesis task on an empty repo (`/plan` -> `/code` creating the initial module + test and bootstrapping `CODE_INDEX.md`), a one-line fix, a two-file change, a fix whose first attempt fails a test, a patch that needs repair, and a protected-file edit that must stop.
- [ ] Each task replayed in CI with a recorded model (saved replies), so it checks the plumbing deterministically, not the model's quality.
- Done when: all golden tasks pass in CI, and the same tasks make the agent demo repeatable.

**OPEN:** which five tasks? Real ones from your history make the best fixtures.

## 8. What this plan does not do

- No new agent powers: terminal commands, web fetch and preview launch stay where S5, S7 and S9 put them.
- No multi-agent or best-of-N runs (see the 11-09 agentic frontiers brainstorm, after 1.0).
- No changes to the Yomama protocol itself.
