# ADR 0113: The Bridge's Stages, akasa Identities, and the One Batch Door

* **Status:** Accepted
* **Date:** 2026-12-19
* **Amends:** ADR 0112 (its session write gate now runs on akasa identities in the write-rules order; its exact bridge URIs are enforced at one edge and by identity); ADR 0103 (a path in a batch no longer follows an earlier move: §2)
* **Extends:** ADR 0110, ADR 0111
* **Depends on:** akasa 0.16 (file identity, `execute_vfs_batch`, the write authorizer called with identities)

## Context

`process_sync_transaction` was 1,186 lines inside a 1,586-line `bridge_vfs.py`: eleven jobs nested two loops deep,
with closures inside the loops. It answered "which file is this?" six ways (`from_external_input` at seven sites, the
working tree's move pointers, string checks on unresolved paths, the block resolver chain, directives resolving their
own ends, and an active-files filter comparing spellings). Directive ends never reached the resolver chain, so a MOVE
or RELOCATE to a repository that isn't mounted was accepted (#154). Checks were interleaved with applying, per block,
and the commit buffered writes into the caller's VFS transaction after the ledger was already recorded, so a write
akasa refused left a ledger entry behind and a protected file's answer was read as `buffered`. The session rule
compared unfolded paths, exempted a whole write when one path was protected, and exempted any folder named like the
control folder.

## Decision

### 1. Five stages over one transaction object
`bridge_vfs.process_sync_transaction` runs parse -> resolve -> check -> apply -> commit over a `BridgeTransaction`
(`bridge_transaction.py`: the request read once, blocks and groups, identities, per-file timelines, results, and two
facts about the batch: its `surface` and its `author`; the authorship rules are not applied yet). Modules:
`bridge_parse` (the edge), `bridge_resolve`, `bridge_check`, `bridge_apply` (with `bridge_directives`,
`bridge_syntax`, `bridge_cache`), `bridge_commit`. Each is under 800 lines; `bridge_vfs.py` is 88 and off the size
ratchet. The stages are surface-neutral: nothing assumes the bridge's HTTP request.

### 2. One resolve stage on akasa identities
Every path a batch touches, FILE headers and every directive end, is resolved once to akasa's `file_identity`; the
working tree is keyed by identity URIs. A path with no identity is refused, never skipped (#154 closed at its root).
The active-files filter, the banned-target check and the pinned-repository check compare identities. The eight block
resolvers are module-level functions in one ordered list (`BLOCK_RESOLVERS`).

What is written is meant (the owner's ruling, Decisions 2026-12-19; amends ADR 0103's transitive move pointers and
the #15 behaviour): no FILE header, directive source or RELOCATE FROM follows a move earlier in the batch, and a
destination is taken as written (a name moved away can be reused). A path names the file at that path now. When it
isn't found and an earlier move in the batch took its file away, the moved path is offered for approval
(`moved_path`), with the chain of moves walked and named: a person rewrites the path in place ("Use This File"
rewrites the directive's own source line as the parser reads it, FROM or FILE, or a RENAME's SCOPE, else the block's
header); a moved path is never a recorded choice (a `selected_uri` naming it is ignored and the offer stands); an agent
resends the block naming it; a RENAME scoped to a moved-away file's old name and a JSON_PATCH under a moved-away header get it
too. Every such failure in the batch is listed at once. The offer walks the batch's moves in order (`tx.tree.moves`)
and names the moved file only while it is still that file at every name on the way and at the end: not deleted, the
name refilled, nor written over whole by a new-file block or another file moved onto it. At the start this means a
name that held two files in the batch (its own, then another) gets no offer, while one only the batch's own move ever
filled does. A header whose path exists (a moved-away name reused) but whose SEARCH
fails there gets the same offer, guarded: the SEARCH matches exactly once at the moved path (not already applied
there), and the batch moved a file away from the header's path; with deep search on, the same guard applies before deep
search runs. Its message says the name holds another file. A failed block is rebased only on its own file's disk text,
never on that of a file moved away from the name, deleted and refilled, or overwritten by a move onto it (the tier-2
cache keys on that too). A RENAME's scope covers the files as they are now in the batch: the listed files on disk, and a listed file a move
brought into the scope. The redirects stay the record commit compiles moves from; nothing resolves through them.
An identity outside every named repository (the workspace root's own volume) is refused like one outside every
volume. Every resolved identity (FILE headers, every directive end, confirmed candidates, RENAME's scope and files)
passes the same banned-target and pinned-repository check, in the resolve stage.

### 3. The edge (amends ADR 0112 §3)
External input becomes a canonical URI only in `bridge_parse` (with the parser). A header or directive end not
written as its canonical URI is flagged, never fixed silently: a header waits for a person with the canonical URI as
the suggestion (`inexact_uri`); a directive end or a scheme-less RENAME SCOPE is refused with it. The tier-1 cache key
carries how the header was spelled, so a warm cache never skips this rule.

### 4. Check and commit through akasa's one door
The working tree compiles to plain operations (save, delete, move, a save with `delete_source`; ARCHIVE is a move) and
goes to akasa as one batch (`execute_vfs_batch`): the door checks it whole and refuses it whole, so a refused batch
writes nothing and records nothing. Past the door, akasa's commit worker writes the batch operation by operation and
stops at a failure (what already ran stays written): true all-or-nothing at commit (staging) is an akasa earmark, not
this ADR. The bridge therefore waits for the batch's write tickets and records in the ledger only the files that
landed; a batch that didn't land whole is reported failed, never committed. Protected changes are handed to the
protected-change handler only once every plain write has landed, and their answers are read before the ledger is
recorded. A refusal of that second call (a session's set changed between the two) can't undo the plain writes: they
are recorded (new files' COMMENTs still reach the Cartographer), and each patch with a file that didn't land is
reported failed, naming the refusal; a patch whose files all landed, or that changed none, stays resolved. When akasa
doesn't confirm the plain writes in time (the owner's call 12-21), the outcome is unknown: they may have landed or may
still land. The batch is reported not confirmed: the transaction's status is `not_confirmed` (ADR 0114; `failed` until then), and its message
never says the writes failed. Nothing goes in the ledger (Undo won't cover it), no protected change is sent, and each patch with a file among them stays resolved, flagged `not_confirmed`.
A way to settle that outcome (akasa withdrawing a batch that hasn't started and announcing each ticket's outcome; ledger
rows written as pending first) is later work. An authority refusal during the stages is a refusal, not a system fault. A pinned RENAME over several
repositories renames in the pinned ones and reports, as a warning, the files in the rest that it would have changed
(`skipped_unpinned`, by the rename's own test; a control-plane or credential file, or a link to one, is never read for it). Deleting a
workspace waits (as long as the bridge waits) for its folder's delete to land before the index drops it; a worker's
failure keeps it listed, and a delete still running when the wait ends says so (504): a later delete, finding the
folder gone, drops it.

### 5. The session rule on identities, in the write-rules order (amends ADR 0112 §1)
ADR 0112's gate compared physical paths as strings, let one protected path exempt a whole write, and exempted any path
under a folder with the control folder's name, before looking at read-only. Now:
`session_writes` runs inside akasa's write gate on identities: a person is never refused; a path with no identity is
refused; read-only (by identity, both ways, nothing exempt, upkeep included); protected paths left to the handler one
by one; then the no-session rule, with only the real control folders exempt.

### 5a. Held upkeep is stale, not lost
Cartography that is upkeep runs as 'system' whoever triggered it (a person's claim or a step's own verify stays
theirs). The host's upkeep ('system') respects every read-only set a session holds, whoever triggered it and with or without a
session of its own (a machine is held by its own session's set). When such a hold refuses an upkeep write, the session
rule raises `UpkeepHeld`; the writer (the Cartographer's index) records the file as stale, rebuild pending
(`upkeep_stale`: a small list in the control folder, keyed by identity URI, written through the VFS), shows it
(`cartographer.markers` `pending_rebuild`, `is_stale`) and never reports the run complete. An entry is cleared only by
the run whose rebuild of that file landed (a partial run leaves the others stale). An upkeep write whose landing akasa
couldn't confirm in time is recorded stale the same way. A session's set is held under the session's lease (akasa's,
ADR 0020; the write-rules model §3): only activity renews it, work the turn started holds it, and it lapses after the
idle timeout. Due rebuilds run when a turn ends and on the upkeep backgrounder's pass (about every minute, which also
finds ended leases), never on a step's registration. An entry whose file no longer resolves is dropped and reported.

### 6. The rest of akasa 0.16's adoption
The lazy mount hook mounts only the volume a lookup missed. The workspace delete names its folder by its real path
(#157). `InSetuContext.resolve_path` follows akasa's rule: a canonical URI, or with `real_path=True` a real absolute
path; nothing guessed (the `is_absolute_artifact` flag is gone).

## Consequences

* Each rule has one owner: identity is akasa's; the edge is `bridge_parse`; the write rules' order is the door's, with
  the session rule inside it.
* Both caches stay, with counters (`bridge_cache_stats`); whether tier 2 earns its keep is a roadmap checkpoint.
* Tests that ran transactions for repositories no volume held now mount them: such a path is refused.
* Not in this change: the authorship rules, agent chat's staged state, the transaction-private overlay, akasa as a
  process, converting the `from_external_input` sites outside the bridge, #158.
