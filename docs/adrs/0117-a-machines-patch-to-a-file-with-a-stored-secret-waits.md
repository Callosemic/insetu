# ADR 0117: A Machine's Patch to a File That Holds a Stored Secret Waits, Untried

* **Status:** Accepted
* **Date:** 2026-12-27
* **Extends:** ADR 0101, ADR 0113, ADR 0114 and ADR 0116

## Context

insetu scrubs its stored secrets out of what a model sees. A patch works on the file's real text, though: whether its
SEARCH fits, whether the result parses, and what a repair finds are all answers about that text. A machine that sends a
patch to a file with a secret in it could learn from those answers what the scrub had taken out.

## Decision

1. **The patch waits, untried.** Before anything is applied, the bridge takes a machine's blocks for a file that holds a
   stored secret out of the batch (`bridge_held.hold`). The machine is told the same whatever they say. Only what shows
   in the patch itself is refused at once: a malformed block, a redaction marker, a delete followed by a new file, or a
   scratch test run.
2. **A person's review applies it.** Once the rest of the batch is written, the patch's own text goes to the pending
   changes. It is applied to the file as it is when a person lists the changes, and again when they confirm. They see the
   new text, or why the patch doesn't fit, and whether it changes the secret. That run leaves nothing in the bridge's
   caches or the error log.
3. **Directives.** A DELETE_FILE waits, as a protected file's does. A MOVE_FILE, ARCHIVE_FILE or RELOCATE is refused, a
   RELOCATE before its symbol is looked up. A RENAME leaves such a file out and names it, whether or not the name is in it.
4. **Searches and repairs pass these files over.** The search for a file that fits a patch ignores them, and no AI repair
   is started for them.
5. **A machine's list of pending changes** gives the patch it sent, but nothing of the file: not its
   text, its hash or whether the patch fits. The same goes for a waiting delete.

A person's own patch to such a file is applied at once, as before.

## Consequences

* The other files of a batch are written while this one waits, as with protected files (ADR 0116).
* An agent doesn't hear whether its patch fitted. The person sees that and can discard it.
* A confirmed change has no ledger row, like every protected change, so Undo doesn't cover it.
