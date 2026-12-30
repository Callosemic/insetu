"""CORE_MODULE_FOLDER_MANDATE: every file of insetu/core sits in a module's folder, never loose beside the folders.

LOOSE_CORE_FILES names the files that sat there when the rule came. The list may only shrink: a new loose file is
reported, and so is an entry whose file is gone.
"""
from pathlib import Path
from typing import FrozenSet, List

from .core import PROJECT_ROOT, report_violation

RULE = "CORE_MODULE_FOLDER_MANDATE"
LOOSE_CORE_FILES = frozenset({
    "attestations.py",
    "directives.py",
    "protected_audit.py",
    "protected_changes.py",
    "session_writes.py",
    "step_timer.py",
    "thread_sites.py",
    "upkeep_stale.py",
    "utils_core.py",
})


def check_core_module_folders(repo_root: Path = PROJECT_ROOT, report: bool = False, listed: FrozenSet[str] = LOOSE_CORE_FILES) -> List[str]:
    """One message for each loose file that isn't listed, and for each listed file that is gone. Names that start with a
    dot are skipped."""
    core = Path(repo_root) / "insetu" / "core"
    loose = {entry.name for entry in core.iterdir() if not entry.is_dir() and not entry.name.startswith(".")} - {"__init__.py"}
    violations: List[str] = []
    for name in sorted(loose ^ listed):
        message = (
            f"insetu/core/{name} sits in no module folder: put it in the folder of the module it belongs to."
            if name in loose
            else f"insetu/core/{name} is gone: take it off LOOSE_CORE_FILES."
        )
        violations.append(message)
        if report:
            report_violation(RULE, core / name, 1, message)
    return violations
