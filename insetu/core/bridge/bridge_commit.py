"""The commit stage: the apply stage's result written through akasa's one door, then the ledger.

Before anything is written, every file the batch changes is read again: one that changed on disk since the
transaction read it stops the commit (the concurrency guard). Then the working tree compiles to plain operations
(`bridge_transaction.compile_operations`: a save, a delete, a move, or a save that removes the file's old name) and goes to akasa as one
batch: the door resolves every path to its identity and checks the whole batch (the configuration gate, the session
rule, protected files) and refuses it whole. akasa's worker then writes it operation by operation and may stop part
way, so the commit waits for the batch's tickets; a change to a protected file is handed to the protected-change
handler once every plain write has landed, and its answer is read here, before anything is recorded: a change it
refuses is one that didn't land. Only then is the ledger recorded, per changed file that landed (a batch that didn't
land whole is reported failed): a snapshot of the file before the change when a person edited it since the last entry, when it is new or deleted, when a new file's block
lands on content, and every fifth entry (the keyframe). A protected file's change enters no ledger. New files'
COMMENTs go to the Cartographer.
"""
import json
import time
import uuid
import zlib
from typing import Any, Dict, List, Tuple

from insetu.core.llm.llm_telemetry import get_active_telemetry_session_id
from insetu.core.protected_changes import REFERENCE_KEY as _PROTECTED_REFERENCE_KEY, SOURCE_KEY as _PROTECTED_SOURCE_KEY
from insetu.core.protected_changes import handle_protected_write
from insetu.core.sdk import VFSTransaction, VFSWriteError, execute_vfs_batch, get_current_origin, sync_vfs_barrier
from insetu.core.utils_core import InSetuURI, compute_vfs_sha256
from .bridge_check import is_protected, only_waiting
from .bridge_held import given_to
from .bridge_resolve import moved_away
from .bridge_transaction import BridgeTransaction, compile_operations, op_files

LEDGER_TTL_SECONDS = 172800.0  # 48 hours, for metronome housekeeping
LANDING_TIMEOUT_SECONDS = 30.0  # how long the commit waits for akasa's worker to write the batch


def recheck_disk(tx: BridgeTransaction) -> None:
    """Fails the transaction when a file it changes was modified on disk while it was evaluated."""
    telemetry = tx.telemetry
    if tx.dry_run or not telemetry["can_commit"]:
        return
    for filepath, tl in tx.tree.timelines.items():
        if not tl.is_modified:
            continue
        current_on_disk = tx.vfs.read(filepath)
        current_hash = compute_vfs_sha256(current_on_disk) if current_on_disk is not None else None
        if current_hash != tl.baseline_hash:
            tx.refuse(f"Concurrency Guard Triggered: '{filepath}' was modified on disk during transaction evaluation.")
            break


def settle(tx: BridgeTransaction) -> None:
    """Records and writes every changed file, or marks a dry run evaluated; then sets the final status."""
    telemetry = tx.telemetry
    if tx.dry_run:
        telemetry["status"] = "dry_run_evaluated"
    elif telemetry["can_commit"]:
        _commit(tx)
    else:  # stopped before the commit, so nothing was handed over to wait
        only_waiting(tx)
    if not telemetry["can_commit"] and telemetry.get("status") != "not_confirmed":  # _commit's own status stands
        telemetry["status"] = "action_required" if telemetry["summary"]["action_required"] > 0 else "failed"


class WritesNotConfirmed(Exception):
    """akasa didn't confirm the plain writes within LANDING_TIMEOUT_SECONDS: each may have landed, may still land, or
    may fail; nothing says which (the owner's call 12-21, option 1). `files` are the files those writes change."""

    def __init__(self, files: List[str]):
        super().__init__(f"{len(files)} write(s) not confirmed")
        self.files = files


def write_batch(tx: BridgeTransaction, ops: List[Dict[str, Any]]) -> Tuple[List[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Sends the batch to akasa and waits for it to land. The plain operations go to `execute_vfs_batch` as one batch:
    the door checks it whole (a refusal raises PermissionError and nothing is written); its tickets are then waited on
    (`sync_vfs_barrier(seqs=)`), since akasa's commit worker runs a batch operation by operation and stops at a failure.
    Only once every plain write has landed are the protected changes handed to the handler (one akasa transaction that
    holds them until it commits). A change the handler doesn't take is a failure like a write that didn't land, one per
    file. Returns (files that landed, failures, the handler's answers for the changes that wait for a person). Raises
    WritesNotConfirmed when akasa doesn't confirm the plain writes in time; the protected changes are then not sent."""
    origin_data = {_PROTECTED_SOURCE_KEY: "bridge", _PROTECTED_REFERENCE_KEY: tx.pid}
    protected = [op for op in ops if any(is_protected(tx, fp) for fp in op_files(op))]
    plain = [op for op in ops if op not in protected]
    failures: List[Dict[str, Any]] = []
    tickets: List[Any] = []
    if plain:
        body, _status = execute_vfs_batch(tx.workspace_id, [{**op, **origin_data} for op in plain])
        tickets = list(body.get("tickets") or [])
        try:
            sync_vfs_barrier(tx.workspace_id, timeout=LANDING_TIMEOUT_SECONDS, seqs=tickets)
        except VFSWriteError as err:
            failures = list(err.failures)
        except TimeoutError:
            raise WritesNotConfirmed(sorted({fp for op in plain for fp in op_files(op)}))
    failed = {f.get("ticket") for f in failures}
    landed = [fp for op, ticket in zip(plain, tickets) if ticket not in failed for fp in op_files(op)]
    waiting: List[Dict[str, Any]] = []
    if protected and not failures:
        # akasa doesn't know a file that holds a stored secret as protected, so the handler is given its change here
        keyed = [op for op in protected if tx.holds_key(op["filepath"])]
        try:
            with VFSTransaction(tx.workspace_id) as batch:
                batch.bulk([{**op, **origin_data} for op in protected if op not in keyed])
        except PermissionError as refused:  # refused after the plain writes landed: they are recorded, these are not
            failures = [{"filepath": fp, "error": f"Refused: {refused}"} for op in protected for fp in op_files(op)]
        else:
            files_of = {op["filepath"]: op_files(op) for op in protected}
            given = [{"filepath": op["filepath"], **given_to(handle_protected_write, {
                **op, "workspace_id": tx.workspace_id, "origin": get_current_origin(), "data": origin_data})} for op in keyed]
            for answer in [*batch.protected, *given]:
                files = files_of.get(answer.get("filepath")) or [answer.get("filepath")]
                if answer.get("status") == "pending_confirmation":
                    waiting.append(answer)
                elif answer.get("status") == "accepted":  # written, or the file already reads so
                    landed += files
                else:
                    failures += [{"filepath": fp, "error": answer.get("message") or "The protected change was refused."} for fp in files]
    return landed, failures, waiting


def _ledger_chunks(tl) -> List[Dict[str, Any]]:
    transitions = sorted(tl.transitions, key=lambda tr: tr.get("order", 0))
    ledger_chunks = [{**tr["ledger_chunk"], "author": tr["patch_tel"].get("author"), "okayed": tr["patch_tel"].get("okayed")}
                     for tr in transitions]  # who wrote each block, and whether a person okayed it (authorship)
    if not ledger_chunks:
        ledger_chunks = [{
            "comment": "File deleted/relocated" if tl.is_deleted else "",
            "type": "delete_file" if tl.is_deleted else "exact",
            "search": tl.baseline or "",
            "replace": "" if tl.is_deleted else (tl.current or ""),
        }]
    return ledger_chunks


def _is_snapshot(db_conn, filepath: str, tl, ledger_chunks: List[Dict[str, Any]]) -> bool:
    orig_content = tl.baseline or ""
    existed_before_tx = tl.existed_on_disk
    last_record = db_conn.execute("SELECT post_patch_hash FROM bridge_ledger WHERE filepath=? ORDER BY timestamp DESC LIMIT 1", (filepath,)).fetchone()
    last_known_hash = last_record['post_patch_hash'] if last_record else ""
    # 1. The Human Intercept Rule (Manual edits detected) or brand-new file creation boundary
    if not existed_before_tx or (tl.baseline_hash or "") != last_known_hash:
        return True
    # 2. Genesis Overwrite Guardrail & Deletion Snapshot Guarantee
    is_genesis = any(not c.get("search", "").strip() for c in ledger_chunks)
    if (is_genesis and orig_content.strip()) or tl.is_deleted:
        return True
    # 3. The 5-Turn Keyframe Routine
    recent_records = db_conn.execute("SELECT is_snapshot FROM bridge_ledger WHERE filepath=? ORDER BY timestamp DESC LIMIT 4", (filepath,)).fetchall()
    return len(recent_records) == 4 and not any(r['is_snapshot'] for r in recent_records)


def _ledger_row(tx: BridgeTransaction, db_conn, filepath: str, tl, now_ts: float) -> Tuple[tuple, str]:
    """The ledger row for one written file, and the new file's genesis COMMENT ("" for none)."""
    ledger_chunks = _ledger_chunks(tl)
    is_snapshot = _is_snapshot(db_conn, filepath, tl, ledger_chunks)
    genesis_comment = ""
    if not tl.existed_on_disk and not tl.is_deleted:
        genesis_comment = next((c.get("comment", "").strip() for c in ledger_chunks if c.get("comment", "").strip()), "")
    compressed_state = None
    if is_snapshot and tl.existed_on_disk and tl.baseline is not None:
        compressed_state = zlib.compress(tl.baseline.encode('utf-8'))
    file_uri = InSetuURI(filepath)
    current_repo = file_uri.repo if file_uri.repo else (file_uri.path.partition('/')[0] if '/' in file_uri.path else "")
    row = (
        f"ptc_{uuid.uuid4().hex[:12]}", tx.pid, get_active_telemetry_session_id(tx.workspace_id), current_repo, filepath,
        "\n".join([c.get("search", "") for c in ledger_chunks]), "\n".join([c.get("replace", "") for c in ledger_chunks]),
        "" if tl.is_deleted else compute_vfs_sha256(tl.current or ""), 1 if is_snapshot else 0, compressed_state,
        now_ts, now_ts + LEDGER_TTL_SECONDS, max(1, len(ledger_chunks)), json.dumps(ledger_chunks),
    )
    return row, genesis_comment


def _commit(tx: BridgeTransaction) -> None:
    telemetry = tx.telemetry
    db_conn = tx.ctx.db
    now_ts = time.time()
    changed = [(fp, tl) for fp, tl in tx.tree.timelines.items() if tl.is_modified]
    recorded = [(fp, tl) for fp, tl in changed if not is_protected(tx, fp)]
    rows = [_ledger_row(tx, db_conn, fp, tl, now_ts) for fp, tl in recorded]  # worked out before the write, recorded after
    try:
        landed, failures, waiting = write_batch(tx, compile_operations(tx)) if changed else ([], [], [])
    except PermissionError as exc:  # the door refused the batch: nothing is written and nothing is recorded
        tx.refuse(f"Refused: {exc}")
        only_waiting(tx)
        return
    except WritesNotConfirmed as unconfirmed:
        _report_not_confirmed(tx, unconfirmed.files)
        return
    landed_set = set(landed)
    recorded, rows = [r for r in recorded if r[0] in landed_set], [row for (fp, _tl), row in zip(recorded, rows) if fp in landed_set]
    for row, _comment in rows:  # the ledger records what landed, and only that
        db_conn.execute('''
            INSERT INTO bridge_ledger (patch_id, transaction_id, session_id, repo, filepath, search_block, replace_block, post_patch_hash, is_snapshot, compressed_state, timestamp, ttl_expires_at, patch_count, chunks_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', row)
    db_conn.commit()
    waiting_files = {a.get("filepath") for a in waiting}
    only_waiting(tx, waiting_files)
    if waiting:
        telemetry["pending_protected_changes"] = [{k: a.get(k) for k in ("filepath", "status", "change_id", "message")} for a in waiting]
    if failures:  # stopped part way, or a protected change refused: what landed is recorded; the transaction is not committed
        names = ", ".join(str(f.get("filepath") or f"ticket {f.get('ticket')}") + (f": {f['error']}" if f.get("error") else "")
                          for f in failures)
        message = (f"Partly written: {len(failures)} write(s) did not land ({names}); the ledger records only what did."
                   if landed else f"Not written: {names}")
        telemetry.update({"can_commit": False, "status": "failed", "message": message, "error": message})
        tx.fail_unwritten(landed_set | waiting_files, {f["filepath"]: f.get("error") for f in failures if f.get("filepath")})
        _publish_created(tx, recorded, rows)  # the new files that landed are described all the same
        return
    telemetry["status"] = "committed"
    _publish_created(tx, recorded, rows)


def _report_not_confirmed(tx: BridgeTransaction, files: List[str]) -> None:
    """The plain writes were sent but not confirmed in time: no ledger row (Undo can't know what landed), no protected
    change sent, no new file described. Each resolved patch whose files were among them keeps its status (it resolved)
    and is flagged `not_confirmed`; the transaction's status is `not_confirmed` (the owner's call 12-22), not `failed`."""
    message = (f"Not confirmed: the writes were sent, but akasa didn't confirm them within {LANDING_TIMEOUT_SECONDS:.0f} s. "
               f"They may have landed or may still land ({', '.join(files)}); check those files before sending the patch "
               f"again. Nothing was recorded, so Undo won't cover this batch.")
    tx.telemetry.update({"can_commit": False, "status": "not_confirmed", "message": message, "error": message,
                         "unconfirmed_files": files})
    only_waiting(tx)
    sent = set(files)
    for patch in tx.telemetry["patches"]:
        if patch.get("status") == "resolved" and sent.intersection(patch["changed_files"]):
            patch["flags"] = list(patch.get("flags") or []) + ["not_confirmed"]


def _publish_created(tx: BridgeTransaction, recorded, rows) -> None:
    landed = {fp for fp, _tl in recorded}
    chains = [moved_away(tx, src) for src, _dst, _s, _d in tx.tree.moves if tx.tree.timeline(src).existed_on_disk]
    moved = {chain[-1]: chain[0] for chain in chains if chain and chain[-1] in landed}
    created_file_comments = {fp: comment for (fp, _tl), (_row, comment) in zip(recorded, rows) if comment and fp not in moved}
    if created_file_comments or moved:
        # New files carry their genesis COMMENT so the Cartographer can describe them in CODE_INDEX.md; a moved file
        # keeps the description it had, and its move's COMMENT says why it moved, not what it is
        try:
            tx.ctx.emit('bridge_files_created', descriptions=created_file_comments, moved=moved)
        except Exception as e:
            print(f"⚠️ [Bridge] Could not publish new-file descriptions: {e}")
