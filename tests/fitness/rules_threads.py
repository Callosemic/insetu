"""THREAD_ORIGIN_MANDATE: every thread or timer insetu or akasa starts says whose context it runs in.

Python doesn't copy context variables (the execution frame: origin, workspace, baggage) into a new thread. One-off
work carries its starter's context through akasa's `start_thread` and `start_timer` (from `insetu.core.sdk`). A
long-lived loop that serves many callers must not: it would keep its first caller's frame for good. It starts with an
explicit clean context (`target=contextvars.Context().run`) and runs each item under that item's own origin.

So a raw `threading.Thread` or `threading.Timer` (or `Thread`/`Timer` imported from threading) is allowed only at a
site listed in THREAD_SITES_REVIEWED (for insetu) or AKASA_THREAD_SITES_REVIEWED (for akasa), keyed by file and
enclosing function:
- "loop": a long-lived loop; its target must be `contextvars.Context().run`.
- "stdlib_only": a module that may not import akasa; its target must be `contextvars.copy_context().run`.
- "wrapper": akasa's own start_thread/start_timer helpers; target must be `contextvars.copy_context().run`.
- "kernel_loop": a reviewed akasa kernel loop/fallback that binds each item's own `execution_frame`; its target may be a
  plain function (a new thread starts with an empty context), but never `contextvars.copy_context().run`.
Everything else uses start_thread or start_timer. An entry whose site no longer exists is reported, so the list only
shrinks.
"""
import ast
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from insetu.core.thread_sites import find_thread_sites
from .core import report_violation

RULE = "THREAD_ORIGIN_MANDATE"

# "<path from the repository root>::<enclosing function>": (kind, reason).
THREAD_SITES_REVIEWED: Dict[str, Tuple[str, str]] = {
    "insetu/core/topology/engine_topology.py::buffer_topology_events": (
        "loop", "The topology slew loop serves every writer; each queued item carries its writer's origin."),
    "insetu/core/system/watchdog.py::process_event": (
        "loop", "The watchdog debouncer serves every outside edit and emits each batch under 'external'."),
    "insetu/core/system/cli_commands.py::launch_gui": (
        "loop", "The embedded server is the daemon: it boots as 'system' and its requests take their origin from the token gate."),
    "insetu/fallback_bridge.py::system_reboot": (
        "stdlib_only", "The fallback bridge runs without akasa, so it copies the context by hand."),
}

# "<path from the akasa repository root>::<enclosing function>": (kind, reason).
AKASA_THREAD_SITES_REVIEWED: Dict[str, Tuple[str, str]] = {
    "akasa/context.py::start_thread": (
        "wrapper", "The kernel's start_thread helper itself: copies the starter's context via contextvars.copy_context()."),
    "akasa/context.py::start_timer": (
        "wrapper", "The kernel's start_timer helper itself: copies the starter's context via contextvars.copy_context()."),
    "akasa/vfs.py::start_vfs_pipeline": (
        "kernel_loop", "The VFS commit loop serves every writer; each queued write runs under its writer's execution_frame."),
    "akasa/hooks.py::_submit_background": (
        "kernel_loop", "Shutdown fallback when the event-bus pool is closed; each runner binds its emitter's execution_frame."),
    "akasa/workers/__init__.py::start_workers": (
        "kernel_loop", "The Metronome loop serves every workspace; each dispatched job runs under its own execution_frame."),
}

_EXPECTED_TARGET: Dict[str, Optional[str]] = {
    "loop": "Context",
    "stdlib_only": "copy_context",
    "wrapper": "copy_context",
    "kernel_loop": None,
}



def check_thread_context(repo_root: Path, report: bool = False) -> List[str]:
    violations: List[str] = []

    def _flag(base: Path, rel: str, line: int, msg: str) -> None:
        violations.append(f"❌ [VIOLATION: {RULE}] {rel}:{line} — {msg}")
        if report:
            report_violation(RULE, base / rel, line, msg)

    def _scan_root(scan_dir: Path, rel_base: Path, reviewed_map: Dict[str, Tuple[str, str]], list_name: str) -> None:
        seen = set()
        for path in sorted(scan_dir.rglob("*.py")):
            if "__pycache__" in path.parts or "vendor" in path.parts:
                continue
            rel = path.relative_to(rel_base).as_posix()
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            except (OSError, SyntaxError):
                continue
            for call, func_name, actual in find_thread_sites(tree):
                if isinstance(call, ast.ClassDef):
                    _flag(rel_base, rel, call.lineno, "A Thread subclass hides where its context comes from: start the "
                                                      f"work with start_thread, or review the loop in {list_name}.")
                    continue
                key = f"{rel}::{func_name}"
                reviewed = reviewed_map.get(key)
                if reviewed is None:
                    _flag(rel_base, rel, call.lineno, "Start one-off work with start_thread or start_timer; "
                                                      f"a long-lived loop is reviewed in {list_name}.")
                    continue
                seen.add(key)
                kind, _reason = reviewed
                expected = _EXPECTED_TARGET[kind]
                if expected is not None and actual != expected:
                    _flag(rel_base, rel, call.lineno, f"Reviewed as '{kind}': the target must be contextvars."
                                                      f"{expected}().run.")
                elif expected is None and actual == "copy_context":
                    _flag(rel_base, rel, call.lineno, f"Reviewed as '{kind}': it would keep its starter's context for "
                                                      "good; the target must not be contextvars.copy_context().run.")
        for key in sorted(set(reviewed_map) - seen):
            _flag(rel_base, key.split("::")[0], 1, f"Stale {list_name} entry '{key}': no thread starts there; remove it.")

    insetu_root = Path(repo_root)
    _scan_root(insetu_root / "insetu", insetu_root, THREAD_SITES_REVIEWED, "THREAD_SITES_REVIEWED")

    akasa_repo = insetu_root.parent / "akasa"
    akasa_pkg = akasa_repo / "akasa"
    if akasa_pkg.is_dir():
        _scan_root(akasa_pkg, akasa_repo, AKASA_THREAD_SITES_REVIEWED, "AKASA_THREAD_SITES_REVIEWED")

    return violations
