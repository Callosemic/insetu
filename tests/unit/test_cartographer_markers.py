"""CODE_INDEX.md keeps descriptions only; the review state ([stale?], missing) lives in the cartographer's ledger.

Owner's calls, 2026-12-17: the markers leave the index, nothing blocks on them, and clearing has two settings: when
(on change, daily or manually) and how (deterministic, or an LLM that runs the deterministic pass first).
"""
import json
import time
from unittest.mock import patch

import akasa.extension as akasa_extension
from akasa.vfs import execute_vfs_save, sync_vfs_barrier
import insetu.core.cartographer.cartographer as carto
import insetu.core.cartographer.cartographer_markers as markers
from insetu.core.topology.engine_topology import force_topology_scan
import unittest

_FENCE = "`" * 3  # spelled out: a literal code fence can't travel inside a patch file

import tests.unit.test_cartographer_file_descriptions as _descriptions
from insetu.core.sdk import execution_frame


class TestMarkersLeaveTheIndex(unittest.TestCase):
    """The same isolated one-repository workspace as the file-description tests, without their tests."""
    setUp = _descriptions.TestMapRepositoriesFileFallback.setUp
    tearDown = _descriptions.TestMapRepositoriesFileFallback.tearDown
    _index_line = _descriptions.TestMapRepositoriesFileFallback._index_line

    def _index(self):
        return (self.repo_dir / "CODE_INDEX.md").read_text(encoding="utf-8")

    def _remap(self):
        force_topology_scan(workspace_id="default")
        carto.map_repositories("default", silent=True)
        sync_vfs_barrier("default")

    def _ledger(self, name):
        ctx = carto.cartographer_bp.get_context("default")
        row = ctx.db.execute("SELECT * FROM symbol_ledger WHERE symbol_name = ?", (name,)).fetchone()
        return dict(row) if row else None

    def _settings(self, **values):
        ctx = carto.cartographer_bp.get_context("default")
        with execution_frame(workspace_id="default", origin="ui"):
            ctx.settings.update(values)

    def _write_index(self, *lines):
        body = "".join(f"{line}\n" for line in lines)
        (self.repo_dir / "CODE_INDEX.md").write_text(
            f"# Alpha Code Index\n\n{_FENCE}text\nalpha/\n├── CODE_INDEX.md                   # Index file\n{body}{_FENCE}\n",
            encoding="utf-8",
        )

    # --- 1. markers leave the index ---

    def test_a_changed_symbol_stays_described_in_the_index_and_stale_in_the_ledger(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        self._write_index("└── a.py                            # Runs A.", "    └── def f()                     # Returns one.")
        self._remap()
        (self.repo_dir / "a.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        self._remap()
        self.assertNotIn("[stale?]", self._index())
        self.assertIn("def f()                     # Returns one.", self._index())
        self.assertEqual(self._ledger("f")["status"], "stale")
        self._remap()  # a later map must not verify it just because no tag is there
        self.assertEqual(self._ledger("f")["status"], "stale")

    def test_an_entry_with_no_description_has_no_comment_and_reads_back(self):
        (self.repo_dir / "bare.py").write_text("X = 1\n\n\ndef g(x):\n    return x\n", encoding="utf-8")
        (self.repo_dir / "pkg").mkdir()
        (self.repo_dir / "pkg" / "inner.py").write_text('"""Inner module."""\n', encoding="utf-8")
        self._remap()
        text = self._index()
        self.assertNotIn("[comment required]", text)
        bare = self._index_line("bare.py")
        self.assertNotIn("#", bare)
        self.assertNotIn("#", self._index_line("def g(x)"))
        # A directory with no description still nests its children: inner.py keeps its own text on the next map.
        self.assertIn("# Inner module.", self._index_line("inner.py"))
        self._remap()
        self.assertEqual(self._index(), text)
        self.assertEqual(self._ledger("g")["status"], "missing")

    def test_editing_the_description_verifies_the_symbol(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        self._write_index("└── a.py                            # Runs A.", "    └── def f()                     # Returns one.")
        self._remap()
        (self.repo_dir / "a.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        self._remap()
        execute_vfs_save("default", "vfs://alpha/CODE_INDEX.md", self._index().replace("# Returns one.", "# Returns two."))
        sync_vfs_barrier("default")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "verified")
        self.assertIn("# Returns two.", self._index_line("def f()"))

    def test_an_old_index_with_tags_moves_them_into_the_ledger(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n\n\ndef h():\n    return 1\n", encoding="utf-8")
        self._write_index(
            "└── a.py                            # [comment required]",
            "    ├── def f()                     # [stale?] Returns one.",
            "    └── def h()                     # [comment required]",
        )
        self._remap()
        text = self._index()
        self.assertNotIn("[stale?]", text)
        self.assertNotIn("[comment required]", text)
        self.assertIn("def f()                     # Returns one.", text)
        self.assertEqual(self._ledger("f")["status"], "stale")
        self.assertEqual(self._ledger("h")["status"], "missing")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "stale")

    # --- 3. clearing: the deterministic pass ---

    def test_deterministic_pass_takes_a_docstring_that_changed_with_the_code(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "verified")
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns two. More detail."""\n    return 2\n', encoding="utf-8")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "stale")
        ctx = carto.cartographer_bp.get_context("default")
        result = carto.clear_index_markers(ctx, how="deterministic")
        sync_vfs_barrier("default")
        self.assertEqual(result["cleared"], 1)
        self.assertIn("def f()                     # Returns two.", self._index())
        self.assertEqual(self._ledger("f")["status"], "verified")

    def test_deterministic_pass_leaves_a_body_only_change_stale(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 2\n', encoding="utf-8")
        self._remap()
        ctx = carto.cartographer_bp.get_context("default")
        result = carto.clear_index_markers(ctx, how="deterministic")
        self.assertEqual(result["cleared"], 0)
        self.assertEqual(self._ledger("f")["status"], "stale")

    def test_llm_runs_the_deterministic_pass_first_and_sends_only_the_rest(self):
        (self.repo_dir / "a.py").write_text(
            'def f():\n    """Returns one."""\n    return 1\n\n\ndef k():\n    return 1\n', encoding="utf-8"
        )
        self._write_index("└── a.py                            # Runs A.", "    ├── def f()", "    └── def k()                     # Returns one too.")
        self._remap()
        (self.repo_dir / "a.py").write_text(
            'def f():\n    """Returns two."""\n    return 2\n\n\ndef k():\n    return 2\n', encoding="utf-8"
        )
        self._remap()
        prompts = []

        def fake_llm(capability, **kwargs):
            prompts.append(kwargs["messages"][0]["content"])
            return {"text": json.dumps({"a.py/def k()": "Returns two too."})}

        ctx = carto.cartographer_bp.get_context("default")
        with patch.object(ctx, "call", fake_llm):
            result = carto.clear_index_markers(ctx, how="llm")
        sync_vfs_barrier("default")
        self.assertEqual((result["cleared"], result["deterministic"], result["revised"]), (2, 1, 1))
        self.assertEqual(len(prompts), 1)
        self.assertIn("KEY: a.py/def k()", prompts[0])
        self.assertNotIn("KEY: a.py/def f()", prompts[0])
        self.assertIn("CURRENT DESCRIPTION: Returns one too.", prompts[0])
        self.assertIn("# Returns two too.", self._index_line("def k()"))

    # --- 3. clearing: when ---

    def test_on_change_clears_after_a_map_job(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns two."""\n    return 2\n', encoding="utf-8")
        force_topology_scan(workspace_id="default")
        self._settings(marker_clearing_when="on_change", marker_clearing_how="deterministic")
        ctx = carto.cartographer_bp.get_context("default")
        carto._background_map(ctx)
        sync_vfs_barrier("default")
        self.assertIn("# Returns two.", self._index_line("def f()"))
        self.assertEqual(self._ledger("f")["status"], "verified")

    def test_manual_never_clears_by_itself(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns two."""\n    return 2\n', encoding="utf-8")
        force_topology_scan(workspace_id="default")
        self._settings(marker_clearing_when="manual", marker_clearing_how="deterministic")
        ctx = carto.cartographer_bp.get_context("default")
        carto._background_map(ctx)
        sync_vfs_barrier("default")
        self.assertEqual(self._ledger("f")["status"], "stale")

    def test_daily_clears_at_most_once_a_day(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        self._settings(marker_clearing_when="daily", marker_clearing_how="deterministic")
        ctx = carto.cartographer_bp.get_context("default")
        calls = []
        real = carto.clear_index_markers
        with patch.object(carto, "clear_index_markers", lambda c, **kw: calls.append(kw) or real(c, **kw)):
            carto._background_map(ctx)
            carto._background_map(ctx)
            self.assertEqual(len(calls), 1, "a second map the same day does not clear again")
            markers.set_last_clearing_run(ctx, time.time() - 25 * 3600)
            carto._background_map(ctx)
            self.assertEqual(len(calls), 2, "a map a day later clears again")

    def test_llm_on_change_is_a_background_job_not_part_of_the_map(self):
        self._settings(marker_clearing_when="on_change", marker_clearing_how="llm")
        ctx = carto.cartographer_bp.get_context("default")
        submitted = []
        with patch.object(ctx.jobs, "submit", lambda name, **kw: submitted.append((name, kw)) or "job"):
            carto._background_map(ctx)
        self.assertEqual([name for name, _kw in submitted], ["clear_markers_task"])

    # --- the queue people see ---

    def test_markers_route_lists_the_queue(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n\n\ndef g():\n    return 1\n", encoding="utf-8")
        self._write_index("└── a.py", "    ├── def f()                     # Returns one.", "    └── def g()")
        self._remap()
        (self.repo_dir / "a.py").write_text("def f():\n    return 2\n\n\ndef g():\n    return 1\n", encoding="utf-8")
        self._remap()
        ctx = carto.cartographer_bp.get_context("default")
        status = markers.marker_status(ctx, carto.resolve_repo_code_index_uri, carto._repo_configs(ctx))
        alpha = status["repos"]["alpha"]
        self.assertEqual((alpha["stale"], alpha["missing_symbols"], alpha["missing_entries"]), (1, 1, 1))
        self.assertEqual(alpha["stale_items"][0]["description"], "Returns one.")


class TestMarkerRoutes(unittest.TestCase):
    def test_a_machine_may_read_the_queue_but_not_start_a_clearing_run(self):
        self.assertTrue(akasa_extension.is_machine_callable("cartographer.markers", "GET"))
        self.assertFalse(akasa_extension.is_machine_callable("cartographer.clear_markers", "POST"),
                         "a clearing run may call a paid model; a person starts it (or the schedule does)")

    def test_settings_offer_when_and_how(self):
        by_id = {s["id"]: s for s in carto.CARTOGRAPHER_SETTINGS_SCHEMA}
        self.assertEqual([o["value"] for o in by_id["marker_clearing_when"]["options"]], ["on_change", "daily", "manual"])
        self.assertEqual([o["value"] for o in by_id["marker_clearing_how"]["options"]], ["deterministic", "llm"])
        self.assertEqual(by_id["clear_index_markers_now"]["endpoint"], "cartographer/clear_markers")

    def test_no_fitness_rule_gates_on_index_markers(self):
        from pathlib import Path as _Path
        rules = (_Path(__file__).resolve().parents[1] / "fitness" / "rules_python.py").read_text(encoding="utf-8")
        self.assertNotIn("CARTOGRAPHER_PLACEHOLDER_BAN", rules)


class TestMarkersReviewFixes(TestMarkersLeaveTheIndex):
    """The paired check's findings (Fable and Opus, 12-17), each reproduced before its fix."""

    def test_a_renamed_file_keeps_its_stale_symbols_stale(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        self._write_index("└── a.py                            # Runs A.", "    └── def f()                     # Returns one.")
        self._remap()
        (self.repo_dir / "a.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "stale")
        (self.repo_dir / "a.py").rename(self.repo_dir / "b.py")
        self._remap()
        row = self._ledger("f")
        self.assertTrue(row["filepath"].endswith("/b.py"))
        self.assertEqual(row["status"], "stale")

    def test_a_docstring_edited_before_the_body_still_counts_as_changed_with_the_code(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns two."""\n    return 1\n', encoding="utf-8")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "verified")
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns two."""\n    return 2\n', encoding="utf-8")
        self._remap()
        ctx = carto.cartographer_bp.get_context("default")
        self.assertEqual(carto.clear_index_markers(ctx, how="deterministic")["cleared"], 1)
        self.assertIn("# Returns two.", self._index_line("def f()"))

    def test_an_automatic_llm_run_does_not_resend_what_it_could_not_settle(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        self._remap()
        calls = []

        def tautology(capability, **kwargs):
            calls.append(1)
            return {"text": json.dumps({"a.py/def f()": "Function f."})}

        ctx = carto.cartographer_bp.get_context("default")
        with patch.object(ctx, "call", tautology):
            for _ in range(3):
                carto.clear_index_markers(ctx, how="llm", automatic=True)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("Function f.", self._index())
        with patch.object(ctx, "call", tautology):
            carto.clear_index_markers(ctx, how="llm")  # a person's run tries again
        self.assertEqual(len(calls), 2)

    def test_daily_covers_every_repository_and_is_stamped_only_after_it_ran(self):
        self._settings(marker_clearing_when="daily", marker_clearing_how="deterministic")
        ctx = carto.cartographer_bp.get_context("default")
        scopes = []
        with patch.object(carto, "clear_index_markers", lambda c, **kw: scopes.append(kw.get("target_repos")) or {"cleared": 0}):
            carto._background_map(ctx, target_repos=["alpha"])
        self.assertEqual(scopes, [None])
        markers.set_last_clearing_run(ctx, 0.0)

        def boom(c, **kw):
            raise RuntimeError("clearing failed")

        with patch.object(carto, "clear_index_markers", boom):
            result = carto._background_map(ctx)  # the map itself still succeeds
        self.assertEqual(result["message"], "Cartography complete.")
        self.assertTrue(markers.daily_clearing_due(ctx), "a failed run does not use up the day")

    def test_an_explicit_blank_description_stays_blank(self):
        (self.repo_dir / "a.py").write_text('"""Module doc."""\n', encoding="utf-8")
        self._write_index("└── a.py                            #")
        self._remap()
        self.assertTrue(self._index_line("a.py").rstrip().endswith("#"))
        self.assertNotIn("Module doc.", self._index_line("a.py"))

    def test_clearing_an_index_another_workspace_writes_verifies_nothing(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns one."""\n    return 1\n', encoding="utf-8")
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Returns two."""\n    return 2\n', encoding="utf-8")
        self._remap()
        ctx = carto.cartographer_bp.get_context("default")
        with patch.object(carto, "may_write_index", lambda *a, **k: (False, "elsewhere")):
            carto.clear_index_markers(ctx, how="deterministic")
        self.assertEqual(self._ledger("f")["status"], "stale")

    def test_old_tags_in_head_never_restale_a_symbol(self):
        legacy = "# X\n\n" + "`" * 3 + "text\nalpha/\n└── a.py # Runs A.\n    └── def f() # [stale?] Returns one.\n" + "`" * 3 + "\n"
        live = legacy.replace("# [stale?] Returns one.", "").replace("def f() ", "def f()")
        with patch.object(carto, "execute_binary", lambda *a, **k: type("R", (), {"returncode": 0, "stdout": legacy})()):
            comments = carto.extract_existing_comments(self.repo_dir / "CODE_INDEX.md", self.repo_dir, vfs_content=live)
        self.assertEqual(comments.get("a.py/def f()"), "Returns one.")

    def test_enrich_is_started_by_a_person_too(self):
        self.assertFalse(akasa_extension.is_machine_callable("cartographer.enrich", "POST"))

    def test_a_failed_llm_batch_is_not_marked_tried(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        self._remap()
        calls = []

        def outage(capability, **kwargs):
            calls.append(1)
            raise RuntimeError("rate limited")

        ctx = carto.cartographer_bp.get_context("default")
        with patch.object(ctx, "call", outage):
            carto.clear_index_markers(ctx, how="llm", automatic=True)
            carto.clear_index_markers(ctx, how="llm", automatic=True)
        self.assertEqual(len(calls), 2, "the second automatic run tries again after an outage")

    def test_a_moved_symbol_whose_name_is_not_unique_keeps_its_description(self):
        for name in ("a.py", "b.py"):
            (self.repo_dir / name).write_text(f"def main(argv):\n    return '{name}'\n", encoding="utf-8")
        self._write_index(
            "├── a.py                            # Runs A.",
            "│   └── def main(argv)              # Hand-written: runs A.",
            "└── b.py                            # Runs B.",
            "    └── def main(argv)              # Hand-written: runs B.",
        )
        self._remap()
        (self.repo_dir / "a.py").rename(self.repo_dir / "c.py")
        self._remap()
        self.assertIn("# Hand-written: runs A.", self._symbol_line("c.py"))

    def _symbol_line(self, filename):
        lines = self._index().splitlines()
        idx = next(i for i, line in enumerate(lines) if f"── {filename}" in line)
        return lines[idx + 1]

    def test_a_verified_description_is_never_replaced_by_an_older_docstring_change(self):
        (self.repo_dir / "a.py").write_text('def f():\n    """Doc one."""\n    return 1\n', encoding="utf-8")
        self._write_index("└── a.py                            # Runs A.", "    └── def f()                     # Hand text.")
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Doc two."""\n    return 2\n', encoding="utf-8")
        self._remap()
        ctx = carto.cartographer_bp.get_context("default")
        with execution_frame(workspace_id="default", origin="ui"):
            ctx.call("cartographer.verify_symbols", repo="alpha", symbols=["f"])  # a person confirms "Hand text."
        self._remap()
        (self.repo_dir / "a.py").write_text('def f():\n    """Doc two."""\n    return 3\n', encoding="utf-8")
        self._remap()
        self.assertEqual(carto.clear_index_markers(ctx, how="deterministic")["cleared"], 0)
        self.assertIn("# Hand text.", self._index_line("def f()"))

    def test_a_file_moved_and_edited_at_once_stays_stale(self):
        (self.repo_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        self._write_index("└── a.py                            # Runs A.", "    └── def f()                     # Returns one.")
        self._remap()
        (self.repo_dir / "a.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        self._remap()
        (self.repo_dir / "a.py").unlink()
        (self.repo_dir / "b.py").write_text("def f():\n    return 3\n", encoding="utf-8")
        self._remap()
        self.assertEqual(self._ledger("f")["status"], "stale")
