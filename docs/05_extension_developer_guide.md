# 05: inSetu Extension Developer Guide (The "Pit of Success")

**Identity**: The Architect.
**Mission**: To define the required pathways for building inSetu extensions. By utilizing the SDK, the easiest way to write an extension is mathematically the safest, most compliant way.

---

## 1. The SDK Philosophy (ADR 0017)
Extensions must never manually wire multi-tenant boundaries, write raw SQLite creation loops, or orchestrate manual DOM teardowns. The core Micro-Kernel provides an SDK that encapsulates these responsibilities. If you find yourself importing raw `os`, `sqlite3`, or `zustand/vanilla`, you are violating the architecture.
## 2. Backend: The `InSetuExtension` Contract
All backend extensions must be instantiated using the `InSetuExtension` wrapper, not raw Flask Blueprints.

### Workspace Extensions (`.insetu/extensions/`)
Bundled extensions live in the package (`insetu/extensions/`). Extensions you build yourself live outside it, in `.insetu/extensions/<name>/` under the workspace root, so they survive a `pip install --upgrade` and never touch the installed package. Each one is a folder holding `engine_<name>.py` (with `__depends__ = [...]` and a `<name>_bp = InSetuExtension(...)`), and optionally `ext_<name>.js` and other assets.

The folder's address is `ctx://extensions`, always there and the same in every workspace. You write a file through the Yomama bridge with its full address (`<<<<<<< FILE: ctx://extensions/<name>/engine_<name>.py`), or with any editor on your disk; a link to the address opens the file in insetu's editor (the Files screen doesn't list the folder). An agent's, a routine's or an MCP client's write there waits for a person's confirmation, like prompts and routines (the owner's calls 12-22 and 12-27). insetu only **runs** an extension whose exact files a person approved (S8):

1. At boot, insetu fingerprints every file in each folder (SHA-256 of each file, `__pycache__` and `.pyc` skipped). An extension loads only if its fingerprint matches the approval recorded in the attestation store (`.insetu/attestations.json`), and the bytes that were fingerprinted are the bytes that run.
2. A new or edited extension stays off. The banner shows it as waiting; **Review Files** lists what was added, changed or removed since the last approval, and **Approve & Restart** records the approval and restarts. If the files changed after you reviewed them, the approval is refused and you review again. Once running, it appears in Settings as `<Title> (workspace)` and is enabled per workspace like a bundled extension.
3. The browser code of a running extension is served only while its files still match what was loaded. Edit any file and it stops being served until you approve the new version and restart.
4. A folder with a symbolic link, over 20 MB, without `engine_<name>.py`, or named like a bundled extension or core module is never loaded.

Approving and revoking (`system/extensions/workspace/approve`, `.../revoke`) are human-only: hidden from MCP and banned in routines. An approved extension runs with insetu's full rights, so approve only code you have read. The pre-import AST check (no direct `akasa` imports, no raw `open()` or `urlopen()`) catches common SDK mistakes early; it is not a security boundary. The same goes for the thread check, which reads every `.py` file of the extension (but not its top-level `tests/` folder, a `vendor/` folder or a file over 256 KB) and refuses to load an extension that starts a raw `threading.Thread` or `threading.Timer`: use `start_thread` or `start_timer` from the SDK, or, for a loop that serves many callers, `target=contextvars.Context().run`.

### The Declarative Schema
Do not hook into `system_boot` to execute `CREATE TABLE`. Pass a `schema` dictionary to the constructor. The OS will automatically handle schema migrations via diffing on boot.

```python
from insetu.core.sdk import InSetuExtension

MY_SCHEMA = {
"my_table": {
"id": "TEXT PRIMARY KEY",
"name": "TEXT NOT NULL"
}
}
MY_SETTINGS = [
{
"id": "api_key",
"label": "API Key",
"type": "password",
"scope": "workspace", # Options: "workspace", "daemon", "repo"
"secure": True,
"default": "",
"description": "Global API key for this extension."
}
]
my_ext_bp = InSetuExtension(
'my_ext',
**name**,
title="My Custom Extension",
description="Provides streamlined custom feature capabilities to the workspace context.",
schema=MY_SCHEMA,
settings_schema=MY_SETTINGS,
external_dependencies=["beautifulsoup4"], # Optional: Whitelisted PyPI packages
external_binaries=["git", "pandoc"],      # Optional: Host CLI binary requirements
)

```
### The Extension Context (`ctx`)
Routes must be declared relative to the extension root (e.g., `@bp.route('list')`). The SDK automatically resolves this to `/api/<workspace_id>/ext_name/list`. 

Handlers must accept the `ctx` object. This object enforces spatial physics and prevents cross-tenant contamination:
* **`ctx.db`**: Returns an SQLite connection already keyed to the active workspace.
* **`ctx.paths`**: Returns the active tenant's directory resolution maps.
* **`ctx.settings`**: Returns a dictionary of the extension's runtime configuration, natively bound to either global switchboard settings or tenant configurations.
* **`ctx.vfs.save()`**: Routes all file writes through the atomic background commit queue.
* **`ctx.vfs.read(filepath)`**: Reads files safely. Automatically unwraps `vfs://` (physical) and `ctx://` (artifact) URI schemes to support cross-domain fetching.
* **`ctx.resolve_path(filepath)`**: Resolves a canonical URI (`vfs://`, `ctx://`, `ws://`) to its physical path; a bare or relative path resolves to `None` (nothing is guessed).
```python
@my_ext_bp.route('save', methods=['POST'], docstring="[sync] Saves structured record data.")
def save_data(ctx):
    """Saves structured record data."""
    data = ctx.payload
    # Write to the DB safely
    ctx.db.execute("INSERT INTO my_table (id, name) VALUES (?, ?)", (data['id'], data['name']))
    ctx.db.commit()
    return {"status": "success"}

```

### 2.4 Asynchronous Background Workers (@worker)

Extensions executing long-running asynchronous background operations (e.g., polling, web scraping, tree sweeping) must declare them via the blueprint-level `@worker` decorator rather than raw standalone functions or unmanaged threads.

Progress must be reported explicitly through the `ctx.jobs.update_progress()` interface; using Python generator `yield` statements for progress reporting is strictly banned.

```python
@my_ext_bp.worker("sync_task")
def background_sync(ctx, force_all: bool = False):
    ctx.jobs.update_progress("Initializing remote synchronization loop...")
    # Execute off-thread operations safely using context boundaries
    return {"status": "completed", "message": "Synchronization complete."}

```

When scheduling background tasks in the worker ledger, use the explicit function matching your lifecycle intent:
* **Recurring Metronome Tasks**: Use `submit_job(job_id, ext_name, callback_name, interval_ms, ...)` where `interval_ms > 0`.
* **One-Shot Delayed Tasks**: Use `submit_one_shot_job(job_id, ext_name, callback_name, delay_ms, ...)` for tasks that execute once after `delay_ms` elapses and self-destruct from the ledger upon completion.

### 2.5 Step Chaining & Pipelines
If an operation requires multiple distinct background phases (or relies on other extensions), do not force a single worker to manage the entire lifecycle synchronously. Instead, use the native Kernel `_chain` payload to queue a sequence of steps. The Kernel automatically forks the next step in the chain as an independent task once the current one succeeds.

```python
@my_ext_bp.route('start_pipeline', methods=['POST'])
def start_pipeline(ctx):
    # Pass a _chain dict when submitting the job
    ctx.jobs.submit(
        "stage_one_task",
        target_data="...",
        _chain={
            "steps": [
                {"ext_name": "my_ext", "worker_name": "stage_two_task"},
                {"ext_name": "gather", "worker_name": "compile_contexts"}
            ],
            "on_complete_hook": "my_pipeline_finished" # Fires on the Event Bus at the very end
        }
    )
    return {"status": "accepted"}

```

### 2.6 Multi-Track Event Parity

When building performance-optimized extensions that cache filesystem metadata into an SQLite layer (CQRS), do not assume all workspace updates arrive in batch arrays. 
Cache-rebuilding functions must listen to the unified VFS lifecycle hook:
1. `vfs_mutated` (Receives an array of mutation objects covering saves, deletes, moves, and multi-file transactions).
### The Typed Event Bus (Hook Signatures)
When subscribing to OS lifecycle events via `@hooks.on()`, always cross-reference the `TypedDict` definitions at the top of `insetu/hooks.py`. These structural contracts (e.g., `HookPayload_FileMutation`) guarantee the exact `kwargs` available, eliminating payload hallucination.

## 3. Frontend: The `InSetuElement` Contract
All UI components must extend the `InSetuElement` Lit wrapper. 
### Unidirectional Data Flow (UDF) & State
Never import `createStore` from `zustand` directly. Use `createExtensionStore`, which automatically scopes `localStorage` keys by `workspace_id` to prevent cross-tenant bleeding. To create scoped, reactive boundaries for individual store keys without binding entire data structures, utilize the `createIsolatedSlice(store, sliceKey)` utility.
```javascript
import { createExtensionStore, createIsolatedSlice, InSetuElement } from '/static/extensions/system/insetu_sdk.js';

export const MyStore = createExtensionStore('MyExt', {
    items: [],
    loading: false
});
```

### Memory Hygiene & Subscriptions
Never manually assign and tear down store subscriptions inside `disconnectedCallback`. Use `this.subscribe()`.

```javascript
export class MyComponent extends InSetuElement {
    connectedCallback() {
        super.connectedCallback();
        // The SDK automatically destroys this listener on unmount
        this.subscribe(MyStore, state => {
            this.items = state.items;
        });
    }
    // Natively reacts to the user hot-swapping workspaces
    onWorkspaceLoad(newWorkspaceId) {
        // Fetch new data for the new tenant
    }
}
```
### Event Bus PubSub & Brokered Resources

Directly assigning `window.addEventListener` inside extensions is highly dangerous as it causes persistent memory leaks across multi-tenant workspace swaps if not manually cleared. The SDK provides an automated lifecycle broker.
*   **`this.registerGlobalListener(eventType, targetNode, callback, options)`**: Securely binds a listener (e.g., to `window` or `document`) that automatically unmounts when the component is destroyed.
*   **`this.registerInterval(callback, delayMs)`**: Securely spins up a polling loop that is automatically cleared on unmount.
*   **`this.dispatch(eventName, detailData)`**: A clean helper to broadcast CustomEvents to the `window` to communicate with other disconnected components natively.
*   **`window.inSetu.events.emit(eventName, detailData)` / `emitHook(zone, payload)`**: Centralized SDK event and hook dispatchers providing safe, fail-safe broadcasts across extension and core boundaries.

### Network Requests & Domain Accessors

Raw `fetch()` calls and manual URL strings are strictly banned. Use the native `this.api` wrapper. Furthermore, extensions are strictly banned from importing directly from core chassis files (`../app.js`, `../fs.js`, `../store.js`). Use native SDK getters instead (ADR 0024):
* **`this.ecosystem`**: Auto-hydrated workspace topology (`this.ecosystem.allRepos`, `this.ecosystem.pinnedRepos`, `this.ecosystem.targetConfigs`).
* **`this.vfs`**: Virtual File System methods (`this.vfs.viewSourceFile()`, `this.vfs.fetchAndCopy()`, `this.vfs.downloadFile()`).
* **`this.ui`**: UI/Modal orchestrations (`this.ui.openFolderBrowser()`, `this.ui.setGlobalStatus()`, `this.ui.viewTextBlob()`).
* **`this.sys`**: System/Workspace commands (`this.sys.executeWorkspaceMutation()`, `this.sys.switchTab()`).
* **`this.editor`**: Text editor integration (`this.editor.insertTextAtCursor()`, `this.editor.getEditorContent()`).
* **`this.utils`**: General utilities (`this.utils.slugify()`, `this.utils.copyRawText()`, `this.utils.normalizeEntityData(data)`).

### EntityData Standardization Mandate
When writing `entityActions` matchers, callbacks, or CustomEvent details, always treat `data.filepath` as the absolute Single Source of Truth:

```javascript
entityActions: [{
    targetEntity: 'file',
    id: 'my-action',
    label: 'Process',
    match: (data) => data.filepath && data.filepath.endsWith('.py'),
    onClick: (data) => {
        const norm = window.inSetu.utils.normalizeEntityData(data);
        console.log("Operating on SSOT path:", norm.filepath);
    }
}]

```


```javascript
async fetchData() {
    const res = await this.api.get('list');
    const data = await res.json();
    this.ui.setGlobalStatus("Data Loaded", 2000);
}

```

## 4. Declarative Layout Registration
Extensions do not imperatively append themselves to the DOM. They expose a layout schema to `window.ExtensionRegistry`, mapping their Web Components to OS slots.

```javascript
window.ExtensionRegistry.registerExtension('my_ext', {
    name: "My Extension",
    version: "1.0.0",
    shortcuts: [
        {
            context: 'global',
            key: 'ctrl+s',
            label: 'Save Active File',
            action: (e) => { ... }
        }
    ],
    layoutSlots: [
        {
            slot: "slots:sub-navigation",
            targetParent: "edit",
            id: "my_tab",
            label: "My Feature",
            component: "insetu-ext-myfeature"
        }
    ]
});
```

*(Note: For the definitive audit and graduation requirements, refer strictly to `06_extension_compliance_checklist.md`)*