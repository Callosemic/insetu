---
title: "Mental Model: Agent Orchestrator, Routine DAGs & 6-Bucket Context Envelope"
description: "Black-box DAG execution contracts, the 6 volatility-ordered context buckets, fork-join holding confinement, and self-contained healing loops."
domain: "Core Architecture"
tags: [mental-model, agent, orchestrator, routines, prompts, rag, dag, invariants]
---

# Mental Model: Agent Orchestrator, Routine DAGs & 6-Bucket Context Envelope

Code shows what the Agent Orchestrator does today; this document states the architectural invariants that govern how Routines, Prompts, Context Buckets, and Healing Loops compose across every future refactor.

---

## 1. Core Ontology: Routines vs. Prompts

1. **Routine (The Process / Black-Box Computation):**
   - A Routine (`ctx://routines/*.md`) is an executable Directed Acyclic Graph (DAG) linking discrete units of compute (`llm` inference, deterministic `exec` capabilities, `loop` convergence blocks, and nested `routine` calls) to accomplish a task.
   - **Inspectable yet Composable:** While a Routine's internal steps are transparent and editable as Markdown-as-Code, every Routine functions externally as a **black box** with a strict input/output boundary.
   - **Root Entry & Terminal Sink:** A Routine receives an initial state envelope at its root node(s) (`parents: []`) and emits a deterministic outgoing payload and settled envelope from its terminal sink node(s), allowing any Routine to be invoked identically by a human slash command, a scheduled job, an MCP client, or a parent Routine.
   - **A routine that fails a check stays visible.** A routine whose frontmatter holds a URI with no scheme is listed as refused, with the reason and, when the fix is unambiguous, a proposed fix (otherwise the reason alone). One shared check decides this. Only a person applies the fix, through a single approve action, which refuses if the file has changed since the proposal or the fix no longer matches what the check proposes.

2. **Prompt (The Unit Instruction):**
   - A Prompt (`ctx://prompts/*.md` or a `## <node_id>` section) is a pure instruction template telling an LLM what to do within a **single unit** of a Routine's process.
   - Prompts do not own control flow or orchestration state; they project a subset of the Routine's active buckets and the parent node's incoming payload into a single inference request.
   - **A prompt reference is a typed slot.** A full `ctx://`, `vfs://` or `ws://` URI is used as given; a bare name means a prompt inside `ctx://prompts/`. Anything else is refused, with a suggested fix when one is clear, and the person chooses. One resolver decides this for every routine reader.

---

## 2. The 6 Canonical Context Buckets (Ordered by Volatility)

Rather than passing an unstructured dictionary across steps, a Routine operates over a typed **Execution Envelope** partitioned into **6 canonical buckets**.

The 6 buckets are strictly ordered from **least volatile** (100% static across turns and nodes) to **most volatile** (changing on every node evaluation). Prompt compilers must serialize active buckets in this exact sequence to maximize KV-cache prefix hits across multi-step DAGs and multi-turn sessions:

| Order | Bucket | Volatility | Contents & Role |
| :--- | :--- | :--- | :--- |
| **1** | **`governance`** | Static (Tier 0) | **Constitutional Guardrails:** Engineering standards (`01_engineering_standards.md`), API/SDK contracts, subsystem mental models (`docs/models/*.md`), and active ADRs. Read-only across the entire run. |
| **2** | **`hierarchy`** | Semi-Static | **Structural & Topological Map:** Repository directory trees, `CODE_INDEX.md` AST symbol maps, sub-bucket boundaries, and import/call graphs. Tells nodes *where* things live without paying full-file token costs. |
| **3** | **`meta`** | Low Volatility | **Run & Episodic State:** The active plan (an insetuPlan file, §4.2), session summary, open/active tracker tickets, and working-set TTL metadata. Tracks *why* the run is executing and *where* it is in a multi-step plan. |
| **4** | **`data`** | Medium Volatility | **Concrete Workbench Payload:** The actual source files (full text or AST-sliced interfaces), `_diffs.txt` hunks, and structured artifacts currently being inspected or modified. |
| **5** | **`telemetry`** | High Volatility | **Empirical Sensor Readings:** Structured test diagnostics (`TestDiagnosticSchema` / JUnit XML failures), Yomama Bridge anchor/syntax verification errors, linter outputs, exported `terminal` extension `stdout`/`stderr` buffers, and live app/DOM snapshots (e.g., Playwright). |
| **6** | **`prompt`** | Per-Node (Tail) | **Focal Attention & Pipe Payload:** The current node's instruction text, formal output schema directives, and the `incoming` payload piped directly from its parent node(s). |

---

## 3. Edge Topologies & Fork-Join Confinement (`holding`)

Nodes in a Routine DAG pass payloads along directed edges while reading from and committing mutations to the 6 canonical buckets under strict concurrency laws:

1. **`1 -> 1` (Sequential Pipe & Deterministic Bucket Mutation):**
   - When Node A transitions to a single child Node B, Node A's `outgoing` payload becomes Node B's `prompt.incoming` payload.
   - Because execution is single-threaded at the boundary, Node A may deterministically mutate shared buckets (for example, a deterministic scout reading `hierarchy` and writing discovered files into `data`).

2. **`1 -> N` (Parallel Broadcast Fan-Out):**
   - Node A branches to $N$ concurrent children ($B_1 \dots B_N$) that evaluate different facets of the same payload in parallel.
   - **The Fork Snapshot Invariant:** While $B_1 \dots B_N$ execute concurrently inside a wavefront, the 6 main buckets (`governance`, `hierarchy`, `meta`, `data`, `telemetry`, `prompt`) are **frozen as a read-only snapshot**. Parallel branches may never mutate shared buckets directly.
   - Each branch $B_i$ receives Node A's full `outgoing` payload as its `incoming` payload and writes its result to an isolated slot in a temporary **`holding[B_i]`** buffer.

3. **`1 (split) -> N` (Scatter / `map_over` Fan-Out):**
   - Node A outputs an iterable collection (or references a partitioned collection in `data`).
   - The orchestrator scatters the collection across $N$ parallel worker shards ($B[0] \dots B[N-1]$).
   - Each shard receives read-only access to the frozen main buckets plus **only its assigned shard item** (`incoming.item`), writing its output to **`holding[i]`**.

4. **`N -> 1` (The Reduce / Convergence Sink):**
   - A downstream Reduce node $C$ declares multiple parents (`parents: [B_1, ..., B_N]`) or follows a `map_over` fan-out.
   - **The Convergence Barrier:** Node $C$ executes only after all upstream branches have settled into the temporary `holding` buffer.
   - Node $C$ receives the deterministically ordered `holding` collection as its `incoming` payload and regains **exclusive write authority** to fold and commit mutations back into the main `data`, `meta`, or `telemetry` buckets.

---

## 4. Bucket Masking / Coeffect Projection (`reads` & `writes`)

Not every node in a Routine should pay the token cost or suffer the attention dilution of seeing all 6 buckets:

* **Declarative Projection (`reads`):** Each node projects only the buckets required for its specific cognitive task:
  - **Fast Context/Test Scouts:** Project `[hierarchy, prompt]` (and diff headers in `data` when scouting tests for a diff) to select candidate files without loading `governance` or full `data` bodies.
  - **Architectural Synthesis (`/code`, `/implement`):** Project `[governance, meta, data, prompt]`.
  - **Self-Contained Patch Healers:** Project strictly `[data.target_file, telemetry.bridge_error, prompt.failed_patch]`—giving the healer the complete `n-1` target file buffer, the single failed patch block, and the exact diagnostic error while omitting `governance`, `hierarchy`, `meta`, and all other untouched files in the batch.
* **Declarative Mutation (`writes`):** Nodes explicitly target which bucket their output updates (e.g., `writes: data` for a context assembler, `writes: telemetry` for a test runner or bridge verifier).

### 4.1 Interleaved Fast Scout & Plan Loop (`scout_and_plan_loop`: `(scout_targets -> plan_tasks)` $\times 3$), Working-Set Pruning & Subsetted `CODE_INDEX` Projection
1. **Interleaved `(scout_targets -> plan_tasks)` Convergence Loop (`type: loop`, `until: plan_tasks.status == 'ready'`, `max_iterations: 3`):**
   - Asking a fast model to both scout files and construct a multi-step plan in a single JSON response overloads its reasoning, while scouting in a vacuum without planning loses structural alignment with the requested items. `/code` therefore runs a bounded `type: loop` (`scout_and_plan_loop`, up to 3 cycles) that alternates between two focused fast-tier nodes—**`scout_targets`** (file discovery) and **`plan_tasks`** (task synthesis & gap detection):
   - **Step A — `scout_targets` (`tier: fast`, File & Linked-Doc Discovery):**
     - **Sole Cognitive Job:** Find the `vfs://<repo>/<path>` implementation/test files (`requested_files`), shared `.md` docs (`global_files`), and any unread `.md` plans/interfaces (`inspect_files`) for the user's requested items (guided on Cycle 2+ by `loop.prev.plan_tasks.missing_context_notes` and `loop.prev.plan_tasks.tasks`).
     - Any URI placed in `inspect_files` is immediately clamped to `topology_ledger` and read into `attached_docs_content` before `plan_tasks` runs.
   - **Step B — `plan_tasks` (`tier: fast`, Plan Synthesis & Coverage Gate):** Used only for requests that need no plan step (§4.4). A request that needs one starts with a single `plan` step instead, and the fast loop writes no edit tasks for it.
     - **Sole Cognitive Job:** Map every requested item into ordered `tasks` (`T1..TN` with step-pinned `targets`) against `scout_targets.requested_files` and `attached_docs_content`.
     - If any requested item references an unread `.md` plan not yet in `attached_docs_content` or lacks its target implementation file, `plan_tasks` sets `"status": "need_context"`, lists unread docs in `"inspect_files"`, and records `"missing_context_notes"` to drive the next `(scout_targets -> plan_tasks)` cycle.
     - Once all requested items have complete tasks and targets, `plan_tasks` sets `"status": "ready"`, terminating `scout_and_plan_loop`.
   - **Deterministic Self-Consistency Guard:** When `existing_plan` is normalized, every task's `targets` list is automatically enriched with any existing workspace files mentioned in that task's `description` or `test_contract`, and `CODE_INDEX.md` is excluded from `full`/`slice` working-set mounting (since `fetch_context` projects `CODE_INDEX.md` via the neighborhood `outline` lens).
     - **Path & Directory Resolution Discipline:** Only clamped, valid `topology_ledger` URIs are accumulated across hops (a single unresolved path never forces extra LLM hops when valid targets were already resolved, and directory URIs like `vfs://akasa/docs/` resolve to their index/README file).
     - **Strict `pinned_repos` Boundary & Unpinned Repo Consent:** Candidate path disambiguation (`find_path_candidates`) may fall back across repositories **only within the user's active `pinned_repos` set**. If a prompt, plan, or scout references a file that belongs to a mounted repository *outside* the user's active `pinned_repos`, the engine must **never** silently pull that repository into context; instead, it records an explicit unpinned-repository notice/request so the user can choose whether to pin the additional repository.
   - **Questions Wait for a Decision Window (`plan_tasks.clarifications`):** `scout_and_plan_loop` never halts mid-loop to block on human input. What the signals, the words and a search leave unclear (for example, whether to execute Sprint 1 only or Sprints 1–3 of a referenced plan) is asked in the window right after the ask (§4.5). A question that comes up later waits for the next window, and the work goes on with the most cautious reading, marked as assumed.
   - The downstream thinking model retains a bounded allowance of up to 2 probes for missing repository context (`<<<<<<< QUERY_CONTEXT`, `max_probes: 2`, as in §13) and a bounded 1-request allowance for genuine human architectural/product decisions (`<<<<<<< ASK_USER`) before producing its final output.
2. **Subsetted `CODE_INDEX` Slices for Thinking Models (No Full-Index Dumps):**
   - Because a repository's full `CODE_INDEX.md` can exceed 200 KB, full `CODE_INDEX.md` files belong to fast-tier scouting rather than thinking-tier synthesis.
   - Thinking models receive a targeted subset of the index derived from an expanded blast-radius walk around the active working set.
3. **Node-by-Node & Wavefront Working-Set Lifecycle:**
   - The active working set is dynamic across the DAG rather than static for the whole turn: it updates as each node adds or removes files.
   - When execution splits into a parallel wavefront (`1 -> N` or `map_over`), the working context reflects all files added across that wavefront while it runs, and evicts branch-local files that are not carried forward into the working set of subsequent nodes.

### 4.2 Unified Plan Schema (`meta.active_plan`), Continuous Thinking-Loop Plan Evaluation & Turn-by-Turn Step Sequencing
Whether a multi-step task originates from an insetuPlan file, an unstructured prose review brief (`gemini_offline_bridge_followup.md`), or a broad natural-language instruction (*"look through the code for DRY violations and get rid of them"*), the Agent Harness normalizes it into a single canonical `active_plan` schema (`PlanTask(id, kind, description, completed, transaction_id, targets, test_contract)`) mounted in **`Bucket 3: meta`**:

1. **Stage-2 Plan Lock-In & Continuous Plan Evaluation in the Thinking Loop (`<<<<<<< TASK_MANAGE`):**
   - **Initial Plan Lock-In Before Thinking Step 1:** A canonical plan file is read with `parse_plan_markdown`. A request that needs a plan step (§4.4) is locked in as one step, `T1`, of kind `plan`. Any other multi-part request goes through the fast funnel (§4.1). `global_files` stay apart from each step's `targets` and `reads`.
   - **First Thinking Step:** Receives the locked-in plan with `[T1]` active and works that step in its own mode (§4.3): a plan step plans, an edit step patches. It may refine the plan with `<<<<<<< TASK_MANAGE`, and uses `<<<<<<< QUERY_CONTEXT` only for files the active step needs.
   - **Continuous Plan Evaluation Across Turns (`<<<<<<< TASK_MANAGE`):** Continuous plan evaluation is built directly into the thinking loop across turns: at any step, the thinking model can emit `<<<<<<< TASK_MANAGE` directives (`COMPLETE`, `UPDATE` / `ADD`, `DROP`, `ACTIVE`) to check off completed work, update step descriptions or target files, or break up a complex step into sub-steps (`T2a`, `T2b`), continuing step-by-step until the plan is completely implemented.
2. **An insetuPlan Is Its Own File, and a Maintainer's Planning Materials Stay Outside It:**
   - **Discrete YAML files (eventually md-db files), distinct from chat sessions but attachable to them.** Any session could address a plan through the role that holds it (§4.5). For now a plan attaches to a single chat session at a time: the session holds only a link to it, by the plan's own id, and its place in it, never a copy. When the file is missing, the session says so, and nothing starts from an older version. A one-step plan has no file and lives in its session. Opening the plan in another session detaches it from the first. Of the roles, only the one that holds the plan writes to its file. When the person edits it by hand, the edit is checked, and the steps it touches are unsettled.
   - **Plan files live in `.insetu-data`,** at repository level or user level, the same division prompts have. **A plan changes one repository only,** and by default it is saved there. Two plans with the same name don't override each other.
   - **A plan can depend on plans in other repositories.** Work that needs a second repository gets a plan of its own there. The first plan lists it, and the steps that need it stay open until what the line asks for is true. They go into a later piece, so the first piece can be approved and built meanwhile. The line that lists it can say in plain words what has to be true and how to check it, which the planning model writes; a release is one example, and nothing in the format knows about releases. With nothing written, it means that the other plan has landed. inSetu checks only that case itself. The overall goal stays in the plan the person asked for, and the person approves each repository's plan by itself. A private repository's plan stays in that repository, and only its name shows in the plan that needs it. Before inSetu saves a plan in an open repository that names a private one, it warns the person, who chooses whether to reword it.
   - **Coupled repositories are worked on in one chat by default,** one plan at a time. Popping a plan out into a chat of its own is offered right away.
   - **A plan keeps a history of its valid versions,** outside the chat, the plan file and the bridge's ledger. When a hand edit breaks the plan or its file goes missing, work stops, and the person can restore the last valid version. Nothing is restored by itself, and the file stays the only plan in use.
   - **Mental models, treatments, RFCs, sprint plans, blueprints and tracker items are external planning materials.** Every maintainer handles these differently, so none of them can be assumed. They can inform a plan, and a step may update one as an explicit part of the plan, but they are not part of the insetuPlan's own machinery: nothing ticks, rewrites or normalizes them automatically.
   - **An approval in an insetuPlan is a record, not a command.**
3. **Foveated Plan Projection & Working-Set Scoping per Turn:**
   - A step names two lists of files: **`targets`**, what it may change, and **`reads`**, what it must see but may only look at (a test harness, the code under test, a doc it checks against). A file named in a step's description or test contract goes into its reads, never its targets. A step can list a file that an earlier step creates, even though it isn't on disk yet. A change to a read is refused whole, moves, renames and deletes included, and the refusal names the files. Turning a read into a target is the person's decision. A change outside both is allowed but flagged for the person. Only what the plan decided not to change is protected: reads, and the run's pinned material. A file that's merely in view is not. A step's reads win over the person's pins for that step only.
   - During Turn $k$, `Bucket 3: meta` projects the active task at **`full` lens** and the other tasks at **`outline` lens**. `Bucket 4: data` mounts the active task's targets and reads in full, one hop of neighbours around the targets as slices, and what is pinned for the whole run: the brief and the text search (§4.4). Files a step fetched with `QUERY_CONTEXT` are recorded in its reads, so they are still there on its next turn.
   - **Run pins and the person's pins.** The run's pinned material (the plan's own source file among it) lasts for the run, is read-only, and is always seen in full; the active step's targets outrank it. It is released when the plan ends or is replaced. The person's own pins last for the whole plan; moving from step to step never clears them.
   - Exploratory steps (`kind: inquire` or `lookup`) and plan steps can amend remaining unchecked tasks in `meta.active_plan` as new codebase facts are discovered.
4. **Apply-Driven Step Check-Off & Next-Step Drafting:**
   - When a step's Staged Patch Stack is ratified via **Apply** (`agent.record_transaction`), the transaction ID (`tx_...`) is bound to the active `PlanTask`.
   - A step with a test contract isn't completed until its run is reported. Completing a step drafts the next one in the mode its kind needs (§4.3 item 3); nothing is sent in the person's name.

### 4.3 The Polyglot Workspace & Per-Step Epistemic Reduction Law
`inSetu` never segregates routines into "code routines" vs. "prose routines" vs. "research/`md-db` routines." The workspace is modeled as **inherently polyglot at rest**, and every turn—or every individual `PlanTask` step $T_k$ within a multi-step plan—dynamically reduces to a 3-tuple evaluated Just-In-Time (JIT):

$$\text{StepState}(T_k) = \bigl(\text{EpistemicMode},\; \text{Scope},\; \text{ActiveDomains}(B_{\text{data}})\bigr)$$

1. **Axis 1 — Nine Kinds, Each Open or Fixed (`epistemic_mode` / `PlanTask.kind`):**
   A message and a plan step both carry a **kind**, one of the nine pairs of frames, and a **side**, open or fixed (`vfs://insetu/docs/models/frames.md` §2). A kind outside the nine is refused, with a note back to the model in the same hop; it is never turned into `edit`. A refusal is a state, not an error: a refused step changes nothing, and the refusal travels up through every routine that contains it.

   Five of the nine get behaviour of their own as steps: the prompt, the tier role, and whether patches are allowed. That behaviour is what this document calls the six **modes**. A plan names a step by one of the eighteen frames. `explore`, `verify` and `audit` are modes only, never a step's kind; `verify` is a mechanism that a step calls on through its tests (`vfs://insetu/docs/models/frames.md` §1):
   - **`explore`** (inquire / lookup)**:** Look around: read outlines and candidate files, ask for context. Changes nothing.
   - **`plan`** (reframe / plan)**:** Decide what done means and how to prove it (§4.4). Never writes edits itself.
   - **`edit`** (experiment / edit)**:** Change the step's targets with Yomama blocks, and nothing else.
   - **`verify`** (challenge / check)**:** Run the domain's checks and compare each result with what was expected. Each test in the step's contract says what it should do: pass, or fail with a predicted message. A test expected to fail that passed, or failed for another reason, is a problem with the test: reported and re-planned, never fixed in the code. A test expected to pass that failed goes to triage. No mismatches means the step is done. A reproduction, a round of new tests and an implementation are one mode with different expectations.
   - **`audit`** (challenge / check)**:** Review a change, or a plan before it is built, and report findings. A code review covers both the immediate steps (their local intention and done-when conditions, with evidence) and whether the change introduces new bugs or technical debt, or otherwise violates basic engineering standards. A plan's review covers the same two halves (§4.4). Findings are ranked, each marked as read in the code or inferred. Audit never fixes; no patches are staged from an audit reply (item 5).
   - **`explain`** (interpret / explain)**:** Answer, walk through, report progress, or say what is next. Changes nothing.

   The other four kinds (imagine / propose, weigh / grade, reflect / sharpen and ping / acknowledge) have no mode of their own. What each does inside a plan, and whether code or a model carries it, is in `vfs://insetu/docs/models/frames.md` §3. Where a model carries one, it goes there as talk, labelled as what it is, and the reply is passed back. Steps stay a flat list until plans move to md-db.

   In the pair-coding review loop, starting and planning the tests are `plan`; reproducing a bug, writing the spec tests and implementing are each `edit` then `verify` with their own expectations; the reviews and the report are `audit`; planning the fixes is `plan`.

2. **Axis 2 — Dynamic Scope Resolution (`scope_mode: step | plan | turn | dirty | backlog`):**
   - **While a Plan Has Unchecked Steps (`active_task_id != None`):** Defaults to **`scope: step`**: the active step's targets and reads, one hop of neighbours as slices, and the run's pins (§4.2 item 3).
   - **What an edit step sees of the standards:** Standards are mostly checked after the fact, leaving room for solutions and showing which rules should move. The plan step gets the full standards. An edit step sees only the hard invariants a repository declares as always in force, plus any standard the plan step cited. Fitness rules run at every verify; audit checks against the full standards. A repository that declares nothing keeps every thinking step under the full standards.
   - **When All Plan Steps Reach `[x]` Complete (`active_task_id == None`) or on `:plan` Scope:** Widens to **`scope: plan`** for review, explain and progress questions, and to **`scope: backlog`** for *"what's next?"*.
     - **The plan diff** is each touched file from before the plan's first transaction to now (`bridge.turn_diff` over the transactions recorded across `T1..TN`). A file changed outside the plan since its last transaction is flagged, so lines the plan did not write are marked. A file no step touched is not in it; `scope: dirty` covers that once git is in core. A plan with no recorded transactions is refused (never replaced by the latest transaction from another session), and the turn's files are offered instead.
     - **Mounted for review:** the plan diff, every touched file (sliced when large), every step's reads as read-only slices, the text search, the brief, the done-when checklist and the check results. A read a step patched anyway shows in the diff as a change to a file the plan meant only to read.
     - **For `backlog`:** Projects a 1-turn `[COMPLETED PLAN RECEIPT]` in `meta`, inspects remaining unchecked items in the brief or plan and open Tracker/notice items, and presents the next options on a decision card (`<<<<<<< ASK_USER`).

3. **Zero-Extra-Hop Frame Resolution (Deterministic First, Piggybacked Fast-Tier Second):**
   Resolving `(epistemic_mode, scope_mode)` at the start of a turn must **never** add an extra LLM round-trip:
   - **A message is sorted before the active step sets the mode (§4.5).** The active step's kind sets a turn's mode only when the message is work on that step.
   - **The current mode.** There is always a current mode, one of the six. A person choosing a mode sets it; a plan step's kind sets it when the step starts; otherwise the first request sets it. It holds across turns. A request changes it only when it is an explicit instruction that can't be carried out in the current mode, in one of two ways, and the agent says which: an **interruption**, a self-contained request handled in its own mode for that turn, after which the current mode resumes; or a **break**, a request that redirects the work, whose mode becomes the current mode. Repeated interruptions toward the same mode lead the agent to propose a break rather than take one. A turn's mode is settled once and holds for everything that turn runs.
   - **Modes are the person's vocabulary; routines are the agent's means.** The six modes are the only overrides a person needs. Routines are how the agent does a particular kind of work: each serves a mode within a knowledge domain (code or prose, for example), and the agent chooses the routine.
   - **Deterministic Fast-Path (`0ms`, `0 tokens`):** Explicit `/command[:scope]` triggers, Plan Stepper action pills (`[🔍 Review Work]`, `[🧭 What's Next?]`), mid-plan step execution (`active_task.kind` + `scope: step`), and post-plan completion prompts when `unchecked_count == 0` resolve `(epistemic_mode, scope_mode)` deterministically in Python.
   - **Piggybacked Fast-Tier Resolution (`0 extra hops`):** When an un-scoped natural-language prompt enters `/auto` (`classify_intent`) or `/code`'s `scout_and_plan_loop` (`plan_tasks`), the existing fast node's JSON schema emits `epistemic_mode` and `scope_mode` alongside its normal output in the same single call.
   - **What the settled state decides (deterministically):**
     1. **The prompt.** One routine carries a prompt section per mode, and the mode picks the section: a test report reads as a report, a review request as a review, and only an edit step is asked for patches. There is no routine per mode; the aim is a very small set of user-facing routines, or none besides custom ones. *Retires under the insetuPlan, where the plan supplies the frame and routines don't know modes.*
     2. **The drafted next step.** It opens in the mode its kind sets. It is drafted, never sent.
     3. **The tier role.** Each mode has a floor (§14), which a routine may raise but never lower.

4. **Axis 3 — Artifact-Driven Domain Craft Projection (`ActiveDomains(B_data)`):**
   Rather than hardcoding code-specific instructions into routine skeletons, `compile_llm_node_request` inspects the URI schemes and file types actually mounted in `Bucket 4: data` for the current step and projects only the matching **Domain Craft Lenses** into `Bucket 6: prompt` (and runs only the matching deterministic sensors in `Bucket 5: telemetry`):
   - **Code Targets (`.py`, `.js`, `.ts`, `.rs`) in `data`:** Projects AST `SEARCH/REPLACE` & `RELOCATE`/`RENAME` rules, `MODULE_SIZE_RATCHET` / fitness invariants, and pairs edits with `testing.run` + Tree-Sitter syntax gates.
   - **Two-Axis `md-db` Targets (`mddb://` or managed `.md` records) in `data`:** Projects `JSON_PATCH` frontmatter/sub-record rules, the Bounded 2-Level Folder Law, `allowed_children` & `ur:` attestation invariants, and pairs edits with `ctx.mddb.audit_upkeep`.
   - **Prose / Documentation Targets (`.md`, `.txt`, `.typ`) in `data`:** Projects inline `TEXTEDIT` (`{{-del}}{{+ins}}`) and section `SEARCH/REPLACE` rules, heading hierarchy & `[link]`/`[[wikilink]]`/`[@citation]` integrity checks, and voice/tone directives.
   - **UI Targets (components, custom elements, styles, client-side actions):** A domain of its own, with its own craft lens and tier-role table (§14). Changes people can see are checked by a look check (§4.4); a render lens (screenshots at each width, console errors) is the planned deterministic first pass.
   - **Polyglot Steps (Multiple Domains in `data`):** Composes the active domain lenses for each target type present in the step's working set.
5. **Post-Plan Completion Lifecycle (Review, Close, What's Next):**
   When every task in `meta.active_plan` is complete, scope widens (item 2) and the finished plan shows four pills: Review, Explain, Close, What's next.
   - **Audit is one mode.** Scope decides what is mounted: the plan's change, the uncommitted changes (`scope: dirty`), or the files in the turn. Size decides how it runs: one pass when the scope fits one context; otherwise a deterministic split by how the code is coupled (imports, callers, the text search), so wiring between files stays inside one part, each part audited at audit tier, then a merge step that groups and ranks the findings without judging them. Deterministic checks run before any model reads anything. `/audit` is a core routine.
   - **Reviewing your work takes the review loop's shape:**
     1. **Audit** reports findings only: both halves of a code review (item 1), findings ranked, each read or inferred, and each changed function's input kinds. No patches are staged from it.
     2. **Triage** is a plan step: for each finding, fix now (and what that delays) or join a plan, local fix or pattern. It adds the fix steps. Your calls go to a decision card, or to the report when unattended. A standards finding is either "fix the code" or "the standard may be wrong here"; the second is always the person's call, recorded with the rule and the reason.
     3. **The fixes** run as ordinary edit and verify steps.
     4. **Audit again** over the whole change, by a fresh pair.
   - **A blind pair does the auditing.** Once the tests are green, two fresh calls read the diff, the files around it, the goal and the done when, and nothing of the builder's reasoning. They are asked the open question: does the change do its job, and does it bring in bugs, technical debt or broken standards? The pair is not a vote. Every finding is checked, including one that only a single reviewer raised, and it is shown by a test that fails first where a test can show it.
   - **When review stops.** It stops when a round finds nothing that holds up, and it comes back to the person every two rounds with three choices: continue, skip, or skip and plan what remains for later. The card shows what each round found and what is still open, and a plain skip records the open findings. At rounds 4, 8, 12 and so on there is a standard reassessment, a fresh call that reads every round: is this churning or flip-flopping, and what is the real seam? What this change caused is fixed here; what was there before becomes a logged issue. Which level a fix goes to is §4.4 item 9. Each round records its new findings by severity. A threshold learned from those records only suggests that the loop may be done; the person decides, and it never releases on its own.
   - **Closing the work.** An audit of the docs against the change (which docs, contracts, READMEs and indexes now disagree, which decisions need an ADR), a plan of one edit per doc and one ADR per decision, then prose edits at thinking tier role, reviewed against the code and run independently. A docs sync may add but never silently drop an invariant or caveat, and every enforcement claim names the code that enforces it. A run records its close notes as it goes (decisions taken, plan amendments, docs to refresh, known gaps), so the close package is built from records.
   - **What's next.** Projects the completed plan for one turn as a compact `[COMPLETED PLAN RECEIPT]` in `Bucket 3: meta`, inspects the brief's remaining unchecked sections and open Tracker/notice items, and either proposes the next plan on a decision card or replaces the completed plan with the newly requested one.

### 4.4 The Plan Step: Handles, Reach and Observers

1. **Terms.**
   - A **handle** is anything with a name that code or configuration can refer to: a function or class, a route path, a capability id, a settings key, a table or column, an event name, a file path, a template field.
   - Its **reach** is every place it is named, as the exact text search finds them, across languages: names inside strings count.
   - What callers **observe** of a handle is its name, its shape (signature, fields, columns) and its behaviour from outside (what it returns, raises, writes or sets off).
   - A **local** change alters nothing observable of any handle, or only of handles whose reach is their own file. A **reaching** change alters something observable of a handle whose reach goes beyond its file, a body-only change included when callers would see a different result.
2. **Whether work gets a plan step.** Anything that changes or delivers something is a plan (§4.5). This check decides its size: a plan step and full planning, or a single step. Settled without a model when the request names or attaches a plan or brief (yes), continues the active plan (continue it), is read-only (no), or the person chose by command or pill. Otherwise a decision-tier call names the handles the request would touch and whether each change is observable, and the exact search measures their reach. A plan step is needed for any reaching change, any bug fix, several distinct changes, or more than one repository; in doubt, plan. The call is shown with its reason and each handle's reach, a pill flips it, and every call and flip is recorded. Without a plan step, the step still writes its tests before its fix, in the same reply.
3. **What the plan step returns** (thinking tier role):
   - the done-when checklist, from one source: when the sprint text has its own "Done when", the checklist is derived from it and points back to it; when it has none, it is written into the plan. Either way it lives on `active_plan`;
   - everything the change touches: every caller, reader and writer of its handles, from the exact text search, saying why any hit is left out;
   - the test plan: each behaviour beside the test that proves it. Each test states what it shows, in one plain sentence tied to the done when; how it behaves before the change (it fails with the expected message, or passes if it guards something that works); that it passes after; and which kinds of input it covers (§4.3, `verify`).

   It then adds the steps that follow. Before the person sees the plan, a **blind pair** reviews it: two fresh calls that get the plan and its files, and nothing about how the planner got there. When the person chose between ways out, the plan records the choice with their reason, and the reviewers read it. They are asked the open question, which for a plan covers whether its immediate steps meet their intention and done-when conditions, and whether building it would introduce new bugs or technical debt, or otherwise violate basic engineering standards. The role that holds the plan (§4.5) checks each finding against the code it points to, marked "read, not run". A finding that holds up unsettles its step and gets a test that must fail first when the plan is built. A rejected one reaches the person with the plan, with its reason.

   The pair runs by default on a fully planned change, at every dial setting, and the card makes it easy to skip. A skipped plan records that it wasn't blind reviewed. A one-step fix skips this review and still has its diff reviewed. The plan step closes only when the plan is approved (§4.5).
4. **The text search.** Deterministic and exact: for each term the plan step names, every hit as path, line and text, across the pinned repositories; `bridge.test`, `bridge/test` and `bridge_test` count as one term; vendored copies are included and marked; each term shows its hit count, with the rest on request. It is pinned for the whole run. Until the topology records vendored files as a class of their own, the text search finds them with its own walk: every file read through the VFS, the repository's ignore rules applied, oversized files skipped. The walk is marked in the code as a known violation and retires when the topology classifies vendored files.
5. **Who observes a change.** Read from where its handles reach: code in other files (a plan step, the caller inventory, tests); people, when it changes what renders or how an action behaves (a look check: the plan lists what to look at, at which widths, and a person answers it on a decision card); docs, when its handles reach prose (the close's docs audit).
6. **The spec lives on the plan.** A completed spec step keeps its test contract (each test with its expected outcome) and its transaction, which holds the tests as applied, so whether a test changed after approval is a comparison the agent can run.
7. **Without a test setup.** A repository with no declared test command keeps the classic flow: a person asks, a model writes the edits, the patches are checked deterministically (exact apply, syntax, fitness rules where present), the person applies, and the work moves on. Plans still come first: a plan step drops only its test plan, and in its place lists what to check after applying, which the person ticks like a look check. The record says what was checked ("applied; patch and syntax checks only"), so nothing reads as tested. Unattended runs are refused without a test setup. With a test setup, every new test needs a recorded red run, unless the repository turns that off.
8. **How deep a plan goes.**
   - **A first plan writes down to structure and thinks down to code** (the grain scale, `frames.md` §5). It keeps what the planner learned from reading the code, as facts with where they were seen, and leaves out how it would have written the fix.
   - **At each level after that, a plan that exists is reassessed, and one that is declared but not yet planned is started as a sub-plan.** Each lowest step is itself an insetuPlan, scouted and planned as a subset of the whole, so that no step is only a blind implementer. The builder reads the code again before writing any patch, because the plan may be out of date. That look doesn't replace the blind review.
   - **Breadth only at the child level, depth only down the first child.** The first planner speculatively designs the pieces, one piece for a small plan. A piece is the smallest part that can land on its own, be checked on its own and be reviewed whole. Only the immediate first one gets a guarantee of being planned any deeper. A later piece gets a goal, a done when, what it needs and what is guessed, all marked as guesses. The first piece is planned whole, and a guess that, if wrong, would change how the work is cut up is checked before the person sees the plan.
   - After each landing the rest is reassessed. Each piece has its own plan approval and landing: the person approves once per piece. Inside an approved piece, a step's plan comes back to the person only when it changes the plan above it or goes outside the agreed boundaries. The same holds for a step that was unsettled. Changes made by the plan's own steps don't unsettle a step; only changes from outside the plan do.
9. **Which level a fix goes to.**
   - A plan that can see the seam marks it to its core and at least offers the possibility of fixing to that level. The person chooses. Two signs that a fix belongs higher up: bugs that bounce back and forth in entangled code, and a pattern shared in two, three or more places, where changing one puts it out of step with the others. When there is more than one way out, the planner asks before it writes the steps and before the blind review, so that neither has to be redone.
   - If the person chose a smaller scope and it clearly isn't working out, the agent brings it back up to reassess.
   - A seam found while working or reviewing would widen the agreed scope of work, so it needs a person's approval. It becomes a logged issue to be decided on, not an addition to the existing plan. Logged issues are a list at the end of the plan file that no step works from, and they are shown to the person together at landing. When the plan can't finish without fixing one, it comes back to the person right away.

### 4.5 From a Message to a Landed Change: Sorting, Scope, Windows and the Dial

1. **Every message is sorted first,** into one of four:
   - **talk:** about the conversation itself;
   - **answer:** about the subject, with nothing to deliver;
   - **plan change:** about the request or the open plan;
   - **work:** it changes or delivers something, so it is a plan.

   **A bug is explained before it is planned.** The person first gets a short, plausible chain of events for how it happens, because it is the clear cause and effect that convinces.

   **A reply to talk or to a question changes nothing.** When it holds a patch, inSetu offers that as a plan instead of applying it.

   The plan filter picks the layer, and the layer belongs to the use, not the frame. When one message carries several frames, `frames.md` §3 says which goes first.
2. **From a prompt to a scope.** A person says something like "fix this bug in this file", in any repository, and that has to be enough.
   - inSetu's signals come first: the pinned repositories, the pinned and reference files, the mode, the active step. Then the words. Then a search.
   - A named place is where the search starts. Only words like "only" or "don't touch" make a fence.
   - If the repositories affected can't be worked out from the prompt or the signals, it simply asks. Anything else still unclear is asked right after the ask.
   - After scouting, the plan may adjust its scope downward or upward, freely until it is approved, and it says why. Approving the plan settles what may change.
   - Widening into another repository is a security matter, so it always asks first, and the work there gets a plan of its own (§4.2). Widening or shrinking inside allowed repositories is a matter of prudence and judgment.
3. **Decision windows** *(tentative)*. A person's decisions come in clusters, not as individual points. There are four windows: right after the ask; plan approval; a stop during the build that can't go on without an answer; and landing. A question that comes up between windows waits for the next one, and the work goes on with the most cautious reading, marked as assumed.
4. **The dial** says who answers in each window. The stand-in's answer is **provisional**: acted on, recorded, and reviewed by the person afterwards. Conceptually, the stand-in stands between the user and the planner, and answers for the user where the dial allows it.

   A planner decides what belongs at its level. On a decision that would be the user's, each planner it passes adds its own judgment, without seeing the others. The top-level planner weighs them and decides as the stand-in, or judges alone when the question is its own. The record keeps the judgments and who decided. An issue that a trigger passes straight through (`frames.md` §3) carries only the judgment of the planner that raised it.

   | Window | Architect | Manager | Yolo |
   | --- | --- | --- | --- |
   | After the ask | the person | the stand-in guesses small things, provisional; the person when the ask could mean two different jobs | the stand-in, provisional |
   | Plan approval | the person | the person, with the way out | the stand-in, provisional |
   | A stop in the build | the person | the stand-in settles prudence calls, provisional; the person when the goal, the done when or the way out would change | the stand-in, provisional |
   | Landing | the person | the person | the stand-in, provisional, up to the final commit |

   **Always the person's, at every setting:** widening into another repository, protected files, the final commit, and approving a routine an agent wrote.

   **One card serves every window.** It holds whatever needs the person there: the plan with its review findings, the tests in plain sentences, a stop with its ways out, the choice after every second review round, protected files with their diffs, the issues logged on the way. It is answered whole or sent back with a note, and nothing is written until it is answered. Landing is the exception, since the change is already in the working tree by then: a "no" there offers to undo the plan's changes.
5. **The chat agent talks to the person, and the planner holds the plan.** Inside the plan the planner is the subject (`frames.md` §1), and it surfaces to the user, or to the stand-in, as needed. In practice the top-level planner and the chat agent are one. Planners of lower-level plans are separate instances, and each surfaces to the planner above it. The chat agent sorts the messages (item 1) and brings the person the windows. The planner turns what they ask into plan changes, hands each step to a builder with only what the step needs, and collects findings. Neither writes code, and a planner never reviews its own plan. Ideally the plan, and the directive and prompt scaffolding around it, let any model slip into the planner's role fresh. So the plan records the person's intentions in their own words, each decision with who made it, why and whether it is final, what was ruled out, and where things stand. The role's own instructions stay out of the plan.
6. **A message sent during a run is read between steps, at any level:** as soon as the current model call, test run or patch finishes. It is sorted as in item 1. Talk or a question is answered and the run carries on. A plan change stops the run before the next step it touches. Separate work gets its own small plan, and then the first one resumes. When it can't tell, it holds the next step and asks. Stop works at any moment.
7. **Tests come before code.** Writing the tests is its own step, ahead of the code step. The person approves the tests when they come in; that approval starts their run on the old code, and applying the new code starts them again. Both may come in one reply, with the code held back until the tests behaved as predicted. The test step is completed when the first run has been compared with its predictions, and the code step when the second has. A surprise unsettles the step. One builder writes both for now, and changing an approved test needs approval again. Whether they are the right tests is judged by the blind pair, on the plan and on the diff.
8. **In a web chat, a trip ends only when a person chooses, something runs, or fresh eyes are needed.**

---

## 5. Observability & Two-Level Budgeting: Mechanical Context Ceiling vs. Cumulative Session Spend

`inSetu` separates token and cost governance into two distinct levels reflected directly in the **Two-Part Context Budget HUD**:

1. **Level 1 — Mechanical Per-Call Context Ceiling (HUD Part 1: Live Working Context):**
   - **What It Measures:** The point-in-time input token load entering the active/next `llm` node, compared against the target model's physical `context_length` from `model_catalog.json` (defaulting to `200,000` tokens when unknown).
   - **75% Mechanical Threshold:** The working set is optimal below `75%` of the target model's `context_length`. Crossing `75%` transitions the HUD to `warning` (`Near Ceiling`) and triggers peripheral lens step-down (`full` $\rightarrow$ `slice` $\rightarrow$ `outline`) on non-pinned artifacts; crossing `90%` transitions the HUD to `danger`. Fast-tier scout calls are bounded only by their own model's physical window.
2. **Level 2 — Cumulative Session Spend Watermark (HUD Part 2: Session Token & Cost Ledger):**
   - **What It Measures:** Cumulative session spend (`total_cost_usd`), computed as $\sum (\text{in\_tok} \times \text{rate}_{\text{in}} + \text{out\_tok} \times \text{rate}_{\text{out}})$ across all cognitive tiers (`decision`, `fast`, `standard`, `thinking`, `frontier`). Because `fast`-tier calls cost a fraction of `thinking`-tier calls, `fast` scouting and compaction naturally consume negligible budget while `thinking`/`frontier` calls dominate the watermark.
   - **`web_chat` Imputed Thinking Cost:** Although `web_chat` (`transport: manual`) does not bill an API key, external web chats enforce rolling message/time limits. `web_chat` turns impute standard `thinking`-tier token rates into the session ledger to provide a consistent gauge of session load.
   - **Ratcheting Session Watermark ($X_{\text{new}} = X_{\text{old}} + Y$):** Each session maintains a cumulative spend ceiling $X$ (`budget_limit_usd`, initialized to $X_0$) and an increment step $Y$ (`budget_step_usd`):
     - **API-Based LLM Nodes:** When `total_cost_usd >= X` prior to an automated API LLM call, the run pauses (`status: "paused_for_budget"`). Clicking **Resume Turn** ratchets the session ceiling by $Y$ ($X_{\text{new}} = X_{\text{old}} + Y$) and continues from the paused wavefront.
     - **`web_chat` Nodes (Warning Pass-Through):** When `web_chat` is the active transport and `total_cost_usd >= X`, the orchestrator does **not** halt with a blocking button gate before the handoff. Instead, it proceeds to the Web-Chat Handoff panel with an inline, buttonless budget warning message; submitting the `web_chat` reply implicitly confirms continuation and ratchets $X_{\text{new}} = X_{\text{old}} + Y$ until an automated API LLM call trips the wire.
3. **Collapsible Per-Node Execution Trace ("Thinking"):**
   - Each turn surfaces a collapsible execution trace showing what the current node is, which nodes have already run, and which node is currently running.
   - When a step fans out into parallel branches or shards, the child executions are listed nested under the parent step.

---

## 6. Self-Contained Healing Loops (Epistemic Reconciliation)

Outputs from `llm` nodes are treated as **hypotheses** until ratified by a deterministic `exec` sensor (`topology`, `bridge.sync`, or `testing.run`). Whenever a hypothesis meets a physical system boundary, reconciliation occurs through a **self-contained healing loop**:

1. **Topological Reconciliation:** Candidate file URIs proposed by an LLM scout are clamped against `topology_ledger` (`clamp_uris_to_topology`) before entering `data`.
2. **Syntactic, Anchor & Out-of-Band Collision Reconciliation (Yomama Bridge Loop):**
  - Proposed patch blocks are evaluated in canonical order (`0 .. n`) in memory (`bridge.sync`). If patch `n` fails to anchor or introduces an AST syntax error, an isolated healing loop runs with `[data.pre_buffer_n_minus_1, telemetry.syntax_or_anchor_error, prompt.failed_block_n]` and substitutes the repaired block in-place at index `n`.
  - **Out-of-Band Edit Guard (`snapshot_sha256`):** When `data` mounts a file, the envelope records its `LIVE` disk hash (`snapshot_sha256`). If the developer manually edits and saves the file while an `llm` node is mid-inference, `bridge.sync` detects the hash divergence prior to disk flush, attempts a non-overlapping 3-way rebase against the new `LIVE` state, and—if the modified lines collide—holds the patch in `VIRTUAL` (`diff:live..virtual`) for human review rather than clobbering the out-of-band edit.
3. **Behavioral Reconciliation (Test Diagnostic Loop):** Once patches pass syntax verification, `testing.run` executes the repository's approved test command and writes structured failures (`TestDiagnosticSchema`) into `telemetry`. If `telemetry` reports failures, a bounded convergence loop (`type: loop`) projects `[data.modified_files, telemetry.test_failures]` to repair the regression or atomically rolls back the transaction via `bridge.revert`. Until P18 stages agent writes, routines call `testing.request` (a person starts the run from the test run card) and strict rollback is refused before commit.

---

## 7. Envelope Seeding, Deterministic Capabilities & JIT Compute Materialization

1. **Everything Deterministic Is a Routine Step (`type: exec`) & No-Intervention Paths:**
    - Any deterministic sequence of operations in `inSetu` exposed as a capability (scouting relevant tests for a diff, auditing symbol drift, assembling blast-radius slices, running tests, committing patches, or executing `git.commit` / `git.push` at a milestone sink) must be composable as standard `type: exec` nodes within a Routine DAG.
    - `exec` nodes execute in-process prior to or between `llm` nodes, reading from and mutating the 6 canonical buckets deterministically.
    - **Declarative Intervention Policy (`intervention: none | on_failure | review`):** A routine may declare where it stops for a person. Whatever it declares, its changes wait for the person to apply them, except under the dial's yolo setting (§4.5), which is the person's yes given in advance and is no command of its own. Under yolo the DAG goes on through disk flush once the deterministic gates pass (`bridge.sync` anchor/syntax verification, `snapshot_sha256` collision check, and `testing.run` status `passed`), or heal within bounded convergence loops. What always stays with the person still waits for them, the final commit included (§4.5).

2. **Frontmatter `includes:` Are Initial Envelope Seeds (No Prebuilt Workflow Contexts):**
    - A Routine's frontmatter `includes:` list is strictly a declarative seed list that populates the initial buckets (`governance`, `hierarchy`, `meta`, `data`) when the Routine is invoked.
    - Routines do **not** pre-compile static `ctx://workflows/workflow_*_context.txt` files during background Gather sweeps. Context is materialized Just-In-Time (JIT) when execution reaches an `llm` compute node, after all upstream `exec` nodes (such as `topology.scout_tests` or `context.assemble`) have enriched and pruned the buckets.

3. **The Two-Sided Formal LLM Compute Contract (Ingress & Egress Parity Across API and `web_chat`):**
    `web_chat` (`transport: manual`) is strictly a transport driver where a human acts as the network wire for a paused `type: llm` node. Every `type: llm` node across the OS obeys a symmetric two-sided contract:
    - **Contract A — `LLMCallEnvelope` (Ingress):**
      Before dispatch, the orchestrator compiles the node into two distinct JIT artifacts:
      1. **The JIT Context Payload (Buckets 1–5):** The volatility-ordered serialization of `governance`, `hierarchy`, `meta`, `data`, and `telemetry` (materialized as both a `Full Context` Quickpack and a content-addressed `Same-Window Delta` Quickpack via `web_chat_sent_hashes`).
         - **What a web chat already has:** A file already sent in the same window is listed as "already in your chat window" as long as its content has not changed and the lens it needs now is the same as, or lower than, the one already sent. A file named in the current `QUERY_CONTEXT` is always sent again in full, changed or not: chatbots drop files on their own, and a model that asks for a file back gets it.
      2. **The Prompt Payload (Bucket 6):** The resolved node instructions, `active_plan_prompt_block` banner, `incoming` pipe data, and formal `output_schema` / Yomama Patch Protocol directives—never polluted with raw `<workspace_context>` file dumps.
      Automated drivers transmit `(JIT Context Payload, Prompt Payload)` directly over HTTP/CLI; `web_chat` pauses at the node boundary (`paused_for_user`) and renders the exact same envelope (`_build_handoff_branch`).
    - **Contract B — `process_llm_node_egress` & `process_turn_task_directives` (Egress):**
      The moment a response arrives—whether from an HTTP API call, a resumed `web_chat` handoff (`handoff_responses`), or an ad-hoc paste (`agent/ingest_reply`)—it passes through one canonical egress pipeline:
      1. **Epistemic File/Lens Probes (`<<<<<<< QUERY_CONTEXT`):** Expands requested files/symbols/messages in `RoutineEnvelope` and re-prompts the node (up to 1 hop).
      2. **Epistemic Human Decision Probes (`<<<<<<< ASK_USER`):** Extracts structured clarification questions (`boolean`, `single_choice`, `multi_choice`, `short_text`, up to 1 hop per node when no code patches are present), pauses the node (`status: "paused_for_user"` with `pending_questions`), renders `<insetu-agent-decision-card>` in Chat, and injects the user's structured answers into `Bucket 3: meta` (`recalled_messages_text` / Same-Window Delta) to resume the node.
      3. **Plan Directives (`<<<<<<< TASK_MANAGE` via `process_turn_task_directives`):** Extracts and strips `TASK_MANAGE` blocks, immediately applying plan-initialization/refinement ops (`add`, `update`, `set_active`) via the pure `reduce_plan_actions` reducer while gating completion ops (`complete`, `reopen`, `drop`) as 1-click confirmation actions (or auto-applying when `auto_complete_plan_tasks` is enabled).
      3. **Schema & Patch Validation:** Validates `output_schema` or parses Yomama patch cells (`parse_blocks`) for downstream `bridge.sync` verification and root-boundary prose/patch splitting (`strip_yomama_blocks_keep_prose`).

---

## 8. Universal Context Artifacts, Representational Lenses & Composable RAG

### 8.1 Everything in Context Is a URI-Addressed Artifact (`URI` + `Lens` + `Decay`)
Every item mounted across the 6 buckets—whether a physical source file (`vfs://`), a compiled context or telemetry buffer (`ctx://`), a conversation turn or turn-bound sensor reading (`msg://`), or a structured database record (`mddb://`)—is modeled uniformly as a **Context Artifact** anchored by its canonical URI and projected through a **Representational Lens (`lens`)**:

$$\text{Project}(\text{URI}, \text{lens}, \text{params}) \rightarrow \text{Context Representation}$$

| Artifact Scheme | `full` Lens (Focal / Hot) | `diff` Lens (Temporal Delta) | `slice` Lens (Structural / Warm) | `outline` Lens (Coordinate / Cold) | Decay Axis |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`vfs://` / `ctx://`** *(Files, Docs & `ctx://telemetry/*`)* | Complete current file text (or full failure traceback / terminal buffer) | Interleaved AST diff (`head..live`, `live..virtual`, `head..virtual`) | AST interface signatures & docstrings (`slice_interface`) or structured failure batch (`TestDiagnosticSchema`) | 1-line `CODE_INDEX.md` subtree coordinates or loop ledger receipt (`meta.loop_ledger`) | **Working-Set Idle Turns, Loop Iteration Age & Graph Hop Distance** |
| **`msg://`** *(Session, Turn & Sensor Ledger: `msg://<session_id>` & `msg://<message_id>[#telemetry]`)* | **Turn Dossier (`msg://<msg_id>`):** Prompt, pre/post `__envelope__` working set, DAG `execution_trace`, joined `llm_telemetry` node calls (`prompt_excerpt` + `response_excerpt`), verbatim prose + `raw_content` patches, & `bridge_heal_audit` / test cases | Applied turn patch diff (`bridge.turn_diff` for `transaction_id`) + working-set lens delta | **Session Overview (`msg://<session_id>`)** or **Turn Receipt (`msg://<msg_id>`):** `active_plan` state, tier cost ledger, DAG `execution_trace` tree (`hop1..k`), & 1-line LLM/sensor table | Cold summary block (`compacted_view_json`) or 1-line turn/loop coordinate (`#seq`, mode, tx) | **Turn & Loop Iteration Age** (Hot $\rightarrow$ Warm $\rightarrow$ Cold) |
| **`mddb://`** *(Tracker / Notes / Plan / Records)* | Full Markdown + YAML frontmatter + sub-spans | Record field/body delta | YAML frontmatter + roll-ups + heading tree | 1-line record coordinate (`[id] title • status`) | **Containment / Ur-Graph Distance** |

Because every artifact shares the same `(URI, bucket, lens, tokens)` contract:
* **Uniform Foveated Decay (Level-of-Detail Mipmapping):** As an artifact moves further from the current focal point (in turn age, loop iteration, or graph hop distance), its lens automatically steps down (`full` $\rightarrow$ `slice` $\rightarrow$ `outline`) rather than either bloating the window or vanishing without a trace.
* **Uniform In-Place Promotion (`QUERY_CONTEXT`):** Any `outline` or `slice` artifact across any scheme (`vfs://...`, `ctx://...`, `msg://...`, `mddb://...`) can be promoted back to `full` or `diff` in-place via `<<<<<<< QUERY_CONTEXT`.

* **Standard Code & Document Lenses:**
    1. **`full` (Pure Semantic Data):** The complete current content of the resource on disk. Used for primary edit targets and self-contained `n-1` patch healing.
    2. **`diff` (Temporal Delta + Enclosing AST Scope across the State Triangle):** The single-stream interleaved diff (`format_interleaved_file_diff`) showing `-` / `+` changes inside full enclosing AST function scopes alongside the 1-line signature skeleton of untouched sibling functions. Because a file in `inSetu` spans three temporal states—**`HEAD`** ($S_{\text{git}}$, the last Git commit or pre-turn keyframe snapshot), **`LIVE`** ($S_{\text{live}}$, the current working file on disk/VFS), and **`VIRTUAL`** ($S_{\text{virtual}}$, the staged in-memory buffer produced by a dry-run patch evaluation or unsaved editor buffer)—the `diff` lens parameterizes any pair `(base -> target)` across the triangle:
      - **`diff:head..live` (Working Tree Diff — Default):** Projects $S_{\text{git}} \rightarrow S_{\text{live}}$, showing all uncommitted modifications currently on disk relative to `HEAD` (used by `/wrap`, `/audit`, and `git_diffs`).
      - **`diff:live..virtual` (Staged Turn Delta):** Projects $S_{\text{live}} \rightarrow S_{\text{virtual}}$, isolating the exact delta a staged in-memory patch batch (`bridge.sync` with `dry_run=True`) will apply to the current working file before touching disk.
      - **`diff:head..virtual` (Cumulative Net Diff):** Projects $S_{\text{git}} \rightarrow S_{\text{virtual}}$, showing the net end-to-end change relative to `HEAD` if the virtual in-memory state is committed (eliminating multi-turn churn noise during pre-commit review).
    3. **`slice` (Structural / Interface Guide):** The AST interface projection (`slice_interface`) retaining imports, exports, type/function signatures, docstrings, and requested symbols while eliding implementation bodies.
    4. **`outline` (Coordinate Map):** The ultra-compact 1-line-per-symbol summary (`CODE_INDEX.md` projection) used to orient scouts and show suite-wide test coverage at minimal token cost.
* **Multimodal & Domain Lenses (Extensible via Lens Providers):**
    - **`render`:** Rasterized visual projection of a synthetic model, diagram, or live UI component (e.g., headless browser/Playwright viewport capture).
    - **`transcript`:** Textual projection of an audio or voice recording resource.

Because the canonical URI stays invariant across lenses, a Routine step or user HUD action can **promote or demote** a resource in-place (e.g., `outline` $\rightarrow$ `slice` $\rightarrow$ `diff` $\rightarrow$ `full`) without duplicating entries or losing provenance.

**The provider contract.** Every scheme above, and any domain provider outside code, implements one lens contract: `project`, `neighbours`, `outline_root` and `resolve`, with distance bands owned by the envelope rather than the provider. See `vfs://insetu/docs/plans/2026-11-12-lens-contract.md` (roadmap P25).

**The outline root.** An outline is always an outline. `outline_root` serves the blurriest lens, the best whole fit for the budget, and never substitutes a slice; a slice may accompany an outline but never replaces one. Every line is a name, a count and a few words. Levels are whole: a provider serves the finest level that fits, never part of one, so the same scope and budget always give the same outline. The budget is a share of the model's input limit (the smallest, when a routine uses several), decided when the run starts and kept. The root has no focus; detail near the targets comes from distance bands.

**Categories.** When a scope's finer levels do not fit, categories sit above them: a derived tree kept by one engine mechanism for any provider, not a feature of code. For code the levels are `CODE_INDEX.md`, then the file tree, then categories as soon as files do not fit. There is no directory-depth level, because folders carry meaning only when people keep them disciplined. The bounds decide the tree's structure, the budget decides how much of it is seen at once, and the targets and the model's own requests decide where it is seen deeper. Nodes split at their own level and depth grows only at the top, so every branch stays the same depth. A change bubbles up and stops at the first level it does not affect. A person's descriptions win. With no model, the folder structure is the deterministic fallback.

### 8.2 Declarative Input Dependencies (`requires:`) & Default Fallbacks
Routines and RAG execution nodes declare what resource lenses they require and how to populate them when the user does not attach explicit overrides:
* **User-Attachment Precedence:** If the user invokes a routine with explicit attachments matching the dependency (for example, attaching a specific diff bucket or dirty files when invoking `/wrap`), those resources seed `data` under the requested lens.
* **Deterministic Repo/Scope Fallback:** If no matching user attachment is provided, the dependency resolves its `default` selector against `topology_ledger` (for example, selecting all `git_status != ''` files in the target repository—or within the colon-scoped `:sub_bucket`—and mounting them into `data` with `lens: "diff"`).

### 8.3 Proximity Filters, Cross-Domain Jumps & Foveated Lens Decay
*(See `vfs://insetu/docs/models/proximity_filters_and_domain_jumps.md` for the complete formal specification, multiplex schema syntax, and multi-stage pipeline grammar.)*

Rather than hardcoding a single monolithic "blast radius" heuristic, `inSetu` models RAG retrieval as a composable algebra of **Proximity Filters** (within-domain expansion) and **Domain Jumps** (cross-domain projection), grounded in **Multiplex Graph Theory**, **Heterogeneous Information Network (HIN) Meta-Paths**, **Software Traceability**, and **Reciprocal Rank Fusion (RRF)**:

1. **Proximity Filters (Parameterized Traversal Over Multiplex & Continuous Spaces):**
    A Proximity Filter $F(S_0, \text{basis}, k, \text{lens\_schedule})$ takes a seed set $S_0$ (attached URIs, dirty diff symbols, or a query string), measures distance along a specific algorithmic **`basis`** up to depth/band $k$, and emits ranked `(uri, symbol_or_span, distance_band, score, lens)` tuples across four canonical filter families:
    - **Syntactic AST Graph (`basis: ast.call_graph` | `ast.module_imports`):** Discrete hop distance ($d = 1, 2, 3\dots$) across Tree-Sitter / `ast` function call graphs and module import trees.
    - **Evolutionary & Conditioning Graph (`basis: affinity.co_change` | `affinity.conditioning`):** Discrete hop distance weighted by patch-ratified Hebbian co-change (`same_tx`, `adjacent_tx`, `same_session`) and `Read -> Patched` conditioning edges.
    - **Lexical & Fuzzy String Spectrum (`basis: string.<fuzziness>`):** Continuous lexical distance ($d \in [0.0, 1.0]$) with configurable `fuzziness`: `exact` / `regex` ($d=0.0$), `identifier_parts` (splitting `camelCase`/`snake_case` tokens across language boundaries), `bm25` (SQLite FTS5), and `trigram` / `levenshtein` (surviving typos, diacritics, and near-duplicate code blocks).
    - **Semantic Vector Space (`basis: vector.cosine`):** Continuous embedding similarity anchored to structural units (`symbol_ledger` functions, `md_records` heading spans, and `governance` subsections) rather than arbitrary character chunks.
    - **Custom Multiplex Schema Layers (`basis: schema.<name>`):** Repository-declared relational layers in `.insetu-data/schema.yaml` or `settings/topology.md` built from three core relational primitives—`same_property` (equivalence join, e.g., presets sharing a logical `midi_channel`), `numeric_window` (metric adjacency, e.g., a physical `bank_number` $\pm 1$ or `seq_order` $\pm 1$), and `edge_ref` (directed pointer hop, e.g., `Bank Jump` targets or `ur:` links)—allowing the same set of nodes to be traversed along distinct physical vs. logical topologies.

2. **Cross-Domain Jumps (HIN Meta-Paths & Polyglot Traceability):**
    A **Domain Jump** ($\text{Jump}(S_{\text{origin}}, \text{target\_domain}, \text{bridges})$) projects active nodes from an origin domain (e.g., `source`) across an ontological or language boundary into a target domain (`verification.unit`, `verification.behavioral`, `verification.fitness`, `verification.parity`, `governance`, or `work`). To bridge domains even when they share no programming language or direct AST imports (such as Python behavioral tests executing JS modules via Node, or UX tests querying DOM tags), Domain Jumps combine six **Bridge Linkers** via scale-free **Reciprocal Rank Fusion (RRF)**:
    - **`bridge.explicit_contracts`:** Parity registries (`tests/parity/*.json`), plan `test_contract:` annotations, and Tracker ticket target links.
    - **`bridge.cross_lang_refs`:** String-literal specifiers crossing runtime boundaries (`/static/extensions/...` URLs, `<sutram-*>` custom element tags, and `@route` / `ctx.call("<ext>.<verb>")` capability IDs).
    - **`bridge.ast_symbols`:** Same-language imports and cross-language exported identifier occurrences.
    - **`bridge.affinity`:** Language-agnostic Hebbian co-change and co-failure edges from `bridge_ledger`.
    - **`bridge.stem_and_tags`:** Normalized filename/identifier stem alignment and shared frontmatter facets.
    - **`bridge.vector_intent`:** Semantic similarity between source symbol docstrings and behavioral/UX test docstrings.

3. **Foveated Distance-to-Lens Decay (`full` $\rightarrow$ `slice` $\rightarrow$ `outline`):**
    To prevent multi-hop graph expansion ($d \ge 2$) from causing an $O(b^k)$ token explosion, every Proximity Filter and Domain Jump maps hop distance (or RRF rank band) directly to a Representational Lens:
    - **Band 0 (Focal Seeds / Top-K Primary Targets):** Mounted at **`full`** (or **`diff`**) lens.
    - **Band 1 (1-Hop Callers/Callees, Coupled Tests & Same-Channel Peers):** Mounted at **`slice`** lens (signatures, types, docstrings, and YAML metadata).
    - **Band 2+ (Extended Perimeter & Suite Map):** Mounted at **`outline`** lens (1-line coordinates), giving `llm` nodes complete topological awareness with 1-hop `QUERY_CONTEXT` authority to promote any perimeter node to `slice` or `full` on demand.

4. **The Two-Speed Lifecycle: LLM-Synthesized Setup, Deterministic Per-Turn Execution:**
    - **Cold-Start & Major Structural Shifts (LLM-Assisted Schema Authoring):** When a repository is first onboarded—or when `topology.audit_upkeep` detects structural drift (new unmapped directories, new `schema.yaml` kinds/fields, or orphaned test suites with zero bridge edges)—an upkeep/onboarding routine uses the LLM once to propose declarative `proximity_filters` and `domain_jumps` in `.insetu-data/settings/topology.md` or `.insetu-data/schema.yaml` for human review.
    - **Iterative Everyday Turns (100% Deterministic, 0 Tokens):** Once declared (or using the zero-config default RRF recipe for standard code and `md-db` repos), all per-turn execution in `rag.seed_diffs`, `rag.blast_radius`, and `rag.scout_tests` runs deterministically in milliseconds over SQLite (`topology_ledger`, `symbol_ledger`, `md_records`, `affinity_edges`, and FTS5) as standard `type: exec` DAG units.

### 8.4 The Coupling Graph: Hebbian Affinity & Asymmetric Conditioning
To retrieve functionally coupled files and governing documentation that do not share direct AST imports, `rag.blast_radius` and `rag.scout_tests` query a hybrid coupling graph combining **Patch-Ratified Hebbian Affinity** with **Static Citation Anchors**. Raw UI pinning or read-only `/ask` attachments are ignored to prevent conversational noise from polluting the graph.

1. **Symmetric Write $\leftrightarrow$ Write Coupling (3-Tier Patch Co-Occurrence):**
  Derived strictly from committed `bridge_ledger` transactions (enabling zero-config bootstrap from existing ledger/Git history) with multi-day exponential decay:
  - **Intra-Transaction (`same_tx`, Weight `3.0`, 14-Day Half-Life):** Files modified together inside the exact same `bridge.sync` `transaction_id`.
  - **Adjacent-Turn (`adjacent_tx`, Weight `2.0`, 10-to-14-Day Half-Life):** File $A$ patched in Turn $N$ and File $B$ patched in Turn $N+1$, capturing immediate cause-and-effect repair pairs across iterative turns and healing loops.
  - **Intra-Session (`same_session`, Weight `1.0`, 7-Day Half-Life):** Files modified within the same session or rolling transaction window.

2. **Asymmetric Read $\rightarrow$ Write Conditioning (`context_to_patch`):**
  - Because read-only governance files (`docs/models/*.md`, ADRs, contracts) and stable reference modules are rarely patched alongside the code they govern, the graph records directed conditioning edges (`Read(A) -> Patched(B)`).
  - **Patch Ratification Gate:** An edge from unpatched resource $A$ (present in `governance` or `data` during the turn) to target $B$ is reinforced **only** when `bridge.sync` ratifies and commits a patch to $B$. Future mutations or scouts targeting $B$ automatically pull $A$ into the envelope.

3. **Zero-Decay Static Citation & Landmark Edges (`citation_edges`):**
    - During topology scans, the indexer deterministically links `docs/models/*.md`, ADRs, and contracts to the `vfs://` files, directories, and module stems they explicitly cite in prose or frontmatter.
    - These structural edges carry **zero time decay**, guaranteeing that subsystem mental models remain permanently wired to their target modules even before the first session turn is executed.

### 8.5 Cross-Repository Federated RAG (`vfs://<repo>/` Boundary Crossing)
In a multi-repository workspace (such as `insetu`, `sutram`, and `akasa`), architectural changes routinely span repository boundaries—for example, updating a `<sutram-*>` web component in `vfs://sutram/`, a shared schema in `vfs://akasa/`, and a consumer view or capability route in `vfs://insetu/`. Because every URI in the 6-bucket envelope is canonically qualified as `vfs://<repo>/<path>` and indexed in a shared workspace SQLite ledger, RAG units operate natively across repository boundaries:

1. **Workspace-Global Hebbian & Citation Graph:**
    - `bridge_ledger`, `affinity_edges`, and `citation_edges` key all nodes by their full `vfs://<repo>/<path>` URI rather than repo-relative paths.
    - Modifying files across `insetu`, `sutram`, and `akasa` within the same transaction (`same_tx`), adjacent turns (`adjacent_tx`), or session (`same_session`) automatically forms cross-repo Hebbian affinity edges. When a file in `insetu` is later targeted, `rag.blast_radius` automatically mounts its coupled `sutram` or `akasa` counterparts at `slice` lens.

2. **Deterministic Cross-Repo Bridge Linkers:**
    - Beyond direct language imports (`from akasa...`, `@sutram/...`), the symbol indexer links cross-repo boundaries across three workspace bridge surfaces:
    - **UI Custom Elements:** Custom element registrations (`customElements.define('sutram-...', ...)`) in `sutram` $\leftrightarrow$ tag instantiations (`<sutram-...>`) in `insetu`.
    - **Capability & RPC Identifiers:** `@route("<ext>.<verb>")` definitions $\leftrightarrow$ `call("<ext>.<verb>")` client/SDK invocations across repos.
    - **Cross-Repo Doc Citations:** Mental models or contracts in one repo citing `vfs://<other_repo>/...` URIs.

3. **Federated `hierarchy` & Multi-Repo `rag.seed_diffs`:**
    - `topology.overview` and `hierarchy` include `CODE_INDEX.md` symbol maps for the primary repository alongside public export/component maps for federated workspace repositories (`insetu`, `sutram`, `akasa`), enabling `scout_targets` and in-node `QUERY_CONTEXT` probes to select and promote files from any mounted repo in the workspace.
    - When `/wrap` or `rag.seed_diffs` runs without an explicit repo filter, or with `scope: workspace`, it can aggregate dirty diffs across all modified workspace repositories into a unified `data` envelope.

---

## 9. The Session Thread Ledger: Conversational Loops, State-Transition Nodes & Rewind Orthogonality

Every Chat Session (`chat_sessions`) is a persistent state ledger maintaining two coupled channels across turns:
1. **The Thread Transcript (`meta.history` — Canonical Procession + Active Compacted View):**
   - **Canonical Procession:** The session maintains the complete, ordered procession of original messages (`user` prompts, `assistant` prose, `raw_content` patches, and `transaction_id` receipts), each with a stable identifier (`msg_<id>`) and monotonic sequence number (`seq`).
   - **Active Compacted View:** In parallel, the session maintains the current compacted representation injected into prompts (recent turns verbatim, intermediate turns as concise receipts, and older turns condensed into a session summary), retaining references to the original message IDs so any earlier turn can always be referenced or recalled in full by the user or agent.
   - **The ledger only grows.** Deleting a message is a forward rewind (§9.1): the message and everything after it stay in the ledger, marked superseded, and leave the active procession and the compacted view. In the chat they collapse into one small message ("N messages rewound") that can be expanded to show them. Removing text for good is a purge, a full delete; it is a separate action and not needed yet.
2. **The Session Working Set (`data.working_set` & `meta.active_plan`):** The rolling set of files attached or modified across recent turns (`a.py, b.py, c.py, d.py`), governed by the 5-turn TTL lens decay (`full` for 5 turns $\rightarrow$ `slice` at turn 6 $\rightarrow$ evicted at turn 9, with explicitly user-pinned files exempt while scout-added files decay normally).

### 9.1 Every Message Node Is a Self-Contained Cognitive Restore Point (Orthogonal to File History)
To support deterministic rewinding and retrying from any prompt in a conversation without turning the chat ledger into a shadow version-control system ("mini-git"), `inSetu` enforces a strict boundary between **Cognitive Session State** and **Physical File State**:
1. **Self-Contained Cognitive Envelope Snapshots & Turn Telemetry Binding per Node:**
   - Every message node in `chat_messages` records not only its text and point-in-time file hashes, but also the **Cognitive Envelope Snapshot** (`context_hashes_json["__envelope__"]`) and foreign-key link (`turn_msg_id`) to all telemetry generated during that turn:
     - **On a `user` Prompt Node (Pre-Turn Entry State):** Records the invoked `mode`, `routine_id`, `scope`, and visible command trigger (`/code`, `/plan`, `/ask`, etc.), alongside the exact pre-turn `working_set` (before that turn's scout ran), the plan's link and place (a plan without a file, whole), and external `web_chat` `sent_hashes`.
     - **On an `assistant` Reply Node (Post-Turn Settled State & Execution Trace):** Records the settled post-turn `working_set` (`uri`, `lens`, `tokens`), the plan's link and place (a plan without a file, whole), ratified `sent_hashes`, and the settled `execution_trace` tree (so a turn's DAG trace and hop children remain permanently inspectable after `chat_sessions.checkpoint_json` clears).
     - **Turn-Bound Telemetry (`turn_msg_id` on `llm_telemetry` & `bridge_heal_audit`):** Every LLM inference call (including fast scout hops and `web_chat` handoffs) and every Yomama Bridge auto-heal record executed during a turn is stamped with `turn_msg_id`. Projecting `msg://<session_id>` at `slice` lens (`00_session_overview.txt`) and `msg://<message_id>` at `full` lens (`turn_<NNN>_dossier.txt`) powers both in-chat `QUERY_CONTEXT` recall and downloadable `.zip` / Gather diagnostic bundles without a separate telemetry serializer.
2. **Forward Rewind (`agent.rewind` and message delete — Append-Only, Zero Disk File Reversion):**
   - Rewinding to any `user` prompt node $k$, or deleting message $k$, brings the session back to its state before $k$ **as the newest entry in the ledger**. A rewind entry is appended that records the restored state, the session's `working_set`, link to its plan and `sent_hashes` return to the exact pre-Turn-$k$ entry snapshot (evicting any files added by Turn $k$'s aborted or superseded scout), any paused checkpoint is cleared, and cold compaction blocks overlapping $\ge k$ are invalidated.
   - **Nothing is deleted.** Message $k$ and every message after it stay in `chat_messages`, marked superseded by the rewind entry. They leave the active procession, the next turn's history and the compacted view, but keep their `msg://` addresses and `seq` numbers, so every reference to them still resolves. New turns continue the numbering.
   - **Rewind and delete differ only in the composer.** A rewind restores the composer's `/mode` trigger and prompt text from $k$, ready to edit and resend; a delete leaves the composer as it is.
   - **In the chat**, the superseded messages collapse into a single small message at the point of the rewind, expandable to show them.
   - **A purge is separate.** Removing a message's content for good (a full delete) is a different, explicit action from a rewind or a delete, and is not built yet.
   - Rewinding the conversation **never** reverts physical files on disk, a plan's file included. When the plan has changed since, the rewind's message says so. Physical file history and undo belong exclusively to the Yomama Sync Bridge (`bridge_ledger` / `/undo`) and Git (`bonsai`); a rewound prompt always evaluates against the current live state of the workspace files on disk.
3. **Corrupt session state heals from the ledger.** When a stored session field fails to parse (working set, the plan's link and place, or a plan without a file whole, web-chat state), it is restored from the newest assistant turn whose snapshot of that field parses. The raw value is quarantined in the same transaction, and the person gets a repair notice in the chat naming the field and the turn it was restored from. The default is used only when no snapshot parses. Two fields are not in the snapshots: the token ledger resets with a notice, and the compacted view resets and re-compacts on the next turn, since it is derived. Read-only paths heal in memory and write nothing. The bytes are never repaired mechanically.

---

## 10. Execution Threading, `ctx://`, and `vfs://` I/O Contracts

To prevent worker-pool starvation, mid-turn VFS write echoes, and unmounted-volume failures across production and unit tests, the Agent Harness and RAG pipeline obey four strict execution and storage boundaries:

1. **Law 1 — Single-Hop Worker Dispatch & No Unawaited Routine Jobs:**
   - **HTTP Boundary (`202 Accepted`):** Top-level user actions (`POST agent/prompt`, `POST bridge/sync`, `POST gather/pack_selection`) submit a background job via `ctx.jobs.submit(..., job_category="ui_blocking")` so the HTTP thread returns immediately.
   - **In-Process Composition (`ctx.call(..., wait=True)`):** When a worker or routine invokes a capability in-process, it MUST call `ctx.call(..., wait=True)`. Declarative routines (`orchestrator.py`) execute deterministically wavefront-by-wavefront and MUST NEVER fire unawaited `ctx.call(..., wait=False)` background tasks that outlive the turn or test boundary.
2. **Law 2 — In-Memory `RoutineEnvelope` & Scratch vs. Published `ctx://contexts/` Artifacts:**
   - **In-Flight Turn State (`RoutineEnvelope` & `ctx.jobs.write_scratch`):** Intermediate context projections (`neighborhood_code_index_outline`, `session_transcript_history`, `delta_content`, and node outputs `< 256 KB`) remain **in memory** inside `RoutineEnvelope`. Node outputs $\ge 256\text{ KB}$ spill to `ctx.jobs.write_scratch(...)` (`.insetu/cache/scratch/`), which bypasses the VFS write queue, `topology_ledger`, and `manifest_ledger`.
   - **Published Context Packs (`ctx://contexts/`):** The `ctx://contexts/` volume is reserved exclusively for compiled, manifest-registered context packs written via `ctx.compile_context` (`gather.pack_selection` and `context.assemble`). `orchestrator.py` MUST NOT call raw `ctx.vfs.save("ctx://contexts/...", ...)` during node execution.
   - **Topological Buckets vs. Recipe Snapshots (`manifest_ledger` Lifecycle):** Published `ctx://contexts/` entries divide into two lifecycles: (a) **Topological Buckets** (`meta.type == "gather"`, excluding `Quickpacks` / `Exported Contexts`), which track repository `dirtyBuckets` watermarks and self-heal via `generate_context_file()`; and (b) **Recipe Snapshots** (`meta.domain` in `{"Quickpacks", "Exported Contexts"}` or `meta.type == "telemetry"`), which are point-in-time snapshots that never trigger full-workspace recompiles in the UI and self-heal on cache miss directly from their recorded `manifest_ledger` `files` recipe (or `bridge.compile_telemetry`).
3. **Law 3 — Read-Only `vfs://` Orchestrator Boundary:**
   - During a routine turn, `orchestrator.py` and `context_assemble.py` treat `vfs://<repo>/...` as strictly read-only (`ctx.vfs.read`). All repository mutations flow exclusively through `ctx.call("bridge.sync", ...)` (for code and patches) or `_persist_routine_response` (for declared document outputs).
4. **Law 4 — Lazy Declarative Volume Self-Healing (`vfs_mount_missing`):**
   - If a `ctx://<volume>` URI (`ctx://routines`, `ctx://prompts`, `ctx://contexts`, `ctx://diffs`, `ctx://settings`) is read or written before ` workspace_boot` or after a test-harness reset, the `vfs_mount_missing` hook delegates directly to the owning `InSetuExtension.mount_volumes(workspace_id)` so `TemplateOverlayVFSDriver` and custom volume drivers are preserved without clobbering scheme drivers.

## 11. Routine Archetypes: How Routines Read the Session

All Routines execute within this session ledger and **write** their final turn receipt and any newly patched files back into the session. However, Routines divide into two execution archetypes based on how they **read** from the session and how they leave the composer state:

### 11.1 Sticky Conversational Loop Routines (`/auto`, `/code`, `/ask`, `/plan`)
* **Purpose:** Iterative, multi-turn human-AI collaboration where each turn builds on the conversational thread.
* **Reads Thread History (`use_history: true`):** Ingests the compacted Thread Transcript (4 hot verbatim messages + warm turn receipts including `files_patched` + cold `<session_summary>`) alongside the active Working Set (`data.working_set`).
* **Sticky Composer Behavior (`sticky: true`):** Remains active as the selected mode across consecutive turns so the developer can iterate naturally over the thread without re-selecting `/code` or `/plan`.

### 11.2 One-Shot Task Routines (`/test`, `/wrap`, `/closeout`, `/audit`, `/upkeep`, `/ratchet`)
* **Purpose:** Focused, self-contained engineering pipelines invoked at milestones during a session.
* **`/audit`** is the core audit routine (§4.3 item 5), at every scope.
* **Ignores Conversational Chatter (`use_history: false`):** Does **not** inject the conversational prompt/answer history into its LLM nodes, preventing prior chat prose from polluting or biasing the task.
* **Pulls Context Selectively from Session & Workspace (`requires:`):** Pulls only the concrete artifacts it needs from the session (for example, `/test` pulls the session's modified/working-set files `a.py, b.py, c.py, d.py` and runs `rag.scout_tests` to attach their relevant unit tests; `/wrap` pulls dirty repository diffs and scouts their tests).
* **Writes Clean Turn Receipt Back to Thread History:** Upon completion, records a structured turn entry in the session's Thread Transcript (e.g., *"Test performed on `a.py, b.py, c.py, d.py`"* + diagnostic/resolution summary + `files_patched`) and updates the Session Working Set so subsequent `/code` turns have full visibility into what the one-shot routine did.
* **One-Shot Composer Reset (`sticky: false`):** Automatically returns the composer trigger to the prior conversational mode once the one-shot execution completes.

---

## 12. Bounded Continuous Convergence Loops (`type: loop`)

Routines support bounded autonomous iteration (`max_iterations: M`, `until: "<condition>"`) across two operational scales without suffering context-window inflation:

### 12.1 The Two Loop Scales
1. **Inner Tactical Convergence Loops (e.g., `max_iterations: 5` — Test & Lint Clearing):**
  - **Objective:** Drive a concrete empirical sensor in `telemetry` to zero errors (`until: "{{ telemetry.test_diagnostics.status }} == 'passed'"`).
  - **Cycle:** `exec (testing.request)` $\rightarrow$ `llm (triage_and_fix)` $\rightarrow$ `exec (bridge.sync)` $\rightarrow$ repeat until `status == 'passed'` or `iteration == 5`. Until P18, `testing.run` is banned in routines, so each pass waits for a person to start the requested run.
2. **Outer Strategic Execution Loops (e.g., `max_iterations: 20` — Plan $\rightarrow$ Execute $\rightarrow$ Test):**
  - **Objective:** Autonomously step through a multi-task architectural plan (`meta.active_plan`) until all tasks are complete (`until: "{{ meta.active_plan.unchecked_count }} == 0"`).
  - **Cycle:** On iteration $k$, a deterministic cursor selects the next unchecked task `- [ ] [S1.T_k]` from `meta.active_plan`, rotates the `data` bucket to mount that task's `targets` (`full` lens), blast-radius interfaces (`slice` lens), and `test_contract` (`full` lens), executes the edit and inner test verification, marks `[x] [S1.T_k] (tx_...)` in `meta.active_plan`, and advances to iteration $k+1$.

### 12.2 Markovian $O(1)$ Context Invariant Across Iterations
Bounded loops must **never** accumulate raw LLM outputs or full test logs from prior iterations into a growing transcript:
* **In-Place Bucket Refresh:** At the start of iteration $k$, `data` reflects the current post-patch VFS files on disk and `telemetry` is **overwritten** with the latest sensor reading (e.g., only the tests still failing on iteration $k$).
* **Compact Episodic Loop Ledger (`meta.loop_ledger`):** Prior iterations are represented solely by a 1-line-per-iteration micro-receipt in `meta.loop_ledger` (e.g., `[Iter 2/5]: Patched c.py (tx_9b2c) -> failed_count dropped 3 -> 1; remaining: test_edge_case`), preventing the model from repeating a failed hypothesis while keeping token usage flat ($O(1)$) from Iteration 1 through Iteration 20.

### 12.3 Loop Safety & Termination Guardrails
Every bounded loop enforces three deterministic circuit breakers in addition to `max_iterations`:
1. **Stagnation & Oscillation Circuit Breaker:** The orchestrator fingerprints `(data_hash, telemetry_failure_signature)` after each iteration. If two consecutive iterations yield an identical failure signature (stagnation) or revisit a prior state hash (A $\leftrightarrow$ B oscillation), the loop halts early (`status: "halted_stagnant"`) rather than burning the remaining turn budget.
2. **Pre-Loop Rollback Anchor (`pre_loop_tx_anchor`):** Before Iteration 1 mutates any file, the orchestrator records a keyframe transaction boundary in `bridge_ledger`. Each iteration's `bridge.sync` commit is appended to the loop's transaction chain, enabling either single-iteration step-back (if an iteration increases failure count) or atomic full-loop rollback (`on_exhaustion: "rollback"`) if the loop fails to converge under `strict_test_enforcement`.
3. **Checkpoint & Cancellation Yielding:** Between every iteration (and at every `web_chat` handoff node), the loop checks `_is_cancelled()` and persists `meta.loop_ledger` + `wavefront_index` to `chat_sessions.checkpoint_json` so long-running 20-turn loops can be paused, inspected, or resumed cleanly.

**Churn while building a plan.** Three things raise an alarm: the same test fails twice for the same reason after two different fixes; the code goes back to an earlier state; or a later step changes lines that an earlier step wrote (an overlap that only prompts the look). Code catches exact repeats. The fast tier role judges the fuzzier cases, such as the same failure in other words, or a real conflict against a harmless overlap; it can raise an alarm and can't cancel one that code raised. With no fast model set up, only exact repeats raise an alarm, and an overlap is just recorded. The thinking tier role finds the seam, reading what has been tried, and the person gets the ways out and what each does to the plan. **Two fix attempts are the limit, whatever the reason:** when a step's tests still fail after two, the step stops and comes back to the person with what was tried. They choose to continue, which allows two more, to change the plan, or to stop. Who settles a stop follows the dial (§4.5). Each of these calls is recorded with what turned out to be true.

---

## 13. In-Node Epistemic Probes, Human Decision Checkpoints & Scoped Capability Invocation (`QUERY_CONTEXT`, `ASK_USER` & `CALL_CAPABILITY`)

While predictable pipeline stages (`bridge.sync`, test gates, upfront RAG scouting) are modeled as explicit `type: exec` nodes in the Routine DAG, an `llm` node frequently needs to pull a missing file/symbol into `data` mid-inference or invoke a whitelisted domain capability (such as querying or transitioning a Tracker ticket, extracting a symbol slice, or inspecting a diff) without requiring a hardcoded multi-node sub-graph.

`inSetu` exposes the `InSetuExtension` Capability Registry (`get_registered_capabilities()`) to `llm` nodes through **Scoped Capability Binding**:

1. **Declarative Capability Whitelisting (`capabilities:`):**
  - **Default Read-Only Probes:** Every `llm` node (unless `max_probes: 0`) automatically possesses read-only epistemic probe authority to fetch/promote `vfs://` resource lenses (`full`, `slice`, `diff`, `outline`), slice AST symbols (`cartographer.extract`), and search workspace text (`fs.search`).
  - **Scoped Node Grants:** A node may declare `capabilities: ["<ext>.<verb>", ...]` (or namespace wildcards such as `tracker.*`) to grant the LLM permission to invoke specific registered capabilities during that step.
  - **Hard Security Ceiling (Tier 0 Guardrail):** Human-only capabilities (no method a machine may call, `is_machine_callable`: `dev.exec`, `testing.approve`, `testing.run`, `preview.open_lan`, `system.extensions.workspace.approve`, etc.) can **never** be granted to or invoked by an `llm` node. In read-only modes (`/ask`), grants are further clamped to the routes that declare `risk="read"` (`is_read_only_safe_capability`). All source code file modifications must still flow through Yomama `FILE:` patch blocks into `bridge.sync`.

2. **JIT Schema Projection into the `prompt` Bucket:**
  - For each capability granted to an `llm` node, the prompt compiler inspects `get_registered_capabilities()` and projects the route's docstring and `TypedDict` request schema (`typeddict_to_openapi`) into the node's `prompt` bucket.
  - Because only the node's explicitly granted capabilities are projected (rather than all OS routes), token overhead remains minimal and parameter contracts stay 100% synchronized with backend route definitions.

3. **Transport-Agnostic Invocation (`CALL_CAPABILITY` & `QUERY_CONTEXT`):**
  - To maintain 100% parity across cloud APIs, local models, CLI binaries, and manual copy-paste `web_chat`, models request capability execution using structured Yomama blocks (`<<<<<<< CALL_CAPABILITY` with `CAPABILITY: <ext>.<verb>` and `ARGS: {...}`, terminated by the standard execute marker).
  - For file and lens requests, `<<<<<<< QUERY_CONTEXT` serves as a concise alias that promotes or mounts the requested `vfs://` resource and lens directly into `data`.

4. **Deterministic Bucket Routing & Bounded Re-Evaluation (`max_probes: K`):**
  - When an `llm` node emits a `CALL_CAPABILITY` or `QUERY_CONTEXT` block, the orchestrator validates the capability against the node's whitelist, executes `ctx.call(capability, wait=True, **args)` in-process, and routes the result into the canonical bucket rather than appending raw dumps to chat history:
    - **File / Symbol / Diff Reads** $\rightarrow$ Mounted or lens-promoted in-place inside **`data`**.
    - **Topology / Search Queries** $\rightarrow$ Mounted into **`hierarchy`**.
    - **Diagnostic / Domain Capability Outputs** $\rightarrow$ Recorded in **`telemetry`** (under `telemetry.capability_results`).
  - Each `llm` node is governed by a `max_probes` ceiling (defaulting to `max_probes: 2`, configurable from `0` to `3`, max 5 calls per pass). Once `probe_attempt == max_probes` is reached, capability call directives are stripped for the final pass so the model must synthesize its output.
  - **`web_chat` Parity:** Ingesting a `web_chat` reply containing `CALL_CAPABILITY` or `QUERY_CONTEXT` executes the capability in-process, updates the target buckets (`data` / `hierarchy` / `telemetry`), refreshes the JIT **[Context]** artifact in the Handoff UI, and keeps the handoff focused on the current node for the final reply.

5. **Epistemic Human Decision Probes (`<<<<<<< ASK_USER` — Thinking Tier Only) vs. Non-Blocking Fast-Tier Clarifications:**
  - **Strict Anti-Laziness Hierarchy:** An `llm` node must **never** ask the user a question that the repository's files, schemas, or tests can answer—missing codebase facts must always be fetched via `<<<<<<< QUERY_CONTEXT`. `<<<<<<< ASK_USER` is reserved strictly for genuine architectural trade-offs, destructive confirmations, or underspecified product requirements.
  - **Two-Tier Ergonomics (Fast vs. Thinking):**
    1. **Fast Tier (`scout_and_plan_loop`):** Never blocks on `ASK_USER`. A scope fork that `plan_tasks` spots goes to a decision window (§4.5), and until it is answered the work goes on with the most cautious reading, marked as assumed.
    2. **Thinking Tier (`generate_patch`, `/plan`, `/ask`):** May emit a single `<<<<<<< ASK_USER` block (1–3 questions of type `boolean`, `single_choice`, `multi_choice`, or `short_text`, terminated by `>>>>>>> EXECUTE`, max 1 hop per node). Both API and `web_chat` transports pause on the node and render `<insetu-agent-decision-card>` in Chat (with automatic `"Other (specify)..."` fallback inputs on choice questions); submitting the card serializes `=== USER DECISION RESPONSES ===` into `Bucket 3: meta` (`recalled_messages_text` and Same-Window Delta Context) and resumes the node.
  - **Who answers, and the record.** The dial decides who answers in each window (§4.5). What goes to the person is answered only by the person: the route that submits answers is human-only, so no agent or MCP client can answer its own question, and answers carry the human origin. Every decision is recorded with its question, answer, origin and a status: answered, deferred or provisional.
  - **Unattended runs.** An unattended run never takes a question's default: the question goes into the report, that branch stops, and the run carries on with what it can finish. Fast-tier clarifications still take their conservative default, and the report lists each one taken. Direction, not yet built: in an unattended run the top-level planner is the stand-in too (§4.5). Its answers stay provisional, on a sandboxed run branch, and a person reviews them before anything merges. Until then, only a person answers a decision.

---

## 14. Tier Roles, Effort & Independence

The models call the tiers **tier roles**: `decision`, `fast`, `standard`, `thinking` and `frontier` are the roles a step can play, and a profile maps each one to a model. Plain "tier" is already taken by the three-tier architecture, Tier 0 security and the roadmap. In code and routines the field stays `tier`: a node's `tier` names its tier role.

1. **What checks a step's output sets its lowest tier role.** The less that stands between a step's output and the repository, the higher that floor. A step may run above its floor (a higher tier role, or more effort) when evidence shows it helps; it never runs below it, and a lower request is refused. The floor fixes the role, not the model: which model fills each tier role stays the person's own setting. Audit's floor is the top because it is the last check before the person, not because reviewing is harder than coding. A later step counts as a check only if it sees the material itself, not an earlier step's report of it. This is inSetu's standard from the runs so far; it changes if later evidence shows otherwise. An unknown tier name is refused.

   | Tier role | Work | What checks it |
   | --- | --- | --- |
   | decision | Choosing from a fixed set | The schema |
   | fast | Semi-mechanical work | A deterministic check, always |
   | standard | Interpretation without design | The person quickly, or a later step |
   | thinking | Coding-level work | Tests and reviews |
   | frontier | Audit and architecture | Only the person |

2. **Floors per mode.** explore at decision or fast; plan and edit at thinking; verify runs deterministically, with standard for the mismatches; audit at frontier; explain at standard. The step's mode and its floor apply to the nodes that produce the step's answer, not to helper nodes inside the routine (a classifier, a scout, a fast triage call). A routine also states the mode it runs in when nothing else settles one. *That default retires under the insetuPlan; which nodes produce the answer stays.*
3. **Each domain has its own table.** The code table rests on the review-loop runs; the others are drafts, not yet rooted in evidence, to revisit when the first runs in each domain come in.
   - **Code.** decision: route, mode and scope, whether a request needs a plan step. fast: finding candidate paths, healing a patch block, bookkeeping (paths clamped to the workspace; a healed patch must apply exactly). standard: triage of test mismatches, explain, report wording from records. thinking: the plan step, edits, fix rounds. frontier: reviews of a change, planning the fixes, the closing review.
   - **md-db (draft).** decision: which record, field or route. fast: patches to known frontmatter fields, status moves, links between records (patch validation and the upkeep audit). standard: a ticket written from a conversation, summaries, finding duplicates. thinking: restructuring (re-parenting, splitting epics, migrating a record type). frontier: designing the record model.
   - **Prose (draft).** decision: typo fix or rewrite, which doc. fast: typos, links, heading levels, citation format, renaming a term everywhere (link, citation and heading checks). standard: changelogs, summaries, refreshing a doc from a diff. thinking: docs that must match the code (plan amendments, ADRs, standards), reviewed against the code. frontier: mental models and arguments: Claude drafts, the person dictates.
   - **UI (draft).** decision: which component, route or screen. fast: renaming a class, event or icon token everywhere (the exact search shows every use moved). standard: wording and labels on screen. thinking: a component's behaviour, layout, how an action flows (a look check the person answers, then tests for the logic). frontier: the design of an experience.
4. **Effort and independence are settings of their own, not tier roles.**
   - **Effort** is the reasoning budget for one node, capped by the size of its input. More is not always better: a high-effort review once failed to finish a whole diff that a medium one completed.
   - **Independence** is a fresh context (no transcript, the blind package only) and a different model from the author's, since a reviewer that shares the author's assumptions shares its blind spots.

   **A blind review is a pair:** two independent reviewers on two different models, each at medium effort. Through an API they are the profile's frontier and thinking models, the one place where an audit also runs at the thinking tier role. The card names both models, over an API as well as in a web chat, where they are the two to open. How a routine names the models it needs has to become more robust before an API is the main way the loop runs. Open: "a different model from the author's" cannot be met when a profile maps both roles to one model, or when two independent reviewers run at once. One shape: a tier role lists more than one model in order, and an independent node takes the first that is not the author's; when none differs, the review runs but is recorded as not independent.

## 15. Quality, Not Process

inSetu is opinionated about quality, not about method. Where a method can vary and quality hold, it offers the method and insists on the outcome:
- **Invariants,** enforced: what the result must be (inSetu's own, such as security, origins, human-only approvals and staging before writing, plus a repository's fitness rules and declared always-in-force standards).
- **Evidence,** required however it was produced: a test for each promised behaviour, a recorded red run for each new test, done-when items with evidence, every review finding handled, a logged plan for every deferred abstraction.
- **Method,** offered as defaults and replaceable: the review loop's steps and prompts, the triage questions (including imagining the greenfield implementation), the number of review rounds.

Technical debt is judged against the repository's own standards; generic hygiene is reported, never enforced on its own.
