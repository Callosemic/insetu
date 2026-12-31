## Declarative Agent Routine Authoring Guide (`ctx://routines/*.md`)

Routines in inSetu are stored as **Markdown-as-Code (`.md`)** files inside `ctx://routines/` (workspace scope) or `ctx://routines/.templates/user/` (global user templates).
### 1. YAML Frontmatter Schema
```markdown
---
id: my_custom_routine
title: My Custom Routine
domain: Routines
description: Short summary of what this routine automates.
slash_command: /my_routine
scopes:
  - all
  - docs
  - tests
transport: auto
includes:
  - ctx://diffs/my_repo_diffs.txt
show_if_exists:
  - ctx://diffs/my_repo_diffs.txt
output: "{{ nodes.generate_patch.text | nodes.step_two.text }}"
default_epistemic_mode: edit
mode_sections:
  - edit
  - verify
nodes:
  - id: step_one
    type: llm
    tier: fast
    carries_step_mode: false
    parents: []
  - id: step_two
    type: llm
    tier: thinking
    carries_step_mode: true
    parents:
      - step_one
    output_schema: conversational_with_patches
  - id: apply_changes
    type: exec
    capability: bridge.sync
    parents:
      - step_two
    condition: "{{ nodes.step_two.parsed.has_patches }}"
    payload:
      text: "{{ nodes.step_two.text }}"
      dry_run: true
---

## step_one
Analyze the request (Scope: `{{ inputs.scope | all }}`): {{ user_goal | general cleanup }}

## step_two:edit
Synthesize the final response and Yomama patches based on `{{ nodes.step_one.text }}`.

## step_two:verify
Evaluate verification results without emitting patches.
```

### 1b. Epistemic Modes, Mode Sections & Tier Floors
* **`default_epistemic_mode:`** Declares the routine's default epistemic mode (`explore`, `plan`, `edit`, `verify`, `audit`, `explain`). Any routine that runs `bridge.sync` should declare `default_epistemic_mode: edit`.
* **`carries_step_mode: true | false`** Marks which LLM node(s) carry the active step's epistemic mode and enforce its tier floor; helper/scout/classifier nodes set `carries_step_mode: false`.
* **`mode_sections:` & `## <node_id>:<mode>`** Multi-mode routines declare `mode_sections: [...]` in frontmatter and provide a matching `## <node_id>:<mode>` section (e.g. `## step_two:edit`, `## step_two:verify`) for every listed mode. Unknown mode suffixes are rejected at validation time.
* **Canonical Tiers & Mode Floors:** Only the five canonical tiers are accepted (`decision`, `fast`, `standard`, `thinking`, `frontier`). Mode-carrying nodes omitting `tier:` default to the mode's floor, and declaring a tier below the floor is refused:
  * `explore` → floor `decision` (default `fast`)
  * `plan`, `edit` → floor `thinking`
  * `verify`, `explain` → floor `standard`
  * `audit` → floor `frontier`
* **Plan Step Kinds (18 Words):**

{{include_prompt: ctx://prompts/.templates/agent/step_kinds.md}}

### 2. Colon-Scoped Slash Commands (`/routine:scope` & `/user:routine:scope`)
* **Declared Scopes (`scopes:`):** Routines can declare a `scopes:` list in frontmatter (e.g., `[all, docs, modularize, tests, apply]`).
* **Automatic Input Binding:** Invoking `/my_routine:docs` or `/user:my_routine:docs` in Chat automatically binds `{{ inputs.scope }}` to `"docs"` and `{{ inputs.stage }}` to `"apply"` when `:apply` is appended.
* **External Web-Chat Handoff (`transport: manual`):** Setting `transport: manual` (or running without an API key) pauses at each LLM step and renders **Copy Context** and **Copy Prompt** buttons in Chat so you can paste the compiled payload into an external chatbot and submit its reply in the bottom input box.

### 3. Execution Primitives & Capabilities
* **Parallel Execution:** Nodes whose `parents` lists are satisfied in the same stage execute concurrently.
* **Fan-Out (`map_over` & `repeat`):** Add `map_over: "{{ nodes.prev.items }}"` to map a node across a list concurrently, or `repeat: 3` to run a parallel K-way ensemble.
* **Bounded Loops (`type: loop`):** Use `type: loop` with `max_iterations: 3`, `until: "{{ ... }}"`, and a nested `body:` node list for iterative convergence.
* **`response_path:` & `archive_path:`** Save the routine's response as a document (`response_path: vfs://my_repo/notes/report_{date}.md`, `archive_path: vfs://my_repo/notes/archive/`).
* **Common `exec` Capabilities:**
  * `topology.overview`, `topology.verify_plan_targets`, `topology.audit_upkeep`
  * `gather.pack_selection`
  * `cartographer.extract`, `cartographer.verify_symbols`, `cartographer.markers` (`cartographer.enrich` is started by a person)
  * `bridge.sync`, `bridge.turn_diff`, `bridge.commit_message`. In a routine, `bridge.sync` doesn't write a patch (only `/yomama` does, with the text a person sent): it checks and repairs the patch, which is then staged in Chat for a person to Apply, so later steps still see the files as they were. A repaired patch is in `{{ nodes.generate_patch.text }}`. Without `dry_run`, the step's latest patch (in a loop, the last pass's) is staged with the answer, whatever the routine's `output` shows. With `dry_run: true`, as in the built-in routines, the patch in the `output` is staged; don't combine that with `response_path`: the patch then goes into that document and isn't staged.
  * `testing.request`, `agent.ensure_plan_file`
