"""Thin pytest wrapper for the inSetu unit and fitness test suite."""
import os
import sys
from pathlib import Path

import pytest


INSETU_REPO_ROOT = Path(__file__).resolve().parent.parent

_OPTIONS_WITH_VALUE = frozenset({
    "-k", "-m", "-o", "-p", "-c", "-W", "-r", "-n",
    "--override-ini", "--basetemp", "--junitxml", "--deselect",
    "--ignore", "--rootdir", "--maxfail", "--timeout",
    "--tb", "--durations", "--log-level", "--junit-prefix",
})
_PATH_VALUE_OPTIONS = frozenset({"-c", "--basetemp", "--junitxml", "--ignore", "--rootdir"})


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


if __name__ == "__main__":
    caller_cwd = Path.cwd()
    translated = _translate_args(sys.argv[1:], caller_cwd)
    os.chdir(INSETU_REPO_ROOT.as_posix())
    sys.exit(pytest.main(translated))