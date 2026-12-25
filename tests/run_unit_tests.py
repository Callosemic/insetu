"""Thin pytest wrapper for the inSetu unit and fitness test suite."""
import os
import shlex
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest


INSETU_REPO_ROOT = Path(__file__).resolve().parent.parent

_OPTIONS_WITH_VALUE = frozenset({
    "-k", "-m", "-o", "-p", "-c", "-W", "-r", "-n",
    "--override-ini", "--basetemp", "--junitxml", "--deselect",
    "--ignore", "--rootdir", "--maxfail", "--timeout",
    "--tb", "--durations", "--log-level", "--junit-prefix",
    "--numprocesses", "--maxprocesses", "--dist", "--color",
})
_PATH_VALUE_OPTIONS = frozenset({"-c", "--basetemp", "--junitxml", "--ignore", "--rootdir"})
# Long options that leave a run whole; of the short ones, -q, -v, -x and -r do.
_FULL_RUN_OPTIONS = frozenset({
    "--quiet", "--verbose", "--exitfirst", "--no-fitness", "--junitxml", "--tb", "--durations", "--maxfail",
    "--timeout", "--color",
})


def _resolve_path_or_node_id(arg: str, caller_cwd: Path):
    """Returns resolved path/node-id string if arg names an existing path, else None."""
    head, sep, tail = arg.partition("::")
    cand_caller = (caller_cwd / head) if not Path(head).is_absolute() else Path(head)
    if cand_caller.exists():
        return cand_caller.resolve().as_posix() + (sep + tail if sep else "")
    cand_repo = INSETU_REPO_ROOT / head
    if cand_repo.exists():
        return cand_repo.resolve().as_posix() + (sep + tail if sep else "")
    return None


def _translate_args(raw_args, caller_cwd: Path):
    """Translates legacy --failed/--last-failed and bare positional filter words into pytest args."""
    pytest_args = []
    positional_filters = []
    idx = 0
    while idx < len(raw_args):
        arg = raw_args[idx]
        if arg in ("--failed", "--last-failed"):
            pytest_args.append("--lf")
        elif arg in _OPTIONS_WITH_VALUE and idx + 1 < len(raw_args):
            val = raw_args[idx + 1]
            if arg in _PATH_VALUE_OPTIONS and not Path(val).is_absolute():
                val = (caller_cwd / val).resolve().as_posix()
            pytest_args.extend([arg, val])
            idx += 1
        elif arg.startswith("-") and "=" in arg:
            opt, _, val = arg.partition("=")
            if opt in _PATH_VALUE_OPTIONS and val and not Path(val).is_absolute():
                val = (caller_cwd / val).resolve().as_posix()
                pytest_args.append(f"{opt}={val}")
            else:
                pytest_args.append(arg)
        elif not arg.startswith("-"):
            resolved = _resolve_path_or_node_id(arg, caller_cwd)
            if resolved is not None:
                pytest_args.append(resolved)
            else:
                positional_filters.append(arg)
        else:
            pytest_args.append(arg)
        idx += 1
    if positional_filters and "-k" not in pytest_args:
        pytest_args.extend(["-k", " or ".join(positional_filters)])
    return pytest_args


def _is_full_run(pytest_args):
    """True when every option leaves the run whole. A path, a filter, --lf, --pdb or your own -n makes it something else."""
    remaining = iter([*shlex.split(os.environ.get("PYTEST_ADDOPTS", "")), *pytest_args])
    for arg in remaining:
        short = arg.startswith("-r") or (arg.startswith("-") and set(arg[1:]) <= set("qvx"))
        if not short and arg.partition("=")[0] not in _FULL_RUN_OPTIONS:
            return False
        if arg in _OPTIONS_WITH_VALUE:
            next(remaining, None)
    return True


def _parallel_args(pytest_args):
    """Adds pytest-xdist's workers, one per core, to a full run. `-n0` runs it in one process; the environment variable
    PYTEST_XDIST_AUTO_NUM_WORKERS sets another number."""
    if find_spec("xdist") is None:
        if _is_full_run(pytest_args):
            print("pytest-xdist isn't installed, so the tests run one at a time. To run them in parallel: "
                  "pip install pytest-xdist", file=sys.stderr)
        return [arg for arg in pytest_args if arg != "-n0"]
    return [*pytest_args, "-n", "auto", "--dist", "worksteal"] if _is_full_run(pytest_args) else pytest_args


if __name__ == "__main__":
    caller_cwd = Path.cwd()
    translated = _translate_args(sys.argv[1:], caller_cwd)
    os.chdir(INSETU_REPO_ROOT.as_posix())
    # This checkout's insetu, not one installed from another folder. ../akasa comes along because kiemma would put it in
    # front of a checkout that is on the path already, and akasa's tests would hide inSetu's.
    akasa_checkout = INSETU_REPO_ROOT.parent / "akasa"
    sys.path[:0] = [path.as_posix() for path in (INSETU_REPO_ROOT, akasa_checkout) if path.is_dir()]
    sys.exit(pytest.main(_parallel_args(translated)))