---
tier: "epic"
title: "Plan: Browser modules reach each other through events"
description: "Replaces direct calls into another domain's store (window.inSetu.stores.<Other>.getState().<action>()) with events the owning store handles and declared reads, and adds a fitness rule that bans the direct form outside system/."
status: "planned"
repo: insetu
created_at: "2026-12-06"
coordinates_with:
  - "2026-11-19-entity-descriptor-and-action-coeffects.md"
tags: [plan, frontend, stores, events, fitness, tech-debt]
---

# Plan: Browser modules reach each other through events

## Why

On the Python side, one domain reaches another through capabilities (`ctx.call`), so neither imports the other; A2.12 Part 3's handoffs (D5) were built that way. In the browser, the same domains call each other's stores by method name. Part 3 added more of these calls:

- `agent_store.js` calls `window.inSetu.stores.Testing.getState().fetchSessionRuns(sid)` when a turn settles;
- `bridge.js` calls `Testing.getState().startPatchRunFromBridge()` and `startPostApplyRunFromBridge(...)`;
- `testing_store.js` and `testing_card.js` read `window.inSetu.stores.Bridge` (`getCompiledPayload`, `sourceSessionId`, the staged cells).

Each caller depends on another domain's method names, and renaming or moving an action breaks a module that never imported it. Nothing checks these calls today. The cross-store mutation rule (`CROSS_STORE_MUTATION_BAN`, for extensions) bans `.setState()` on another store, not calls to its actions, and core modules are outside it. Found by the A2.12 Part 3 reviews (issue 29), 2026-12-06.

## Target

- **Actions travel as events.** A domain that wants another to act publishes a typed event on `window.inSetu.events`, such as `insetu:agent:turn-settled` with `{ sessionId }`, or `insetu:testing:run-requested` with its payload. The owning store subscribes and acts. Every event's name and payload are listed in `docs/07_sdk_v2_contracts.md`.
- **Reads are declared.** A domain that needs another's state reads it through a selector the owner exports for that purpose, or through a capability. It does not call `getState()` on a store it doesn't own.
- **One rule keeps it.** A JavaScript fitness rule flags `window.inSetu.stores.<X>` used outside `system/` and outside the module that owns `X`.

## Sprints

- [ ] **[S1.T1] Inventory.** List every use of `window.inSetu.stores.<X>` outside the module that owns `X`, with what it does: a read, an action, or a subscription. Include optional chaining, destructured `getState()` and aliases. The list is the plan's input; each entry gets a row in S2.
- [ ] **[S2.T1] Events and reads.** For each entry, choose the event it becomes (name, payload, owner) or the declared read that replaces it. Write them into `docs/07_sdk_v2_contracts.md`.
- [ ] **[S2.T2] Migrate,** one domain pair at a time: agent → testing, bridge → testing, testing → bridge, then the rest of the inventory. For each pair, a test that the event fires and the owning store reacts. The old direct call is removed in the same change.
- [ ] **[S3.T1] The rule.** `CROSS_DOMAIN_STORE_CALL_BAN` in `tests/fitness/rules_javascript.py`. Its test plants every form of the handle the codebase uses (plain, optional chaining, a destructured `getState()`, an alias of the store, a call inside a template), and the rule ships after S2 empties the inventory, with no exemption list.

## Out of scope

- Hash navigation: moving the remaining hand-built `#/<ws>/...` hashes onto `window.inSetu.ui.openSlot` is `2026-11-19-entity-descriptor-and-action-coeffects.md` S3.T5.
- `system/`'s own wiring, which owns the store registry.
