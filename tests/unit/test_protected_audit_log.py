"""
#48 and #47's barrier: the protected-change audit log is append-only and signed, and a protected write is on disk
before the call that made it returns.

The log is a series of segment files, each written whole but never past a size cap, so an event costs a bounded write.
Each line carries a sequence number and an HMAC chained from the line before, keyed with the install key; a sealed
head records the last line. A segment that can't be read is left exactly as it is and the log goes on in the next one.
"""
import contextlib
import io
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path
from unittest.mock import patch


import akasa.vfs as akasa_vfs
import insetu.cli as insetu_cli
import insetu.core.attestations as attestations
import insetu.core.protected_audit as protected_audit
import insetu.core.protected_changes as protected_changes
import insetu.core.system.protected_routes as protected_routes
from akasa.hooks import hooks as akasa_hooks
from insetu.core.sdk import execute_vfs_delete, execute_vfs_save, execution_frame, get_current_origin, reset_kernel_state, sync_vfs_barrier
from insetu.core.system.cli_commands import verify_audit_log_cli
from insetu.core.system.engine_system import TopologyResponse
from tests.unit.test_protected_changes import (
    CHANGED,
    CLI_URI,
    ORIGINAL,
    SHADOW_URI,
    _ProtectedCase,
    audit_log_files,
    audit_log_lines,
)

LOGGER = "insetu.core.protected_audit"


@contextlib.contextmanager
def captured_errors():
    """Collects the module's ERROR records without failing when there are none (unlike assertLogs)."""
    records = []
    handler = logging.Handler(logging.ERROR)
    handler.emit = records.append
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    try:
        yield records
    finally:
        logger.removeHandler(handler)


def _events(count, prefix="e"):
    for i in range(count):
        protected_audit.audit(f"{prefix}{i}", {"id": f"pc_{i:012x}", "filepath": CLI_URI, "action": "save"})
    sync_vfs_barrier("default")


class TestTheLogOnlyGrows(_ProtectedCase):
    """Each event adds one line; no event rewrites more than a segment; a log that can't be read is never shortened."""

    def test_each_event_adds_one_line_and_no_write_exceeds_the_segment_cap(self):
        """Fails on 0.49.0: every event rewrites the whole log, so the writes grow past the cap."""
        cap = 2048
        sizes = []
        real_write = protected_audit._write_audit_file

        def record(path, content):
            if path.parent.name == "audit" and path.suffix == ".jsonl":
                sizes.append(len((content or "").encode("utf-8")))
            return real_write(path, content)

        with patch.object(protected_audit, "AUDIT_SEGMENT_MAX_BYTES", cap), patch.object(protected_audit, "_write_audit_file", side_effect=record):
            _events(40)
        self.assertEqual([line["event"] for line in audit_log_lines(self.control_dir)], [f"e{i}" for i in range(40)])
        self.assertEqual(len(sizes), 40)
        self.assertLessEqual(max(sizes), cap, f"an audit write rewrote {max(sizes)} bytes; the cap is {cap}")
        self.assertGreater(len(audit_log_files(self.control_dir)), 1, "40 events of this size fill more than one segment")

    def test_a_log_that_cannot_be_read_is_never_shortened(self):
        """Fails on 0.49.0: an unreadable log reads as empty, and the next event replaces it with one line."""
        _events(3)
        [current] = audit_log_files(self.control_dir)
        current.write_bytes(current.read_bytes() + b'{"event": "torn \xff"}\n')  # not UTF-8: the VFS can no longer read it
        before = current.read_bytes()
        with captured_errors() as records:
            _events(1, prefix="after")
        self.assertEqual(current.read_bytes(), before, "the unreadable segment was changed")
        self.assertTrue(any(current.name in r.getMessage() for r in records), [r.getMessage() for r in records])
        self.assertEqual([line["event"] for line in audit_log_lines(self.control_dir)], ["after0"], "the event went to a new segment")
        report = protected_audit.verify_audit_log()
        self.assertFalse(report["ok"])
        self.assertIn(("unreadable_segment", current.name), [(p["problem"], p.get("file")) for p in report["problems"]])

    def test_a_failed_audit_write_goes_to_the_logger_with_the_entry(self):
        """Fails on 0.49.0: a failed write is only printed."""
        out = io.StringIO()
        with patch.object(protected_audit, "_write_audit_file", side_effect=OSError("disk full")), contextlib.redirect_stdout(out):
            with self.assertLogs(LOGGER, "ERROR") as logs:
                protected_audit.audit("probe_event", {"id": "pc_000000000001", "filepath": CLI_URI})
        joined = "\n".join(logs.output)
        self.assertIn("disk full", joined)
        self.assertIn("probe_event", joined, "the entry travels with the report, so the event is not lost")
        self.assertNotIn("Could not write the audit log", out.getvalue())


    def test_a_failed_background_audit_write_reaches_the_logger(self):
        """Fails on the first pc48 tree: the write is queued and fails on the commit thread, which _audit never sees."""
        def fail_audit(path, *args, **kwargs):
            if "/audit/protected_changes." in str(path) and str(path).endswith(".jsonl"):
                raise OSError("disk full")
            return real(path, *args, **kwargs)

        real = akasa_vfs.atomic_write_text
        with patch.object(akasa_vfs, "atomic_write_text", side_effect=fail_audit), captured_errors() as records:
            protected_audit.audit("probe_event", {"id": "pc_000000000002", "filepath": CLI_URI})
        joined = "\n".join(r.getMessage() for r in records)
        self.assertIn("disk full", joined)
        self.assertIn("probe_event", joined)

    def test_an_unreadable_unchained_log_does_not_stop_the_audit(self):
        """Fails on the first pc48 tree: every event fails while the old protected_changes.jsonl can't be read."""
        legacy = protected_audit.audit_dir() / protected_audit.AUDIT_FILENAME
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text('{"event": "old"}\n', encoding="utf-8")
        real = Path.read_bytes

        def unreadable(path):
            if path.name == protected_audit.AUDIT_FILENAME:
                raise OSError("permission denied")
            return real(path)

        with patch.object(Path, "read_bytes", unreadable), captured_errors() as records:
            _events(2)
            report = protected_audit.verify_audit_log()
        chained = [line for line in audit_log_lines(self.control_dir) if "seq" in line]
        self.assertEqual([line["event"] for line in chained], ["e0", "e1"])
        self.assertTrue(records, "the unreadable old log is reported")
        self.assertIn("legacy_unreadable", {p["problem"] for p in report["problems"]})

    def test_the_unchained_log_is_pinned_by_the_first_chained_line(self):
        """Guard on the first pc48 tree (pinning existed, untested); the edit check is new."""
        legacy = protected_audit.audit_dir() / protected_audit.AUDIT_FILENAME
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text('{"event": "old"}\n', encoding="utf-8")
        _events(2)
        self.assertTrue(protected_audit.verify_audit_log()["ok"])
        legacy.write_text('{"event": "rewritten"}\n', encoding="utf-8")
        self.assertIn(("chain_start_mismatch", 1), {(p["problem"], p.get("seq")) for p in protected_audit.verify_audit_log()["problems"]})

    def test_a_segment_past_the_six_digit_names_is_still_a_segment(self):
        """Fails on the first pc48 tree: the name pattern matched exactly six digits."""
        folder = protected_audit.audit_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "protected_changes.1000000.jsonl").write_text("", encoding="utf-8")
        self.assertEqual(protected_audit._segment_indices(), [1000000])

    def test_a_line_whose_seq_is_a_boolean_is_not_a_chained_line(self):
        """Fails on the first pc48 tree: JSON true passed isinstance(..., int)."""
        self.assertIsNone(protected_audit._last_line('{"seq": true, "mac": "x"}\n'))


class TestTheLogIsSigned(_ProtectedCase):
    """Lines are chained with the install key: edits, deletions, truncation and a changed key all show in the check."""

    def _rewrite_lines(self, edit):
        """Applies edit(list of raw lines) to the single segment on disk, as someone with file access could."""
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        segment.write_text("".join(edit(lines)), encoding="utf-8")
        akasa_vfs.evict_vfs_cache(segment.as_posix())

    def _signed_events(self, count, prefix="e"):
        _events(count, prefix=prefix)
        unsigned = [line for line in audit_log_lines(self.control_dir) if "mac" not in line]
        self.assertEqual(unsigned, [], "the log is not signed")

    def _problems(self):
        return {(p["problem"], p.get("seq")) for p in protected_audit.verify_audit_log()["problems"]}

    def test_every_line_is_chained_and_an_untouched_log_verifies(self):
        """Fails on 0.49.0: lines carry no sequence number or MAC."""
        _events(5)
        lines = audit_log_lines(self.control_dir)
        for line in lines:
            self.assertTrue({"seq", "prev", "mac", "key_id"} <= set(line), f"line without its chain fields: {line}")
        self.assertEqual([line["seq"] for line in lines], [1, 2, 3, 4, 5])
        self.assertEqual([line["prev"] for line in lines[1:]], [line["mac"] for line in lines[:-1]])
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["lines"], report["verified"], report["unverified"]), (5, 5, 0))

    def test_an_edited_line_is_found(self):
        self._signed_events(5)

        def edit(lines):
            entry = json.loads(lines[2])
            entry["event"] = "something_else"
            lines[2] = json.dumps(entry, sort_keys=True) + "\n"
            return lines

        self._rewrite_lines(edit)
        self.assertIn(("mac_mismatch", 3), self._problems())

    def test_a_deleted_line_is_found(self):
        self._signed_events(5)
        self._rewrite_lines(lambda lines: lines[:2] + lines[3:])
        self.assertIn(("sequence_gap", 4), self._problems())

    def test_lines_cut_off_the_end_are_found(self):
        self._signed_events(5)
        self._rewrite_lines(lambda lines: lines[:3])
        self.assertIn(("truncated", 3), self._problems())

    def test_a_new_install_key_starts_a_new_signer_and_the_older_lines_are_reported_unverified(self):
        self._signed_events(3)
        key_file = Path(os.environ["INSETU_INSTALL_KEY_DIR"]) / "install.key"
        key_file.write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        _events(1, prefix="after_key")
        lines = audit_log_lines(self.control_dir)
        self.assertNotEqual(lines[2]["key_id"], lines[3]["key_id"])
        self.assertEqual(lines[3]["prev"], lines[2]["mac"], "the chain continues across the key change")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["verified"], report["unverified"]), (1, 3))
        self.assertEqual(report["key_changed_at"], [4])

    def _forge_key_id(self, index):
        def edit(lines):
            entry = json.loads(lines[index])
            entry["event"], entry["key_id"] = "FORGED", "0000000000000000"
            lines[index] = json.dumps(entry, sort_keys=True) + "\n"
            return lines
        self._rewrite_lines(edit)

    def test_a_forged_key_id_on_the_first_line_is_found(self):
        """Fails on the first pc48 tree: a line under an unknown key was counted unverified and passed (x2 C1, x1 F-01)."""
        self._signed_events(5)
        self._forge_key_id(0)
        self.assertIn(("key_id_mismatch", 2), self._problems())

    def test_a_forged_key_id_on_a_middle_line_is_found(self):
        """Fails on the first pc48 tree (x2 C1, x1 F-01)."""
        self._signed_events(5)
        self._forge_key_id(2)
        self.assertTrue({("key_reverted", 3), ("key_id_mismatch", 4)} <= self._problems())

    def test_a_forged_key_id_on_the_last_line_is_found(self):
        """Fails on the first pc48 tree (x2 C1, x1 F-01)."""
        self._signed_events(5)
        self._forge_key_id(4)
        self.assertTrue({("key_reverted", 5), ("head_mismatch", 5)} <= self._problems())

    def test_a_forged_trailing_line_is_found(self):
        """Fails on the first pc48 tree: it rode the 'head one behind' allowance (x1 F-02)."""
        self._signed_events(3)
        last = audit_log_lines(self.control_dir)[-1]
        forged = {"event": "FORGED", "seq": last["seq"] + 1, "prev": last["mac"], "prev_key_id": last["key_id"],
                  "key_id": "0000000000000000", "mac": "ab" * 32}
        self._rewrite_lines(lambda lines: lines + [json.dumps(forged, sort_keys=True) + "\n"])
        report = protected_audit.verify_audit_log()
        self.assertFalse(report["ok"])
        self.assertFalse(report["head_behind"])

    def test_a_cut_log_stays_cut_after_the_next_event(self):
        """Fails on the first pc48 tree: the next event chained from the cut tail and resealed the head (x1 F-03)."""
        self._signed_events(5)
        self._rewrite_lines(lambda lines: lines[:3])
        with captured_errors() as records:
            _events(1, prefix="later")
        self.assertTrue(records, "the writer reports the cut it found")
        self.assertIn(("sequence_gap", 6), self._problems())

    def test_a_new_key_before_any_new_event_is_not_tampering(self):
        """Fails on the first pc48 tree: the head sealed under the earlier key read as head_invalid (x3 #1)."""
        self._signed_events(3)
        key_file = Path(os.environ["INSETU_INSTALL_KEY_DIR"]) / "install.key"
        key_file.write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["verified"], report["unverified"], report["head_unverified"]), (0, 3, True))

    def test_the_head_is_checked(self):
        """Partly fails on the first pc48 tree: the head's segment was never compared (x2 M12)."""
        self._signed_events(3)
        head_path = protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME
        original = head_path.read_text(encoding="utf-8")
        head = json.loads(original)
        head["segment"] = "protected_changes.000009.jsonl"
        head["seal"] = attestations.install_mac(head, exclude="seal", purpose=protected_audit.HEAD_MAC_PURPOSE)
        seen = {}
        for label, text in (
            ("missing", None),
            ("unsealed", original.replace('"seq": 3', '"seq": 2')),
            ("other segment", json.dumps(head)),
        ):
            if text is None:
                head_path.unlink()
            else:
                head_path.write_text(text, encoding="utf-8")
            akasa_vfs.evict_vfs_cache(head_path.as_posix())
            seen[label] = {p["problem"] for p in protected_audit.verify_audit_log()["problems"]}
        self.assertEqual(
            {label: expected in seen[label] for label, expected in (("missing", "head_missing"), ("unsealed", "head_invalid"), ("other segment", "head_mismatch"))},
            {"missing": True, "unsealed": True, "other segment": True}, seen)

    def test_a_crash_before_the_head_update_reads_as_one_behind(self):
        """Fails on the first pc48 tree for the first line: a missing head read as head_missing (x1 F-09). (Changed in
        the kit-4 round: the log is born with a genesis head, so the crash is before the head that follows the line.)"""
        real = protected_audit._write_audit_file

        def no_head(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME and json.loads(content)["seq"] > 0:
                raise OSError("crashed before the head")
            return real(path, content)

        results = {}
        for count in (1, 3):
            for path in audit_log_files(self.control_dir) + [protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME]:
                if path.exists():
                    path.unlink()
                    akasa_vfs.evict_vfs_cache(path.as_posix())
            _events(count - 1)
            with patch.object(protected_audit, "_write_audit_file", side_effect=no_head), captured_errors():
                _events(1, prefix="last")
            report = protected_audit.verify_audit_log()
            results[count] = (report["ok"], report.get("head_behind"), [p["problem"] for p in report["problems"]])
        self.assertEqual(results, {1: (True, True, []), 3: (True, True, [])})

    def test_a_clean_report_always_says_whether_the_head_is_behind(self):
        """Fails on the first pc48 tree: head_behind appeared only when true (x2 L19)."""
        _events(2)
        self.assertIs(protected_audit.verify_audit_log()["head_behind"], False)

    def test_an_audit_mac_is_not_an_approval_seal(self):
        """Fails on the first pc48 tree: a line's mac equalled the attestation seal of the same body (x2 M11)."""
        self._signed_events(1)
        [line] = audit_log_lines(self.control_dir)
        body = {k: v for k, v in line.items() if k != "mac"}
        self.assertNotEqual(line["mac"], attestations._seal_of(body, attestations._install_key(create=False)))

    def test_the_check_waits_for_a_write_in_progress(self):
        """Fails on the first pc48 tree: verify did not take the module's lock (x2 M7)."""
        _events(2)
        held, release = threading.Event(), threading.Event()

        def hold():
            with protected_audit._LOCK:
                held.set()
                release.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        held.wait(5)
        checker = threading.Thread(target=protected_audit.verify_audit_log)
        checker.start()
        checker.join(0.3)
        still_waiting = checker.is_alive()
        release.set()
        holder.join(5)
        checker.join(5)
        self.assertTrue(still_waiting, "verify ran while a writer held the lock")

    def test_the_install_key_is_created_by_insetu_not_by_the_calling_machine(self):
        """Fails on the first pc48 tree: an MCP proposal created the key under origin 'mcp' (x1 F-08; the user's call)."""
        origins = []
        real = attestations._install_key

        def spy(create):
            key = real(False)
            if key is None and create:
                origins.append(get_current_origin())
            return real(create)

        with patch.object(attestations, "_install_key", side_effect=spy):
            self._propose(origin="mcp")
        self.assertEqual(origins[:1], ["system"])

    def test_lines_record_the_origin_class_of_whoever_proposed_and_whoever_acted(self):
        """Fails on 0.49.0: lines record the origin but not its class."""
        change_id = self._propose(origin="mcp")
        with execution_frame(transport="HTTP", origin="ui"):
            protected_changes.discard(change_id)
        sync_vfs_barrier("default")
        discarded = [line for line in audit_log_lines(self.control_dir) if line["event"] == "discarded"][-1]
        self.assertEqual((discarded["proposed_by"]["origin"], discarded["proposed_by"]["origin_class"]), ("mcp", "machine"))
        self.assertEqual((discarded["actor"]["origin"], discarded["actor"]["origin_class"]), ("ui", "human"))


class TestWritesLandBeforeReturning(_ProtectedCase):
    """#47's barrier: a confirmed or editor write is on disk when the call returns, and a write that failed is not reported done."""

    def _slow_writes(self, delay=0.5):
        real = akasa_vfs.atomic_write_text

        def slow(path, content, *args, **kwargs):
            if str(path).endswith("cli.py"):
                time.sleep(delay)
            return real(path, content, *args, **kwargs)

        return patch.object(akasa_vfs, "atomic_write_text", side_effect=slow)

    def _failing_writes(self):
        real = akasa_vfs.atomic_write_text

        def fail(path, content, *args, **kwargs):
            if str(path).endswith("cli.py"):
                raise OSError("simulated disk failure")
            return real(path, content, *args, **kwargs)

        return patch.object(akasa_vfs, "atomic_write_text", side_effect=fail)

    def test_an_editor_save_is_on_disk_when_it_returns(self):
        """Fails on 0.49.0: the save returns as soon as the write is queued."""
        with self._slow_writes(), execution_frame(transport="HTTP", origin="ui"):
            body, status = protected_changes.save_from_editor("default", CLI_URI, CHANGED)
            on_disk = self.cli.read_text(encoding="utf-8")  # no barrier here: what a restart would see now
        self.assertEqual((body["status"], status), ("accepted", 202), body)
        self.assertEqual(on_disk, CHANGED)

    def test_an_editor_save_whose_write_fails_is_not_accepted(self):
        """Fails on 0.49.0: the failure happens in the background, after 'accepted' was returned."""
        with self._failing_writes(), execution_frame(transport="HTTP", origin="ui"):
            body, status = protected_changes.save_from_editor("default", CLI_URI, CHANGED)
        self.assertEqual(status, 500, body)
        self.assertEqual(self._cli_text(), ORIGINAL)
        self.assertIn("write_failed", self._audit_events())

    def test_a_confirm_whose_write_fails_is_not_confirmed_and_stays_pending(self):
        """Fails on 0.49.0: confirm waits for the queue, but reports 'confirmed' although nothing was written."""
        change_id = self._propose()
        with self._failing_writes(), execution_frame(transport="HTTP", origin="ui"):
            body, status = protected_changes.confirm(change_id, protected_changes.content_hash(CHANGED))
        self.assertEqual(status, 500, body)
        self.assertEqual(self._cli_text(), ORIGINAL)
        self.assertEqual([c["id"] for c in protected_changes.list_pending()], [change_id], "the change can be confirmed again")
        self.assertEqual(self._audit_events(), ["proposed", "write_failed"])

    def test_a_confirmed_delete_that_fails_is_not_confirmed(self):
        """Fails on 0.49.0: a failed delete leaves its tombstone in the VFS, so the file looks deleted while it is on disk."""
        shadow = self.cli.parent / "__pycache__" / "cli.cpython-313.pyc"
        shadow.parent.mkdir()
        shadow.write_text("stale bytecode", encoding="utf-8")
        with execution_frame(origin="routine"):
            change_id = execute_vfs_delete("default", SHADOW_URI)[0]["change_id"]
        real_remove = os.remove

        def fail(path, *args, **kwargs):
            if str(path).endswith(".pyc"):
                raise OSError("simulated disk failure")
            return real_remove(path, *args, **kwargs)

        with patch.object(akasa_vfs.os, "remove", side_effect=fail), execution_frame(transport="HTTP", origin="ui"):
            body, status = protected_changes.confirm(change_id, protected_changes.DELETE)
        self.assertEqual(status, 500, body)
        self.assertTrue(shadow.exists())
        self.assertEqual([c["id"] for c in protected_changes.list_pending()], [change_id])
        with execution_frame(transport="HTTP", origin="ui"):  # the retry the pending record promises (x2 H3, x1 F-05)
            body, status = protected_changes.confirm(change_id, protected_changes.DELETE)
        self.assertEqual(status, 200, body)
        self.assertFalse(shadow.exists())


class TestTheCheckRuns(_ProtectedCase):
    """verify_audit_log() runs from the CLI (insetu audit verify) and at boot (the user's call, 12-12)."""

    def test_the_cli_command_reports_and_exits_non_zero_on_a_problem(self):
        """Fails on the first pc48 tree: there is no command."""
        _events(3)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(verify_audit_log_cli(self.root.as_posix()), 0)
        self.assertIn("3 lines", out.getvalue())
        [segment] = audit_log_files(self.control_dir)
        segment.write_text("".join(segment.read_text(encoding="utf-8").splitlines(keepends=True)[:2]), encoding="utf-8")
        akasa_vfs.evict_vfs_cache(segment.as_posix())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(verify_audit_log_cli(self.root.as_posix()), 1)
        self.assertIn("truncated", out.getvalue())

    def test_boot_checks_the_log_and_keeps_the_result(self):
        """Fails on the first pc48 tree: nothing runs the check at boot. (Changed in the kit-3 and kit-4 rounds: the
        check is a background job submitted at boot; the test runs the job's body.)"""
        callbacks = [cb for _, cb in akasa_hooks._hooks.get("system_boot", [])]
        self.assertIn(protected_routes.check_audit_log_at_boot, callbacks)
        self._signed_events_for_boot()
        with captured_errors() as records:
            protected_audit.run_boot_check(protected_audit.boot_generation())
        summary = protected_audit.boot_audit_summary()
        self.assertFalse(summary["ok"])
        self.assertIn("truncated", summary["problems"])
        self.assertTrue(records, "a failed check is logged")

    def _signed_events_for_boot(self):
        _events(3)
        [segment] = audit_log_files(self.control_dir)
        segment.write_text("".join(segment.read_text(encoding="utf-8").splitlines(keepends=True)[:2]), encoding="utf-8")
        akasa_vfs.evict_vfs_cache(segment.as_posix())


class TestBlindRoundThree(_ProtectedCase):
    """Fixes from the insetu blind round on kit 3 (pc48 x22 to x24). Each fails on the tree before it for the reason in
    its docstring."""

    def _head_path(self):
        return protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME

    def _write(self, path, text):
        Path(path).write_text(text, encoding="utf-8")
        akasa_vfs.evict_vfs_cache(Path(path).as_posix())

    def _problems(self):
        return {p["problem"] for p in protected_audit.verify_audit_log()["problems"]}

    def test_a_failed_segment_write_leaves_the_head_alone(self):
        """Fails: the head was queued before the segment write was confirmed, so a failed segment write with a head that
        landed left the head ahead of the log (a false 'truncated', and the next line chained to a lost one)."""
        _events(2)
        head_before = self._head_path().read_text(encoding="utf-8")
        real = akasa_vfs.atomic_write_text

        def fail_segment(path, *args, **kwargs):
            if "/audit/protected_changes." in str(path) and str(path).endswith(".jsonl"):
                raise OSError("disk full")
            return real(path, *args, **kwargs)

        with patch.object(akasa_vfs, "atomic_write_text", side_effect=fail_segment), captured_errors():
            protected_audit.audit("lost", {"id": "pc_000000000009", "filepath": CLI_URI})
        sync_vfs_barrier("default")
        self.assertEqual(self._head_path().read_text(encoding="utf-8"), head_before)
        _events(1, prefix="next")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertEqual([line["seq"] for line in audit_log_lines(self.control_dir)], [1, 2, 3])

    def test_the_chain_starts_at_line_one(self):
        """Fails: the chain start never checked seq == 1, and _is_seq accepted 0 and negative numbers. (Lines signed by
        an earlier key can't be checked, so line 1 is deleted and the genesis pin moved onto line 2 without a MAC
        failing.)"""
        _events(3)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        first = json.loads(lines[1])
        first["prev"] = json.loads(lines[0])["prev"]  # the genesis pin, moved onto line 2
        self._write(segment, json.dumps(first, sort_keys=True) + "\n" + lines[2])
        self.assertIn("chain_start_mismatch", self._problems())
        self.assertFalse(protected_audit._is_seq(0))
        self.assertFalse(protected_audit._is_seq(-3))

    def test_a_corrupt_head_is_invalid_not_missing(self):
        """Fails: a head.json that isn't JSON read as missing, so a one-line log with a corrupt head passed."""
        _events(1)
        self._write(self._head_path(), "{not json")
        problems = self._problems()
        self.assertIn("head_invalid", problems)
        self.assertNotIn("head_missing", problems)

    def test_a_head_from_an_earlier_key_is_still_compared(self):
        """Fails: a head sealed by an earlier key skipped every comparison, so lines cut off the end after a key change
        passed."""
        _events(3)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        [segment] = audit_log_files(self.control_dir)
        self._write(segment, "".join(segment.read_text(encoding="utf-8").splitlines(keepends=True)[:2]))
        self.assertIn("truncated", self._problems())

    def test_one_behind_must_name_the_same_segment(self):
        """Fails: 'one behind' compared seq and mac but not the segment the head names."""
        _events(3)
        head = json.loads(self._head_path().read_text(encoding="utf-8"))
        lines = audit_log_lines(self.control_dir)
        head.update(seq=lines[1]["seq"], mac=lines[1]["mac"], segment="protected_changes.000007.jsonl")
        head["seal"] = attestations.install_mac(head, exclude="seal", purpose=protected_audit.HEAD_MAC_PURPOSE)
        self._write(self._head_path(), json.dumps(head))
        report = protected_audit.verify_audit_log()
        self.assertFalse(report["head_behind"])
        self.assertIn("head_mismatch", {p["problem"] for p in report["problems"]})

    def test_an_unreadable_last_segment_is_not_called_a_cut(self):
        """Fails: after skipping an unreadable segment, the writer also logged 'lines were removed', and chained from a
        head one behind an earlier readable segment, so two lines shared a seq."""
        _events(2)
        real = protected_audit._write_audit_file

        def no_head(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME:
                raise OSError("crashed before the head")
            return real(path, content)

        with patch.object(protected_audit, "_write_audit_file", side_effect=no_head), captured_errors():
            _events(1, prefix="behind")  # segment 1 ends at 3; the head stays at 2
        second = protected_audit.audit_segment_path(2)
        second.write_bytes(b'{"seq": 4, "mac": "x", "event": "torn \xff"}\n')
        akasa_vfs.evict_vfs_cache(second.as_posix())
        with captured_errors() as records:
            _events(1, prefix="after")
        messages = [r.getMessage() for r in records]
        self.assertFalse(any("lines were removed" in m for m in messages), messages)
        seqs = [line["seq"] for line in audit_log_lines(self.control_dir) if isinstance(line.get("seq"), int)]
        self.assertEqual(len(seqs), len(set(seqs)), seqs)

    def test_a_corrupt_segment_does_not_hide_the_ones_before_it(self):
        """Fails: _last_readable_line stopped at a segment of valid UTF-8 that isn't a chained line."""
        _events(2)
        corrupt = protected_audit.audit_segment_path(2)
        self._write(corrupt, "not json at all\n")
        last = protected_audit._last_readable_line(3)
        self.assertEqual(last and last["seq"], 2)

    def test_differently_padded_names_are_one_segment(self):
        """Fails: protected_changes.000001.jsonl and protected_changes.0000001.jsonl gave index 1 twice."""
        _events(1)
        [segment] = audit_log_files(self.control_dir)
        (segment.parent / "protected_changes.0000001.jsonl").write_text("", encoding="utf-8")
        indices = protected_audit._segment_indices()
        self.assertEqual(len(indices), len(set(indices)), indices)

    def test_a_deleted_log_with_its_head_left_is_logged_as_a_cut(self):
        """Fails: with every segment deleted and the head left, the writer chained from the head without saying so."""
        _events(2)
        for path in audit_log_files(self.control_dir):
            path.unlink()
            akasa_vfs.evict_vfs_cache(path.as_posix())
        with captured_errors() as records:
            _events(1, prefix="after")
        self.assertTrue(any("lines were removed" in r.getMessage() for r in records))

    def test_extra_fields_cannot_overwrite_the_core_ones(self):
        """Fails: audit(**extra) was unpacked after the core fields, so event= or actor= in extra replaced them."""
        protected_audit.audit("real_event", {"id": "pc_000000000010", "filepath": CLI_URI}, actor={"origin": "forged"}, at=0)
        sync_vfs_barrier("default")
        [line] = audit_log_lines(self.control_dir)
        self.assertEqual(line["event"], "real_event")
        self.assertNotEqual(line["actor"].get("origin"), "forged")
        self.assertNotEqual(line["at"], 0)

    def test_a_log_where_nothing_verifies_is_warned_about(self):
        """Fails: a non-empty log with no line under the current key read as a plain ok (the person's call: a warning,
        exit 0, since a real key change looks the same until the next event)."""
        _events(2)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertIn("no_verified_lines", report.get("warnings", []))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(verify_audit_log_cli(self.root.as_posix()), 0)
        self.assertIn("No line verifies", out.getvalue())
        self.assertIn("earlier install key", out.getvalue())

    def test_the_boot_check_runs_off_the_boot_path(self):
        """Fails: check_audit_log_at_boot verified every segment synchronously inside system_boot (standards §5).
        (Changed in the kit-4 round: §5 asks for submit_immediate_job, so boot submits a job and does no checking.)"""
        submitted = []

        class _Jobs:
            def submit(self, task_name, **kwargs):
                submitted.append((task_name, kwargs))
                return "job_1"

        class _Ctx:
            jobs = _Jobs()

        with patch.object(protected_routes.system_bp, "get_context", return_value=_Ctx()), \
                patch.object(protected_audit, "verify_audit_log", side_effect=AssertionError("checked on the boot path")):
            protected_routes.check_audit_log_at_boot()
        self.assertEqual([name for name, _ in submitted], ["audit_boot_check"])

    def test_a_kernel_reset_forgets_the_boot_check(self):
        """Fails: _BOOT_AUDIT survived reset_kernel_state, and the summary shared its problems list."""
        protected_audit._BOOT_AUDIT = {"ok": False, "lines": 1, "unverified": 0, "problems": ["truncated"]}
        summary = protected_audit.boot_audit_summary()
        summary["problems"].append("mutated")
        self.assertEqual(protected_audit._BOOT_AUDIT["problems"], ["truncated"])
        reset_kernel_state()
        self.assertIsNone(protected_audit.boot_audit_summary()["ok"])

    def test_the_cli_refuses_anything_after_verify(self):
        """Fails: `insetu audit verify --whatever` ran the check, ignoring the rest."""
        with patch.object(insetu_cli.sys, "argv", ["insetu", "audit", "verify", "--json"]), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            insetu_cli.main()
        self.assertEqual(caught.exception.code, 1)

    def test_the_topology_contract_names_the_audit_summary(self):
        """Fails: api_system_topology returned audit_log but TopologyResponse didn't declare it."""
        self.assertIn("audit_log", TopologyResponse.__annotations__)


class TestBlindRoundThreeChecks(_ProtectedCase):
    """Regressions the fresh-agent checks found in the kit-3 fix round (Fable and Opus); each fails on that round's
    first pass for the reason in its docstring."""

    def _no_head(self):
        real = protected_audit._write_audit_file

        def no_head(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME:
                raise OSError("crashed before the head")
            return real(path, content)

        return patch.object(protected_audit, "_write_audit_file", side_effect=no_head)

    def test_a_crash_then_a_key_change_is_not_tampering(self):
        """Fails on the first pass: a head one behind after a crash, then a new install key, read as head_mismatch
        (one behind required the last line to verify, which an earlier key's line never does)."""
        _events(2)
        with self._no_head(), captured_errors():
            _events(1, prefix="last")
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["head_behind"])

    def test_a_head_several_lines_behind_its_verified_lines_is_behind_not_tampered(self):
        """Fails on the first pass: two writes in a row whose heads didn't land (a slow queue's timeout, now that the
        head waits for its line) left the head two behind, read as head_mismatch though every line verifies."""
        _events(2)
        with self._no_head(), captured_errors():
            _events(2, prefix="late")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["head_behind"])

    def test_a_boot_check_finishing_after_a_reset_is_forgotten(self):
        """Fails on the first pass: a boot check still running when reset_kernel_state ran wrote its result after it."""
        _events(1)
        release = threading.Event()
        real = protected_audit.verify_audit_log

        def slow():
            release.wait(5)
            return real()

        generation = protected_audit.boot_generation()
        with patch.object(protected_audit, "verify_audit_log", side_effect=slow):
            worker = threading.Thread(target=protected_audit.run_boot_check, args=(generation,))
            worker.start()
            reset_kernel_state()
            release.set()
            worker.join(5)
        self.assertIsNone(protected_audit.boot_audit_summary()["ok"])


class TestBlindRoundThreeWrites(_ProtectedCase):
    """The write path's fixes from the same round."""

    def test_a_failed_write_does_not_send_its_paths_to_the_client(self):
        """Fails: _guarded_write put str(VFSWriteError), with physical paths, in the 500 body (akasa's contract says
        that text is for logs)."""
        real = akasa_vfs.atomic_write_text

        def fail(path, content, *args, **kwargs):
            if str(path).endswith("cli.py"):
                raise OSError(f"simulated disk failure at {path}")
            return real(path, content, *args, **kwargs)

        with patch.object(akasa_vfs, "atomic_write_text", side_effect=fail), execution_frame(transport="HTTP", origin="ui"):
            body, status = protected_changes.save_from_editor("default", CLI_URI, CHANGED)
        self.assertEqual(status, 500)
        self.assertNotIn(self.root.as_posix(), json.dumps(body))
        self.assertNotIn("simulated disk failure", json.dumps(body))

    def test_a_confirmed_write_is_on_disk_when_confirm_returns(self):
        """Guard (passes on the round-3 tree; the review found confirm() had no slow-write test, only save_from_editor)."""
        change_id = self._propose()
        real = akasa_vfs.atomic_write_text

        def slow(path, content, *args, **kwargs):
            if str(path).endswith("cli.py"):
                time.sleep(0.5)
            return real(path, content, *args, **kwargs)

        with patch.object(akasa_vfs, "atomic_write_text", side_effect=slow), execution_frame(transport="HTTP", origin="ui"):
            body, status = protected_changes.confirm(change_id, protected_changes.content_hash(CHANGED))
            on_disk = self.cli.read_text(encoding="utf-8")
        self.assertEqual(status, 200, body)
        self.assertEqual(on_disk, CHANGED)


class TestBlindRoundFour(_ProtectedCase):
    """Fixes from the insetu blind round on kit 4 (pc48 x25 to x27). Each fails on the tree before it for the reason in
    its docstring."""

    def _head_path(self):
        return protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME

    def _write(self, path, text):
        Path(path).write_text(text, encoding="utf-8")
        akasa_vfs.evict_vfs_cache(Path(path).as_posix())

    def _problems(self):
        return {p["problem"] for p in protected_audit.verify_audit_log()["problems"]}

    def _no_head_for(self, seqs):
        real = protected_audit._write_audit_file

        def no_head(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME and json.loads(content)["seq"] in seqs:
                raise OSError("crashed before the head")
            return real(path, content)

        return patch.object(protected_audit, "_write_audit_file", side_effect=no_head)

    def test_the_log_is_born_with_a_head(self):
        """Fails: a crash before the very first head left a log with no head, and a missing head with one verified
        line read as fine, so deleting the head and every line but the first passed (x25 F1)."""
        with self._no_head_for({1}), captured_errors():
            _events(1)
        head = json.loads(self._head_path().read_text(encoding="utf-8"))
        self.assertEqual(head["seq"], 0, "a genesis head is sealed before line 1")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["head_behind"])
        _events(3, prefix="more")
        [segment] = audit_log_files(self.control_dir)
        self._write(segment, segment.read_text(encoding="utf-8").splitlines(keepends=True)[0])
        self._head_path().unlink()
        akasa_vfs.evict_vfs_cache(self._head_path().as_posix())
        self.assertIn("head_missing", self._problems())

    def test_a_crash_on_the_first_line_under_a_new_key_is_not_tampering(self):
        """Fails: a head sealed by the earlier key, one behind the first line under the new key, read as head_mismatch
        (x25 F2)."""
        _events(2)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        with self._no_head_for({3}), captured_errors():
            _events(1, prefix="first_new")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["head_behind"])

    def test_a_non_ascii_seal_or_mac_is_a_mismatch_not_a_crash(self):
        """Fails: hmac.compare_digest raised TypeError on a non-ASCII seal or mac, so verify crashed and every audit
        write failed reading the head (x25 F4)."""
        _events(2)
        head = json.loads(self._head_path().read_text(encoding="utf-8"))
        head["seal"] = "é" * 64
        self._write(self._head_path(), json.dumps(head))
        self.assertIn("head_invalid", self._problems())
        with captured_errors():
            _events(1, prefix="after")
        self.assertEqual(audit_log_lines(self.control_dir)[-1]["event"], "after0", "the writer still writes")
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        first = json.loads(lines[0])
        first["mac"] = "ü" * 64
        self._write(segment, json.dumps(first, sort_keys=True) + "\n" + "".join(lines[1:]))
        self.assertIn("mac_mismatch", self._problems())

    def test_only_canonical_names_are_segments(self):
        """Fails: protected_changes.0000001.jsonl deduped to segment 1 and read as protected_changes.000001.jsonl
        (x25 F5)."""
        _events(1)
        [segment] = audit_log_files(self.control_dir)
        segment.rename(segment.parent / "protected_changes.0000001.jsonl")
        akasa_vfs.evict_vfs_cache(segment.as_posix())
        self.assertEqual(protected_audit._segment_indices(), [], "a non-canonical name is not a segment")
        self.assertFalse(protected_audit.verify_audit_log()["ok"], "the log's only segment is gone")
        self.assertEqual(protected_audit._SEGMENT_NAME.match("protected_changes.1000000.jsonl").group(1), "1000000")
        self.assertIsNone(protected_audit._SEGMENT_NAME.match("protected_changes.000000.jsonl"), "segments start at 1 (x27)")

    def test_a_dropped_boot_check_logs_nothing(self):
        """Fails: a boot check overtaken by a reset still logged its stale failure (x25 F7)."""
        _events(2)
        [segment] = audit_log_files(self.control_dir)
        self._write(segment, segment.read_text(encoding="utf-8").splitlines(keepends=True)[0])
        stale = protected_audit.boot_generation()
        reset_kernel_state()
        with captured_errors() as records:
            protected_audit.run_boot_check(stale)
        self.assertEqual(records, [])
        self.assertIsNone(protected_audit.boot_audit_summary()["ok"])

    def test_the_boot_summary_keeps_the_warning(self):
        """Fails: the boot summary dropped no_verified_lines, so a relabelled log said nothing at boot (x25 F9)."""
        _events(2)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        protected_audit.run_boot_check(protected_audit.boot_generation())
        self.assertEqual(protected_audit.boot_audit_summary().get("warnings"), ["no_verified_lines"])

    def test_a_purpose_label_cannot_contain_nul(self):
        """Fails: install_mac accepted a purpose with NUL, the separator between the label and the body."""
        with self.assertRaises(ValueError):
            attestations.install_mac({"a": 1}, exclude="mac", purpose="bad\x00label")

    def test_a_segment_of_only_whitespace_is_empty_not_unreadable(self):
        """Fails: a segment holding only whitespace logged 'can't be read' and was skipped."""
        _events(1)
        second = protected_audit.audit_segment_path(2)
        self._write(second, "   \n")
        with captured_errors() as records:
            _events(1, prefix="after")
        self.assertFalse(any("can't be read" in r.getMessage() for r in records), [r.getMessage() for r in records])

    def test_the_audit_files_are_protected_from_machines(self):
        """Guard (x26 M3 asked whether the segment and head names are covered, not only the old log's name): a machine's
        write to either is refused."""
        _events(1)
        for name in ("protected_changes.000001.jsonl", protected_audit.AUDIT_HEAD_FILENAME):
            path = (protected_audit.audit_dir() / name).as_posix()
            with execution_frame(origin="mcp"):
                body = execute_vfs_save("default", path, "forged", {"is_absolute_artifact": True})
            body = body[0] if isinstance(body, tuple) else body
            self.assertEqual(body.get("status"), "error", (name, body))

    def test_the_harness_resets_the_boot_check_between_tests(self):
        """Fails with the old harness (test_protected_changes._ProtectedCase reset through akasa.reset_state, which skips
        insetu's own resets), so a boot check's result carried into the next test (x26 L3); the fix is in the harness."""
        self.assertIsNone(protected_audit.boot_audit_summary()["ok"])
        protected_audit._BOOT_AUDIT = {"ok": False, "lines": 1, "unverified": 0, "problems": ["truncated"], "warnings": []}
        self.tearDown()
        self.setUp()
        self.assertIsNone(protected_audit.boot_audit_summary()["ok"])


class TestKitFourChecks(_ProtectedCase):
    """Fixes from the paired checks on the kit-4 fix round (pc48 ins6, Fable and Opus). Each fails on the round's first
    draft, the tree the checks read, for the reason in its docstring; the two forged-head tests pass on the kit-4 tree,
    which still had the stricter earlier-key rule."""

    def _head_path(self):
        return protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME

    def _write(self, path, text):
        Path(path).write_text(text, encoding="utf-8")
        akasa_vfs.evict_vfs_cache(Path(path).as_posix())

    def _problems(self):
        return {p["problem"] for p in protected_audit.verify_audit_log()["problems"]}

    def _cut_to(self, count):
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        self._write(segment, "".join(lines[:count]))
        return [json.loads(line) for line in lines[:count]]

    def test_a_hand_written_head_under_an_unknown_key_does_not_hide_a_cut(self):
        """Fails: a head under a made-up key_id, naming an earlier line (or written as a genesis head), made a log cut
        from 10 lines to 5 verify, with no key and no key change."""
        _events(10)
        kept = self._cut_to(5)
        self._write(self._head_path(), json.dumps({"seq": 3, "mac": kept[2]["mac"], "segment": "protected_changes.000001.jsonl", "key_id": "f" * 16, "seal": "x", "at": 0}))
        self.assertIn("head_mismatch", self._problems())
        self._write(self._head_path(), json.dumps({"seq": 0, "mac": kept[0]["prev"], "segment": None, "key_id": "f" * 16, "seal": "x", "at": 0}))
        self.assertIn("head_mismatch", self._problems())

    def test_an_earlier_key_head_covers_only_the_first_line_under_the_new_key(self):
        """Fails: after a real key change, an earlier-key head naming the last earlier-key line made a cut that kept
        several new-key lines verify; a crash leaves only the first new-key line past it."""
        _events(5)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        earlier_head = self._head_path().read_text(encoding="utf-8")
        _events(5, prefix="new")
        self._cut_to(8)
        self._write(self._head_path(), earlier_head)
        self.assertIn("head_mismatch", self._problems())

    def test_a_lone_surrogate_seal_or_mac_is_a_mismatch_not_a_crash(self):
        """Fails: encoding a lone surrogate ("\\ud800" in the JSON) raised UnicodeEncodeError, so verify crashed and the
        writer dropped the next event."""
        _events(2)
        head = json.loads(self._head_path().read_text(encoding="utf-8"))
        head["seal"] = "\ud800" * 64
        self._write(self._head_path(), json.dumps(head))
        self.assertIn("head_invalid", self._problems())
        with captured_errors():
            _events(1, prefix="after")
        self.assertEqual(audit_log_lines(self.control_dir)[-1]["event"], "after0", "the writer still writes")
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        first = json.loads(lines[0])
        first["mac"] = "\udfff" * 64
        self._write(segment, json.dumps(first, sort_keys=True) + "\n" + "".join(lines[1:]))
        self.assertIn("mac_mismatch", self._problems())

    def test_a_failed_genesis_head_does_not_lose_the_line(self):
        """Fails: when the genesis head couldn't be written, line 1 wasn't either, so every event reached only the
        logger and the log stayed empty."""
        real = protected_audit._write_audit_file

        def no_genesis(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME and json.loads(content)["seq"] == 0:
                raise OSError("no room for the head")
            return real(path, content)

        with patch.object(protected_audit, "_write_audit_file", side_effect=no_genesis), captured_errors() as records:
            _events(1)
        self.assertEqual([line["event"] for line in audit_log_lines(self.control_dir)], ["e0"])
        self.assertTrue(records, "the failed head is logged")
        self.assertTrue(protected_audit.verify_audit_log()["ok"], "line 1's own head landed")

    def test_a_segment_whose_existence_cannot_be_checked_is_unreadable(self):
        """Fails on the kit-4 tree (fixed in its round, untested there): when exists() itself fails, the segment reads as
        unreadable, never raises."""
        path = protected_audit.audit_segment_path(1)
        with patch.object(protected_audit, "_read_text", return_value=None), patch.object(Path, "exists", side_effect=PermissionError("no")):
            self.assertEqual(protected_audit._read_segment(path), ("unreadable", None))

    def test_the_cli_prints_the_key_warning_only_for_that_warning(self):
        """Fails on the kit-4 tree (fixed in its round, untested there): the CLI printed the no-verified-lines text for
        any warning."""
        report = {"ok": True, "lines": 1, "verified": 1, "unverified": 0, "problems": [], "head_behind": False,
                  "head_unverified": False, "warnings": ["some_other_warning"]}
        out = io.StringIO()
        with patch.object(protected_audit, "verify_audit_log", return_value=report), contextlib.redirect_stdout(out):
            verify_audit_log_cli(self.root.as_posix())
        self.assertNotIn("No line verifies", out.getvalue())


class TestBlindRoundFive(_ProtectedCase):
    """Fixes from the insetu blind round on kit 5 (pc48 x28 to x30). Each fails on the tree before it for the reason in
    its docstring."""

    def test_a_folder_whose_files_cannot_be_opened_does_not_hang_the_writer(self):
        """Fails: when every read in audit/ raises (the folder listable but not searchable, or an errored mount), the
        look for segments still in the write queue counted each unreadable name as present and never stopped, holding
        the audit lock (x29 F1)."""
        _events(1)
        done = threading.Event()

        def write():
            with captured_errors():
                _events(1, prefix="blocked")
            done.set()

        with patch.object(protected_audit, "_read_text", side_effect=PermissionError("not searchable")):
            thread = threading.Thread(target=write, daemon=True)
            thread.start()
            self.assertTrue(done.wait(5), "the audit writer hung")

    def test_a_segment_the_listing_missed_is_still_found(self):
        """Guard for the fix above: a segment the folder listing doesn't show yet (still in the write queue) but that
        reads back is still the one the next line follows."""
        with patch.object(protected_audit, "AUDIT_SEGMENT_MAX_BYTES", 2048):
            _events(12)
        indices = protected_audit._segment_indices()
        self.assertGreater(len(indices), 1)
        with patch.object(protected_audit, "_segment_indices", return_value=indices[:1]):
            index, _, last = protected_audit._audit_tail(100)
        self.assertEqual(index, indices[-1])
        self.assertEqual(last["seq"], 12)

    def test_a_head_that_cannot_be_read_is_never_overwritten(self):
        """Fails with the hang fix alone (on the tree before it, by the same hang): with reads failing for one event
        (writes working), the writer took the unreadable head for no head,
        restarted the chain in a new segment and resealed the head over the real one, so the log reported
        chain_restarted for good once reads came back (ins7 Opus S1)."""
        _events(3)
        head_before = (protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME).read_text(encoding="utf-8")
        with patch.object(protected_audit, "_read_text", side_effect=PermissionError("not searchable")), captured_errors() as records:
            _events(1, prefix="blind")
        self.assertTrue(records, "the entry goes to the logger")
        self.assertEqual((protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME).read_text(encoding="utf-8"), head_before)
        self.assertEqual(len(audit_log_files(self.control_dir)), 1, "no segment was started")
        _events(1, prefix="after")
        report = protected_audit.verify_audit_log()
        self.assertTrue(report["ok"], report)

    def test_an_unreadable_segment_the_listing_missed_is_never_overwritten(self):
        """Fails with the hang fix alone (the tree before it stepped past it): a segment on disk that the listing didn't
        show and that can't be read was overwritten once the one before it filled, so its lines were gone and verify read clean (ins7 Fable, a state the module can't make itself;
        the writer now refuses rather than trusting that)."""
        with patch.object(protected_audit, "AUDIT_SEGMENT_MAX_BYTES", 2048):
            _events(4)
        self.assertEqual(protected_audit._segment_indices(), [1], "segment 1 is full; the next line opens segment 2")
        missed = protected_audit.audit_segment_path(2)
        missed.write_bytes(b"\xff\xfe not text")
        akasa_vfs.evict_vfs_cache(missed.as_posix())
        with patch.object(protected_audit, "AUDIT_SEGMENT_MAX_BYTES", 2048), \
                patch.object(protected_audit, "_segment_indices", return_value=[1]), captured_errors() as records:
            _events(1, prefix="after")
        self.assertTrue(records, "the entry goes to the logger")
        self.assertEqual(missed.read_bytes(), b"\xff\xfe not text")

    def test_lines_going_backwards_past_an_unreadable_line_are_reported(self):
        """Fails: past an unreadable line the chain checks were skipped, so earlier lines spliced in after it (seq going
        back) read as only one unreadable_line (x31 F-02). A gap there is expected; going back never is."""
        _events(6)
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        self._write_segment(segment, "".join(lines[:5]) + "not json\n" + "".join(lines[2:5]) + lines[5])
        problems = [p for p in protected_audit.verify_audit_log()["problems"] if p["problem"] == "sequence_gap"]
        self.assertTrue(problems, "seq went from 5 back to 3")

    def _write_segment(self, path, text):
        Path(path).write_text(text, encoding="utf-8")
        akasa_vfs.evict_vfs_cache(Path(path).as_posix())

    def test_a_head_that_reads_but_is_corrupt_is_still_written_past(self):
        """Fails with the first version of the refusal above (ins8 Opus), which also stopped at a head that reads but
        isn't UTF-8: such a head is reported as head_invalid and written past; only one that can't be reached stops it.
        (Changed for the person's 22:0x call: the line written past it is marked, so verify reports head_replaced.)"""
        _events(2)
        head = protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME
        head.write_bytes(b"\xff\xfe not text")
        akasa_vfs.evict_vfs_cache(head.as_posix())
        with captured_errors():
            _events(1, prefix="after")
        self.assertEqual(audit_log_lines(self.control_dir)[-1]["event"], "after0")
        problems = {p["problem"] for p in protected_audit.verify_audit_log()["problems"]}
        self.assertEqual(problems, {"head_replaced"})

    def test_a_head_that_cannot_be_opened_is_never_overwritten(self):
        """Fails with the narrowed refusal (ins9 Fable): akasa's read swallows an OSError on open and returns nothing,
        the same as for content it can't decode, so a head that couldn't be opened (EACCES, EIO) read as corrupt and was
        written past, restarting the chain."""
        _events(3)
        head = protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME
        before = head.read_text(encoding="utf-8")
        real_read_bytes = Path.read_bytes

        def no_open(path):
            if path.parent == protected_audit.audit_dir():
                raise PermissionError("can't open")
            return real_read_bytes(path)

        with patch.object(protected_audit, "_read_text", return_value=None), patch.object(Path, "read_bytes", no_open), \
                captured_errors() as records:
            _events(1, prefix="blind")
        self.assertTrue(records, "the entry goes to the logger")
        self.assertEqual(head.read_text(encoding="utf-8"), before)
        _events(1, prefix="back")
        self.assertTrue(protected_audit.verify_audit_log()["ok"])

    def test_the_cli_reports_a_folder_it_cannot_list(self):
        """Fails: insetu audit verify printed a traceback when audit/ couldn't be listed, instead of saying so and
        exiting 1 (x29 F6)."""
        _events(1)
        out = io.StringIO()
        with patch.object(protected_audit, "_segment_indices", side_effect=PermissionError("no listing")), contextlib.redirect_stdout(out):
            self.assertEqual(verify_audit_log_cli(self.root.as_posix()), 1)
        self.assertIn("couldn't be read", out.getvalue())


class TestTheHeadCannotBeReplacedQuietly(_ProtectedCase):
    """The person's call (2026-12-13, 22:0x): a line written over a missing or corrupt head is marked, and verify keeps
    reporting it, so cutting the log and removing the head can't be laundered by the next event (ins9 Fable)."""

    def _head(self):
        return protected_audit.audit_dir() / protected_audit.AUDIT_HEAD_FILENAME

    def _cut_to(self, count):
        [segment] = audit_log_files(self.control_dir)
        lines = segment.read_text(encoding="utf-8").splitlines(keepends=True)
        segment.write_text("".join(lines[:count]), encoding="utf-8")
        akasa_vfs.evict_vfs_cache(segment.as_posix())
        return [json.loads(line) for line in lines[:count]]

    def _set_head(self, text):
        self._head().write_text(text, encoding="utf-8")
        akasa_vfs.evict_vfs_cache(self._head().as_posix())

    def _after_two_events(self):
        with captured_errors():
            _events(2, prefix="after")
        return {p["problem"] for p in protected_audit.verify_audit_log()["problems"]}

    def test_a_cut_with_the_head_deleted_stays_visible(self):
        """Fails: the next event chained from what was left and wrote a fresh head, so the cut read clean."""
        _events(6)
        self._cut_to(3)
        self._head().unlink()
        akasa_vfs.evict_vfs_cache(self._head().as_posix())
        self.assertIn("head_replaced", self._after_two_events())

    def test_a_cut_with_the_head_corrupted_stays_visible(self):
        """Fails: as above, with the head overwritten by junk."""
        _events(6)
        self._cut_to(3)
        self._set_head("{not json")
        self.assertIn("head_replaced", self._after_two_events())

    def test_a_cut_with_a_head_under_an_unknown_key_stays_visible(self):
        """Fails: a hand-written head under a key no line was signed with isn't trusted, so the next event chained
        from what was left and resealed."""
        _events(6)
        kept = self._cut_to(3)
        self._set_head(json.dumps({"seq": 3, "mac": kept[2]["mac"], "segment": "protected_changes.000001.jsonl",
                                   "key_id": "f" * 16, "seal": "x", "at": 0}))
        self.assertIn("head_replaced", self._after_two_events())

    def test_a_key_change_is_not_a_replaced_head(self):
        """Guard: the head under the earlier key, which signed the last line, is a key change, not a replaced head."""
        _events(3)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        self.assertNotIn("head_replaced", self._after_two_events())

    def test_a_crash_after_a_key_change_is_not_a_replaced_head(self):
        """Fails: a key change, then a crash before the new head landed, left the head under the earlier key one behind
        the first new-key line, and the next event marked head_replaced for good (ins10 Fable F1), though verify reads
        that state as behind."""
        _events(3)
        Path(os.environ["INSETU_INSTALL_KEY_DIR"], "install.key").write_text(secrets.token_bytes(32).hex(), encoding="ascii")
        real = protected_audit._write_audit_file

        def no_head(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME:
                raise OSError("crashed before the head")
            return real(path, content)

        with patch.object(protected_audit, "_write_audit_file", side_effect=no_head), captured_errors():
            _events(1, prefix="first_new")
        self.assertNotIn("head_replaced", self._after_two_events())

    def test_with_no_install_key_nothing_counts_as_the_first_new_key_line(self):
        """Fails: with no install key, an empty mac on the last line compared equal to the empty expected value, so a
        hand-written earlier-key head passed as a crash after a key change (x32 F2)."""
        tail = {"seq": 4, "key_id": None, "mac": "", "prev": "m3", "prev_key_id": "k" * 16}
        head = {"seq": 3, "mac": "m3", "segment": "protected_changes.000001.jsonl", "key_id": "k" * 16, "seal": "x"}
        with patch.object(protected_audit, "_read_head", return_value=head), \
                patch.object(attestations, "install_key_id", return_value=None):
            self.assertEqual(protected_audit._replaced_head(tail), "unknown_key")

    def test_a_caller_cannot_mark_a_line_itself(self):
        """Fails on the tree before this round (nothing dropped it): head_replaced comes only from the writer; a caller's
        extra field of that name is dropped."""
        _events(1)
        protected_audit.audit("e9", {"id": "pc_x"}, head_replaced="forged")
        sync_vfs_barrier("default")
        self.assertNotIn("head_replaced", audit_log_lines(self.control_dir)[-1])

    def test_a_head_one_behind_is_not_a_replaced_head(self):
        """Guard: a head whose update didn't follow is behind, not replaced."""
        _events(2)
        real = protected_audit._write_audit_file

        def no_head(path, content):
            if path.name == protected_audit.AUDIT_HEAD_FILENAME:
                raise OSError("crashed before the head")
            return real(path, content)

        with patch.object(protected_audit, "_write_audit_file", side_effect=no_head), captured_errors():
            _events(1, prefix="lost_head")
        self.assertNotIn("head_replaced", self._after_two_events())
