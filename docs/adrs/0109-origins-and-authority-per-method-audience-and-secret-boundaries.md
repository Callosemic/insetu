# ADR 0109: Origins and Authority, Per-Method Audience, and Secret Boundaries

* **Status:** Accepted
* **Date:** 2026-12-08
* **Context:** `docs/models/origins_and_authority.md`, `docs/plans/2026-12-07-what-machines-may-do.md`, `docs/plans/2026-12-08-what-machines-may-do-deferred-abstractions.md`
* **Related:** akasa ADR 0017 (Origins and Authority), the kernel side of this decision

## Context

An end-to-end security sweep of the running `inSetu` application revealed that capability exposure, configuration writes, and secret handling were enforced inconsistently across separate mechanisms:

1. MCP `tools/list` hid `.settings` routes by name, but `tools/call` and declarative routines could still invoke them, allowing machine origins to read the master key, store credentials, or modify sensitive configuration (`llm.profiles`, `system.config`, `tracker.vocab_settings`, `offline.repo_toggle`).
2. MCP exposure (`mcp_expose`) and routine banning (`ROUTINE_BANNED_CAPABILITIES`) were maintained as separate lists that disagreed on high-consequence routes (`hooks.execute`, `system.reboot`, `system.workspaces.delete`).
3. Execution frames invented `cli` / `internal` / `worker` origins from transports when no caller set an origin, while raw `threading.Thread` / `threading.Timer` calls, MCP `resources/read` & `prompts/get`, and the watchdog debouncer dropped or lacked origins.

## Decision

1. **Three Origin Classes & Fail-Closed Missing Origins (`akasa>=0.14.0,<0.15`):**
   * Classify every origin into `human` (`ui`, `cli`), `system` (`system`), or `machine` (`mcp`, `routine`, `agent`, `public`, `external`, `scheduled`).
   * Entry points declare their origin explicitly: the HTTP token gate (`ui`), CLI commands (`cli`), boot/migrations (`system`), all MCP JSON-RPC methods (`mcp`), routine execution (`routine`), and the filesystem watchdog (`external`).
   * Missing origins fail closed (treated as machine, raising `MissingOriginError` under test mode and reporting once per call site otherwise).
2. **One Per-Method Capability Predicate (`is_machine_callable`):**
   * Routes declare `audience="human" | "machine"` (or per-method dicts such as `audience={'GET': 'machine', 'POST': 'human'}`).
   * Retire static routine ban lists (`_DYNAMIC_ROUTINE_BANNED_CAPABILITIES`, `orchestrator.ROUTINE_BANNED_CAPABILITIES`). MCP `tools/list`, MCP `tools/call`, `is_routine_banned_capability()`, `ctx.call`, and the HTTP wrapper all enforce `is_machine_callable`.
   * Dual-method handlers (`llm.profiles`, `system.config`, `system.workspaces`) branch strictly on `ctx.method`, never on payload presence.
3. **Configuration & Secret Boundaries:**
   * Machine origins cannot mutate settings, configuration files, or secrets; `system` may write configuration during upkeep/migrations but cannot write, reveal, or rotate secrets or record human approvals.
   * Master-key access leaves the settings schema in favor of human-only `security/key/reveal` (clipboard copy via `copyTextFromPromise`, never rendered) and `security/key/rotate` (`intent="danger"` confirmation) handled by `ui_settings_actions.js`.
   * `utils_core.set_repeater_secret()` enforces `write_secret` permission before encryption and synchronizes under `akasa`'s `SECRET_VAULT_LOCK`.
   * `attestations.py` registers `install.key` as a secret file and defers legacy migrations under `origin="public"`.
4. **Thread & Topology Origin Hygiene (`THREAD_ORIGIN_MANDATE`):**
   * One-off threads/timers must use `start_thread` / `start_timer` to inherit context; long-lived loops (`engine_topology.py`, `watchdog.py`, `cli_commands.py`) must start with `contextvars.Context().run` and run each unit of work under its own writer's origin.
   * `topology_event_buffer` records `origin_class` so per-class resolve jobs drain only their own writers' rows without cross-origin attribution or evicting live files on disk.

## Consequences

* **Breaking Changes:** Machine origins (MCP clients, routines, agents) lose access to all `.settings` / `.settings.schema` routes, `hooks.execute`, `hooks.delete`, `system.reboot`, `system.workspaces.create`, `system.workspaces.delete`, `system.fs.list_local`, `mcp.rpc`, `testing.run` GET, and write methods of `llm.profiles`, `system.config`, `system.workspaces`, `tracker.vocab_settings`, and `offline.repo_toggle`. The static `ROUTINE_BANNED_CAPABILITIES` and `READ_ONLY_MODE_ALLOWED_CAPABILITIES` exports are removed.
* **Deferred Abstractions:** Remaining structural follow-ups (per-method capability spec objects `#101`/`#110`, VFS write-failure tickets `#94`, topology flush origin grouping `#104`, ordered background lanes `#105`/`#93`, and module ceiling paybacks `#98`) are tracked in `docs/plans/2026-12-08-what-machines-may-do-deferred-abstractions.md`.
