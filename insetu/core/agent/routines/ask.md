---
id: ask
title: Read-Only Architectural Q&A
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
    tier: medium
    parents:
      - load_topology_overview
      - fetch_context
    order: 20
    use_history: true
---

## initial_answer
You are answering a read-only architectural question about the workspace. Do NOT emit Yomama patch blocks.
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