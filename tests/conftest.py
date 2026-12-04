"""inSetu pytest conftest: collects the architectural fitness suite as one pytest item scoped to pytest's rootdir."""
import ast
import contextlib
import io
from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption("--no-fitness", action="store_true", default=False, help="Skip the architectural fitness suite.")


class FitnessItem(pytest.Item):
    """Runs insetu's architectural fitness suite against config.rootpath as one pytest item."""

    def runtest(self):
        from tests.fitness.core import FitnessState as _FitnessState, PROJECT_ROOT as _PROJECT_ROOT
        from tests.fitness.rules_python import BackendFitnessVisitor as _BackendFitnessVisitor

        root = Path(self.config.rootpath).resolve()
        _FitnessState.violations_found = 0
        buf = io.StringIO()
        if root == _PROJECT_ROOT.resolve():
            from tests.fitness import run_all as _run_all
            with contextlib.redirect_stdout(buf):
                _run_all()
        else:
            with contextlib.redirect_stdout(buf):
                for py_file in sorted(root.rglob("*.py")):
                    if "tests" in py_file.parts or "__pycache__" in py_file.parts:
                        continue
                    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                    _BackendFitnessVisitor(py_file, py_file.name, is_test=False).visit(tree)
        if _FitnessState.violations_found > 0:
            raise AssertionError(buf.getvalue().strip())

    def repr_failure(self, excinfo):
        return str(excinfo.value)

    def reportinfo(self):
        return self.path, None, "fitness"


class FitnessFile(pytest.File):
    """Virtual pytest.File parent giving FitnessItem the canonical node id tests/fitness_functions.py::fitness."""

    def collect(self):
        yield FitnessItem.from_parent(self, name="fitness")


def _caller_named_paths(config) -> bool:
    if getattr(config, "args_source", None) != pytest.Config.ArgsSource.ARGS:
        return False
    root = Path(config.rootpath).resolve()
    root_tests = root / "tests"
    for arg in getattr(config, "args", ()) or ():
        head = str(arg).split("::", 1)[0]
        p = Path(head)
        resolved = p.resolve() if p.is_absolute() else (root / p).resolve()
        if resolved not in (root, root_tests):
            return True
    return False


def pytest_collection_modifyitems(session, config, items):
    if config.getoption("--no-fitness", default=False):
        return
    if config.getoption("-k", default="") or config.getoption("--lf", default=False) or _caller_named_paths(config):
        return
    fitness_file = FitnessFile.from_parent(session, path=Path(config.rootpath) / "tests" / "fitness_functions.py")
    items.extend(fitness_file.collect())
