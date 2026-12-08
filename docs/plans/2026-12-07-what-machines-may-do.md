---
tier: "epic"
title: "Plan: What machines may do (origins, capabilities, configuration, secrets)"
description: "One authority model in four layers: every call carries an origin, failing closed when it has none; each route declares per method whether machines may call it, enforced once where every call passes; machine-origin changes to configuration are refused now and held for a person later; secrets are never written, revealed, rotated or returned for a machine. Closes #59 and the findings of the 12-07 sweep."
status: "Phase 1 implemented (v7): akasa 0.14.0, insetu 0.48.0"
repo: [akasa, insetu]
created_at: "2026-12-07"
coordinates_with:
  - "2026-11-10-agent-loop-and-sandbox.md"
  - "2026-11-28-akasa-db-transactions-and-domain-db-isolation.md"
tags: [plan, security, secrets, mcp, routines, configuration, origins, fitness]
---

# Plan: What machines may do

Mental model: `docs/models/origins_and_authority.md`. Phase 1 is implemented (see "Implemented" at the end); Phases 2 and 3 are planned. The plan began as a fix for one leaked key (#59); the sweep and the field scan showed secrets are one case of a wider gap, so it became one authority model in four layers, with an origin sweep (findings G1 to G9) so no call is left without one.

## Why

**Origins.** **Human origins** are `ui` and `cli` (the user's stance: interaction through inSetu's UI has human provenance). **Machine origins** are `mcp`, `routine`, `agent`, `public` (the unauthenticated routes) and, new in this plan, `external` (a change the watchdog saw, made outside insetu by an editor or a `git pull`) and `scheduled` (a recurring or delayed job running later than it was asked for). **`system`**, new in this plan, is insetu's own upkeep: boot and workspace-boot migrations, with exactly one permission beyond a machine's: writing configuration. A job or a background hook is not an origin; it runs with the origin of whoever started it.

**The sweep (2026-12-07, akasa `f640431`, insetu `0991de6`).** The real app booted in-process with a throwaway HOME and workspace; one secret of each kind planted (an LLM endpoint key, the PyPI token, the research and Freshdesk keys, the master key, the install key, the session token, every ciphertext); every capability with a GET and no path parameters (127 of 265) called over HTTP and, where listed, over MCP; every file under the workspace and HOME searched. Then the write side was probed. The probes became the Phase 1 tests (`tests/unit/authority_harness.py`, `tests/unit/test_machine_authority.py`).

| # | Finding | How we know |
|---|---|---|
| F1 | **#59, worse than logged.** The master key comes back from `security.settings`, `security.settings.schema` and `system.config`; `system.config` is an MCP tool. Reading any schema creates a key when none exists. | Reproduced, HTTP and MCP. |
| F2 | **MCP can call every hidden `.settings` route by name.** The MCP tool list skips them by name; the MCP call path refuses only `mcp_expose=False`, which they don't set. An MCP client read the master key through `security.settings`, stored its own PyPI token through `update.settings` (`_method: POST`), and rotated the master key to one it chose. | Reproduced, all three. |
| F3 | **Routines can write every extension's settings and rotate the key.** The 32 `.settings` routes are not banned in routines. A routine-origin call stored a PyPI token and rotated the key. | Reproduced. |
| F4 | **MCP can repoint an LLM endpoint.** `llm.profiles` POST is an MCP tool; a call set an endpoint's `base_url` to an outside host and its key to its own. Changing only `base_url` would send the stored key there on the next call. | Write reproduced; the key's egress read in `engine_llm.py`. |
| F5 | **Two exposure checks disagree.** MCP reads `mcp_expose`; the routine ban reads a static list plus `mcp_expose`. `hooks.execute`, `system.reboot` and `system.workspaces.delete` are banned in routines but callable over MCP. | From the registry in the sweep. |
| F6 | **About 35 configuration fields can do harm if a machine changes them** (next table), and they can be written through F2 and F3 and through routes that are not `.settings` routes: `llm.profiles`, `system.config` POST, `tracker.vocab_settings`, `offline.repo_toggle`. Reproduced: 15 settings-writing routes changed a configuration file over MCP and 9 from routine-origin calls. (`topology.landmarks` POST only reads and `editor.preference` writes the editor's own store, not settings; both were wrongly listed in v1 to v4.) | Field scan of every registered schema (110 fields); writes reproduced by the configuration test. |
| F7 | **Two secret writers, two sentinels.** Secure fields go through akasa's `SettingsManager` (masked `••••••••`); repeater secrets through insetu's `get_/set_repeater_secret` (masked `********`), vaulted by a hook that runs only for `system` and `llm`. | Read in the code. A hub save of a plaintext LLM key left no plaintext on disk after vaulting (reproduced). |
| F8 | **Rotation can strand secrets.** Values it can't decrypt are left as they were, then the key is overwritten; per-workspace failures are swallowed. | Read in the code. |
| F9 | **Reading can write.** `SettingsManager.get` encrypts and saves a plaintext value found in `secrets.json`, creating the master key if none exists. | Read in the code. |
| F10 | **The scrubber is incomplete.** `collect_workspace_secrets` reads only top-level values per extension (a repo-scoped secret would be skipped; none exist today), doesn't know the master or install key, and decrypts the whole vault on every call. | Read in the code. |
| F11 | **Calls lose their origin in four places.** (a) Boot, workspace-boot migrations and the metronome start with no frame. (b) The watchdog's debouncer emits `vfs_mutated` for outside edits with no origin (`watchdog.py:96`). (c) 15 raw `threading.Thread`/`Timer` starts in insetu and akasa skip the job machinery, so the starter's origin is dropped (#62 is one). (d) **The VFS commit pipeline drops it:** queued writes from many callers are committed in batches by a background thread that emits `vfs_mutated` with no origin (`vfs.py:612`), so the hooks reacting to an MCP client's file save run as `worker`, not `mcp`. The direct write path (`vfs.py:924`) keeps it. Jobs and synchronous and background hooks otherwise keep their starter's origin (`submit_*_job` stamps `_origin` and overwrites any in the payload; `hooks.emit_background` passes the emitter's). | Read in the code, not run. |

**The origin sweep (2026-12-07, v4).** Every place an origin is created, handed across a thread, queue or process, or could be dropped, in both repositories:

| # | Finding | How we know |
|---|---|---|
| G1 | **A frame opened with no caller invents an origin from its transport, and the default is human.** `execution_frame()` with no caller gets `cli`; an `IPC` root gets `internal`; a `WORKER` root gets `worker`. Nothing in either repository sets `cli` on purpose, so every `cli` origin today is invented, and any code that opens a bare frame in a thread with no caller (`llm_telemetry.py:33` is one) acts as a person. | Reproduced (a bare frame reports `cli`); call sites read. |
| G2 | **Threads don't carry the origin at all.** Python does not copy context variables into a new thread, so every raw `Thread` or `Timer` (F11 (c)) starts with none. akasa's I/O executor copies the context explicitly (`workers/__init__.py:381`), which is the pattern to reuse. | Python's behaviour; call sites read. |
| G3 | **A forged `_origin` survives when the submitter has none.** Job submission overwrites `_origin` in the arguments only if the submitter has an origin; from no frame, a caller-supplied `_origin` is kept. | Read in `_prepare_job_payload`. |
| G4 | **Deferred jobs keep a person's authority forever.** Recurring and delayed jobs (`submit_job`, `submit_one_shot_job`, and jobs resumed after a restart) run as `ui` on every tick when a person scheduled them: a person's authority held by a timer. | Read in the code; the origin is stored with the job. |
| G5 | **Coalescing by name joins jobs across origins.** A machine request can join a person's running job and receive its result. No new authority (the job was already running), but coalescing should key on the origin class too; goes with #24. | Read in `submit_immediate_job`. |
| G6 | **Whoever holds the session token is the person.** Any local process holding the token (a cronic script, a CLI command talking to the daemon) arrives as `ui`. That is the token's boundary, S6's to narrow; the model says so. CLI commands that call the daemon over HTTP arrive as `ui`, not `cli`; both are human, so only the label is off. | Read in the token gate and the CLI. |
| G7 | **MCP's other methods run with no origin.** Only `tools/call` and MCP's routine tools open an `mcp` frame. The MCP endpoint is a plain Flask route outside akasa's wrapper, so `resources/read` (`ctx.read_compiled_context`, `ctx.vfs.read`) and `prompts/get` run with no origin at all, over HTTP and over stdio, and whatever they call takes an invented one. Reads today, but a compile they start runs with no origin. | Reproduced (corrected 12-07 from "runs as `ui`", which the test disproved). |
| G8 | **`agent` is never set.** Model-driven work runs inside routines, under `routine` (`orchestrator.py:77` wraps the whole routine body), so nothing is uncovered; `agent` stays reserved for an agent that acts outside routines. | Read in the code. |
| G9 | **The browser speaks as you.** Everything the browser sends is `ui`. A search of the agent and bridge stores for writes made without a click found none; not a full audit. Browser code must never act on model output without a click; a JavaScript fitness rule can hold that line later (with the micro-app and P29 work). | Searched, not exhaustive. |

**Already carried, checked in the sweep:** synchronous hooks (same thread); background hooks (the emitter's origin is passed in); akasa's I/O executor (copies the context); the routine body; MCP `tools/call` and routine tools; public routes (set at the token gate and sticky: a `public` frame never becomes anything else); jobs submitted from a frame (stamped); jobs after a restart (the origin is stored with the job).

**The field scan (F6).** Fields a machine should not be able to change, by what the change does:

| What a change does | Fields |
|---|---|
| Sends data or a key somewhere else | `llm.compute_endpoints.base_url`, `.driver`; `llm.llm_profiles.tiers.*`; `llm.active_profile_id`; `freshdesk.domain` (the key goes to that host); `ingest.allowed_private_hosts`; `update.distribution_target`, `update.auto_publish` |
| Widens who can connect | `remote.identity_mode`, `allowed_hosts`, `auto_bind`, `serve_port_mode`, `custom_serve_port`; `system.port`; `preview.bind_host`, `static_cors`, `tailscale_https`, `port` |
| Runs code or switches off a safeguard | `preview.entry_target`, `server_mode`, `serve_dir`, `auto_start`; `agent.helper_mode` (live auto-heal, #19), `strict_test_enforcement`, `budget_limit_usd`, `budget_step_usd`; `system.extensions` (can turn on dev or the terminal), `preload_all_extensions`, `shared_mounts`, `export_shared_domains`, `child_env_passthrough` |

A list this long is the reason this plan protects configuration as a whole rather than field by field: a list would miss the next field and the next door.

**Clean in the sweep:** no other route returned a planted secret or any ciphertext, over HTTP or MCP; `fs.fetch` can't reach `secrets.json` under four URI forms; on disk, plaintext lives only in `~/.insetu/master_key.txt`, `~/.insetu/install.key` and `.insetu/auth/session_token`, as designed; child processes never get the boot token. Settings that travel inside a repository (`.insetu-data/settings/agent.md`, `testing.md`) are already protected targets.

**Not swept:** the 8 GET routes with path parameters (`agent.messages`, `agent.sessions`, `editor.vendor`, `freshdesk.tickets.thread`, `system.jobs`, `testing.run`, `testing.run.log`, `testing.run.text`) and POST routes that return data. The Phase 1 sweep test covers them with fixtures.

## Target: four layers

Each layer is a pattern insetu already has, applied everywhere.

### Layer 0: origins (who is acting)

- **Every call has an origin.** A frame opened with none inherits its caller's; a root frame with none is a bug the tests catch. **A frame never invents one from its transport** (G1): `worker`, `internal`, `IPC` and the transport defaults go. Real entry points say who is acting: the HTTP request entry says `ui`, the CLI's entry point says `cli`, boot says `system`, MCP's dispatcher says `mcp` for every method (G7), the routine runner says `routine`.
- **Three classes.** Human: `ui`, `cli`. System: `system`. Machine: `mcp`, `routine`, `agent`, `public`, `external`, `scheduled`. `akasa.context` holds the sets, `origin_class()`, and one table of what each class may do; every check reads that table, so `system`'s permissions are defined in exactly one place.
- **`external` is machine for authority.** A `git pull` can bring in anyone's changes, so whatever reacts to an outside edit (reindexing, remapping) gets no human authority: it can't reach human-only routes or write configuration.
- **`system` may write configuration** (boot and workspace-boot migrations) but never reaches human-only actions: no reveal, rotation or approval.
- **Missing is a bug, and fails closed** (decided 12-07). A call with no origin is treated as machine (no human-only routes, no configuration writes, no secret writes) and reported: under test mode it raises, so the suite fails at the call site; in a running insetu it logs the call site once and reports it to the system-error stream. Code that legitimately runs as insetu itself says `system` explicitly.
- **Handing off keeps it.** Every thread insetu or akasa starts copies the starter's context, as akasa's I/O executor already does (G2), until the lanes plan replaces raw threads; job submission always discards a caller-supplied `_origin` and stamps the real one (G3); coalescing keys on the origin class (G5).
- **Deferred work holds no one's authority** (G4, decided 12-07): a recurring or delayed job, or one resumed after a restart, runs as `scheduled`, a machine origin, whoever scheduled it. Immediate jobs keep the submitter's origin, since the person is waiting on them. The four recurring jobs today (research gathering and scraping, the dev telemetry sweep, tracker archiving, the cronic log sweep) need nothing beyond a machine's permissions. If a deferred job ever needs more, a person grants exactly that when scheduling it, as a sealed record in the attestation store (the pattern cronic's approved-script digests already use); the dispatch check that reads such grants is built when the first job needs one.
- **Where origins are restored:** boot and workspace boot open a `system` frame; the watchdog's debouncer emits under `external`; the VFS commit pipeline carries each queued write's origin and emits `vfs_mutated` once per origin per workspace, so hooks run under the origin of the write they react to. The 15 raw threads copy their starter's context now (G2) and move onto lanes with the kernel-owned lanes plan (Lane C, audit week).

### Layer 1: capabilities (who may call)

- Every route declares, **per method**, whether machines may call it: `audience="machine"` (the default today) or `audience="human"`. The registry keeps it per method, because `GET` and `POST` of one capability differ (`llm.profiles`: reading is open, saving is human-only).
- **One check, where every call passes.** akasa's `ctx.call` dispatch and its HTTP route wrapper refuse a human-only method unless the frame's origin is human. MCP's tool list, MCP's call path and the routine ban all read the same predicate, `is_machine_callable(cap_id, method)`, so they can't disagree (F5). A capability is listed over MCP when any of its methods is machine-callable; `_method` is checked per method.
- Existing declarations map onto it: `mcp_expose=False`, `risk="exec"` and `risk="ui_only"` mean human-only; `risk="read"` means machine and safe for `/ask`. The static routine ban list becomes declarations on the routes it names; it stays as a reviewed list that only shrinks until it is empty.
- **Human-only in Phase 1:** every `<ext>.settings` and `.settings.schema` method (decided 12-07, "yes for now"); `security.*`; the write methods of `llm.profiles`, `system.config`, `tracker.vocab_settings`, `offline.repo_toggle`; `hooks.execute`, `system.reboot`, `system.workspaces.delete` (decided 12-07: they don't need MCP).
- **The default stays machine-callable** in this plan. Flipping it to human-only unless declared is S5; this layer is the mechanism S5 will flip.

### Layer 2: configuration (what machines may change)

- **Phase 1:** akasa refuses every machine-origin (and origin-less) write to settings (`SettingsManager.update`/`set`) and to the config files behind them (`host.json`, `config.json`, `workspace.settings.json`, `repo.settings.json`, `.insetu-data/settings/*`), with a message that says a person has to make the change. Human and `system` origins write. Nothing that ships depends on a machine writing settings; `tracker.vocab_settings` and `offline.repo_toggle` are human-only for writing until Phase 2.
- **Phase 2:** the refusal becomes a hold. A machine-origin change to configuration is staged as a pending protected change and shown in the Review Changes banner with its JSON diff, as `conftest.py` is today, so a machine can *propose* a configuration change and a person decides. Layer 0's classes give the protected-change handler its per-target rule: configuration targets hold machine origins only. Secret values in a held change are stripped before it is staged (Layer 3).
- Machines may read configuration (secrets masked), except where Layer 1 makes a route human-only.

### Layer 3: secrets (what machines may never touch)

- **akasa owns secrets.** Phase 2 makes one kernel module, `akasa.secrets`, the only code that encrypts, decrypts, stores or clears one; callers name a slot (extension, scope, repository, field, and an item id for repeaters). `SettingsManager`'s secure fields and insetu's repeater secrets both go through it; one sentinel (F7).
- **Never written, revealed or rotated for a machine.** Phase 1: setting or clearing a secret, `reveal_master_key()` and `rotate_master_key()` call `require_human_origin()` themselves, so a route that forgets its declaration is still safe. `system` can't reveal or rotate either. A secret is never held for review: a person can't judge a ciphertext diff, and a held plaintext would sit on disk.
- **Never returned across a capability.** Code in the process still reads a secret during a machine-started call (an MCP call to `llm.complete` needs the endpoint key to make the request), so reads are not origin-gated in the vault; what is enforced is that no capability's reply carries one. The sweep test enforces that for every route, and the scrubber is the backstop for prompts, logs and telemetry (F10 fixed in Phase 2).
- **A schema declares a slot, never a value**, and materializing schemas has no side effects. A fitness rule: a field whose id looks like a key, token, secret or password is `secure`, or is on a reviewed list that only shrinks.
- **Keys are made on the first secret a person stores, never on a read.** The master key's location and fingerprint can be shown without creating anything.
- **Kernel helpers:** the origin sets, `origin_class()` and `require_human_origin(action)` live in `akasa.context`; insetu's attestations, protected changes and testing approvals use them.
- **Phase 3 (after demo-ready):** one root key in the home keyring with keys derived per purpose (secret envelopes, attestation seals: the install key derived from it, one re-approval, accepted 12-07) and per workspace; AEAD envelopes bound to their slot (`v2:`, migrated on write or rotation); a passphrase-wrapped recovery bundle; decryption only at egress (LLM headers, child environments, `fetch_url` headers) behind a fitness rule; an optional OS keychain driver.

## Phases

### Phase 1: close the holes (akasa 0.14.0, then insetu 0.48.0)

`feat:` with a `BREAKING CHANGE:` footer in both (decided 12-07): machines lose capabilities and `rotate_master_key`'s signature changes; with `major_on_zero = false` that makes minor releases. Each step is test-first.

0. **akasa, origins.** The three classes and `origin_class()`; `system` and `external`; no origin invented from a transport (G1); a missing one fails closed and is reported; the VFS commit pipeline carries each write's origin and emits per origin; threads akasa starts copy their starter's context; job submission discards a caller's `_origin`, stamps the real one, keys coalescing on the class and runs deferred work as `scheduled` (G2 to G5); boot and workspace boot open `system` frames. insetu: the HTTP and CLI entry points name `ui` and `cli`; MCP's whole dispatcher runs under `mcp` (G7); the watchdog's debouncer emits under `external`; insetu's raw threads copy their starter's context; any boot path the tests flag opens a `system` frame.
1. **akasa, the predicate.** `require_human_origin`; per-method `audience` in the registry; `is_machine_callable`; the check in `ctx.call` and the HTTP wrapper; settings and schema routes registered human-only.
2. **akasa, the master key.** Out of the security schema, which becomes two action fields: *Reveal key* (copies it; the description names the file's location and the key's fingerprint) and *Rotate key* (danger intent, asks first). `describe_master_key()` creates nothing. The settings-save rotation hook goes. Routes `security/key/reveal` and `security/key/rotate`, POST, human-only, `Cache-Control: no-store`. Rotation in two phases: re-encrypt every vault in memory first (trying the fallback keys), abort with nothing written if any value fails, keep the old key beside the new one until every vault is written, then remove it (F1, F8).
3. **akasa, nothing on read.** Materializing schemas and `SettingsManager.get` never create a key or write (F9).
4. **akasa, configuration and secret writes.** Machine-origin and origin-less settings and config-file writes refused; secret writes, reveal and rotation human-only in the kernel (Layers 2 and 3).
5. **insetu, onto the predicate.** MCP list, MCP call and routine ban use `is_machine_callable`; the human-only declarations above; the origin sets from akasa; the static list becomes declarations.
6. **insetu, the hub.** The settings action handler copies a reveal result with `copyTextFromPromise` (gesture-safe on iOS) and never renders it; asks before a `danger` action.
7. **insetu, the field rule.** Key-like ids are `secure` or on `SECRET_FIELD_REVIEWED`.
8. **Docs.** The SDK contract and the akasa kernel contract document the origin classes, `audience` and `require_human_origin`; the engineering standards' MCP and routine rules point at the one predicate; "Universal Repeater Secret Vaulting" and "Scrub at the Boundary" gain the Layer 3 rules.

### Phase 2: hold, and one vault (audit week or the hardening track)

The per-target hold rule and configuration writes held for review (Layer 2); `akasa.secrets` with slots, `SettingsManager` and repeater secrets on it, any extension's secure repeater subfield vaulted, one sentinel with old values read during migration (F7); the scrubber's complete, cached set (F10); the MCP conveniences made machine-writable again, now that their writes are held. The raw threads' origins arrive with the lanes plan (Lane C), which runs alongside.

What Phase 1 fixed only at the level its bug needed (#94, #98, #101, #104, #105, #110) has its plan in `2026-12-08-what-machines-may-do-deferred-abstractions.md`.

### Phase 3: one keyring (after demo-ready)

The Phase 3 items under Layer 3.

## Failing-test plan (Phase 1)

**Written 2026-12-07**: 23 akasa tests and 12 insetu tests fail on akasa `f640431` and insetu `0991de6` for the reasons in their docstrings; two akasa guards pass, as stated. Applied from the patches into clean worktrees, the results are the same, and every existing akasa test still passes. The insetu tests boot the app in a subprocess with the network refused (`authority_harness.py`), so no boot reaches the checkout. Contracts the tests fix for implementation: `akasa.context.origin_class`, `require_human_origin`, `MissingOriginError` (a `PermissionError`, raised under test mode, naming the call site; reported once per call site to `system_error` with source `Origins` otherwise); `audience=` on routes and `akasa.extension.is_machine_callable(cap_id, method)`; `akasa.auth.describe_master_key()` (`exists`, `path`, `fingerprint`), `reveal_master_key()`, `rotate_master_key(new_key=None)`; routes `security/key/reveal` (answers `value`) and `security/key/rotate`; threads started through akasa's `start_thread` or with `contextvars.copy_context().run`; in the hub, an action field with `reveal: true` is copied with `copyTextFromPromise`, and one with `intent: "danger"` asks `confirm(field.confirm)` first.

Each test must fail on today's code (akasa `f640431`, insetu `0991de6`) for the reason in its last column before any fix is written. All run in temporary roots, with `AKASA_MASTER_KEY_PATH` and `INSETU_INSTALL_KEY_DIR` pointing into them.

**akasa, `tests/unit/test_origins.py`**

| Test | Asserts | Fails today because |
|---|---|---|
| `test_origin_classes` | `ui` and `cli` are human; `system` is system; `mcp`, `routine`, `agent`, `public`, `external` are machine; `None` classifies as machine. | No classes, no `system` or `external`. |
| `test_jobs_and_hooks_keep_the_starters_origin` | A job submitted and a background hook emitted from an `mcp` frame run under `mcp`, and a forged `_origin: "ui"` in the payload is overwritten. | Guards what works today; stated as such (may pass). |
| `test_queued_vfs_write_reaches_its_hooks_with_its_origin` | A save queued from an `mcp` frame and one from a `ui` frame, committed in one batch: a `vfs_mutated` hook sees each mutation under its own origin. | The pipeline emits with no origin, so the hook sees `worker`. |
| `test_missing_origin_fails_closed` | With no frame and test mode off: a human-only route, a configuration write and a secret write are refused, and the call site is reported once to the system-error stream. | Nothing is refused or reported. |
| `test_missing_origin_raises_under_test_mode` | With no frame and test mode on: the same three calls raise an error naming the missing origin and the call site. | Nothing raises. |
| `test_boot_writes_carry_system` | Configuration written during a kernel boot is written under `system` and succeeds once machine and origin-less writes are refused. | Boot has no origin. |
| `test_no_origin_is_invented` | A frame opened with no caller, under every transport, has no origin (and raises under test mode on its first authority check); it never reads `cli`, `internal` or `worker`. | A bare frame reads `cli` (G1). |
| `test_threads_akasa_starts_keep_the_origin` | Work handed to the VFS worker, the event bus and the I/O executor from an `mcp` frame runs under `mcp`. | The VFS worker loses it (F11 (d)); the rest guard what works (stated as such). |
| `test_a_forged_origin_never_survives` | A job submitted with `_origin: "ui"` in its arguments runs under the submitter's real origin, and from no frame it is refused as a missing origin. | From no frame the forged `ui` is kept (G3). |
| `test_deferred_work_runs_as_scheduled` | A recurring and a delayed job scheduled from `ui` or from `mcp`, and a job resumed after a simulated restart, run under `scheduled` and can't write configuration or reach a human-only route. | They run under the scheduler's origin, `ui` included (G4). |
| `test_coalescing_keeps_origin_classes_apart` | A machine request for a job a person has running starts its own job instead of joining. | It joins (G5). |

**akasa, `tests/unit/test_machine_authority.py`**

| Test | Asserts | Fails today because |
|---|---|---|
| `test_require_human_origin` | Raises `PermissionError` under every machine origin, `system` and no frame; passes under `ui` and `cli`. | Doesn't exist in akasa. |
| `test_audience_is_per_method` | A route declared `GET` machine and `POST` human registers both; `is_machine_callable` answers per method. | The registry merges `mcp_expose` across methods; no predicate. |
| `test_dispatch_refuses_human_only_methods_for_machines` | Under each machine origin, `ctx.call` of a human-only method raises `PermissionError` and the handler never runs; under `ui` and `cli` it runs; a job submitted from an `mcp` frame that calls it is refused too. | `ctx.call` checks nothing. |
| `test_settings_routes_are_human_only` | `<ext>.settings` and `.settings.schema`, every method, are not machine-callable. | They are. |

**akasa, `tests/unit/test_master_key_boundary.py`**

| Test | Asserts | Fails today because |
|---|---|---|
| `test_security_schema_carries_no_key_material` | After a key exists, the materialized security schema and `SettingsManager("security").get_all()` contain neither the key nor a field defaulting to it. | The key is the field's default. |
| `test_reading_schemas_creates_no_key` | With no key file, materializing every schema and reading every extension's settings leaves no key file anywhere. | The security schema calls `get_master_key()`. |
| `test_reading_a_secure_field_writes_nothing` | A plaintext value planted in `secrets.json`, read through `get`, leaves the file byte-identical and creates no key. | `get` encrypts and saves it. |
| `test_describe_master_key_reports_without_creating` | Gives exists, path and a fingerprint that is not the key; creates nothing. | Doesn't exist (`AttributeError`; accepted: nothing today can describe the key). |
| `test_key_actions_refuse_non_human_origins` | Under each machine origin, `system` and no frame: reveal and rotate raise `PermissionError`; the key file is unchanged. | `rotate_master_key` rotates under any origin (the reveal half fails on `AttributeError`). |
| `test_saving_security_settings_never_rotates` | A `security` update carrying `master_fernet_key`, from `ui`, leaves the key unchanged and writes no key into `host.json`. | The `security_settings_updated` hook rotates. |
| `test_rotation_writes_nothing_when_a_secret_cannot_be_decrypted` | One vault value under an unknown key: rotation raises; the key file and every `secrets.json` are byte-identical afterwards. | The key is replaced and the value stranded. |
| `test_rotation_reencrypts_every_workspace_and_keeps_no_old_key` | Two workspaces' secrets decrypt under the new key; no previous-key file remains. | `rotate_master_key(None)` returns `False`. |
| `test_key_routes_are_human_only_and_not_cached` | `security.key.reveal` and `.rotate` are POST, human-only; reveal answers `Cache-Control: no-store`. | Not registered. |
| `test_machine_origin_configuration_and_secret_writes_are_refused` | Under each machine origin and with no frame: `update`/`set` of any field, and a `save_json_config` to each config file, raise and write nothing; under `ui`, `cli` and `system` they write. | Any origin writes. |

**insetu, `tests/unit/test_machine_authority.py`** (the sweep, made permanent)

| Test | Asserts | Fails today because |
|---|---|---|
| `test_no_route_returns_a_secret` | One secret of each kind planted; every GET route over HTTP (path parameters from fixtures) and every listed MCP tool; no reply carries a planted secret, a key, the session token or ciphertext. | `security.settings`, `.settings.schema` and `system.config` return the master key. |
| `test_mcp_list_call_and_routine_ban_agree` | For every capability and method: listed or callable over MCP ⇔ machine-callable ⇔ not banned in routines. | F5, and F2's 32 settings routes. |
| `test_mcp_cannot_call_unlisted_capabilities` | `tools/call` on `security.settings`, `update.settings` (GET and `_method: POST`) and every capability not in `tools/list` answers "Unknown tool" and changes nothing. | F2: they run. |
| `test_machines_cannot_change_configuration` | From an MCP call and from a routine-origin call: every `<ext>.settings` POST, and the write methods of `llm.profiles`, `system.config`, `tracker.vocab_settings` and `offline.repo_toggle`, change no file; `llm.profiles` GET still answers. | F3, F4, F6: they write. |
| `test_machines_cannot_reach_human_only_actions` | `hooks.execute`, `system.reboot`, `system.workspaces.delete` and `security.key.*` refused over MCP and from routines (`system.reboot` and `workspaces.delete` stubbed so nothing happens if the refusal fails). | F5: MCP reaches the first three; the last don't exist. |
| `test_every_mcp_method_runs_as_mcp` | `resources/read`, `prompts/get` and `tools/call`, over HTTP and over stdio, run their work under `mcp` (a probe capability and a probe VFS hook record the origin). | `resources/read` and `prompts/get` run with no origin, over HTTP and over stdio (G7). |
| `test_threads_insetu_starts_keep_the_origin` | Each of insetu's raw `Thread`/`Timer` starts (fitness: found by scanning) copies the starter's context. | They don't (G2). |
| `test_outside_edits_arrive_as_external` | A file changed on disk behind insetu's back reaches `vfs_mutated` hooks under `external`; a hook reacting to it can't write configuration. | The watchdog emits with no origin. |
| `test_app_boot_has_no_origin_less_writes` | A full app boot in a temporary root writes configuration only under `system` or `cli`, never origin-less (an audit hook on config-file writes records each writer's origin). | Boot writes with no origin. |
| `test_key_like_fields_are_secure` (fitness) | Every field whose id looks like a key, token, secret or password is `secure` or on `SECRET_FIELD_REVIEWED`. | `security.master_fernet_key` is key-like and not `secure`. |
| `test_reveal_is_copied_not_rendered` (Node) | Given a reveal field and a mocked POST, the settings action handler calls `copyTextFromPromise` and puts no key text in the DOM or the status bar. | The handler shows `data.message` and knows no reveal. |
| `test_danger_action_asks_first` (Node) | A `danger` action with a declined confirmation makes no request. | The handler posts at once. |

Existing tests that change: `test_config_cascade.py::test_master_fernet_key_rotation_reencrypts_secrets` moves to the rotate route under `ui`; `test_dev_exec_exposure.py` and `test_exec_route_exposure.py` move onto the predicate; tests that write settings or call human-only routes without a frame gain an explicit `cli` or `system` frame, each checked by hand.

## Decided (2026-12-07)

1. Settings and schema routes are human-only for every method, reads included, for now.
2. `hooks.execute`, `system.reboot` and `system.workspaces.delete` leave MCP; they don't need it.
3. `llm.profiles`: reading stays machine-callable (an outside agent may want to know the profiles); saving is human-only.
4. Configuration is protected as a whole (Layer 2), not by a guarded-field list; refused in Phase 1, held for review in Phase 2.
5. Releases are minor (`feat:` with `BREAKING CHANGE:`): akasa 0.14.0, then insetu 0.48.0.
6. Deriving the install key from a root key (Phase 3) is accepted; re-approving takes about ten minutes.
7. Every call carries an origin, inherited from its caller; none is allowed, and none is invented from a transport. Watchdog-detected changes are `external`; insetu's own boot and approved schedules are `system`. A missing origin is a bug: it fails closed, raises under test mode and is reported in a running insetu (Layer 0).
8. The `tracker.vocab_settings` and `offline.repo_toggle` writes are human-only in Phase 1 and come back for machines, held, in Phase 2. (`editor.preference` turned out not to write settings, so it stays open.)
9. `system` may write configuration but can't reveal, rotate or approve.
10. Deferred work runs as `scheduled`, a machine origin. `system` is only insetu's own upkeep, and its permissions live in one table in akasa. Extra permission for a deferred job comes only from a sealed grant a person records when scheduling it, built when the first job needs one.

## Not in this plan

- **LLM tools over MCP when the active profile is chat-only.** If a tier resolves to the web-chat driver, `llm.complete` and its kin can't answer an MCP client. Raised by the user 12-07: either hide them from MCP in that state or answer with a clear error. A separate small item (the predicate could take a per-workspace condition, but that is more than this plan needs); logged with the issues.
- **The session token in the browser's `localStorage`**: S6 (per-device tokens).
- **Flipping exposure to human-only by default**: S5, on Layer 1's mechanism.
- **Moving the 15 raw threads onto lanes**: the kernel-owned lanes plan (Lane C, audit week). Until then they copy their starter's context (G2).
- **Narrowing who holds the session token** (G6): S6.

## Done when (Phase 1)

Every Phase 1 test passed after failing first for its stated reason; both suites green on 3.10 to 3.12; the sweep script, rerun, finds nothing but the three key files on disk; #59 moved to Fixed, with F1 to F6, F8, F9 and F11 and G1 to G5 and G7 logged and closed by the same patches; F7 and F10 logged for Phase 2; G6 noted with S6, G8 and G9 recorded; the chat-only MCP item logged.

## Implemented (Phase 1, 2026-12-07)

Every Phase 1 test failed first for its stated reason and passes now; both suites otherwise as before. Where the implementation differs from the text above, or the text above was wrong:

- **`system` can't store a secret.** The mental model's table says so; the first draft of `test_machine_origin_configuration_and_secret_writes_are_refused` let `system` write `secret_value`, and was corrected to refuse it.
- **One predicate, per capability.** A capability is listed over MCP, callable through `tools/call` and allowed in routines exactly when some method is machine-callable; each method is then checked where it is dispatched. The exposure test compares per capability, not per method (the first draft flagged `llm.profiles` and `system.config`, whose GET is machine and POST human, as mismatches). `mcp.rpc`, the in-process gateway, is human-only: MCP clients use `/api/<workspace>/mcp`.
- **Per-method audience** is a dict: `audience={"GET": "machine", "POST": "human"}` (`llm.profiles`, `system.config`).
- **Upkeep that writes configuration runs as `system`:** boot (`akasa.boot()`), the lazy settings migration on `load_config` (`hydrate_and_migrate_cascade_settings`), and moving legacy host approvals into the attestation store.
- **A machine's preview start keeps no port:** `preview.start` stays machine-callable, but a sticky port is saved only when the origin may write configuration.
- **Known gap, for the lanes plan:** the LAN-lease expiry timer copies its starter's context, so it runs as the person who granted the lease rather than as `scheduled`. It only narrows exposure (it restarts the server on loopback).
- **Found during implementation, fixed with a test first:** a job chain's next step and its completion hook were dispatched after the finished step's frame had closed, so they ran with no origin (`test_a_chain_keeps_its_starters_origin_to_the_end`). Found by rerunning the secrets sweep outside test mode, where the missing origin was reported rather than raised; with the fix, a full app boot and sweep report none.
- **Where a missing origin is reported:** the first stack frame outside akasa and outside the host's registered pass-through files (insetu's SDK wrapper).
- **Module moves to stay inside size ratchets:** akasa's template placeholders to `akasa/templates.py` (re-exported from `akasa.context`), the security extension to `akasa/security.py`; insetu's settings action handler to `ui_settings_actions.js`. Ceilings raised, with reasons: akasa `extension.py` 922 → 945, `vfs.py` 1119 → 1128, `workers/__init__.py` 1200 → 1216; insetu `engine_preview.py` 928 → 931. Lowered: `ui_system_settings.js` 1845 → 1808.

## Blind-review fixes (Phase 1, 2026-12-08)

Five blind reviews of the Phase 1 snapshot (Neon low 1 and 2, medium, high; Carbon medium), grouped into 47 issues. Your calls on the four open questions are in the roadmap's Decisions (12-08). Every fix has a test that failed first for its stated reason (akasa `tests/unit/test_authority_review_fixes.py`, insetu `tests/unit/test_authority_review_fixes.py` and the authority harness), except where noted.

- **Layer 1 fails closed.** A method not declared `machine` needs a person: an unknown method, a missing spec, and `HEAD` (checked as `GET`; Flask accepts it on every GET route). A dict `audience` naming a method the route doesn't serve, or `audience=""`, raises at registration; lowercase keys count. An unknown `_method` raises. `ctx.call` runs the handler under the method it checked, and `llm.profiles` and `system.config` branch on `ctx.method`, so a GET with a write payload reads.
- **No origin is invented over HTTP.** The route wrapper no longer defaults to `ui`; a missing origin raises under test mode instead of becoming a 403. Tests that mount a blueprint on a bare Flask app open a person's frame (`tests/unit/person_entry.py`).
- **The static ban list is gone.** Routes declare themselves (`system.reboot`, `system.workspaces.delete` and `hooks.execute` gained `audience="human"`; the rest already declared `risk` or `mcp_expose=False`); `_ROUTINE_BANNED_BASELINE`, `_DYNAMIC_ROUTINE_BANNED_CAPABILITIES`, `get_dynamic_routine_banned_capabilities()` and `orchestrator.ROUTINE_BANNED_CAPABILITIES` are removed, and the exposure tests ask `is_machine_callable`. `testing.run`'s GET (one run's detail) declares `audience="human"`, since it shares the capability id with starting a run; the baseline used to impose that. An unknown capability in a routine is reported as `unknown_capability`.
- **Long-lived loops start clean.** The topology slew loop, the watchdog debouncer and the GUI's embedded server copied their first caller's frame for good. They now start with an empty context; the slew loop's items carry their writer's origin, and its job and SSE timer run under it. One-off threads use `start_thread`/`start_timer` (new). The thread rule moved to the fitness suite (`THREAD_ORIGIN_MANDATE`), catches `from threading import Thread`, and lists reviewed loops by file and function.
- **Queued writes keep their baggage, and listeners see mutations in order.** The commit thread emits a batch as runs of one writer, in order, on one background thread (`emit_background_in_order`). Background hooks now get the emitter's baggage too. Ordering across batches is unchanged (#94's ramifications).
- **Jobs.** Arguments must be a JSON object; an old row with no origin runs as `scheduled`; `public` coalesces only with `public`.
- **Configuration by path.** A configuration or secrets file is one of the names directly inside a control directory, case-folded; an extension's own `data/<ext>/config.json` is not. The vfs save, move, delete and bulk paths apply the same check, so a direct write is gated too. A repeater with secure item fields counts as a secret. `set()` and `update()` treat the masked placeholder alike. `reset()` restores the base names.
- **Master key.** One lock (`SECRET_VAULT_LOCK`) for rotation and akasa's secret writes. Rotation reads each vault from disk (a corrupt one refuses), refuses a blank key and strips a given one, keeps every key a vault may still need (never overwriting a key an unfinished rotation left), and removes them only after each vault reads back under the new key; otherwise it raises with them kept. `decrypt_secret` tries kept keys when `master_key.txt` is missing; a blank workspace key no longer hides the global one; `reveal` refuses a key file that is not text; the rotate route is `no-store`. Whether the vfs barrier itself should report write failures is #94.
- **Upkeep under `public`.** The legacy settings migration and the host-approval migration wait when a public request is the first to load; the next load that may write does them.
- **The sweep** now calls every listed MCP tool (POST-only included) and searches every file under the workspace and HOME, databases included, for the planted secrets; `type: hidden` fields are checked for key-like names. **Not done:** the eight GET routes with path parameters are still called with a placeholder (`probe`), not seeded fixtures as planned; the sweep lists them, and none serves key material.
- **Smaller:** the refusal text says "a person or the host's own upkeep" where `system` may act; pass-through files match by path; a blank origin is a missing one; the MCP frame names the client's workspace; `_as_cli` runs a command without a frame if the SDK doesn't import; `NON_HUMAN_ORIGINS` (unused) removed; the harness removes its sandbox; an action event without detail is ignored. The two exposure tests the plan named moved onto `is_machine_callable`.
- **Checked, no change:** nested frames inherit their parent's origin, so `llm_telemetry`'s frame is fine; insetu's two deferred jobs (git status sweep, gather's delayed compile) write no configuration and call no human-only route (read, not tested).
- **Logged, not fixed:** #94 (the barrier can't see write failures), #95 to #99 (older seams the reviews exposed), and the settings view showing the old fingerprint until it is reopened after a rotation (#100).
- **Not test-first:** the thread rule's fixture test was written after the rule; the harness cleanup was in place before its test first ran.
- **Module moves and ceilings.** The origin vocabulary moved to `akasa/origins.py` (re-exported from `akasa.context`, which must stay under 800 lines). Ceilings raised, with reasons (including both review rounds after it): akasa `extension.py` 945 → 968, `vfs.py` 1128 → 1157, `workers/__init__.py` 1216 → 1222; insetu `engine_system.py` 814 → 816, `engine_topology.py` 2202 → 2219, `utils_core.py` 1495 → 1496. Settings-access baseline for `engine_system.py` lowered 19 → 18.

### The review of the fixes (Neon high, 12-08)

One fresh review of the fix diffs against the issue list. It marked most items fixed and found these, now fixed test-first unless noted:

- **Regressions in the first round:** a route declaring both `risk="read"` and `audience="human"` (testing.run's GET) entered the /ask read-only set, because the first round dropped `audience="human"` from `route()`'s human-only check; a refused bulk vfs write left its earlier items staged (every item is now checked before any is staged); the topology slew loop grouped a batch by origin, re-ordering save, delete, save of one file (it now runs contiguous runs of one writer, in order).
- **Gaps:** the gate judged a link by its own name (a link named `note.txt` to `secrets.json` passed): it now judges the file the link points at; when the workspaces can't be listed, any directory with the control directory's name counts (fail closed); secret subfields are found at any depth (`item_schema`, `fields`, `columns`), and a nested schema that isn't a list counts as holding one; a plain `update()` no longer takes the vault lock, so configuration never waits on a rotation; a barrier timeout before rotation reads the vaults is a refusal, not a 500; `args_json=[]` or `0` and a stored blank `_origin` are handled; an `audience` dict naming one method twice raises; a move is gated before the protected-target check; the slew loop reports its own failure as `system`.
- **Tests that could pass while testing nothing:** the GET-with-payload check now also requires the reads to succeed and no file to change; the former-baseline check covers every method, GET included; the reset test checks the name was gated before `reset()`; the thread test checks baggage too; the duplicate thread-rule test is gone. New tests cover move, delete and bulk gating, the reveal route's 409, and the host-approval migration under `public` (the last three guard behaviour the first round already had). `test_exec_route_exposure.py` moved onto `is_machine_callable` (the first round's note said both exposure tests had; only one had).
- **No change, with reasons:** rotation removing previous keys in the global directory while a workspace-local key is active is correct, since it runs only after every workspace's vault reads back under the new key; `start_thread`'s signature is new in this release, and every caller is updated; the declined-confirm `cancelled` reply and the stale fingerprint stay with #100; `get_master_key`'s own path resolution stays with #97; the eight path-parameter GET routes still get a placeholder; both CODE_INDEX files regenerate when inSetu maps the repositories.

### The review of the whole change (Carbon medium, 12-08)

One review of the cumulative diff (Phase 1 and both fix rounds). Fixed test-first, except where noted:

- **MCP called routines it didn't list.** `tools/list` shows only routines declaring `mcp_expose: true`, but `tools/call` ran any routine by name; it now answers "Unknown tool" for one it doesn't list. A routine's reply no longer crashes serializing its envelope.
- **A signed-in request to a public route ran with no origin.** The token gate opened `public` only without the token; with it, it opened nothing. It now runs as `ui`. (`test_public_route_frame_blocks_vfs_mutations_until_authenticated` asserted the old `None`; it now asserts `ui`.)
- **Machines and dual-method capabilities.** MCP listed `llm.profiles` and `system.config` with their human-only POST schema; it now lists the schema of a method a machine may call. A machine's `ctx.call` with arguments goes to `GET` when only `GET` is declared for machines, so an MCP client can pass a read's parameters.
- **Routes the old list named wrongly.** `system.workspaces.create`, the workspace switch (`system.workspaces` POST) and the host folder browser (`system.fs.list_local`) now declare themselves human-only (the old list named `system.CreateWorkspace` and `system.SwitchWorkspace`, never routes).
- **The gate.** Key files (`master_key*.txt`), everything under a control directory's `auth/` and the control directory itself now count as secrets. Paths are compared in the platform's own separators (on Windows the first round compared backslashes with forward slashes, so the gate never matched); there is no Windows run to show it, so that part has no test.
- **Existing tests changed:** `test_mcp_tool_declaration_schema_contract` expects properties only when a method a machine may call has a request schema (`llm.profiles`' GET has none); `test_ctx_call_runs_the_method_it_checked` now asks for POST explicitly to see a machine refused.
- **Smaller:** a route whose `audience` dict makes a method human-only is never safe for /ask mode, and `is_read_only_safe_capability` also requires the capability to be machine-callable (the import-time `READ_ONLY_MODE_ALLOWED_CAPABILITIES` snapshot and `get_dynamic_read_only_capabilities` are gone); rotating again to the same key finishes an unfinished rotation instead of returning "nothing to do"; insetu's repeater secret writer takes `SECRET_VAULT_LOCK`; the slew loop carries baggage and keeps one writer's run whole across other workspaces' events; the thread rule sees `import threading as _threading` and Thread subclasses; a danger action uses the workbench's `confirmModal` (the browser's `confirm` stays the fallback); stack frames compare in normalized case.
- **Checked, no change:** `get_security_blueprint()` is set whenever `akasa` is imported (`akasa/__init__.py` imports `akasa.security`, and importing `akasa.auth` runs it first); the settings action module is warmed for offline use (the build manifest globs the components folder).
- **Logged:** #101 (routes that share a capability id share one audience and one handler per method), #102 (`encrypt_secret` creates the master key before the caller's permission check). Already tracked: the vfs barrier and pending writes after a failed flush (#94), Ring 0 template vocabulary (#95), the ratchets (#98), the dual secret stores (F7).

### A blind review of the whole change (Carbon medium, 12-08, second)

The same model and setting, without the earlier reviews. Fixed test-first:

- **A workspace read could switch workspaces.** `api_workspaces` treated a payload naming a workspace as a switch whatever the method, so a machine's GET with `active_workspace` shut the active workspace down. It branches on `ctx.method` alone, as 07 already said.
- **A machine's write fields were dropped silently.** A machine's call with arguments on a capability whose POST is human-only went to GET and lost the write's fields. A field only a human-only method's request schema declares now raises `PermissionError`.
- **The gate missed the home control directory and parts of `auth/`.** The directory in the home folder that holds the production master key now counts as a control directory, and `auth/` itself and everything under it at any depth are secrets. `resolve_global_key_path` moved from `akasa.auth` (Ring 4) to `akasa.state` (Ring 2) so the gate can ask it; `auth` imports it under its old name. `test_get_master_key_isolates_under_test_mode_without_reset_state` now patches `get_daemon_cwd` where the resolver reads it.
- **The install key.** It signs a person's approvals and sits beside the master key; insetu now names it a secret file through akasa's new `register_secret_file_name`. Where `INSETU_INSTALL_KEY_DIR` puts it outside a control directory, the gate does not see it.
- **`hooks.delete` was open to machines** while its siblings (`save`, `toggle`, `approve`, `execute`) were human-only. It now declares `audience="human"`.
- **A machine's `preview.start` with an override failed**, because the overrides were saved as settings; the standard says a machine's start keeps nothing. A machine's `port`, `serve_dir`, `server_mode` and `entry_target` apply to that run only (a command still needs a person's approval at launch). `bind_host`, `static_cors` and `tailscale_https` widen who can reach the server, so a machine asking for them is refused, even for one run: a run-only `0.0.0.0` could revive a LAN lease a person granted earlier.
- **A person's and a machine's resolve jobs raced on the topology buffer**, each taking every row, so one could resolve the other's writes under the wrong origin. Buffer rows record their writer's origin class, a resolve job drains only its own class (rows from before the column count as a machine's), and resolves run one at a time per workspace.
- **MCP:** a tool lists only its own method's path parameters (capability specs keep `path_params_by_method`), so `agent.messages`' GET no longer asks for the human-only DELETE's `message_id`; a routine's reply leaves out its internal envelope.
- **Smaller:** the harness's unused `reads_open` is gone (empty whenever `machine_callable` is).
- **Not real:** the `public` and machine job-id mismatch in the slew loop (a `public` frame cannot write through the VFS, so it never reaches the loop); direct `akasa.*` imports in insetu tests (`tests/` is whitelisted).
- **Logged:** #103 (machine-callable deletes the old list never named: `agent.routines.delete`, `skills.delete`, `gather.clear_quickpacks`), #104 (flush callers drain every writer's buffered rows under the reader's origin), #105 (`vfs_mutated` batches can run concurrently across the background pool), #106 (`insetu/cli.py` and `app.py` put a sibling `../akasa` on `sys.path`, which shadows insetu's `tests.*`), #107 (the thread rule checks insetu only), #108 (read-time migrations should run once at boot under `system`), #109 (module-scope window listeners in the settings components). `get_master_key()` not taking `SECRET_VAULT_LOCK` joins #102. Already tracked: #93, #94, #95, #96, #98, #100, #101, F7. CODE_INDEX drift is reconciled at release.

### A second blind review of the whole change (Carbon medium, 12-08, third)

Same setting, all four fix rounds in view. Fixed test-first, except where noted:

- **`context.assemble` in routines.** It is the orchestrator's alias for `gather.context.assemble`, not a registered route, so the one predicate called it unknown and routines using it (as the agent model describes) were refused, in /ask mode too. `ROUTINE_ACTION_ALIASES` maps it before both checks. The stale `cartographer.verify_plan_targets` left the read-only list.
- **The gate's fallback.** When the workspaces cannot be listed, the gate still counts the control directories it knows (the daemon's, the home one, the global key's), not only directories with the control directory's name, so a master key directory set by `AKASA_MASTER_KEY_PATH` under another name stays protected.
- **Moves and bulk writes** check the physical path against protected targets, as save and delete do.
- **Error reports run as `system`.** Every `system_error` (hooks, workers, the metronome, the VFS pipeline, missing origins) goes through `hooks.emit_system_error`, which opens a `system` frame; worker and pipeline failures used to report with no origin.
- **A machine's preview run** takes Tailscale and CORS as off whatever a person saved, so pointing `serve_dir` at the repository root does not publish it on the tailnet; `auto_start` left the run-only list (it does nothing for one run, so asking to change it is a settings change).
- **Repeater secrets** check `write_secret` before encrypting, which can create the master key (part of #102; `encrypt_secret` itself still creates it). `test_repeater_secrets_hold_the_vault_lock` now runs as a person.
- **Ring 0 template words (#95).** `akasa/templates.py` carried insetu's words (prompt macros, routine namespaces, wordcount tags, prompt includes). akasa now has `register_template_vocabulary` and knows none; insetu's SDK registers the same words its JS side passes to sutram's helper (Python's list unchanged, so the parity fixtures hold). The insetu test of the registered words guards the move rather than failing on round 4.
- **Not reachable today, logged:** #110, a read-safe capability whose POST is a separate machine-callable handler would let /ask mode call the POST (each of the seven read-safe capabilities with both methods uses one read handler).
- **Not checked yet, logged:** #111, the topology job's tail-exit window (a write coalescing onto a job that has just finished draining; the same pattern as before the per-class job ids) and whether `/api/system/openapi.json` should leave out or mark human-only methods.
- **Not real:** `cronic.delete` (already human-only through `risk="exec"`). `favorites.delete` joins #103. Already tracked: the ratchets (#98), #93, #94, #96, #101, #106, #107, #108, #109, F7.

### A third blind review of the whole change (Carbon medium, 12-08, fourth)

It reviewed the tree before round 5 (the patches were not yet applied), so four of its findings are round 5's (the preview exposure flags, `auto_start`, the repeater-secret order, #95). The rest, fixed test-first:

- **A directory holding a control directory.** Deleting or moving it took the vault along; the gate looked only at the path itself. A directory now needs `write_secret` when a known control directory lies under it, or when it directly holds a directory with the control directory's name (an unlisted workspace). An unlisted workspace deeper than one level is not found; walking the tree on every write is not worth it.
- **Each method keeps its own request schema.** Routes sharing a capability id kept one `request_schema` for every method, so a machine's GET took a human-only POST's schema: MCP listed it, and the write-field refusal let its fields through. The registry keeps `request_schema_by_method`, read by the refusal and by MCP (the first step of the deferred plan's Part 1). MCP also picks, among the methods a machine may call, one that has a schema; round 4 took the first, which could be a GET with none. Neither case is reachable with today's routes.
- **The topology ledger follows the disk.** With per-class resolve jobs, a person's delete and a machine's save of one file could resolve in either order, and the older delete then evicted a file that is on disk. A delete now evicts only ledger rows whose files are gone. One slew loop starts even when two first events arrive together.
- **A machine's preview on an adopted port** reports that port, not the saved one.
- **Not reachable, no change:** a person's in-process `ctx.call` with arguments goes to POST on a dual-method capability (no in-process person calls `system.config`, `llm.profiles` or `system.workspaces`); nothing reads `ctx.method == "CALL"`.
- **Logged:** a settings action with both `intent: "danger"` and `reveal` would spend Safari's gesture on the confirm before the copy (none exists); akasa's own `route()` keeps a leading `<param>` segment in the capability id (insetu's strips it; no akasa route has one); `VFS_WRITE_WHITELIST` matches `__init__.py` by basename, exempting `akasa/auth/__init__.py` and `workers/__init__.py`; inline Node scripts in `test_machine_authority.py`; tests reading private names; whether sutram's settings linter knows `button_label`, `reveal`, `intent` and `confirm` (sutram is not in this checkout).

### A fourth blind review of the whole change (Carbon medium, 12-08, fifth)

On the tree with every round applied. By the stopping rule it found one new error in the diff, fixed test-first, and one hardening item:

- **A refusal raised inside a handler was a 500.** The HTTP wrapper turned an audience refusal into 403, but a configuration, settings or secret refusal raised inside the handler escaped. Refusals now raise `AuthorityRefusal` (a `PermissionError`), and the wrapper answers it with 403 around the handler as well; a disk `PermissionError` is not mapped, and `MissingOriginError` still raises.
- **`get_master_key` holds `SECRET_VAULT_LOCK`** while it creates or moves the key file (part of #102; `encrypt_secret` creating the key before a caller's check is still #102).
- **Not real:** rotation with a workspace-local key and a global key (the active key is chosen per daemon, not per workspace, so every workspace a daemon serves uses the same file, and rotation rewrites that file and every vault together, as before this change); the "unused" `contextvars` in `vfs.py` and `load_routine_definition` in `routine_check.py` (both used).
- **Latent, logged as #112:** `SettingsManager.update` treats any repeater holding a secure subfield as a secret write, even when every subfield is the unchanged mask, so a `system` write of such a repeater would be refused (nothing does this today: `*_settings_updated` is emitted by a person's saves, and boot migrations write through `save_json_config`). A person's in-process `ctx.call` with arguments on a GET/POST capability goes to POST (no such caller today; `llm.catalog`'s POST would fetch live).
- **Already tracked:** #93, #94, #98, #101, #104, #105, #106, #108, #109, #110, #111, F7, F10, the `reset()` asymmetry (kept: import-time registrations must survive), `_BUFFER_LOCKS` (one small lock per workspace), CODE_INDEX at release.

By the stopping rule this ends the loop: the one error was small and is fixed, so the change releases without another round.
