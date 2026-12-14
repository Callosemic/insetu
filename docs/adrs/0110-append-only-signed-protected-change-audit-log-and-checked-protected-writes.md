# ADR 0110: An Append-Only, Signed Protected-Change Audit Log, and Protected Writes Checked by Ticket

* **Status:** Accepted (2026-12-13)
* **Date:** 2026-12-13
* **Context:** issues #48 and #47 (Pre-existing issues), `docs/plans/2026-12-08-what-machines-may-do-deferred-abstractions.md` (Part 2), `docs/01_engineering_standards.md` §9.4
* **Related:** ADR 0101 (S8 confirmed protected changes), which this extends; akasa ADR 0018 (write tickets and write outcomes), the kernel side

## Context

1. The protected-change audit log (`protected_changes.jsonl`) was read and rewritten whole on every event, so one failed read emptied it (#48). It had no integrity check: a line could be edited, removed or cut off without trace.
2. A confirmed protected write, or an editor save of a recovery file, could be reported done before it reached the disk, and a write that failed looked the same as one that landed (#47).
3. akasa 0.15.0 gives every queued write a ticket and makes `save_json_config` raise when a write didn't land (ADR 0018), so insetu's callers have to decide what a failed write means.

## Decision

1. **The log only grows.** It moves to `insetu/core/protected_audit.py` (added to `PROTECTED_WRITE_HOMES`) and lives in `.insetu/audit/` as segments capped at 256 KiB (`AUDIT_SEGMENT_MAX_BYTES`). An event adds one line; a full segment is never written again; segments are kept forever. The old `protected_changes.jsonl` is never written again and is pinned by hash in line 1's `prev`.
2. **The log is signed.** Each line carries `seq`, `prev`, `prev_key_id`, `key_id` and an HMAC-SHA256 under the install key with its own purpose label (`attestations.install_mac`; lines, heads and approval seals never verify as one another). A sealed head names the last line; the log is born with a genesis head (`seq` 0) before line 1. The install key is created as insetu's own upkeep (origin `system`).
3. **Verification.** `verify_audit_log()` reports edited, relabelled, deleted, reordered, spliced and cut-off lines, unreadable segments and lines, and a head that doesn't match. A head whose update didn't land reads as behind, not tampering. It runs from `insetu audit verify` (exit 1 on a problem) and at boot as a background job, with its result in the boot state's `audit_log`; showing it is a notice in the system notices plan.
4. **Decisions taken during review (the user's calls, 2026-12-13).**
   * A log in which no line verifies under the current install key is a warning (`no_verified_lines`, exit 0), since a real key change looks the same until the next event.
   * A line written over a missing, corrupt or unknown-key head carries `head_replaced` in its signed body and is reported for good, so a cut with the head removed can't be laundered by the next event. Auditing carries on.
   * Findings that touch only lines or heads signed by an earlier install key go to audit log v2, not into this change.
5. **A failed read never costs the log.** An unreadable segment is left as it is and the log continues in the next one. A head that can't be reached, or an unlisted segment that can't be read, stops the write; the entry goes to the logger.
6. **Writes are checked by ticket.** Every audit write, and `_guarded_write()`'s protected write, passes its ticket to `sync_vfs_barrier(seqs=...)`. A protected write that didn't land returns 500 without paths, keeps the change pending and audits `write_failed`.
7. **`save_json_config` raising.** insetu's call sites let it raise, except the four migration writes (the legacy boot migration's config tidy and watermark, the config-load hook's settings and port moves), which log, report through `hooks.emit_system_error` (no payload) and carry on.
8. **Splits, not raised ceilings.** The protected-change routes and the boot job move to `insetu/core/system/protected_routes.py`, the config-load hook to `insetu/core/system/config_cascade.py`; `reset_kernel_state` runs core modules' own resets through `register_state_reset`.

## Consequences

* An edit, cut, splice or relabelling of the log is reported, at boot and from the CLI, and a failed read can no longer shorten it.
* A confirmed protected write is on disk before it is reported done, or it is reported failed and stays pending.
* insetu requires `akasa>=0.15.0,<0.16`.
* **Known limits** (module docstring and standards): a rollback of both log and head to an earlier copy; heads and lines under an earlier install key, whose MACs can't be checked once the key is replaced; every segment deleted along with the head; and anyone who can read the install key. Audit log v2 (a hash chain, Ed25519 signatures and a keyring of retired public keys, with a central key registry in akasa) is the planned answer, in one design session after A2.8.
* **A workaround to remove.** akasa's read returns None both for a file it couldn't open and for bytes it couldn't decode, so `protected_audit._unreachable` reads the head's bytes directly. Remove it when akasa reports read outcomes (deferred-abstractions plan, Part 2, read side).
