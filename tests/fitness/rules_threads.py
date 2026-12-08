"""THREAD_ORIGIN_MANDATE: every thread or timer insetu starts says whose context it runs in.

Python doesn't copy context variables (the execution frame: origin, workspace, baggage) into a new thread. One-off
work carries its starter's context through akasa's `start_thread` and `start_timer` (from `insetu.core.sdk`). A
long-lived loop that serves many callers must not: it would keep its first caller's frame for good. It starts with an
explicit clean context (`target=contextvars.Context().run`) and runs each item under that item's own origin.

So a raw `threading.Thread` or `threading.Timer` (or `Thread`/`Timer` imported from threading) is allowed only at a
site listed in THREAD_SITES_REVIEWED, keyed by file and enclosing function:
- "loop": a long-lived loop; its target must be `contextvars.Context().run`.
- "stdlib_only": a module that may not import akasa; its target must be `contextvars.copy_context().run`.
Everything else uses start_thread or start_timer. An entry whose site no longer exists is reported, so the list only
shrinks.
"""
import ast
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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

_EXPECTED_TARGET = {"loop": "Context", "stdlib_only": "copy_context"}


def _target_context_kind(call: ast.Call) -> Optional[str]:
    """'Context' or 'copy_context' when the thread's target (a Timer's function) is that context's .run, else None."""
    candidates = [kw.value for kw in call.keywords if kw.arg in ("target", "function")]
    if _ctor_name(call) == "Timer" and len(call.args) >= 2:
        candidates.append(call.args[1])
    for c in candidates:
        if isinstance(c, ast.Attribute) and c.attr == "run" and isinstance(c.value, ast.Call):
            fn = c.value.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in ("Context", "copy_context"):
                return name
    return None


def _ctor_name(call: ast.Call) -> str:
    fn = call.func
    return fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")


def _thread_constructors(tree: ast.AST):
    """(node, enclosing function name) for every threading.Thread/Timer construction or subclass, aliases included
    ('import threading as _threading', 'from threading import Thread as T')."""
    modules = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == "threading"}
    imported = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "threading"
                for a in n.names if a.name in ("Thread", "Timer")}

    def _is_thread_ref(fn):
        return ((isinstance(fn, ast.Attribute) and fn.attr in ("Thread", "Timer") and isinstance(fn.value, ast.Name)
                 and fn.value.id in modules) or (isinstance(fn, ast.Name) and fn.id in imported))

    def _walk(node, func_name):
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else func_name
            if isinstance(child, ast.Call) and _is_thread_ref(child.func):
                yield child, func_name
            if isinstance(child, ast.ClassDef) and any(_is_thread_ref(b) for b in child.bases):
                yield child, func_name
            yield from _walk(child, name)

    yield from _walk(tree, "<module>")


def check_thread_context(repo_root: Path, report: bool = False) -> List[str]:
    violations: List[str] = []
    seen = set()

    def _flag(rel: str, line: int, msg: str) -> None:
        violations.append(f"❌ [VIOLATION: {RULE}] {rel}:{line} — {msg}")
        if report:
            report_violation(RULE, Path(repo_root) / rel, line, msg)

    for path in sorted((Path(repo_root) / "insetu").rglob("*.py")):
        if "__pycache__" in path.parts or "vendor" in path.parts:
            continue
        rel = path.relative_to(repo_root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except (OSError, SyntaxError):
            continue
        for call, func_name in _thread_constructors(tree):
            if isinstance(call, ast.ClassDef):
                _flag(rel, call.lineno, "A Thread subclass hides where its context comes from: start the work with "
                                        "start_thread, or review the loop in THREAD_SITES_REVIEWED.")
                continue
            key = f"{rel}::{func_name}"
            reviewed = THREAD_SITES_REVIEWED.get(key)
            if reviewed is None:
                _flag(rel, call.lineno, "Start one-off work with start_thread or start_timer (insetu.core.sdk); "
                                        "a long-lived loop is reviewed in THREAD_SITES_REVIEWED.")
                continue
            seen.add(key)
            kind, _reason = reviewed
            if _target_context_kind(call) != _EXPECTED_TARGET[kind]:
                _flag(rel, call.lineno, f"Reviewed as '{kind}': the target must be contextvars."
                                        f"{_EXPECTED_TARGET[kind]}().run.")
    for key in sorted(set(THREAD_SITES_REVIEWED) - seen):
        _flag(key.split("::")[0], 1, f"Stale THREAD_SITES_REVIEWED entry '{key}': no thread starts there; remove it.")
    return violations
