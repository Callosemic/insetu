"""TELEMETRY_DB_DOMAIN_ISOLATION: only the llm domain runs SQL on llm_telemetry, reads included."""
import ast
import contextlib
import io
import unittest
from pathlib import Path

from tests.fitness.core import FitnessState
from tests.fitness.rules_python import BackendFitnessVisitor


class TestTelemetryDomainIsolationRule(unittest.TestCase):
    """Every way the codebase writes SQL (plain, f-string, '+' join, multi-line) is caught outside the llm domain."""

    SNIPPET = (
        "def reads(conn, cols, sid, n):\n"
        "    conn.execute('SELECT * FROM llm_telemetry ORDER BY timestamp DESC LIMIT ?', (n,))\n"
        "    conn.execute(f'SELECT {cols} FROM llm_telemetry WHERE session_id=?', (sid,))\n"
        "    conn.execute('SELECT call_id ' + 'FROM llm_telemetry WHERE turn_msg_id=?', (sid,))\n"
        "    conn.execute(\"\"\"\n"
        "        SELECT caller_tag\n"
        "        FROM llm_telemetry\n"
        "    \"\"\")\n"
        "\n"
        "def writes(conn):\n"
        "    conn.execute('DELETE FROM llm_telemetry WHERE timestamp < ?', (0,))\n"
        "\n"
        "def mentions():\n"
        "    return '=== SESSION LLM CALL SUMMARY TABLE (llm_telemetry) ==='\n"
    )

    def _violations(self, rel_parts, is_test=False):
        fake_path = Path(__file__).resolve().parent.parent.parent.joinpath(*rel_parts)
        prev = FitnessState.violations_found
        FitnessState.violations_found = 0
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                BackendFitnessVisitor(fake_path, fake_path.name, is_test=is_test).visit(ast.parse(self.SNIPPET))
            return buf.getvalue()
        finally:
            FitnessState.violations_found = prev

    def test_reads_and_writes_outside_the_llm_domain_are_flagged(self):
        for rel in (("insetu", "core", "bridge", "bridge_telemetry.py"), ("insetu", "core", "gather", "msg_lens.py")):
            with self.subTest(path="/".join(rel)):
                out = self._violations(rel)
                self.assertEqual(out.count("TELEMETRY_DB_DOMAIN_ISOLATION"), 5, out)

    def test_a_table_name_in_prose_is_not_sql(self):
        out = self._violations(("insetu", "core", "gather", "msg_lens.py"))
        self.assertNotIn("msg_lens.py:14", out, "The table name inside a heading (line 14) is not a query")

    def test_the_llm_domain_and_tests_are_exempt(self):
        for rel, is_test in (
            (("insetu", "core", "llm", "llm_telemetry.py"), False),
            (("insetu", "core", "llm", "engine_llm.py"), False),
            (("tests", "unit", "test_demo.py"), True),
        ):
            with self.subTest(path="/".join(rel)):
                self.assertNotIn("TELEMETRY_DB_DOMAIN_ISOLATION", self._violations(rel, is_test=is_test))


if __name__ == "__main__":
    unittest.main()
