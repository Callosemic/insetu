"""inSetu pytest conftest: isolates test writes from the checkout/home and collects the architectural fitness suite."""
import ast
import contextlib
import io
import os
import shutil
import site
import tempfile
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def pytest_addoption(parser):
    parser.addoption("--no-fitness", action="store_true", default=False, help="Skip the architectural fitness suite.")


def pytest_configure(config):
    """Redirect daemon cwd, home directory, and install-key path into a per-process temp root."""
    root = Path(tempfile.mkdtemp(prefix="insetu-pytest-")).resolve()
    isolated_cwd = root / "workspace"
    isolated_home = root / "home"
    isolated_cwd.mkdir(parents=True, exist_ok=True)
    isolated_home.mkdir(parents=True, exist_ok=True)

    original_cwd = Path.cwd().resolve()
    original_env = {
        key: os.environ.get(key)
        for key in ("HOME", "USERPROFILE", "INSETU_INSTALL_KEY_DIR", "PYTHONUSERBASE")
    }
    original_path_home = Path.home

    os.environ["PYTHONUSERBASE"] = site.getuserbase()  # found from HOME otherwise, so a child process would lose it
    os.environ["HOME"] = str(isolated_home)
    os.environ["USERPROFILE"] = str(isolated_home)
    os.environ["INSETU_INSTALL_KEY_DIR"] = str(isolated_home / ".insetu")

    @classmethod
    def _isolated_home(cls):
        env_home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
        if env_home:
            return cls(env_home)
        return isolated_home

    Path.home = _isolated_home

    from insetu.core.sdk import set_daemon_cwd as _set_daemon_cwd

    _set_daemon_cwd(str(isolated_cwd))
    config._insetu_write_isolation = {
        "root": root,
        "isolated_cwd": isolated_cwd,
        "isolated_home": isolated_home,
        "original_cwd": original_cwd,
        "original_env": original_env,
        "original_path_home": original_path_home,
    }


def pytest_unconfigure(config):
    """Restore original home/environment accessors and remove the per-process temp root."""
    state = getattr(config, "_insetu_write_isolation", None)
    if not state:
        return
    from insetu.core.sdk import reset_kernel_state as _reset_kernel_state

    # Ends the app's background work, which would write the folder again after its removal. It prints a line of its own.
    with contextlib.redirect_stdout(io.StringIO()):
        _reset_kernel_state()
    shutil.rmtree(state["root"], ignore_errors=True)
    Path.home = state["original_path_home"]
    for key, value in state["original_env"].items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture(autouse=True)
def _guard_isolated_daemon_cwd(request):
    """Fails a test that ends with the daemon folder in the checkout or the launch folder, and puts the folder back."""
    yield
    state = getattr(request.config, "_insetu_write_isolation", None)
    if not state:
        return
    from insetu.core.sdk import (
        get_daemon_cwd as _get_daemon_cwd,
        set_daemon_cwd as _set_daemon_cwd,
    )

    current = Path(_get_daemon_cwd()).resolve()
    isolated_root = state["root"]
    if not current.is_relative_to(isolated_root) and (
        current == state["original_cwd"] or current.is_relative_to(_PROJECT_ROOT)
    ):
        _set_daemon_cwd(str(state["isolated_cwd"]))
        pytest.fail(f"This test left the daemon folder at {current}, where the app would write its .insetu/. "
                    "Restore what get_daemon_cwd() gave before the test, not os.getcwd().")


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
