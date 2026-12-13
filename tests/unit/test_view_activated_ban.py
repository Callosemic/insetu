"""LEGACY_VIEW_ACTIVATED_BAN: the shell never called onViewActivated(); surfaces use onProjectionShown() (sutram ADR-0037)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tests.fitness.core as fitness_core
import tests.fitness.rules_javascript as rules_js


class TestViewActivatedBan(unittest.TestCase):

    def _violations(self, js_source: str) -> list:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "ext_sample.js").write_text(js_source, encoding="utf-8")
            recorded = []

            def _capture(rule_name, filepath, line_num, message):
                recorded.append((rule_name, line_num))
            with patch.object(rules_js, "FRONTEND_DIR", tmp_path), \
                 patch.object(rules_js, "BACKEND_DIR", tmp_path / "missing_backend"), \
                 patch.object(rules_js, "report_violation", side_effect=_capture), \
                 patch.object(fitness_core, "report_violation", side_effect=_capture):
                rules_js.check_javascript_files()
        return [line for rule, line in recorded if rule == "LEGACY_VIEW_ACTIVATED_BAN"]

    def test_flags_a_handler_and_a_call(self):
        bad = (
            "class A {\n"
            "    onViewActivated() { this.load(); }\n"
            "    other() { this.onViewActivated(); }\n"
            "}\n"
        )
        self.assertEqual(self._violations(bad), [2, 3])

    def test_allows_the_new_hook_and_mentions_in_comments(self):
        good = (
            "// Moved from onViewActivated(), which the shell never called.\n"
            "/* onViewActivated */\n"
            "class A { onProjectionShown() { this.load(); } }\n"
        )
        self.assertEqual(self._violations(good), [])


if __name__ == "__main__":
    unittest.main()
