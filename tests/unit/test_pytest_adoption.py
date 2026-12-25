"""Row 1.8 wrapper-parity guards, Row 1.9 fitness pytest item, and Row 1.10 KIEMMA_IMPORT_ISOLATION."""
import ast
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from insetu.core.agent.schemas.diagnostics import parse_junit_xml
from insetu.core.utils_core import execute_binary
from tests.fitness.core import FitnessState
from tests.fitness.rules_python import BackendFitnessVisitor
from tests.run_unit_tests import _parallel_args

INSETU_ROOT = Path(__file__).resolve().parent.parent.parent
RUNNER = (INSETU_ROOT / "tests" / "run_unit_tests.py").as_posix()
STEP_TIMER_NODE_ID = "tests/unit/test_step_timer.py::TestStepTimer::test_each_mark_gets_time_since_previous"


def _first_step_timer_node_id() -> str:
    res = execute_binary(
        [sys.executable, RUNNER, "--collect-only", "-q", "tests/unit/test_step_timer.py"],
        cwd=INSETU_ROOT.as_posix(),
        timeout=30,
    )
    for line in res.stdout.splitlines():
        if line.startswith("tests/unit/test_step_timer.py::"):
            return line.strip()
    return STEP_TIMER_NODE_ID


class TestWrapperCliParityGuards(unittest.TestCase):
    """Row 1.8: verifies pytest wrapper CLI flags (--lf/--failed/--last-failed, -q, -k, positional, --no-fitness, unit-only)."""

    def _run_wrapper(self, *args):
        return execute_binary([sys.executable, RUNNER, *args], cwd=INSETU_ROOT.as_posix(), timeout=30)

    def _run_lf_flag(self, flag: str):
        node_id = _first_step_timer_node_id()
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "pcache"
            lf_file = cache_dir / "v" / "cache" / "lastfailed"
            lf_file.parent.mkdir(parents=True, exist_ok=True)
            lf_file.write_text(json.dumps({node_id: True}), encoding="utf-8")
            res = self._run_wrapper("--collect-only", "-q", "-o", f"cache_dir={cache_dir.as_posix()}", flag)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        collected = [ln.strip() for ln in res.stdout.splitlines() if "::" in ln]
        self.assertEqual(collected, [node_id])

    def test_wrapper_flag_k_substring(self):
        res = self._run_wrapper("-q", "-k", "TestStepTimer")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_wrapper_positional_substring(self):
        res = self._run_wrapper("-q", "TestStepTimer")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_wrapper_flag_quiet(self):
        res = self._run_wrapper("-q", "-k", "TestStepTimer")
        self.assertEqual(res.returncode, 0)
        self.assertNotIn("inSetu Workbench & Akasa Unit Test Suite", res.stdout)

    def test_wrapper_flag_no_fitness(self):
        res = self._run_wrapper("--collect-only", "-q", "--no-fitness")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("tests/fitness_functions.py::fitness", res.stdout)

    def test_wrapper_filtered_skips_fitness(self):
        res = self._run_wrapper("--collect-only", "-q", "-k", "TestStepTimer")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("tests/fitness_functions.py::fitness", res.stdout)

    def test_wrapper_unfiltered_runs_fitness(self):
        res = self._run_wrapper("--collect-only", "-q")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("tests/fitness_functions.py::fitness", res.stdout)

    def test_wrapper_flag_lf(self):
        self._run_lf_flag("--lf")

    def test_wrapper_flag_failed(self):
        self._run_lf_flag("--failed")

    def test_wrapper_flag_last_failed(self):
        self._run_lf_flag("--last-failed")

    def test_wrapper_discovers_tests_unit_only(self):
        res = self._run_wrapper("--collect-only", "-q")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        node_ids = [ln.strip() for ln in res.stdout.splitlines() if "::" in ln]
        self.assertTrue(node_ids)
        for nid in node_ids:
            if nid == "tests/fitness_functions.py::fitness":
                continue
            self.assertTrue(nid.startswith("tests/unit/"), f"Unexpected non-unit test collected: {nid}")

    def test_wrapper_empty_k_exits_5(self):
        res = self._run_wrapper("-q", "-k", "parity_registry_sentinel_never_exists")
        self.assertEqual(res.returncode, 5)

    def test_wrapper_option_values_basetemp_and_junitxml(self):
        with tempfile.TemporaryDirectory() as tmp:
            basetemp = (Path(tmp) / "bt").as_posix()
            xml_path = Path(tmp) / "r.xml"
            res = self._run_wrapper("-q", "--basetemp", basetemp, "--junitxml", xml_path.as_posix(), "-k", "TestStepTimer")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue(xml_path.is_file(), "Wrapper must pass --junitxml value through to pytest")
            self.assertIn("TestStepTimer", xml_path.read_text(encoding="utf-8"))

    def test_wrapper_path_filter_skips_fitness(self):
        res = self._run_wrapper("--collect-only", "-q", "tests/unit/test_step_timer.py")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("tests/fitness_functions.py::fitness", res.stdout)

    def test_wrapper_accepts_pytest_node_id_and_tb_short(self):
        res = self._run_wrapper("-q", "--tb", "short", "tests/unit/test_step_timer.py::TestStepTimer")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_wrapper_from_tests_and_temp_dir_collects_same_ids(self):
        root_res = self._run_wrapper("--collect-only", "-q")
        self.assertEqual(root_res.returncode, 0, root_res.stdout + root_res.stderr)
        root_ids = [ln.strip() for ln in root_res.stdout.splitlines() if "::" in ln]
        tests_res = execute_binary([sys.executable, RUNNER, "--collect-only", "-q"], cwd=(INSETU_ROOT / "tests").as_posix(), timeout=30)
        self.assertEqual(tests_res.returncode, 0, tests_res.stdout + tests_res.stderr)
        self.assertEqual([ln.strip() for ln in tests_res.stdout.splitlines() if "::" in ln], root_ids)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_res = execute_binary([sys.executable, RUNNER, "--collect-only", "-q"], cwd=tmp, timeout=30)
        self.assertEqual(tmp_res.returncode, 0, tmp_res.stdout + tmp_res.stderr)
        self.assertEqual([ln.strip() for ln in tmp_res.stdout.splitlines() if "::" in ln], root_ids)

    def test_wrapper_equals_option_path_resolves_against_caller_cwd(self):
        stray = INSETU_ROOT / "out_eq.xml"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                res = execute_binary(
                    [sys.executable, RUNNER, "-q", "--junitxml=out_eq.xml", "-k", "TestStepTimer"],
                    cwd=tmp,
                    timeout=30,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertFalse(stray.exists(), "--junitxml=out_eq.xml must not write into repo root")
                self.assertTrue((Path(tmp) / "out_eq.xml").is_file(), "--junitxml=out_eq.xml must write relative to caller cwd")
        finally:
            stray.unlink(missing_ok=True)


class TestWrapperRunsTheFullSuiteInParallel(unittest.TestCase):
    """A full run spreads over the cores with pytest-xdist; a chosen few run in one process, where workers cost more than they save."""

    def _run_copy(self, *args):
        """Runs the wrapper in a small repository of its own and returns (output, parsed JUnit report)."""
        with tempfile.TemporaryDirectory() as tmp:
            # Beside an akasa with a tests folder of its own, as on a developer's machine. Both are in kiemma's paths.
            root = Path(tmp).resolve() / "insetu"
            (root.parent / "akasa" / "akasa").mkdir(parents=True)
            for repo in (root, root.parent / "akasa"):
                (repo / "tests" / "unit").mkdir(parents=True)
                (repo / "tests" / "unit" / "__init__.py").touch()
            (root / "tests" / "unit" / "helper.py").touch()
            shutil.copy(RUNNER, root / "tests" / "run_unit_tests.py")
            (root / "pyproject.toml").write_text(
                '[tool.pytest.ini_options]\ntestpaths = ["tests/unit"]\n[tool.kiemma]\npaths = [".", "../akasa"]\n', encoding="utf-8")
            for name in ("one", "two"):
                (root / "tests" / "unit" / f"test_{name}.py").write_text(
                    "import unittest\nimport pytest\nimport tests.unit.helper\n"
                    "class TestGroup(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
                    "    def test_breaks(self):\n        self.fail('broken on purpose')\n"
                    "@pytest.mark.parametrize('word', ['a b', 'c'])\ndef test_word(word):\n    pass\n",
                    encoding="utf-8",
                )
            # Its own insetu.core.sdk, which its conftest reads: another insetu is installed or on the path as well.
            (root / "insetu" / "core").mkdir(parents=True)
            (root / "insetu" / "core" / "__init__.py").touch()
            (root / "insetu" / "core" / "sdk.py").write_text("ONLY_IN_THIS_CHECKOUT = True\n", encoding="utf-8")
            (root / "tests" / "unit" / "conftest.py").write_text("from insetu.core.sdk import ONLY_IN_THIS_CHECKOUT\n", encoding="utf-8")
            res = execute_binary([sys.executable, (root / "tests" / "run_unit_tests.py").as_posix(), "--junitxml=r.xml", *args], cwd=root.as_posix(), timeout=30,
                                 env={**os.environ, "PYTEST_ADDOPTS": "", "PYTEST_XDIST_AUTO_NUM_WORKERS": "2"})
            self.assertTrue((root / "r.xml").is_file(), res.stdout + res.stderr)
            ok, report, err = parse_junit_xml((root / "r.xml").read_text(encoding="utf-8"), exit_code=res.returncode, repo_root=root)
            self.assertTrue(ok, err)
            return res.stdout + res.stderr, report

    def test_wrapper_full_run_uses_workers_on_its_own_checkout_and_reports_the_same_test_ids(self):
        spread, in_parallel = self._run_copy()
        alone, one_process = self._run_copy("-n0")
        self.assertIn("2 workers [8 items]" if find_spec("xdist") else "pytest-xdist isn't installed", spread)
        self.assertNotIn("workers", alone)
        self.assertEqual(in_parallel.failed_count, 2)
        for field in ("status", "passed_count", "failed_count", "total_count"):
            self.assertEqual(getattr(in_parallel, field), getattr(one_process, field), field)
        self.assertEqual(sorted(in_parallel.passed_ids), sorted(one_process.passed_ids))
        self.assertEqual(sorted(in_parallel.failed_ids), sorted(one_process.failed_ids))

    def test_wrapper_adds_workers_only_to_a_full_run(self):
        full = ([], ["--no-fitness"], ["--junitxml=r.xml"], ["--junitxml", "r.xml"], ["-q", "--tb", "short", "-rs", "--durations=20"], ["-xvv"], ["--timeout", "90"], ["--color", "yes"])
        chosen = (["tests/unit/test_step_timer.py"], ["-k", "TestStepTimer"], ["-kTestStepTimer"], ["-m", "slow"], ["--lf"], ["--ignore=tests/unit/test_step_timer.py"])
        own_way = (["-n0"], ["-qn0"], ["-n", "2"], ["--numprocesses=2"], ["--pdb"], ["-s"], ["-xs"], ["-p", "no:xdist"])
        with patch("tests.run_unit_tests.find_spec"), patch.dict(os.environ, {"PYTEST_ADDOPTS": ""}):
            for args in full:
                with self.subTest(args=args):
                    self.assertEqual(_parallel_args(args)[:len(args)], args)
                    self.assertIn("-n", _parallel_args(args)[len(args):])
            for args in chosen + own_way:
                with self.subTest(args=args):
                    self.assertEqual(_parallel_args(args), args)
            os.environ["PYTEST_ADDOPTS"] = "-p no:xdist"
            self.assertEqual(_parallel_args([]), [])

    def test_wrapper_without_xdist_runs_in_one_process_and_says_how_to_get_it(self):
        said = io.StringIO()
        with patch("tests.run_unit_tests.find_spec", return_value=None), contextlib.redirect_stderr(said), \
                patch.dict(os.environ, {"PYTEST_ADDOPTS": ""}):
            self.assertEqual(_parallel_args(["-q", "-n0"]), ["-q"])
            self.assertEqual(said.getvalue(), "")
            self.assertEqual(_parallel_args(["--no-fitness"]), ["--no-fitness"])
        self.assertIn("pytest-xdist", said.getvalue())


class TestFitnessPytestItem(unittest.TestCase):
    """Row 1.9: insetu's fitness suite runs as one pytest item scoped to pytest's rootdir and reports RULE-ID path:line message."""

    def test_fitness_pytest_item_catches_planted_violation(self):
        conftest = INSETU_ROOT / "tests" / "conftest.py"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pkg_dir = tmp_path / "insetu" / "core"
            pkg_dir.mkdir(parents=True)
            target_file = pkg_dir / "planted.py"
            original = "def ok():\n    return 1\n"
            self.assertEqual(original.count("return 1"), 1, "Plant mutation must match exactly once")
            planted = original.replace("return 1", "from insetu.core.utils_core import parse_blocks\n    return parse_blocks('')")
            target_file.write_text(planted, encoding="utf-8")
            (tmp_path / "tests").mkdir()
            (tmp_path / "tests" / "conftest.py").write_text(conftest.read_text(encoding="utf-8"), encoding="utf-8")
            res = execute_binary(
                [sys.executable, "-m", "pytest", "-q", f"--rootdir={tmp_path.as_posix()}", (tmp_path / "tests").as_posix()],
                cwd=INSETU_ROOT.as_posix(),
                timeout=30,
            )
            combined = res.stdout + res.stderr
            self.assertNotEqual(res.returncode, 0, f"Fitness pytest item must fail on planted violation:\n{combined}")
            self.assertIn("LEGACY_UTILS_PARSE_BLOCKS_IMPORT_BAN", combined)


class TestKiemmaImportIsolation(unittest.TestCase):
    """Row 1.10: production code in insetu must never import kiemma (any import form)."""

    def _scan_output(self, source: str) -> str:
        FitnessState.violations_found = 0
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "sample.py"
            fp.write_text(source, encoding="utf-8")
            tree = ast.parse(source, filename=str(fp))
            with contextlib.redirect_stdout(buf):
                BackendFitnessVisitor(fp, fp.name, is_test=False).visit(tree)
        return buf.getvalue()

    def test_catches_import_kiemma(self):
        self.assertIn("KIEMMA_IMPORT_ISOLATION", self._scan_output("import kiemma\n"))

    def test_catches_from_kiemma_import(self):
        self.assertIn("KIEMMA_IMPORT_ISOLATION", self._scan_output("from kiemma import plugin\n"))

    def test_catches_aliased_import_kiemma(self):
        self.assertIn("KIEMMA_IMPORT_ISOLATION", self._scan_output("import kiemma as k\n"))

    def test_catches_inline_import_kiemma(self):
        self.assertIn("KIEMMA_IMPORT_ISOLATION", self._scan_output("def f():\n    import kiemma as _k\n    return _k\n"))


if __name__ == "__main__":
    unittest.main()
