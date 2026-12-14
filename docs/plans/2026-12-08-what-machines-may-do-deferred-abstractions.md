# What machines may do: the deferred abstractions

2026-12-08. Companion to `2026-12-07-what-machines-may-do.md`. Phase 1 fixed each of these at the level its bug needed; this plan records the abstraction that remains, from the code as it stands after the fifth fix round. Each part is written test-first and lands on its own. Issue numbers are the pre-existing issues doc's.

Order, by what each unblocks: Part 1 (#101 and #110) first, since it lets `testing.run`'s GET return to machines and gives /ask a per-method answer; Part 2 (#94) before Phase 2, whose held writes need to know a write failed; Parts 3 and 4 (#104, #105) go with the kernel-owned lanes plan; Part 5 (#98) can run any time, one module per change, and should not wait past Phase 2.

## Part 1. One spec per method (#101, with #110)

**What Phase 1 did.** `AkasaExtension.route()` derives the capability id by deleting path parameters from the rule (`re.sub(r'/<[^>]+>', '', clean_rule)`), so two rules can share an id. The registry entry merges them: one `rule`, one `request_schema` and `response_schema` (the first one given wins: `request_schema or existing_spec.get(...)`), one `docstring`, merged `path_params`. Phase 1 kept that shape and added per-method pieces beside it: `handlers_by_method`, `audience_by_method`, `path_params_by_method`, `request_schema_by_method`. `testing.run`'s GET became human-only because it shares an id with starting a run.

**What collides today** (all registered routes, 12-08): three ids, and in each the colliding rules use different methods.

| Capability | Rules |
|---|---|
| `agent.messages` | `DELETE messages/<message_id>` (human), `GET messages/<session_id>` (machine) |
| `agent.sessions` | `GET` and `POST sessions` (machine), `DELETE sessions/<session_id>` (human) |
| `testing.run` | `POST run` (human), `GET run/<run_id>` (human since 12-08, only because of the collision) |

**The abstraction.** A capability is an id plus one spec per method: `{"id", "ext_name", "action", "core", "methods": {METHOD: {"rule", "handler", "path_params", "request_schema", "response_schema", "docstring", "audience", "risk"}}}`. Registration rejects a second rule for the same id and method (`ValueError` naming both rules), so a real clash fails at import instead of overwriting. Nothing about a method is merged with another method's.

**Readers to move** (each reads the method it is about):

- `is_machine_callable(cap_id, method=None)`: `methods[m]["audience"]`; without a method, any.
- `_require_audience(spec, method)` and the HTTP wrapper: the method's audience.
- `ctx.call`: the method choice is unchanged, then the chosen method's handler, signature and path parameters. The write-field refusal reads `methods[m]["request_schema"]` for each human-only method.
- MCP `tools/list`: one tool per capability, schema, path parameters and docstring of the machine-callable method. **Open question for you:** a capability with two machine-callable methods with different schemas (`agent.sessions` GET and POST) lists only the first today. Either list one tool per (capability, method) when schemas differ (`agent.sessions.post`), or keep one tool and pass `_method`. The first is clearer for MCP clients.
- `/api/system/openapi.json` (`insetu/core/system/openapi.py`): per method already through `bp.route_schemas`; add `x-audience` per operation (this also settles the OpenAPI half of #111).
- insetu's `_DYNAMIC_READ_ONLY_SAFE_CAPABILITIES` becomes per method: `risk="read"` records `(cap_id, method)`, and `is_read_only_safe_capability(action, method=None)` answers for the method /ask would call. That closes #110: a `risk="read"` GET can no longer vouch for a separate POST.
- Compatibility: `get_registered_capabilities()` keeps returning the flat keys (`methods` as a list, `rule`, `request_schema` per the method map, `path_params` merged) for one release, built from the new shape, so extensions reading it keep working; a deprecation note in 07 and akasa's 02.

**Tests first.** (1) Registering two rules for one id and method raises. (2) `testing.run`: GET machine-callable, POST human-only, each with its own docstring and path parameters; the `audience="human"` on `run/<run_id>` is removed. (3) MCP lists `agent.messages` with only `session_id` and the GET docstring (already true for parameters, not for the docstring). (4) /ask: a probe capability with `risk="read"` GET and a separate machine POST is safe for GET and not for POST. (5) The flat compatibility view matches today's for a single-rule capability.

**Size.** akasa `extension.py` (the registry block in `route()`, `ctx.call`, the wrapper), insetu `engine_mcp.py`, `sdk/__init__.py`, `openapi.py`, `engine_testing.py`. Medium. It also takes about 30 lines out of `route()`, which helps Part 5.

## Part 2. A barrier that reports failed writes (#94)

**Done 2026-12-12 in akasa 0.15.0** (with the pc48 fix round, the user's call): write tickets as written below, the ticket record split into `akasa/vfs_tickets.py` and the merge-base store into `akasa/vfs_ancestors.py` (so `vfs.py` stays under its ceiling), the pending entry cleared in a `finally` for delete and move, a bulk reporting its failed operation and every one after it, `save_json_config` returning its ticket, and rotation on tickets with `_vault_matches` gone. insetu's `_guarded_write` and the audit writer use tickets. Then, also in 0.15.0 (2026-12-13): `SettingsManager.set` and `.update` check their tickets and raise, and `save_json_config` raises `VFSWriteRefused` or `VFSWriteHeld` when a write didn't land (ADR 0018). insetu's 13 `save_json_config` call sites let it raise (the user's call), except four migration writes that report the failure (the log and `hooks.emit_system_error`: what failed and the error message, never the data) and carry on: the legacy boot migration's config tidy and watermark, and the config-load hook's settings and port moves, after which it must still hydrate the config (the hook moved to `insetu/core/system/config_cascade.py` to keep `engine_system.py` under its ceiling). None writes a protected file, so none can be held yet; Phase 2's held writes will be the first that can.

**Read side, next akasa round (logged 2026-12-13, the user's call).** Reads have the same gap writes had: `read_cached_physical_text` catches `OSError` on open and returns `(None, None)`, so `VFSTransaction.read` returns None for a file that is absent, one that couldn't be opened or read (EACCES, EIO, EMFILE, a directory at the path), and bytes that aren't valid text. These need opposite answers (write freely; stop and report; report the content and carry on). insetu's audit writer works around it (`protected_audit._unreachable` reads the bytes directly when akasa returns None; marked in the code; remove it once akasa says). To decide in akasa: raise a `VFSReadError` on a failed open or read and keep None for absent, or return a read outcome (absent, unreachable, undecodable, ok) as the read-side counterpart of the ticket; what the read cache and the pending overlay do on a failed open; and which callers rely on None today (a caller search first). Goes with the akasa track after A2.8, beside the key-registry design session.

**What Phase 1 did.** `sync_vfs_barrier()` waits until the commit worker has passed a sentinel; it says nothing about whether the writes before it succeeded. `_vfs_commit_worker` catches a failed operation, reports `system_error` and moves on, and the barrier is released either way. Master-key rotation therefore reads each vault back (`_vault_matches`) before removing the previous key.

**A second fault in the same path.** In `_execute_single_vfs_op`, `_clear_pending_write` runs only after the physical operation succeeds. If `os.remove`, `shutil.move` or the save throws, the pending entry stays: `_VFS_PENDING_WRITES` keeps serving a tombstone (or the unsaved content) to every reader, so the file looks deleted (or saved) while the disk says otherwise, until a later write to the same path replaces the entry.

**The abstraction.** Write tickets. Each staged write already has a sequence number (`_pending_seq`). The worker records failures in a bounded map `_VFS_FAILED_SEQS: {seq: (workspace_id, filepath, error)}` (last 1,024). `sync_vfs_barrier(workspace_id, timeout, seqs=None)` keeps its behavior with no `seqs`; with `seqs` it raises `VFSWriteError` listing those that failed (and the barrier still waits for all of them). The save, move, delete and bulk entry points return their ticket in the 202 body (`"ticket": seq`), and `execute_vfs_save` callers inside akasa can pass it straight to the barrier. The pending entry is cleared in a `finally` around each operation, so after a failure readers see the disk again.

**Then.** `rotate_master_key` passes the tickets of its vault writes to the barrier and drops `_vault_matches` (keep the read-back test as the test of the barrier). `SettingsManager` and `save_json_config` callers that must know (Phase 2's held writes, attestations) use tickets, and so do `protected_changes._guarded_write` and the audit writer (done with Part 2); the other barrier callers keep waiting only.

**Tests first.** (1) A save whose physical write raises (patch `atomic_write_text`) is reported by `sync_vfs_barrier(seqs=[t])` as `VFSWriteError`. (2) After that failure, a read returns what is on disk, not the pending content (same for a failed delete). (3) Barrier without `seqs` behaves as today. (4) Rotation with a failing vault write keeps the previous key (exists today with `_vault_matches`; must still pass without it).

**Size.** akasa `vfs.py` (worker, the three operations, the barrier, the entry points), `auth/__init__.py`. Small to medium. Breaking only in that 202 bodies gain a key.

## Part 3. Topology flushes resolve each writer's rows under that writer (#104)

**What Phase 1 did.** Buffer rows record their writer's origin class; the resolve job for a class drains only that class; resolves are serialized per workspace. Every other caller of `resolve_topology_buffer(ws)` still drains all rows under its own origin:

| Caller | Runs as |
|---|---|
| `_background_scan_topology` (scan job) | the scan's submitter |
| `get_omniscient_workspace_files`, `get_topology_files_for_repo`, `clamp_uris_to_topology` | whoever is reading |
| `api_topology_clean_conflicts` | the person (human-only route) |
| gather's `provide_base_workspaces`, `_surgically_update_manifest` | the hook's emitter |
| git's `_background_sweep_status` | the sweep job's submitter |

**Since round 6.** A delete evicts only ledger rows whose files are gone, so the ledger is right whichever job or flush resolves first. What remains is attribution.

**Why it matters.** `resolve_topology_buffer` emits `topology_resolved` under the current origin, and `engine_hooks.process_vfs_triggers` listens: it submits `execute_rule_task` jobs for matching automation rules, and jobs carry the submitter's origin. So when a person's read drains a machine's write, the automation that write triggers runs as the person (the command still needs a person's approval, but every authority check inside the rule's run, and its audit trail, see a person). gather's manifest listener is a cache and does not care.

**The abstraction.** Drained rows carry their class into the frame. `_resolve_topology_buffer_locked` groups the drained rows by `origin_class` (blank = machine, as now) and runs the ledger update and the `topology_resolved` emit once per group inside `execution_frame(origin=<the class's representative origin>)`: `system` for system, `scheduled` for machine (the writer's exact origin is not stored, and `scheduled` is the machine origin that names deferred work), and for human the reader's origin if the reader is a person, else `ui`. A flush caller still drains everything (it needs a complete ledger to answer), but no group runs under someone else's class. To keep the writer's exact origin instead, store `origin` beside `origin_class` (one more column) and open a frame per distinct origin; the class is enough for authority, the exact origin is better for audit. **Open question for you:** class or exact origin.

**Tests first.** (1) A person's `get_topology_files_for_repo` with a buffered machine row emits `topology_resolved` for that row under a machine origin (listener records `get_current_origin()`). (2) An automation rule triggered by a machine row drained by a person's read submits its job as a machine (job row's `_origin`). (3) Rows of one class only: one emit, as today.

**Size.** insetu `engine_topology.py` only. Small. With Part 4's lanes the per-class jobs could become one job that does this grouping, removing the two job ids and #111's tail-exit window (a write that coalesces onto a job between its last empty drain and its completion).

## Part 4. Ordered background emits on lanes (#105, and #93)

**What Phase 1 did.** `hooks.emit_background_in_order(event, emissions)` runs one micro-batch's emissions in order on one pool thread. Each call is one `submit` to `_bg_executor`, a four-thread `ThreadPoolExecutor`, so two consecutive VFS micro-batches can run their `vfs_mutated` listeners at the same time and finish out of order (a delete's listener can run before the save it follows).

**The abstraction (input for the kernel-owned lanes plan).** A lane is a named serial queue that borrows the existing pool: `emit_background_in_order(event, emissions, lane=None)`; with a lane, the batch is appended to that lane's deque and, if the lane is idle, one drainer is submitted that runs batches until the deque is empty, then marks the lane idle (under the hooks lock, so a batch appended during the last drain is not stranded). The VFS pipeline uses `lane=f"vfs:{workspace_id}"`; the topology slew loop and the watchdog's debouncer get their own. No new threads; ordering holds per lane; lanes for different workspaces still run in parallel. `sync_event_bus_barrier` waits for every lane to go idle as well as the pool.

The same lanes carry #93 (deferred timers keep their starter's authority): a timer becomes a delayed lane item submitted with `origin="scheduled"`, which replaces `start_timer` for deferred work (the LAN-lease expiry first). And the 15 raw threads the lanes plan already names move onto lanes or onto `start_thread` with an explicit origin; `THREAD_ORIGIN_MANDATE` (#107) is ported to akasa with them.

**Tests first.** (1) Two VFS micro-batches for one workspace whose first listener sleeps: the second batch's listener starts only after the first's returns. (2) Two workspaces' batches overlap (parallel lanes). (3) A batch appended while the drainer is finishing is run (no lost wakeup). (4) `sync_event_bus_barrier` waits for a busy lane.

**Size.** akasa `hooks.py`, `vfs.py`; insetu `engine_topology.py`, `watchdog.py`, `engine_preview.py`. Medium; it is the core of the lanes plan, which should be written from this part.

## Part 5. Paying back the ratchets (#98)

Phase 1 raised seven module ceilings. Each raise has its reason beside it in `MODULE_LINE_RATCHET`; together they are debt this change added. Each module below names the block that leaves it, where it goes, and the ceiling it returns to. One module per change; each lowers its ceiling in the same change; behavior and public names unchanged (the old module re-exports for one release where anything imports the names).

| Module | Before Phase 1 | Now | What leaves | Where | Back to |
|---|---|---|---|---|---|
| `akasa/akasa/extension.py` | 922 | 980 | Audience: `ROUTE_AUDIENCES`, the audience normalization and validation block in `route()` (about 20 lines), `_schema_fields`, `is_machine_callable`, `_require_audience`, `ctx.call`'s method choice and write-field refusal (about 25 lines) | `akasa/audience.py` (Ring 4 beside `extension`, imports `origins`; functions take a spec, the registry stays in `extension`) | under 922 (about 75 lines out) |
| `akasa/akasa/vfs.py` (done, see below) | 1119 | 1150 | Write guards: protected targets (`register_protected_vfs_targets`, `_protected_segment_match`, `_is_s8_protected_target`, `_protected_hit`, `_route_protected_mutation`, `set_protected_write_handler`, `execute_confirmed_protected_write`) and the write authorizer (`set_vfs_write_authorizer`, `_authorize_write`): about 96 lines | `akasa/vfs_guard.py` (same ring as `vfs`) | about 1060 |
| `akasa/akasa/workers/__init__.py` | 1200 | 1222 | Job origin and arguments: `SCHEDULED_ORIGIN`, `_prepare_job_payload`, `_coalescing_class`, and the row-origin read in `_execute_immediate_job` and `_execute_job` (about 35 lines) | `akasa/workers/job_origin.py` | under 1200 |
| `insetu/core/topology/engine_topology.py` | 2202 | 2234 | The slew limiter and buffer: `_topology_slew_limiter_loop`, `_writer_runs`, `_resolve_folded_events`, the buffer locks and `resolve_topology_buffer`'s wrapper (about 75 lines); Part 3's grouping lands there | `insetu/core/topology/slew.py` | about 2160. `_resolve_topology_buffer_locked` (212 lines) stays for God-object Wave 2 |
| `insetu/extensions/preview/engine_preview.py` | 928 | 939 | Exposure policy: `_validate_overrides`, `_RUN_ONLY_OVERRIDES`, the override decision in `start_repo_server` as `resolve_start_settings(ctx, repo_dir, overrides) -> cfg`, `_lease_subject`, `_expire_lan_lease` (about 45 lines) | `insetu/extensions/preview/exposure.py` | under 928 |
| `insetu/core/utils_core.py` | 1495 | 1497 | `set_repeater_secret` and its sentinel handling | `akasa.secrets` (Phase 2, F7) | under 1495 with Phase 2 |
| `insetu/core/system/engine_system.py` | 814 | 739 | Back at its old ceiling in round 4; in pc48 the protected-change routes moved to `protected_routes.py` and the config-load cascade hook to `config_cascade.py` | | |

**Done:** `akasa/akasa/vfs.py`, in akasa 0.15.0 (pc48, with write tickets): the write guards are in `akasa/vfs_guard.py` (ring 2). The ceiling came back to 1150, not about 1060, because write tickets added lines to `vfs.py` in the same release; the ticket record and the merge-base store left too (`vfs_tickets.py`, `vfs_ancestors.py`).

**Tests.** None new per move: the existing suites are the test, and each change must leave them green with the lower ceiling. `akasa/audience.py` and `vfs_guard.py` go into akasa's `KERNEL_RING_MAP` in `tests/fitness/core.py` in the same change.

## Not in this plan

- Phase 2's held writes and one vault (the plan's own Phase 2), and Phase 3.
- #96 (the `llm/catalog` branch in the generic settings action handler): logged, your call 12-08.
- #103 (machine-callable deletes the old list never named): a per-route decision, not an abstraction.
- #106 to #109: small, each fixed where it is.
