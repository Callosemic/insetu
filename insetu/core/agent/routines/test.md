---
id: test
title: Request Test Run
domain: Core Agent
description: Requests a background test run (testing.request) for a person to start from the test run card.
slash_command: /test
output: "{{ nodes.request_suite_selected.run_id | {{ nodes.request_suite_full.run_id }} }}"
nodes:
  - id: request_suite_selected
    type: exec
    capability: testing.request
    parents: []
    order: 10
    condition: "{{ inputs.target }} != ''"
    payload:
      repo: "{{ inputs.repo }}"
      selection:
        - "{{ inputs.target }}"
  - id: request_suite_full
    type: exec
    capability: testing.request
    parents: []
    order: 20
    condition: "{{ inputs.target }} == ''"
    payload:
      repo: "{{ inputs.repo }}"
---
