"""
The protected-change audit log: every step of a protected change (insetu/core/protected_changes.py) is one signed line.

The log lives in <control dir>/audit/ and only this module writes it. It is append-only: lines are only ever added at
the end of the current segment (protected_changes.000001.jsonl, .000002, ...), and a segment that has reached
AUDIT_SEGMENT_MAX_BYTES is never written again, so an event costs one bounded write. Each line carries `seq`, `prev`
(the previous line's `mac`), `prev_key_id` (the key that signed the previous line), `key_id` and `mac`, an HMAC-SHA256
with the install key under its own purpose label (attestations.install_mac); a sealed head (protected_changes.head.json)
records the last line's seq, mac, key and segment. The log is born with a head: a genesis head (seq 0, naming line 1's
prev) is written before the first line. Every write is checked by its ticket before the call returns.

verify_audit_log() finds an edited, relabelled, deleted, reordered or cut-off line. Lines signed by an earlier install
key can't be checked and are counted as unverified; a line relabelled with another key is caught by the next line's
signed prev_key_id, or by the head for the last line. It cannot tell a rollback of both the log and the head to an
earlier copy, or an earlier sealed head put back with the lines after it cut at any point (the same as head updates
that didn't land; after a key change, an earlier-key head put back with the log cut to the first line under the new key
reads the same way; and between a key change and the next event, a cut under the earlier-key head is reported but
the next event chains from what is left, since only a head sealed by the current key is followed), nor a head
under an earlier key (its seal can't be checked) written over a cut back to a line that key signed, nor every segment
deleted along with the head (the next event then starts a fresh log), and it does not protect against someone who
can read the install key. A segment that can't be read is left exactly as it is: the problem goes to the logger and
the log continues in the next segment. When the head is
ahead of the log (lines were cut), the next line follows the head, so the gap stays visible. A line written while
the head is missing, corrupt or under a key that didn't sign the line before it is marked head_replaced (signed), and
verify keeps reporting it, so a cut with the head removed stays visible. The unchained
protected_changes.jsonl from before is never written again; the first chained line pins it by hash. Segments are kept
forever (decided 2026-12-12).

`verify_audit_log()` runs at boot (a background job submitted by `protected_routes.check_audit_log_at_boot`, its result
in the boot state) and from the command line
(`insetu audit verify`).
"""
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import insetu.core.attestations as _attestations
from insetu.core.sdk import (
    VFSTransaction,
    execute_confirmed_protected_write,
    get_current_origin,
    origin_class,
    register_state_reset,
    sync_vfs_barrier,
)

AUDIT_DIRNAME = "audit"
# The unchained log written before 0.50; kept as it is and pinned by the first chained line's "prev".
AUDIT_FILENAME = "protected_changes.jsonl"
AUDIT_HEAD_FILENAME = "protected_changes.head.json"
AUDIT_SEGMENT_MAX_BYTES = 256 * 1024
# Each kind of record signed with the install key has its own purpose label in its MAC, so an audit line, a head and an
# approval can never be passed off as one another.
LINE_MAC_PURPOSE = "insetu.audit.line.v1"
HEAD_MAC_PURPOSE = "insetu.audit.head.v1"
# "prev" of the first chained line is GENESIS + ":" + the SHA-256 of the unchained log ("none", or "unreadable"); with no
# readable line and no trusted head to follow, the chain restarts from UNKNOWN_PREV.
GENESIS = "genesis"
UNKNOWN_PREV = "unknown"
_SEGMENT_NAME = re.compile(r"^protected_changes\.((?!0{6})\d{6}|[1-9]\d{6,})\.jsonl$")  # the names audit_segment_path writes (from 1)
_LOCK = threading.RLock()
_LOG = logging.getLogger(__name__)


def audit_dir() -> Path:
    """<control dir>/audit/: the audit log's segments and its head, written only by this module."""
    return _attestations.control_dir_path() / AUDIT_DIRNAME


def audit_segment_path(index: int) -> Path:
    """<control dir>/audit/protected_changes.<index, at least six digits>.jsonl."""
    return audit_dir() / f"protected_changes.{index:06d}.jsonl"


def _write_audit_file(path: Path, content: str) -> Optional[int]:
    """Queues a write to the audit log or its head and returns its ticket (None when nothing was queued)."""
    body, status = execute_confirmed_protected_write(
        "default", path.as_posix(), content, {"is_absolute_artifact": True, "ignore_ledger": True}
    )
    if status >= 400:
        raise OSError(f"Could not write {path.name}: {body}")
    return body.get("ticket") if isinstance(body, dict) else None


def _read_text(path: Path) -> Optional[str]:
    try:
        return VFSTransaction("default").read(path.as_posix(), is_absolute_artifact=True)
    except ValueError:
        return None


def audit(event: str, change: Optional[Dict[str, Any]] = None, **extra: Any) -> None:
    """Adds one signed line to the audit log. Never raises: a failed audit write goes to the logger with the entry."""
    entry: Dict[str, Any] = {"event": event}
    try:
        change = change or {}
        origin = get_current_origin()
        proposed_by = change.get("proposed_by")
        if isinstance(proposed_by, dict):
            proposed_by = {**proposed_by, "origin_class": origin_class(proposed_by.get("origin"))}
        entry = {
            **extra,  # first, so a caller's keyword can't replace a core field
            "at": time.time(),
            "event": event,
            "change_id": change.get("id"),
            "filepath": change.get("filepath"),
            "action": change.get("action"),
            "base_hash": change.get("base_hash"),
            "result_hash": change.get("result_hash"),
            "proposed_by": proposed_by,
            "actor": {**_attestations.describe_actor(), "origin": origin, "origin_class": origin_class(origin)},
        }
        with _LOCK:
            _append_audit_line(entry)
    except Exception as exc:
        _LOG.error("Could not write the protected-change audit log (%s). The entry was: %s", exc, json.dumps(entry, sort_keys=True, default=str))


def _same_mac(found: Any, expected: str) -> bool:
    """Constant-time comparison of a MAC read from disk; anything that isn't the same text (a non-ASCII or non-string
    value, or a lone surrogate, included) is a mismatch, never an exception."""
    return isinstance(found, str) and hmac.compare_digest(found.encode("utf-8", "surrogatepass"), expected.encode("utf-8"))


def _is_seq(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _canonical_line(entry: Dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, default=str) + "\n"


def _append_audit_line(entry: Dict[str, Any]) -> None:
    """Chains the entry to the line before it, adds it to the current segment and waits for that write (a failed one
    raises), then reseals the head: the head never names a line that isn't on disk. A failed head write is logged (the
    head is then one behind). The first line of a fresh log is preceded by the genesis head (seq 0), so the log is never
    without one; if that head can't be written, it is logged and line 1 is written anyway (its own head follows)."""
    index, text, tail = _audit_tail(len(_canonical_line(entry).encode("utf-8")) + 320)
    if tail is not None:
        entry.update(seq=int(tail["seq"]) + 1, prev=tail["mac"], prev_key_id=tail.get("key_id"))
    elif index == 1 and not text:
        entry.update(seq=1, prev=_genesis_prev(), prev_key_id=None)
        try:
            _write_head(0, entry["prev"], None, entry["at"])  # the log is born with a head, so it is never without one
        except Exception as exc:
            _LOG.error("The audit log's genesis head could not be written (%s); line 1 is written anyway.", exc)
    else:
        entry.update(seq=1, prev=UNKNOWN_PREV, prev_key_id=None)
    entry.pop("head_replaced", None)  # only the writer sets it
    replaced = _replaced_head(tail) if tail is not None else None
    if replaced:
        entry["head_replaced"] = replaced  # signed with the line, so verify keeps reporting it
        _LOG.error("The protected-change audit head is %s; line %s is marked head_replaced.", replaced, entry["seq"])
    entry["key_id"] = _attestations.ensure_install_key()  # insetu's own upkeep, whoever's call this is
    entry["mac"] = _attestations.install_mac(entry, exclude="mac", create=False, purpose=LINE_MAC_PURPOSE)
    if entry["mac"] is None:
        _LOG.error("The install key is unavailable, so audit line %s is written unsigned.", entry["seq"])
    segment = audit_segment_path(index)
    sync_vfs_barrier("default", seqs=[_write_audit_file(segment, text + _canonical_line(entry))])
    try:
        _write_head(entry["seq"], entry["mac"], segment.name, entry["at"])
    except Exception as exc:
        _LOG.error("Audit line %s was written, but its head could not be updated (%s).", entry["seq"], exc)


def _replaced_head(tail: Dict[str, Any]) -> Optional[str]:
    """Why the head can't vouch for the log the next line follows: "missing", "invalid" (corrupt, or a bad seal under
    the current key), "unknown_key" (sealed by a key that didn't sign the line it follows); None when it can (current,
    behind, or an earlier key's head after a key change). The person's call, 2026-12-13: such a line is marked, so a
    cut with the head removed can't be laundered by the next event."""
    head = _read_head()
    if head is None:
        return "missing"
    if head is _CORRUPT_HEAD or not _is_head_seq(head.get("seq")):
        return "invalid"
    current = _attestations.install_key_id(create=False)
    if head.get("key_id") == current:
        return None if _head_seal_ok(head) else "invalid"
    if head.get("key_id") == tail.get("key_id"):
        return None
    # a crash on the first line after a key change: that line is under the current key, verifies, and names the head's
    # key and the line the head records as the ones before it (verify reads this state as behind, too)
    first_new = current is not None and tail.get("key_id") == current and _same_mac(
        tail.get("mac"), _attestations.install_mac(tail, exclude="mac", create=False, purpose=LINE_MAC_PURPOSE) or "")
    follows = (tail.get("prev_key_id") == head.get("key_id") and head.get("seq") == int(tail["seq"]) - 1
               and head.get("mac") == tail.get("prev"))
    return None if first_new and follows else "unknown_key"


def _write_head(seq: int, mac: Optional[str], segment: Optional[str], at: float) -> None:
    """Seals and writes the head and waits for it: line `seq` (0 for the genesis head, whose mac is line 1's prev)."""
    head = {"seq": seq, "mac": mac, "segment": segment, "key_id": _attestations.ensure_install_key(), "at": at}
    head["seal"] = _attestations.install_mac(head, exclude="seal", create=False, purpose=HEAD_MAC_PURPOSE)
    sync_vfs_barrier("default", seqs=[_write_audit_file(audit_dir() / AUDIT_HEAD_FILENAME, json.dumps(head, sort_keys=True, indent=2))])


def _audit_tail(line_bytes: int) -> Tuple[int, str, Optional[Dict[str, Any]]]:
    """
    (index of the segment the next line goes in, that segment's text so far, the line it follows or None).
    A full segment moves the line to a new one. A segment that can't be read is skipped. A head that can't be reached
    (the read fails, or whether it exists can't be told) stops the write (it raises), so a passing read error never
    restarts the chain or replaces the head; a head that reads but is corrupt is reported by verify and written past, as
    before. A segment past the listing that can't be read also stops the write, so it is never written over. When the trusted head is ahead
    of the log (lines were cut), the line follows the head, so the gap stays visible to verify_audit_log().
    """
    if _unreachable(audit_dir() / AUDIT_HEAD_FILENAME):
        raise OSError("the audit head can't be reached; nothing is written, so the chain and the head stay as they are")
    indices = _segment_indices()
    index = indices[-1] if indices else 0
    while (state := _read_segment(audit_segment_path(index + 1))[0]) == "ok":
        index += 1  # a segment still in the write queue is not on disk yet, so it isn't listed; the queue serves it
    if state != "absent":  # past the listing only a queued segment can be there, and it reads; anything else is refused
        raise OSError(f"{audit_segment_path(index + 1).name} is there but wasn't listed and can't be read; nothing is written")
    text, last, skipped = "", None, False
    if index == 0:
        index = 1
    else:
        state, text = _read_segment(audit_segment_path(index))
        last = _last_line(text) if state == "ok" and text else None
        if state == "ok" and not text.strip():
            text = ""  # only whitespace: an empty segment
        if state != "ok" or (text and last is None):
            _LOG.error(
                "The protected-change audit segment %s can't be read. It is left as it is; the log continues in %s.",
                audit_segment_path(index).name, audit_segment_path(index + 1).name,
            )
            index, text, last, skipped = index + 1, "", None, True
        if last is None:
            last = _last_readable_line(index)  # the nearest readable line before this segment
        if text and last is not None and len(text.encode("utf-8")) + line_bytes > AUDIT_SEGMENT_MAX_BYTES:
            index, text = index + 1, ""
    head = _trusted_head()
    if head is not None and (last is None or int(head["seq"]) > int(last["seq"])):
        if not skipped:  # past an unreadable segment the head is expected to be ahead; that was reported above
            _LOG.error("The protected-change audit log ends at line %s but its head records line %s: lines were removed. "
                       "The log continues from the head, so the gap stays visible.", last["seq"] if last else 0, head["seq"])
        last = head
    return index, (text if not text or text.endswith("\n") else text + "\n"), last


def _last_readable_line(before_index: int) -> Optional[Dict[str, Any]]:
    """The last chained line of the nearest readable segment before `before_index`."""
    for index in sorted((i for i in _segment_indices() if i < before_index), reverse=True):
        state, text = _read_segment(audit_segment_path(index))
        last = _last_line(text) if state == "ok" and text else None
        if last is not None:
            return last
    return None


def _segment_indices() -> List[int]:
    folder = audit_dir()
    if not folder.is_dir():
        return []
    return sorted(int(m.group(1)) for m in (_SEGMENT_NAME.match(p.name) for p in folder.iterdir()) if m)


def _read_segment(path: Path) -> Tuple[str, Optional[str]]:
    """('ok', text), ('absent', None), or ('unreadable', None) for a file that exists but can't be read as UTF-8."""
    try:
        text = _read_text(path)
    except Exception:
        return "unreadable", None
    if text is not None:
        return "ok", text
    try:
        return ("unreadable", None) if path.exists() else ("absent", None)
    except OSError:
        return "unreadable", None


def _unreachable(path: Path) -> bool:
    """The file can't be reached: opening or reading it fails, or whether it exists can't be told. A file whose bytes
    read but can't be decoded is reachable: its content is the problem, not the access. (akasa's read returns nothing
    both for a failed open and for bytes it can't decode, so the bytes are read directly to tell them apart. That is a
    workaround: akasa's reads should say which it was, the read-side counterpart of write outcomes; until then, this.)"""
    try:
        if _read_text(path) is not None:
            return False
    except Exception:
        return True
    try:
        if not path.exists():
            return False
        path.read_bytes()
    except OSError:
        return True
    return False


def _last_line(text: str) -> Optional[Dict[str, Any]]:
    """The last line of a segment, if it is a chained line (a sequence number and a MAC)."""
    lines = [line for line in text.splitlines() if line.strip()]
    try:
        line = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    return line if isinstance(line, dict) and _is_seq(line.get("seq")) and "mac" in line else None


_CORRUPT_HEAD: Dict[str, Any] = {"corrupt": True}


def _read_head() -> Optional[Dict[str, Any]]:
    """The head; None when there is none; _CORRUPT_HEAD when it exists but isn't a JSON object."""
    state, text = _read_segment(audit_dir() / AUDIT_HEAD_FILENAME)
    if state == "absent":
        return None
    try:
        head = json.loads(text) if state == "ok" and text else None
    except ValueError:
        head = None
    return head if isinstance(head, dict) else _CORRUPT_HEAD


def _head_seal_ok(head: Dict[str, Any]) -> bool:
    expected = _attestations.install_mac(head, exclude="seal", create=False, purpose=HEAD_MAC_PURPOSE)
    return expected is not None and _same_mac(head.get("seal"), expected)


def _trusted_head() -> Optional[Dict[str, Any]]:
    """The head, when this install's current key sealed it; else None."""
    head = _read_head()
    return head if head and head is not _CORRUPT_HEAD and _is_seq(head.get("seq")) and _head_seal_ok(head) else None


def _legacy_digest() -> Optional[str]:
    """SHA-256 of the unchained log, 'none' when there is none, None when it exists but can't be read."""
    legacy = audit_dir() / AUDIT_FILENAME
    try:
        return hashlib.sha256(legacy.read_bytes()).hexdigest() if legacy.is_file() else "none"
    except OSError:
        return None


def _genesis_prev() -> str:
    """'genesis:<SHA-256 of the unchained log>' ('none' when there is none): the first chained line pins it."""
    digest = _legacy_digest()
    if digest is None:
        _LOG.error("The old audit log %s can't be read, so the chain can't pin it; the audit goes on.", AUDIT_FILENAME)
    return f"{GENESIS}:{digest or 'unreadable'}"


def verify_audit_log() -> Dict[str, Any]:
    """
    Checks the whole chain. ok is False when a line was edited (mac_mismatch), relabelled with another key
    (key_id_mismatch, key_reverted), deleted or reordered (sequence_gap, chain_broken), cut off the end (truncated), is
    unsigned, when a segment or the old log can't be read, or when the head is missing or doesn't match. Lines signed by
    an earlier install key can't be checked and are counted as unverified; key_changed_at lists where a new key took
    over. head_behind: lines were written whose head update didn't follow (a crash or a queue timeout); head_unverified:
    the head was sealed by an earlier key.
    """
    with _LOCK:
        sync_vfs_barrier("default")
        return _verify_audit_log()


def _verify_audit_log() -> Dict[str, Any]:
    current_key = _attestations.install_key_id(create=False)
    report: Dict[str, Any] = {"ok": True, "lines": 0, "verified": 0, "unverified": 0, "key_changed_at": [], "problems": [],
                              "head_behind": False, "head_unverified": False, "warnings": []}

    def problem(kind: str, **where: Any) -> None:
        report["problems"].append({"problem": kind, **where})

    lines: List[Tuple[Dict[str, Any], str, bool]] = []  # (line, segment name, verified)
    resumed, seen_current = False, False
    for index in _segment_indices():
        name = audit_segment_path(index).name
        state, text = _read_segment(audit_segment_path(index))
        if state != "ok":
            problem("unreadable_segment", file=name)
            resumed = True
            continue
        for raw in (text or "").splitlines():
            if not raw.strip():
                continue
            try:
                line = json.loads(raw)
            except ValueError:
                line = None
            if not isinstance(line, dict) or not _is_seq(line.get("seq")):
                problem("unreadable_line", file=name)
                resumed = True
                continue
            seq = line["seq"]
            report["lines"] += 1
            verified = False
            if line.get("mac") is None:
                problem("unsigned", seq=seq)
            elif current_key and line.get("key_id") == current_key:
                expected = _attestations.install_mac(line, exclude="mac", create=False, purpose=LINE_MAC_PURPOSE) or ""
                verified = _same_mac(line["mac"], expected)
                if verified:
                    report["verified"] += 1
                else:
                    problem("mac_mismatch", seq=seq)
            else:
                report["unverified"] += 1
                if seen_current:
                    problem("key_reverted", seq=seq)
            seen_current = seen_current or verified
            previous = lines[-1][0] if lines else None
            if line.get("head_replaced"):
                problem("head_replaced", seq=seq, why=line["head_replaced"])
            if line.get("prev") == UNKNOWN_PREV:
                problem("chain_restarted", seq=seq)
            elif previous is None and not resumed:
                digest = _legacy_digest()
                if digest is None:
                    problem("legacy_unreadable", file=AUDIT_FILENAME)
                elif line.get("prev") != f"{GENESIS}:{digest}" or seq != 1 or index != 1:
                    problem("chain_start_mismatch", seq=seq)
            elif previous is not None and not resumed:
                if seq != int(previous["seq"]) + 1:
                    problem("sequence_gap", seq=seq)
                if line.get("prev") != previous.get("mac"):
                    problem("chain_broken", seq=seq)
                if line.get("prev_key_id") != previous.get("key_id"):
                    problem("key_id_mismatch", seq=seq)
            elif previous is not None and seq <= int(previous["seq"]):
                problem("sequence_gap", seq=seq)  # past an unreadable line or segment a gap is expected; going back never is
            if previous is not None and line.get("key_id") != previous.get("key_id"):
                report["key_changed_at"].append(seq)
            lines.append((line, name, verified))
            resumed = False
    _check_head(report, lines, current_key, problem)
    report["ok"] = not report["problems"]
    report["warnings"] = ["no_verified_lines"] if lines and not report["verified"] else []  # e.g. a new install key
    return report


def _check_head(report: Dict[str, Any], lines: List[Tuple[Dict[str, Any], str, bool]], current_key: Optional[str], problem: Any) -> None:
    """Compares the sealed head with the last line (verify_audit_log's last step). The log is born with a head (seq 0,
    the genesis head), so a missing head is always a problem once there are lines."""
    head = _read_head()
    last, last_segment, _ = lines[-1] if lines else (None, None, False)
    if head is None:
        if last is not None:
            problem("head_missing")
        return
    if head is _CORRUPT_HEAD or not _is_head_seq(head.get("seq")):
        problem("head_invalid")
        return
    if head.get("key_id") != current_key:  # sealed by an earlier key: the seal can't be checked, the rest still can
        report["head_unverified"] = True
    elif not _head_seal_ok(head):
        problem("head_invalid")
        return
    if last is None:
        if head["seq"] > 0:
            problem("truncated", seq=0)
    elif head["seq"] > int(last["seq"]):
        problem("truncated", seq=last["seq"])
    elif (head["seq"], head.get("mac"), head.get("key_id"), head.get("segment")) == (last["seq"], last.get("mac"), last.get("key_id"), last_segment):
        pass
    elif _behind(head, lines, sealed=not report["head_unverified"]):
        report["head_behind"] = True
    else:
        problem("head_mismatch", seq=last["seq"])


def _behind(head: Dict[str, Any], lines: List[Tuple[Dict[str, Any], str, bool]], sealed: bool) -> bool:
    """Writes whose head update didn't follow (a crash, or a queue timeout), not tampering: the head names an earlier
    line exactly (seq, mac, segment), or is the genesis head of line 1, and

    - sealed (the current key's seal checked): every line after it verifies;
    - sealed by an earlier key (its seal can't be checked, so it could be hand-written): the head's key signed the line
      it names and either every line after it is under that same key (none can be checked: a match is all there is), or
      exactly one line follows, the first under the current key, which verifies and names the head's key as its
      prev_key_id (a crash on the first line after a key change). A head under a key no line was signed with, or one
      that would hide more than that one line, is a mismatch."""
    if head["seq"] == 0:
        first = lines[0][0]
        if not (first["seq"] == 1 and first.get("prev") == head.get("mac") and head.get("segment") is None):
            return False
        named_key, after = head.get("key_id"), lines  # nothing before line 1: the genesis head's key must sign it
        if not sealed and first.get("key_id") != named_key:
            return False
    else:
        for i in range(len(lines) - 2, -1, -1):
            line, segment, _ = lines[i]
            if (head["seq"], head.get("mac"), head.get("segment")) == (line["seq"], line.get("mac"), segment):
                named_key, after = line.get("key_id"), lines[i + 1:]
                break
        else:
            return False
    if sealed:
        return all(verified for _, _, verified in after)
    key = head.get("key_id")
    if named_key != key:
        return False
    if all(line.get("key_id") == key for line, _, _ in after):
        return True
    if head["seq"] == 0 or len(after) != 1:
        return False
    line, _, verified = after[0]
    return verified and line.get("prev_key_id") == key


def _is_head_seq(value: Any) -> bool:
    return _is_seq(value) or (isinstance(value, int) and not isinstance(value, bool) and value == 0)


_BOOT_AUDIT: Optional[Dict[str, Any]] = None
_BOOT_GENERATION = 0  # bumped by each reset, so a check still running when one happens drops its result
_BOOT_LOCK = threading.Lock()


def boot_generation() -> int:
    """The reset generation a boot check starts in (protected_routes submits it with the job)."""
    with _BOOT_LOCK:
        return _BOOT_GENERATION


def run_boot_check(generation: int) -> None:
    """The boot check (standards §5: a background job, submitted by protected_routes.check_audit_log_at_boot). Its
    result goes to the boot state, and a failed check or a warning to the logger, unless a reset happened since
    `generation` (a check overtaken by a reset says nothing)."""
    global _BOOT_AUDIT
    try:
        report = verify_audit_log()
    except Exception as exc:
        report = {"ok": False, "lines": 0, "unverified": 0, "problems": [{"problem": "check_failed", "error": str(exc)}]}
    with _BOOT_LOCK:
        if generation != _BOOT_GENERATION:
            return
        _BOOT_AUDIT = {
            "ok": report["ok"], "lines": report.get("lines", 0), "unverified": report.get("unverified", 0),
            "problems": sorted({p["problem"] for p in report["problems"]}), "warnings": list(report.get("warnings", [])),
        }
        if not report["ok"]:  # logged under the lock, so a reset can't slip in between storing and logging
            _LOG.error("The protected-change audit log failed its check at boot: %s", json.dumps(report["problems"], default=str))
        elif report.get("warnings"):
            _LOG.warning("The protected-change audit log: %s (expected right after an install-key change).", ", ".join(report["warnings"]))


def boot_audit_summary() -> Dict[str, Any]:
    """The boot check's result ({'ok': None} before it has run), for the boot state."""
    with _BOOT_LOCK:
        summary = _BOOT_AUDIT
    if not summary:
        return {"ok": None, "lines": 0, "unverified": 0, "problems": [], "warnings": []}
    return {**summary, "problems": list(summary["problems"]), "warnings": list(summary.get("warnings", []))}


def reset_boot_audit() -> None:
    """Forgets the boot check's result, and any check still running (reset_kernel_state)."""
    global _BOOT_AUDIT, _BOOT_GENERATION
    with _BOOT_LOCK:
        _BOOT_AUDIT, _BOOT_GENERATION = None, _BOOT_GENERATION + 1


register_state_reset(reset_boot_audit)
