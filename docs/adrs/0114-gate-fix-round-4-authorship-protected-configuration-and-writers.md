# ADR 0114: Gate-Fix Round 4: Authorship, Protected Configuration, and Every Writer Declared

* **Status:** Accepted
* **Date:** 2026-12-22
* **Amends:** ADR 0113 (§4's unconfirmed landing gets its own status; §5's read-only rule lets a person's okay through);
  ADR 0112 (MCP lists and runs no routine)
* **Depends on:** akasa 0.16 (ADR 0021, protected volumes)

## Context

Round 4 closes the write gate's last open findings before the release train (the owner's scope, 12-22 04:42 ET): who
wrote a bridge block's content, a rule that covers every writer, MCP's routine tools, three bridge-cut finds, and the
leftovers of the last patch.

## Decision

1. **Authorship per block** (the authorship model, draft of 12-18). Every bridge transaction records its author
   (`person` for a person's call, `machine` otherwise, unless the caller names it) and every patch records `author`
   and `okayed`, on the telemetry and in each ledger chunk. Content a person wrote or saw is theirs; a candidate file a
   person picks counts as okayed (the owner's call 12-22). `okayed` follows the content's author: a block the machine
   healed is not okayed, even in a candidate the person picked.
2. **The healer's sandwich rule.** An AI heal is a match fix, and stays its content's author's, only when it is one
   exact block in the file the block named, with the replacement unchanged, the SEARCH's first and last lines kept, and
   the lines between them the same in number and at least 85% alike, the healer's own floor for a match (the owner's
   call 12-22, amending the dictated rule; `heal_keeps_sandwich`, `SANDWICH_MIN_SIMILARITY`). The likeness is the
   owner's fast design (`middle_likeness`): each middle line trimmed of whitespace at both ends, the characters alike
   from the front and from the back counted first as a floor, then only what's left between them scored, exactly when
   it is small and by identical lines when it is large. It only helps match a SEARCH block, so a few points either way
   don't matter; it stays fast on long blocks. Any other heal is the machine's: in a person's live call nothing is written, the call steps
   down to a dry run, whole, and the repaired blocks come back to the panel, where applying them is the person's okay.
   The call says so with its own status, `held_for_review` (with the reason, and the blocks under `held_for_review`),
   never `dry_run_evaluated`, which is a dry run the person asked for; when something else also stops the call, its
   message follows the hold's. Nothing retries it or starts an AI repair on it (the write rules model's step-down rule, the owner's call
   12-22). A machine's own call is judged by the machine's rules as before.
3. **Read-only stops machines, not the person.** A candidate a person picks in the session's read-only set goes ahead;
   its patch is flagged `read_only_okayed` and the answer says the file is read-only in the session.
4. **Protected configuration** (the owner's call 12-22 04:46 ET). `ctx://prompts` and `ctx://routines` are protected
   volumes (`INSETU_PROTECTED_VOLUMES`, akasa ADR 0021): a machine's or the upkeep's save or delete there waits for a
   person's confirmation, a move is refused, and a person's own writes are ordinary. The folders behind the two volumes
   are protected by folder too (akasa's `register_protected_folders`, insetu's `configuration_folders`): the user and
   module templates (`.templates/user`, `.templates/<module>`), the legacy prompt and routine folders in the control
   folder, each package module's own `prompts/` and `routines/` (whether or not they exist yet), and the workspace's
   own extensions folder whole: its code is loaded, and the loader reads any module's prompts and routines there (the
   owner's call 12-22: a machine's write anywhere under `.insetu/extensions/` waits for a person). So no other spelling
   of the same file reaches it. Every workspace's folders count for every write, so a machine in one
   workspace can't write another's prompts or routines by path. Deleting or moving a folder that holds one counts
   too, and is refused as a person's step. An
   agent's patch that also touches other files is still judged whole, so the whole batch waits. The control folder's
   exemption from the no-session rule no longer lets a machine write them directly. (The finding that a move into `ctx://prompts`
   committed was not a hole: that folder is the workspace's own prompt folder, not a read-only mount.)
5. **Every writer behind the gate or declared** (write rules §4). `DIRECT_WRITE_BAN` covers `open` for writing
   (and `open` with a mode the sweep can't read), `io.open`/`codecs.open`, `os.open` unless only for reading,
   `Path.open` for writing, archive and compressed files opened for writing (`tarfile`, `gzip`, `bz2`, `lzma`,
   and their file classes, `ZipFile`, unless into a buffer in memory), `io.FileIO`,
   `write_text`/`write_bytes`, the `os` writers (`remove`, `rename`, `replace`, `unlink`, `symlink`, `link`,
   `truncate`, ...), `shutil` copies, moves and deletes, `touch`/`symlink_to`/`hardlink_to`/`rename`, one-argument
   `replace`, `extractall`, `shutil.make_archive` and akasa's atomic writers, whatever they are imported as (not a
   writer reached through `getattr` or a variable, nor folders made or temp files placed), outside
   `DECLARED_DIRECT_WRITERS` (each entry says why; a stale entry is reported; `test_direct_write_rule.py`). Until P18's staging no machine starts a tree-changing subprocess: git's `resolve_state` is `risk="exec"`,
   and a hook starts only for a person's write (each topology event carries its writer's class; a sweep that also
   holds a machine's write runs only the repositories and buckets the person's own events touched).
6. **MCP runs no routine** (the owner's call 12-18): it lists none, and a call to one is an unknown tool. This also
   ends the read-only set MCP runs shared.
7. **One lock per session's lease decisions.** A turn's end decides that a set is its own and releases its lease as
   one step, and a turn's start, a resume, a session opened for writes (until it carries its lease) and a release all
   take the same reentrant lock, so a step that registers meanwhile can't land on the instance being released.
8. **Leftovers.** A transaction whose writes akasa didn't confirm in time has the status `not_confirmed` (the owner's
   call 12-22), and the agent's step reports it as such, never as a failed verification. Nothing retries it on its
   own: a routine stops on it as on a refusal (its loop and the rest of the loop's body, the steps after it, a parent routine whose sub-routine it
   was, and a resumed run, which never runs that step again), and the staged stack's Apply doesn't start an AI
   repair. A protected change that was
   never sent loses its "waits for your confirmation" flag. The panel shows a failed or unconfirmed transaction's
   message even when it has patches, and a transaction held for review. No whole-queue wait follows a map or a commit that already waited for its own
   writes (one that timed out failed person routes and, in the sync job, ran the live transaction again); the sync
   job's error path evaluates as a dry run, so it never writes, and reports `failed` (an error, not a step-down), saying the failed run may have written part of the patch.
9. **The fire drill's flag** (the owner's call 12-22). `.panic_lock` lives in the control folder and is a control store
   (`INSETU_CONTROL_STORE_NAMES`), so no machine can create it; `app.py` reads and writes it there, and the lifeboat's
   reboot clears it there. A flag in the workspace root is no longer read.

## Consequences

* Applying an AI repair that changed a block's edges or replacement takes one more press in a person's call.
* An agent's edit to a prompt, a routine or the workspace's extension code waits for the person, whatever the dial.
* A hook no longer runs after an agent's or routine's write.
