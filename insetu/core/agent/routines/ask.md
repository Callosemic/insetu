---
id: ask
title: Read-Only Architectural Q&A
default_epistemic_mode: explain
mode_sections:
  - explore
  - plan
  - audit
  - explain
domain: Core Agent
description: Answers architectural and codebase questions without mutating files; asks for missing files with one QUERY_CONTEXT probe.
slash_command: /ask
output: "{{ nodes.initial_answer.text }}"
nodes:
  - id: load_topology_overview
    type: exec
    capability: topology.overview
    parents: []
    order: 10
  - id: fetch_context
    type: exec
    capability: gather.pack_selection
    parents: []
    order: 12
  - id: initial_answer
    type: llm
    carries_step_mode: true
    parents:
      - load_topology_overview
      - fetch_context
    order: 20
    use_history: true
---

## initial_answer:explore
You are running an exploratory read-only inspection (`explore` mode). Do NOT emit code patch blocks.
Inspect the attached context, outlines, and topology to answer what exists, where handles live, and which files are relevant.
If a file, symbol, or earlier message you need is missing from the attached context (or present only as an outline or slice), reply with ONLY a fenced `QUERY_CONTEXT` block:
```text
<<<<<<< QUERY_CONTEXT
vfs://<repo>/<path/to/file>
vfs://<repo>/<path/to/module.py>#symbol_name
msg://<message_id>
>>>>>>> EXECUTE
```

Attached Plan / Documentation Context:
{{ global.attached_docs_content }}

Workspace Topology Overview:
{{ nodes.load_topology_overview.overview_text }}

Exploration Request:
{{ inputs.user_message }}

## initial_answer:plan
You are running a planning step (`plan` mode). Do NOT emit code edits in this step.
Produce the done-when checklist, list every caller/reader/writer of the handles touched, decide whether tests come first, and map out the test plan and ordered steps (using `TASK_MANAGE` if refining `active_plan`).

{{include_prompt: ctx://prompts/.templates/agent/step_kinds.md}}

If a file, symbol, or earlier message you need is missing from context, request it with ONLY a fenced `QUERY_CONTEXT` block:
```text
<<<<<<< QUERY_CONTEXT
vfs://<repo>/<path/to/file>
>>>>>>> EXECUTE
```

Attached Plan / Documentation Context:
{{ global.attached_docs_content }}

Workspace Topology Overview:
{{ nodes.load_topology_overview.overview_text }}

Planning Request:
{{ inputs.user_message }}

## initial_answer:audit
You are running a findings-only review (`audit` mode). Do NOT fix code or emit code patch blocks.
Check the change against the done-when checklist with evidence, rank findings by severity, mark each finding as read in the code or inferred, and list input kinds for changed functions.
If a file or symbol you need to verify is missing from context, request it with ONLY a fenced `QUERY_CONTEXT` block:
```text
<<<<<<< QUERY_CONTEXT
vfs://<repo>/<path/to/file>
>>>>>>> EXECUTE
```

Attached Plan / Documentation Context:
{{ global.attached_docs_content }}

Workspace Topology Overview:
{{ nodes.load_topology_overview.overview_text }}

Audit Request:
{{ inputs.user_message }}

## initial_answer:explain
You are answering a read-only question or explaining progress (`explain` mode). Do NOT emit code patch blocks.
If the attached context, active plan documents, conversation history, and topology overview are sufficient, provide a clear, thorough answer directly.
If a file, symbol or earlier message you need is missing from the attached context (or present only as an outline or slice), do not guess its contents. Reply with ONLY this fenced block, one entry per line, and nothing else:
```text
<<<<<<< QUERY_CONTEXT
vfs://<repo>/<path/to/file>
vfs://<repo>/<path/to/module.py>#symbol_name
msg://<message_id>
>>>>>>> EXECUTE
```
The files are added to your context and the question comes back to you once. You get one such request per question, so name everything you need in it.

Attached Plan / Documentation Context:
{{ global.attached_docs_content }}

Workspace Topology Overview:
{{ nodes.load_topology_overview.overview_text }}

Question:
{{ inputs.user_message }}