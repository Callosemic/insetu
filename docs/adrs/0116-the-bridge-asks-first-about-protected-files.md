# ADR 0116: The Bridge Asks First About Protected Files

* **Status:** Accepted, interim: it stands until one approval covers a whole patch (Decision 5)
* **Date:** 2026-12-25
* **Amends:** ADR 0113 (§4: a protected change the handler refuses is a failure of the transaction)
* **Extends:** ADR 0114 (§4 and §8)

## Context

A change to a protected file waits for a person, and the bridge hands it over after it has written the patch's plain
files. The handler can refuse it: too many changes already wait, or it is a delete of a file on the recovery path. The
bridge then said the patch was committed, listed the refused file as waiting, and left the plain half written. A
RELOCATE into a protected file could lose its symbol that way: cut from the plain file, never added to the protected
one. Even when the protected half was taken, the symbol was in neither file until the person answered.

A patch is meant to apply whole or not at all (the owner's call 12-18), and ADR 0114 §4 has the whole batch wait when
one of its files does. The code doesn't do that yet: the plain files are written at once and only the protected ones
wait. Holding a whole patch needs one approval for all of it, which is the approval card's work.

## Decision

1. **The bridge asks first** (the owner's call 12-25). Before a batch is written, and in a dry run, the check stage asks
   whether the handler would take every protected change in it (`protected_changes.would_refuse`, by the handler's own
   rules, with room counted for all of them together). If it would refuse one, nothing of the batch is written, and
   each patch that touches a refused file fails with the reason.
2. **A refusal is a failure.** The handler can still refuse after it was asked: another change can take the last place
   in between. The transaction then fails, says what was written and what wasn't, and lists as waiting only what waits.
   Nothing starts an AI repair on a patch that was refused or didn't land: its text isn't the problem.
3. **A RELOCATE with a protected end is refused**, as a MOVE is. Its two halves would be answered apart. The message
   gives the two patches that do the same: add the symbol to its new file, and once it is there, remove it from the old
   one.
4. **A scratch test run is not asked.** Its result goes to a scratch copy, so nothing waits for anyone. Only code can say
   a run is one (`process_sync_transaction(scratch=True)`), never a request, and only for a dry run.
5. **Until the approval card.** When one approval covers a whole patch, the batch waits whole as ADR 0114 §4 says, and
   decision 3 is no longer needed.

## Consequences

* A patch that changes plain and protected files, all of them taken, still writes the plain ones at once while the
  protected ones wait.
* A full store of waiting changes stops a patch that needs a place in it, the plain files included, until the person
  reviews or discards some.
