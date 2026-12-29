# inSetu OS SDK Interface Contracts (V2 Specification)
This contract sheet serves as the absolute single source of truth for the interfaces between the Core OS Substrate and Custom Functional Extensions. Refer strictly to these signatures during feature development to maintain system-wide multi-tenant compliance.

---
## 1. Backend Extension Substrate (`InSetuExtension`)
Python feature scripts must leverage the unified `InSetuExtension` wrapper to intercept routing contexts safely and isolate multi-tenant data.

### 1.1 Declarative Instantiation
Extensions define their SQLite requirements and UI settings schemas upon initialization.

```python
from insetu.sdk import InSetuExtension
my_ext_bp = InSetuExtension(
    name='my_ext', 
    module_name=__name__, 
    title="My Extension", 
    schema={"my_table": {"id": "TEXT PRIMARY KEY", "val": "TEXT"}},
    settings_schema=[{"id": "api_key", "label": "API Key", "type": "password", "secure": True, "scope": "workspace", "default": ""}],
    volumes={
        "my_domain": {
            "tier": "data",  # "data" (.insetu/data/<domain>/) or "cache" (.insetu/cache/<domain>/); "control" only with "folder"
            # "folder": my_folder,  # With the tier "control": a function returning a folder that lies elsewhere; mounting doesn't create it
            "domain": "my_ext",  # Optional: the folder under the tier; defaults to the extension's name
            "scheme": "ctx",
            "module_subdir": "prompts",  # Optional: Mounts TemplateOverlayVFSDriver for 3-tier cascade
            "legacy_dirs": ["ext/my_ext/data"]  # Auto-migrated on Phase 1 boot
        }
    },
    external_dependencies=["beautifulsoup4", "playwright"],  # Whitelisted PyPI packages
    external_binaries=["git", "node"],                       # Required system binaries in PATH
    post_install_commands=[["$PYTHON", "-m", "playwright", "install", "chromium"]],
    requires_reboot_on_install=False
)

# Retrieve a fully hydrated ExtensionContext bound to a tenant workspace
ctx = my_ext_bp.get_context(workspace_id)

```

### 1.2 The `ExtensionContext` (`ctx`) Object

Route handlers (`@my_ext_bp.route('path', methods=['POST'], risk='ui_only'|'exec'|'read')`) and background workers (`@my_ext_bp.worker('task_name')`) receive a `ctx` object to safely interface with the OS. Declaring `risk='ui_only'` or `risk='exec'`, `audience='human'`, `mcp_expose=False`, or registering a `DELETE` route without an explicit `mcp_expose` or `audience`, registers the route human-only (akasa's `audience="human"`), while `risk='read'` makes a route callable in read-only mode (`is_read_only_safe_capability`), unless any of its methods is human-only. Each route declares itself: there is no list of names beside the routes. A route whose methods differ declares `audience={'GET': 'machine', 'POST': 'human'}` (`llm.profiles`, `system.config`, `system.workspaces`), and its handler branches on `ctx.method` (the method that was checked), never on whether a payload came. A machine's call with arguments goes to the method it may call, and MCP lists that method's schema. Routes that share a capability id share its MCP listing: `testing.run`'s GET (one run's detail) is human-only because starting a run is. Whether a machine may call a capability has one answer, akasa's `is_machine_callable(cap_id, method=None)`: the routine ban reads it, and `ctx.call` and the HTTP wrapper refuse a human-only method for a non-human origin (see `docs/models/origins_and_authority.md`). MCP is further restricted to reads (`mcp_may_call` in `engine_mcp.py`): `tools/list` and `tools/call` expose only machine-callable routes declared `risk="read"` or `GET`.
* **`ctx.workspace_id`** *(String)*: The active multi-tenant tracking scope.
* **`ctx.config`** *(Dict)*: Lazy configuration access to the active workspace configuration map.
* **`ctx.paths`** *(Dict)*: Platform paths directory mappings (e.g., `ctx.paths['workspace_root']`).
* **`ctx.manifest`** *(Property)*: Reads the centralized dual-root (`{"vfs": {...}, "ctx": {...}}`) manifest dictionary.
* **`ctx.resolve_path(filepath, *, real_path=False, must_exist=False, allow_heal=False)`** *(Method)*: akasa's rule: resolves a canonical URI (`vfs://`, `ctx://`, `ws://`) to its physical path, or with `real_path=True` takes a real absolute path; returns `None` for anything else (a bare or relative path, an empty scheme), since nothing is guessed. With `must_exist=True` it returns `None` unless the file is on disk; `allow_heal=True` lets a `ctx://contexts` or `ctx://diffs` URI name its first chunk.
* **`ctx.create_entity_file(folder, title, yaml_data, body_content="", prefix=None, filename=None)`** *(Method)*: Standardized Markdown entity generator. Creates a Markdown file with structured YAML frontmatter, slugifies the title, and commits the file atomically to the tenant VFS.
* **`ctx.is_context_on_disk(base_uri, entry=None)`** *(Method)*: Verifies that all constituent chunk files for a compiled context entry physically exist on disk before bypassing compilation.
* **`ctx.read_compiled_context(uri, manifest=None)`** *(Method)*: Reads and seamlessly concatenates all chunks of a multi-part `ctx://` artifact or single VFS file.
* **`ctx.has_missing_domain_artifacts(domain_type)`** *(Method)*: Inspects whether any manifest entry for a specified domain type is missing its physical chunk files on disk.
* **`ctx.compile_context(base_uri, header_block, text_blocks, files, meta, max_kb=None, is_ephemeral=False)`** *(Method)*: SDK gateway delegating context chunking and compilation to the core Gather engine.
* **`ctx.reconcile_domain(domain_uri_prefix, manifest_deltas, domain_dir, filename_suffix="_context.txt", target_repos=None)`** *(Method)*: SDK gateway for flushing VFS barrier sentinels and reconciling domain manifest deltas in SQLite.
* **`ctx.settings.get(key)`** *(Method)*: Retrieves configuration values from the extension's isolated settings UI.
* **`ctx.get_shared_mounts(domain=None)`** *(Method)*: Queries active inter-workspace virtual mounts (`ws://`) declared for the specified domain in `shared_mounts`.
* **`ctx.iter_shared_mount_files(domain, exts=None)`** *(Method)*: Traverses virtual mount trees for a specified domain across authorized publisher workspaces, yielding `(target_ws, ws_uri)`.
* **`ctx.get_manifest_files(target_key)`** *(Method)*: SSOT helper to extract polymorphic lists of files or chunks from the active manifest.
* **`ctx.expand_selection(items)`** *(Method)*: SSOT helper to expand polymorphic selection payloads (files, folders, virtual URIs) into deduplicated physical/logical paths.
* **`ctx.scrub_secrets(text)`** *(Method)*: Scrubs Fernet ciphertext tokens, boot tokens, and decrypted workspace/daemon secret values from outbound or diagnostic strings (`S9`).
* **`ctx.call(capability_name, **kwargs)`** *(Method)*: In-process capability dispatcher executing registered `@route` endpoints across blueprints and returning native dictionaries without HTTP transport overhead.
* **`ctx.emit(event_name, **kwargs)`** *(Method)*: Emits a synchronous event, automatically injecting the tenant workspace ID.
* **`ctx.emit_background(event_name, **kwargs)`** *(Method)*: Emits a background event, automatically injecting the tenant workspace ID.

### 1.3 Security, Recovery & Attestation Interfaces (S8)
* **`file_identity(uri, workspace_id)`**, **`path_identity(physical_path, workspace_id)`**, **`FileIdentity`**, **`UnresolvablePath`** *(re-exported from akasa 0.16)*: A file's one identity, compared by identity and never by spelling (ADR 0113): the bridge, the session rule and upkeep key on it. A path with none raises `UnresolvablePath` and is refused.
* **`execute_vfs_batch(workspace_id, operations)`**, **`VFSBatchRefused`** *(re-exported from akasa 0.16)*: akasa's one write door for a batch: checked whole before anything is staged (a refusal writes nothing), answered with one ticket per operation for `sync_vfs_barrier(seqs=...)`.
* **`acquire_lease`**, **`renew_lease`**, **`release_lease`**, **`lease_is_live`**, **`lease_info`**, **`sweep_leases`**, **`carry_lease`**, **`current_leases`** *(re-exported from akasa 0.16, ADR 0020)*: Leases, renewed only by activity and held by the work queued under them; insetu holds a session's read-only set under the session's lease (`session_writes.py`, the write-rules model §3).
* **`authorize_vfs_write(*physical_paths)`** *(Function, from akasa)*: The write gate every VFS write passes, for code that writes a file outside the VFS (`fs.upload`'s multipart files). At boot, `insetu/core/session_writes.py` chains `authorize_session_write` onto it via `set_vfs_write_authorizer` (after `require_config_write_permission`): raises an `AuthorityRefusal`, a `PermissionError` that the route wrapper answers with 403 (`SessionWriteRefused` for session rules), when a machine attempts to write configuration, secrets, `.git`, git config (#142), any workspace file outside a human-opened write session, or any read-only file of that session. Since akasa 0.16 the gate is called once per write or batch with the identity of every path (`FileIdentity`); the session rule compares identities (`==`, `contains` both ways), judges protected paths one by one, refuses read-only paths for every non-person origin with nothing exempt, and exempts only the real control folders from the no-session rule (ADR 0113). Protected-file handling (`is_protected_vfs_target`) and `public`-origin refusal stay the caller's to apply (#143): `fs.upload` refuses every upload onto a protected file, a person's too, because it would skip the checks the editor runs.
* **`VFSWriteRefused`**, **`NOT_A_FAULT`** *(the first re-exported from akasa)*: A write the VFS refuses is either raised (an `AuthorityRefusal`) or returned (`status: "error"`: a `ws://` path, one that names no file). The `fs` routes raise the second kind as `VFSWriteRefused`, so both answer with a code and the reason, over HTTP and through `ctx.call`. A route handler that answers every `Exception` with a 500 first raises `NOT_A_FAULT` (both refusals and `MissingOriginError`) again.
* **`set_vfs_write_authorizer(fn)`**, **`require_config_write_permission(*paths)`**, **`get_current_frame()`**, **`get_control_dir_name()`** *(Functions, re-exported from akasa)*: Membrane primitives used by `insetu/core/session_writes.py` to chain the session write gate after Akasa's configuration gate.
* **`authorize_vfs_read(*physical_paths)`** *(Function, from akasa)*: The read gate every VFS read passes, for code that reads a file outside the VFS (`fs.fetch` streaming a download or a binary file): raises `PermissionError` when the active origin may not read one of the paths, so machines can't read `.git`, git's credential store or the user's git config (#145). `fs.fetch` and `preview.start` call it.
* **`is_protected_vfs_target(filepath, workspace_id=None)`** *(Function)*: Evaluates whether a target URI or relative path matches `INSETU_PROTECTED_VFS_TARGETS` (the CLI, lifeboat, credential store, or control directory stores).
* **`INSETU_PROTECTED_VOLUMES`** *(Constant)*: `ctx://prompts`, `ctx://routines` and `ctx://extensions` (the folder workspace extensions load from), registered with `register_protected_volumes`: a write there from any origin but a person's goes to the protected-change handler.
* **`set_protected_write_handler(handler_fn)`** *(Function)*: Registers the kernel-level hook invoked when an unprivileged write targets a protected VFS path.
* **`execute_confirmed_protected_write(workspace_id, filepath, content, data=None)`** *(Function)*: Privileged kernel write path bypassing the protected check, strictly confined to `attestations.py`, `protected_changes.py` and `protected_audit.py` (`PROTECTED_WRITE_CHOKEPOINT`). Its 202 body carries the write's ticket: pass it to `sync_vfs_barrier(seqs=[...])`, which raises `VFSWriteError` (re-exported by the SDK) if the write failed; that error's text is for the log, not for clients.
* **`execution_frame(origin=...)`** *(Context Manager)*: Binds execution origin metadata to the current asynchronous frame. Origins (`docs/models/origins_and_authority.md`): human `ui`, `cli`; system `system` (insetu's own upkeep); machine `mcp`, `routine`, `agent`, `public`, `external` (changes the watchdog saw), `scheduled` (deferred jobs). A frame never invents an origin from its transport; a nested frame inherits its caller's. Entry points name it: the token gate `ui`, the CLI `cli`, boot and migrations `system`, the MCP dispatcher `mcp` for every method, the routine runner `routine`, the watchdog `external`. Extensions never set one (`EXTENSION_EXECUTION_FRAME_ORIGIN_BAN`).
* **`get_current_origin()`** *(Function)*: Returns the execution origin string for the active context frame, or `None` when no entry point named one (a bug the authority checks report).
* **`origin_class(origin)`**, **`origin_may(permission, action)`**, **`require_origin_permission(permission, action)`**, **`require_human_origin(action)`**, **`require_origin(action)`**, **`AuthorityRefusal`**, **`MissingOriginError`**, **`HUMAN_ORIGINS`** / **`SYSTEM_ORIGINS`** / **`MACHINE_ORIGINS`** *(re-exported from akasa)*: The origin classes and the one permission table (`write_configuration` for people and `system`; `write_secret`, `call_human_only` and `approve` for people). A missing origin raises `MissingOriginError` under tests and is reported once per call site in a running insetu.
* **`start_thread(target, args=(), kwargs=None, *, name=None, daemon=True)`** and **`start_timer(interval, target, args=(), kwargs=None)`** *(Functions)*: Start one-off work carrying the starter's context (origin, workspace, baggage). A long-lived loop that serves many callers must not copy its starter's context: it starts clean (`target=contextvars.Context().run`) and runs each item under that item's own origin, and is reviewed in `THREAD_SITES_REVIEWED`, or `AKASA_THREAD_SITES_REVIEWED` for akasa (fitness rule `THREAD_ORIGIN_MANDATE`, `tests/fitness/rules_threads.py`). A workspace extension needs no entry: its check accepts the clean form and refuses any other raw thread.
* **`rotate_session_token(control_dir)`** *(Function)*: Regenerates the durable session token in `<control_dir>/auth/session_token`.
* **`attest(kind, subject, digest, detail=None, expires_at=None, until_restart=False)`** *(Function)*: Records a person's approval of an exact content digest in `.insetu/attestations.json`. Refuses machine origins (`AttestationRefused`).
* **`is_attested(kind, subject, digest=None)`** *(Function)*: Queries active, non-expired attestation grants.

**Database & I/O Interfaces:**

* **`ctx.db`** *(DatabaseWrapper)*: Automated SQLite connector keyed securely to the active tenant workspace schema. Exposes `.get_all(table)`, `.insert_or_replace(table, dict)`, `.update(table, data, where_col, where_val)`, `.get_by_id(table, id_val, id_col)`, and `.delete(table, col, val)`.
* **`ctx.vfs`** *(VFSTransaction)*: Atomic Virtual File System context. Exposes `.save(filepath, content, data)`, `.delete(filepath, data)`, `.read(filepath)`, `.read_with_revision(filepath)` (returning `(revision_token, content)`), `.walk(directory)`, and `.bulk(operations)`. Directly utilizing `os.walk` or `open()` is strictly banned.
* **`register_state_reset(reset)`** *(Function)*: Has `reset_kernel_state()` also run a core module's own reset, for state it keeps outside akasa (the audit log's boot check, for example). Registered once, at the module's import.
* **`BoundedCache(name, max_entries=512, ttl=None, copy_mode="json")`** *(Class)*: Thread-safe bounded LRU cache re-exported from `insetu.core.sdk` / `insetu.core.utils_core` with causal `revision` matching, optional `ttl`, defensive cloning, and automatic `reset_kernel_state()` purging (`BESPOKE_MODULE_CACHE_BAN`).
* **`MemoryVFSTransaction`** *(Class)*: Pure in-memory VFS overlay transaction helper re-exported from `akasa.vfs`.
* **`get_current_baggage()`** *(Function)*: Returns the active `ExecutionFrame` baggage dictionary (carrying `session_id` and `turn_msg_id` across worker threads).
* **`is_test_mode()`** *(Function)*: Returns `True` when running under a test runner (`AKASA_TEST_MODE=1`, `PYTEST_CURRENT_TEST`) or an isolated test sandbox.
* **`is_routine_banned_capability(action)`** *(Function)*: `True` when a capability is restricted from declarative routine `exec` steps: exactly when no method of it is machine-callable (`is_machine_callable`). An unregistered name is banned too; `routine_check` reports it as `unknown_capability`.
* **`is_read_only_safe_capability(action)`** *(Function)*: SSOT predicate returning `True` when a capability is permitted in read-only (`/ask`) mode (declared `risk="read"` or listed in the read-only set, and machine-callable).
* **`ctx.sync_vfs_barrier(timeout=5.0)`** *(Method)*: Enqueues an event barrier sentinel onto `_VFS_WRITE_QUEUE` and halts the current thread until all preceding VFS write transactions physically commit.
* **`ctx.jobs`** *(JobManager)*: Off-thread background execution dispatcher. Exposes `.submit(task_name, coalesce=False, **kwargs)` for immediate tasks and `.cancel_immediate(job_id)` to cancel pending or processing jobs and terminate active process trees (`JobCancelledError`). For ledger-scheduled execution, use `submit_job()` for recurring metronome tasks (`interval_ms > 0`) or `submit_one_shot_job()` for self-destructing delayed tasks (`delay_ms`).
    * **Step Chaining:** You may pass a reserved `_chain` dictionary (matching `JobChainPayload`) as a kwarg to `.submit()` to automatically sequence multiple background workers or trigger an `on_complete_hook` event upon final settlement.
* **Scratch, Ranged Output, Job Liveness & Session Validation Helpers (`insetu.core.sdk`):** Re-exports `create_scratch_dir`, `write_scratch_files`, `remove_scratch_dir`, `register_ephemeral_artifact`, `open_job_output`, `read_file_range`, `cancel_immediate_job`, `job_thread_runs`, and `JobCancelledError` from `akasa`, and exposes `validate_session_id(raw_sid) -> (bool, str)` for format-validating optional session IDs (`[A-Za-z0-9_-]{1,128}`).
* **`resolve_dag_chain(ctx, hook_name)`** *(Helper)*: Queries event hook registrations (e.g. `register_compilation_steps`) and resolves a topologically sorted step chain array matching `ChainStepSchema` (`id`, `anchor` [`source`|`body`|`sink`], `order`, `ext_name`, `worker_name`, `depends_on`). Re-exported directly from `insetu.core.sdk`.

---

## 2. Frontend State Architecture (`createExtensionStore`)

All extension states must be declared using the centralized object store factory to ensure complete isolation and prevent multi-tenant data leaks during profile shifts.

* `createExtensionStore(name, initialState, persistKeys)`: Generates a Zustand store. Keys listed in the `persistKeys` array are automatically persisted to `localStorage` under a strictly namespaced tenant identifier.
* `store.getState().resetState()`: A framework-invoked callback that clears runtime memory back to baseline parameters during workspace swaps.

---

## 3. Web Component Substrate (`InSetuElement`)

UI elements must inherit from `InSetuElement` (which extends LitElement) rather than native browser elements to capture lifecycle state tracking and SDK accessors automatically. Components **must** declare `static get extensionName() { return 'ext_name'; }`.
### 3.1 Domain Accessors (ADR 0024)

Extensions are strictly forbidden from relative-importing OS chassis functions. They must consume domain getters attached to `this`:
* **`this.ecosystem`**: Auto-hydrated workspace topology (`this.ecosystem.allRepos`, `this.ecosystem.pinnedRepos`, `this.ecosystem.targetConfigs`).
* **`this.manifest`**: Accessor reading the live partitioned system manifest dictionary (`{"vfs": {...}, "ctx": {...}}`) from `AppStore`.
* **`.setStatus(msg, timeout, isError)`**: Base helper to emit global status updates via `this.ui.setGlobalStatus`.
* **`.compileSystem()`**: Base helper to trigger background system compilations via `this.sys.executeSystemCompile`.
* **`this.vfs`**: `.viewSourceFile(path)`, `.viewFileGitDiff(path)`, `.isFileGitModified(path)`, `.fetchArtifactText(path, options)`, `.fetchAndCopy(path)`, `.downloadFile(url)`, `.shareFiles(file, chunks)`, `.preWarmShareArtifact(baseFile, chunks, isFS)`, `.getChunks(filepathOrData, explicitChunks)`, `.isMultiPartArtifact(filepathOrData, explicitChunks)`, `.normalizeVfsURI(path)`, `.executeBulkMove(items)`, `.executeBulkArchive(items)`, `.executeBulkDelete(items)`
* **`this.ui`**: `.openWorkspaceBrowser(options)`, `.openFolderBrowser(cb)`, `.openSlot(slotId)`, `.setGlobalStatus(msg)`, `.confirmModal(options)`, `.viewTextBlob(title, content, suggestedFilename)`, `.popoutProjection(filepath)`
* **`this.sys`**: `.executeWorkspaceMutation(path, payload)`, `.executeSystemCompile()`, `.switchTab(tabId)`, `.refreshManifest()`. To make a new file, send `fs/save` with `base_hash: NEW_FILE` (exported by `insetu_sdk.js`): the server then refuses a name that is taken, where a save without it replaces the file there.
* **`AppStore.getState().getBrowsePath(subId)`** / **`setBrowsePath(pathArray, subId)`**: Retrieves or updates active browse paths scoped strictly to a designated sub-tab identifier, reflecting navigation into the URL hash without cross-tab interference.
* **`this.editor`**: `.getEditorContent()`, `.setEditorContent(text)`, `.insertTextAtCursor(text)`
* **`this.utils`**: Auto-projected SSOT of all `sutram` and `inSetu` utilities (`window.inSetu.utils`), including `.slugify(str)`, `.fuzzyFilterObjects(arr, query)`, `.truncateFilename(filename, maxLen, ellipsis)`, `.copyRawText(text)`, `.copyTextFromPromise(textOrPromiseFactory)`, `.downloadBlob(blob, filename)`, `.getDropdownEntityActions(entityType, entityData, filterFn)`, `.normalizeEntityData(data)`, `.extractManifestFiles(manifest, targetKey, domain, { fallbackToKey })`, `.toggleRepoInPinSet(currentSetOrArray, repoId, explicitActive)`, `.debounce(fn, ms)`, `.formatArtifactSize(meta)`, `.getScopedStorage(key, defaultVal, wsId)`, `.setScopedStorage(key, value, wsId)`, `.removeScopedStorage(key, wsId)`, `.nativeShareFiles(files)`, `BucketAddress.fromFilepath(path, meta)`
* **`.getOfflineMode(extName)`**: Retrieves the declarative offline mode capability (`"full"`, `"read_only"`, `"none"`) for a targeted extension.
* **`.getMissingDependencies(extName)`**: Inspects whether the target extension has missing Python packages or system binaries.
* **`.installExtensionDependencies(extName, onInstalled)`**: Dispatches an in-app background job installing declared whitelisted packages and executing post-install commands.
* **`FsStore.getState().toggleBufferPreview(filepath, forcePreview)`**: Toggles live macro-expanded preview mode on the target buffer.
### 3.2 Client Network Gateway (ADR 0016)

Network synchronization must route through the client API abstraction to inherit multi-tenant isolation tokens natively. Raw `fetch()` is banned. All API methods enforce client-side extension enablement checks against `window.ACTIVE_EXTENSIONS` prior to network dispatch, returning a 403 Forbidden response if the target extension is disabled.
* `this.api.request(url, options, scopeId)` (also available on `window.inSetu.api` and `store.api`)
* `this.api.get(path, options)` (flat canonical `<module>/<endpoint>` route dispatch; `api.workspace` and `api.system` are permanently eradicated)
* `this.api.post(path, payload, options)`
* `this.api.delete(path, options)`
* `this.api.getJson(path, options)` / `postJson` / `deleteJson` (reject with `SutramApiError`, an `Error` carrying `.status` and `.body`)
* `this.api.fetchImmutableText(path, options)`
* `this.api.bindJobAction(endpoint, payloadGetter, options)` (centralized job-polling button action binder; `options` takes `onAccepted(data)`, called with the server's answer before any job is polled, beside `onProgress`, `onComplete`, and `onError`)
* `this.api.pollJob(jobId, { interval, onProgress, onComplete, onError })`
### 3.3 Brokered Lifecycle Managers
* `this.subscribe(store, selector, listener)`: Unified Zustand observer that cleanly unmounts itself on element disconnection to eliminate memory bleed.
* `this.bindStore(store, selector, options)`: Declarative store binding helper on `InSetuElement`. Configures selector-scoped store subscriptions with structural equality checking, custom `equalityFn` overrides, and declarative `autoFetch` callbacks (`autoFetch: () => ...` or `autoFetch: 'fetchData'`) executed automatically on mount and workspace swaps.
* `this.filterItems(items, options)`: Standardized two-tier list filtering utility on `InSetuElement`. Combines active pinned repository filtering (`pinnedRepos`, `repoField`) with fuzzy query matching across item titles, tags, and paths in a single pass.
* `this.registerInterval(callback, delayMs)`: Tracked scheduling mechanism dismantled automatically on component destruction.
* `this.registerGlobalListener(type, target, callback)`: Base-managed event routing wrapper preventing global namespace contamination.
* `this.onWorkspaceLoad(workspaceId)`: Class lifecycle hook invoked reactively when the active workspace context hot-swaps.
* `this.onForceRefresh()`: Class lifecycle hook invoked reactively when the active tab/sub-tab is re-selected or force-refreshed by the user.
* `this.onProjectionShown()` / `this.onProjectionHidden()`: sutram's visibility hooks (sutram ADR-0037), called by the shell when the surface comes on screen (a tab switch, a phone swipe into its column, a window opened) or leaves it; not on first mount, which `connectedCallback` covers, nor on a closed surface. A refresh here runs on every switch, so keep it cheap, silent and safe to repeat. The never-called `onViewActivated()` name is retired (`LEGACY_VIEW_ACTIVATED_BAN`).
* `buildUriFileTree(uris, rootScope)`: Hierarchical virtual file tree constructor. Operates natively on canonical URIs (`vfs://`, `ctx://`, `ws://`), preserving `node.canonicalUri` across directories and files.
* `<insetu-projection-window-controls>`: Reusable projection toolbar control rendering Pop Out and Dock In actions with automated pre-action save hooks.
* `<insetu-schema-repeater>`: Declarative repeater component for dynamic array-of-objects settings. Supports bounds checking (`min_items`, `max_items`), reordering (`chevron-up`, `chevron-down`), item deletion, custom item renders (`custom_render`), nested `record` field layouts, conditional sub-field evaluation (`show_if`), automatic unique slug derivation (`id_key`, `slug_source`), dynamic select option derivation (`options_from`), and composite `<sutram-target-binding>` controls with external option resolvers.

---

## 4. Declarative Layout & Action Registry

Extensions do not imperatively append themselves to the DOM. They expose a layout schema to `window.ExtensionRegistry`.

### 4.1 The Configuration Payload

```javascript
window.ExtensionRegistry.registerExtension('my_ext', {
    name: "My Extension",
    version: "2.0.0",
    offline_mode: "full", // Options: "full", "read_only", "none"
    // Optional canonical prompt URIs pinned under "Core prompts" in the Prompts Library
    corePrompts: ['ctx://prompts/.templates/my_ext/protocol.md'],
    // Optional named split-button variant sets (one level only; cannot nest inside another set/group)
    variantSets: [{
        id: 'send',
        label: 'Send',
        icon: 'send',
        intent: 'primary',
        group: 'share',
        surfaced: 1,
        order: 12,
        sections: ['Raw', 'Expanded'],
        families: { files: ['file', 'file:note'] },
        defaults: { files: ['file-copy', 'file-share', 'file-download'] }
    }],
    // Injects contextual and bulk buttons onto file/task cards and selection trays
    entityActions: [{
        targetEntity: 'file', // Target entity type or '*'
        targetEntities: ['file', 'folder'], // Optional multi-entity support
        id: 'my-action',
        bulkGroupKey: 'my-group', // Key to aggregate bulk actions across heterogenous items
        label: 'Action',
        bulkLabel: 'Bulk Action', // Optional label override in bulk selection mode
        successLabel: 'Done', // Optional button confirmation text shown for ~900ms after resolve
        set: 'send', // Optional variantSet id to join
        section: 'Raw', // Optional dropdown section heading inside a variantSet or overflow menu
        group: 'share', // Canonical action group ('file' | 'edit' | 'share' | 'vcs' | 'tools')
        surfaced: 1, // Lower rank surfaces first in fit-then-overflow rows; omit for overflow-only
        icon: 'zap',
        intent: 'primary', // success, danger, warning, neutral
        order: 50,
        vfsBound: false, // Auto-flushes dirty buffers before firing when true
        keepDrawerOpen: false, // Keeps narrow card drawer open after action resolves when true
        keepSelection: false, // Keeps SelectionStore intact when handing off to a dialog (dialog clears on commit)
        bulkable: true, // Enables action in multi-select tray
        bulkOnly: false, // Set true to hide from individual card action bars
        match: (data) => data.filepath?.endsWith('.md'),
        onClick: (data, e) => { ... },
        bulkAction: async (items, e) => { ... }, // Bulk handler receiving selected items
        emitEvent: (data) => ({ name: 'insetu:ext:action', detail: data })
    }],
    // Keyboard shortcut bindings
    shortcuts: [
        {
            context: 'global',
            key: 'ctrl+s',
            label: 'Save Active File',
            action: (e) => { ... }
        }
    ],
    // Mounts Lit components into the App Shell routing framework
    layoutSlots: [{
        slot: "slots:sub-navigation",
        targetParent: "edit",
        id: "my_tab",
        label: "My Feature",
        icon: "star",
        intent: "primary",
        order: 10,
        menuStores: ["App"], // Stores to observe for reactive menu item recalculation
        menuActions: (slotCfg) => [{ label: 'New Item', icon: 'plus', onClick: () => { /* ... */ } }],
        component: "insetu-ext-component" // Exclude 'component' if defining a parent container tab
    }],
    // Declarative custom file editor matchers (ADR 0041)
    customEditors: [{ id: 'my-editor', component: 'my-editor-projection', match: (filepath) => filepath.endsWith('.ext'), onOpen: (filepath) => { ... } }],
    // Extends workspace configuration cards with domain-specific controls
    repoConfigOptions: [{ id: 'my-repo-opt', order: 10, component: ({ repo, updateCallback }) => { ... } }],
    bucketConfigOptions: [{ id: 'my-bucket-opt', order: 10, component: ({ bucket, repoDir, updateCallback }) => { ... } }],
    // [DEPRECATED - ADR 0041] Legacy zone hooks (use customEditors, layoutSlots, or window.inSetu.events instead)
    uiHooks: {
        'zone:post-file-save': (filepath) => { /* Deprecated: Use window.inSetu.events */ },
        'zone:modal-ext-menu': (data) => { /* Deprecated: Use layoutSlots */ }
    }
});

```

### 4.2 The Unified Event Bus (ADR 0028)

Decoupled extensions must communicate horizontally using the fail-safe Event Bus.

* **Frontend**: `window.inSetu.events.emit(eventName, detailData)`
* **Backend**: `@hooks.on('event_name')` or `hooks.emit('event_name', **kwargs)`
