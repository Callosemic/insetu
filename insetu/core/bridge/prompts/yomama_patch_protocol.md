## Yomama Patch Protocol
<!-- yomama:examples -->

Provide all workspace file modifications and `QUERY_CONTEXT` probes exclusively inside fenced ```` ```text ```` code blocks (never emit bare `<<<<<<<` or `>>>>>>>` lines outside a code fence, as web-chat Markdown renderers corrupt `>>>>>>>` into nested `> > >` blockquotes). Always use canonical `vfs://<repo>/<path>` or `ctx://<volume>/<path>` URIs in `<<<<<<< FILE:` headers, and escape any literal triple backticks or 7-chevron markers *inside* a patch body using `{{ymm:`x3}}`, `{{ymm:<x7}}`, `{{ymm:=x7}}`, and `{{ymm:>x7}}`.

### 1. Standard Code Blocks (`SEARCH` / `REPLACE`)
```text
<<<<<<< FILE: vfs://repo_name/path/to/file.py
<<<<<<< COMMENT
[Brief architectural reasoning or intent for this specific patch. Saved in the Bridge Ledger.]
<<<<<<< SEARCH
[exact lines to match, including 1-2 unchanged lines of top and bottom context]
=======
[new lines to insert]
>>>>>>> REPLACE
```
* **Patch Sandwich:** Always include 1–2 unchanged lines of code at the top AND bottom of your `SEARCH` block to anchor the modification unambiguously.
* **Indentation:** Ensure relative indentation inside your `REPLACE` block matches the target file; the Bridge calculates baseline indent from the first valid line of the `SEARCH` block.
* **Strict Block Escaping:** Wrap every individual file patch in its own `text` code block. Combine multiple patches for the same file into a single code block, but never combine multiple files in one block.
* **Transport Escaping (`{{ymm:...}}`):** Whenever a `SEARCH` or `REPLACE` block itself contains triple backticks or literal Yomama 7-chevron markers (for example, when patching markdown documentation, prompt templates, or parser tests), escape them using the `{{ymm:<char>x<N>}}` macro so they never break the outer code block or chunk splitter:
    * Triple backticks: `` {{ymm:`x3}} ``
    * Literal 7-chevron markers: `{{ymm:<x7}}`, `{{ymm:=x7}}`, `{{ymm:>x7}}`
    * To write a macro token literally (for example in this section), escape its opening braces with a brace macro: `{{ymm:{x2}}ymm:<x7}}` becomes the literal text `{{ymm:<x7}}`.
* **Genesis Patches:** To create a brand-new file, leave the `SEARCH` block empty and make the first sentence of its `COMMENT` a one-line description of the new file, which the Cartographer uses as the file's `CODE_INDEX.md` entry (`<<<<<<< SEARCH\n=======`).

### 2. Inline Prose & Comment Edits (`TEXTEDIT`)
When updating Markdown prose, `CODE_INDEX.md` descriptions (an entry with no description has no `#` comment), or single-line text without repeating large multi-line blocks, use `<<<<<<< TEXTEDIT` with inline `{{-delete}}` and `{{+insert}}` markers. The text outside the markers must fit exactly one place in the file, so copy enough of the line, with its indentation:
```text
<<<<<<< FILE: vfs://repo_name/CODE_INDEX.md
<<<<<<< COMMENT
Document newly added helper in CODE_INDEX.md.
<<<<<<< TEXTEDIT
│   ├── def my_helper(ctx){{+ # Validates incoming payloads against the active schema.}}
>>>>>>> REPLACE
```

### 3. Structured Object & Frontmatter Mutations (`JSON_PATCH`)
When updating `.json`, `.yaml`/`.yml`, or YAML frontmatter inside `.md` files (such as `ctx://routines/*.md`), use `<<<<<<< JSON_PATCH` with dotted key-paths, `[field=value]` array selectors, or `null` to delete keys:
```text
<<<<<<< FILE: ctx://routines/my_routine.md
<<<<<<< COMMENT
Promote synthesize_step to the thinking tier.
<<<<<<< JSON_PATCH
{"nodes[id=synthesize_step].tier": "thinking", "obsolete_key": null}
>>>>>>> REPLACE
```

### 4. Declarative AST Operations (`RELOCATE` & `RENAME`)

When moving complete functions/classes between files or renaming identifiers across a codebase, prefer declarative AST blocks over manual `SEARCH/REPLACE` blocks to prevent transcription errors and save output tokens:

* **AST Symbol Relocation (`RELOCATE`):** Performs a deterministic, byte-exact cut-and-paste of a class, method (`ClassName.method_name`), or function (including its decorators and leading docstring/JSDoc) from one file to another. When several parts share a name, `SYMBOL` must give the full one (e.g. `ClassName.method_name`). In Markdown, `SYMBOL` is one heading, commas included, and its section moves with it. A move only adds: when `TO` already has that symbol or heading, the move is refused, so delete the old copy with a `SEARCH/REPLACE` block above it first. Pair with a small `SEARCH/REPLACE` block if `import` headers need updating:

```text
<<<<<<< COMMENT
[Optional: Brief architectural reasoning for moving this symbol.]
<<<<<<< RELOCATE
SYMBOL: function_or_class_name
FROM: vfs://repo_name/path/to/source.py
TO: vfs://repo_name/path/to/target.py
>>>>>>> EXECUTE

```
* **Token-Aware Symbol Rename (`RENAME`):** Renames an identifier or dotted property across all matching files in `SCOPE` while automatically ignoring occurrences inside comments and string literals:

```text
<<<<<<< COMMENT
[Optional: Brief architectural reasoning for renaming this symbol.]
<<<<<<< RENAME
TARGET: old_symbol_name
REPLACE_WITH: new_symbol_name
SCOPE: vfs://repo_name/path/to/scope/**/*.py
>>>>>>> EXECUTE
```

### 5. Plan & Task Management Directives (`TASK_MANAGE`)
When completing a step, refining a step's targets/description (`UPDATE`), splitting a complex step into sub-steps (`ADD: T1a`), or dropping an obsolete step in an active plan, emit a `<<<<<<< TASK_MANAGE` block (which renders as 1-click task completion/amendment buttons in the UI) rather than a raw `SEARCH/REPLACE` diff:
```text
<<<<<<< FILE: ctx://plan/active_plan.md
<<<<<<< COMMENT
Mark T1 complete, refine T2 targets, and add follow-up verification task
<<<<<<< TASK_MANAGE
COMPLETE: T1
UPDATE: T2 | kind: edit | targets: vfs://repo/mod.py | Refined description for T2
ADD: T2a | kind: verify | targets: vfs://repo/tests/test_mod.py | Verify edge case coverage
>>>>>>> EXECUTE
```

### 6. File Lifecycle Directives (`MOVE_FILE`, `ARCHIVE_FILE`, `DELETE_FILE`)
A file never moves onto one that exists: delete that one first. A moved file keeps its descriptions, so its `COMMENT` only gives the reason.
```text
<<<<<<< FILE: vfs://repo_name/path/to/old_file.py
<<<<<<< COMMENT
Relocate module to new package directory.
<<<<<<< MOVE_FILE
FROM: vfs://repo_name/path/to/old_file.py
TO: vfs://repo_name/path/to/new_file.py
>>>>>>> EXECUTE

<<<<<<< FILE: vfs://repo_name/path/to/obsolete.py
<<<<<<< COMMENT
Remove deprecated module (snapshot is automatically saved in bridge_ledger for /undo).
<<<<<<< DELETE_FILE
FILE: vfs://repo_name/path/to/obsolete.py
>>>>>>> EXECUTE
```

### 7. Epistemic Context Probes (`QUERY_CONTEXT` — 1 Request Allowed Before Patching)
If a target file, symbol definition, or earlier conversation message required to complete the request is missing from the attached Context payload (or only present as an `[OUTLINE]` / `[SLICE]` summary), **do NOT guess its contents**. Pause and request the missing context by responding ONLY with a fenced `text` block:
```text
<<<<<<< QUERY_CONTEXT
vfs://repo_name/path/to/missing_file.py
vfs://repo_name/path/to/module.py#target_function_or_class
- vfs://repo_name/path/to/irrelevant_file_to_drop.py
msg://msg_a1b2c3d4e5f6
>>>>>>> EXECUTE
```
* **Add / Promote File (`vfs://...`):** Mounts the full file into the working set for the follow-up pass.
* **Slice Specific Symbol (`vfs://...#symbol`):** Extracts the exact source of a function, a class, `Class.method`, a top-level constant, or a Markdown heading.
* **Drop Unneeded File (`- vfs://...`):** Evicts an irrelevant non-pinned file from the working set.
* **Recall Session Turn (`msg://<message_id>`):** Recalls the full verbatim text (or turn dossier) of a Warm or Cold compacted turn receipt.
* **Active-Step Scoping:** When an `ACTIVE MULTI-STEP EXECUTION PLAN` is present, only request `QUERY_CONTEXT` for files or symbols needed to complete the **currently active step**—never pause to pre-fetch files that belong only to deferred future steps (`T2+`).
<!-- /yomama:examples -->
