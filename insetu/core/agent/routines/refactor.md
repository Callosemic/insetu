---
id: refactor
title: AST-First Structural Refactor
default_epistemic_mode: edit
domain: Core Agent
description: Executes behavior-preserving structural refactorings using Yomama RELOCATE, RENAME, and SEARCH/REPLACE blocks.
slash_command: /refactor
output: "{{ nodes.generate_patch.text | nodes.synthesize_refactor.text }}"  # generate_patch: where bridge.sync leaves a repaired patch
nodes:
  - id: load_overview
    type: exec
    capability: topology.overview
    parents: []
    order: 10
  - id: synthesize_refactor
    type: llm
    tier: thinking
    carries_step_mode: true
    parents:
      - load_overview
    order: 20
    output_schema: conversational_with_patches
    max_retries: 2
    system_prompt: "{{ inputs.system_prompt }}"
  - id: apply_refactor
    type: exec
    capability: bridge.sync
    parents:
      - synthesize_refactor
    order: 30
    condition: "{{ nodes.synthesize_refactor.parsed.has_patches }}"
    payload:
      text: "{{ nodes.synthesize_refactor.text }}"
      dry_run: true
---

## synthesize_refactor
Perform the requested structural refactoring while strictly preserving external behavior and public contracts.
Prefer `<<<<<<< RELOCATE` and `<<<<<<< RENAME` AST directives when moving or renaming top-level symbols, and `<<<<<<< SEARCH` / `>>>>>>> REPLACE` for internal cleanups.

Workspace Topology Overview:
{{ nodes.load_overview.overview_text }}

Refactoring Objective:
{{ inputs.user_message }}