"""EXEC_ROUTE_RISK_MANDATE: a route that can run a command is hidden from MCP and banned in routines, or reviewed and listed.

MCP exposure is opt-out today (S5 makes it opt-in by risk class). Until then this rule finds the routes that reach
a command and requires them to say so: `risk="exec"` (or `"ui_only"`, or `mcp_expose=False`) hides a route from MCP
and bans it in routines in one place (`InSetuExtension.route`). A route that reaches a command but is safe to expose
(a read-only git query, a dry run) is listed in EXEC_ROUTE_REVIEWED with the reason. The list may only shrink: an
entry whose route no longer reaches a command, or no longer exists, is reported so it is removed.

What counts as reaching a command, within one module: a call to `ctx.exec.run` or `ctx.exec.popen` (any `.exec.run`
or `.exec.popen`), `execute_binary`, `execute_git`, `git_runner`, `compile_diff_context`, `subprocess.run`/`Popen`/`call`/`check_call`/`check_output`, or
`os.system`/`os.popen`; directly, through a module-level function the route calls, or through a worker it submits by
name (`ctx.jobs.submit("task", ...)` and `@bp.worker("task")`). Helpers in other modules are not followed, so the rule
can miss a route; it does not invent one.
"""
import ast
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

RULE = "EXEC_ROUTE_RISK_MANDATE"
# Helpers in other modules that run git, named because the rule follows helpers only within one module (#129):
# git_runner binds execute_git to a repository (git_exec.py); compile_diff_context runs git diff (diff_compile.py).
SINK_FUNCTION_NAMES = frozenset({"execute_binary", "execute_git", "git_runner", "compile_diff_context"})
SINK_EXEC_METHODS = frozenset({"run", "popen"})
SINK_MODULE_CALLS = {
    "subprocess": frozenset({"run", "Popen", "call", "check_call", "check_output"}),
    "os": frozenset({"system", "popen"}),
}
HIDING_RISKS = frozenset({"exec", "ui_only"})

# "<path from the repository root>::<route rule>": why the route may stay visible to MCP and routines until S5.
EXEC_ROUTE_REVIEWED: Dict[str, str] = {
    "insetu/core/cartographer/cartographer.py::verify_symbols": "Read only: looks symbols up in the repository.",
    "insetu/core/fs/engine_fs.py::git_diff": "Read only: git diff.",
    "insetu/core/topology/engine_topology.py::overview": "Read only: git queries for the overview.",
    "insetu/core/topology/engine_topology.py::landmarks": "Read only: git queries for landmarks.",
    "insetu/core/topology/engine_topology.py::audit_upkeep": "Read only: git queries for the upkeep audit.",
    "insetu/extensions/dev/engine_dev.py::logs": "Read only: the daemon's journal.",
    "insetu/extensions/dev/engine_dev.py::logs/download": "Read only: exports the daemon's journal.",
    "insetu/extensions/git/engine_git.py::sweep/status": "Read only: git status across repositories.",
    "insetu/extensions/git/engine_git.py::compile_diffs": "Read only: git diff; routines use it.",
    "insetu/extensions/git/engine_git.py::status": "Read only: git status.",
    "insetu/extensions/git/engine_git.py::resolve_state": "Read only: git state.",
    "insetu/extensions/git/engine_git.py::fetch_preview": "git fetch: updates remote-tracking refs only, never the working tree or a branch.",
    "insetu/extensions/hooks/engine_hooks.py::execute": "Runs only a hook command a person approved, re-checked before every run (#11); banned in routines.",
    "insetu/extensions/preview/engine_preview.py::start": "Runs only a preview command a person approved.",
    "insetu/extensions/preview/engine_preview.py::close_lan": "Stops a LAN lease; narrows exposure.",
    "insetu/extensions/publish/engine_publish.py::compile-document": "Converts a document; runs no repository code.",
    "insetu/extensions/update/engine_update.py::preview_bump": "Dry run: semantic-release --noop.",
    "insetu/extensions/update/engine_update.py::preview_publish": "Dry run: semantic-release --noop.",
    "insetu/extensions/update/engine_update.py::status": "Dry run: semantic-release --noop for the version status.",
}


def _is_sink(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in SINK_FUNCTION_NAMES
    if isinstance(func, ast.Attribute):
        owner = func.value
        if func.attr in SINK_FUNCTION_NAMES:
            return True
        if func.attr in SINK_EXEC_METHODS and isinstance(owner, ast.Attribute) and owner.attr == "exec":
            return True
        if isinstance(owner, ast.Name) and func.attr in SINK_MODULE_CALLS.get(owner.id, ()):
            return True
    return False


def _decorator(fn: ast.AST, kind: str) -> Optional[ast.Call]:
    for deco in getattr(fn, "decorator_list", []):
        if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.func.attr == kind:
            return deco
    return None


def _route_hides(deco: ast.Call) -> bool:
    keywords = {kw.arg: kw.value for kw in deco.keywords if kw.arg}
    risk = keywords.get("risk")
    if isinstance(risk, ast.Constant) and str(risk.value).strip().lower() in HIDING_RISKS:
        return True
    mcp = keywords.get("mcp_expose")
    return isinstance(mcp, ast.Constant) and mcp.value is False


def _first_str_arg(call: ast.Call) -> Optional[str]:
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return None


def scan_module(source: str) -> List[Tuple[str, int, bool]]:
    """Returns (route rule, line, hidden) for every route in the module that reaches a command."""
    tree = ast.parse(source)
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    workers: Dict[str, str] = {}
    for name, fn in funcs.items():
        deco = _decorator(fn, "worker")
        task = _first_str_arg(deco) if deco else None
        if task:
            workers[task] = name
    reaches: Set[str] = set()
    edges: Dict[str, Set[str]] = {}
    for name, fn in funcs.items():
        out: Set[str] = set()
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            if _is_sink(node):
                reaches.add(name)
            if isinstance(node.func, ast.Name) and node.func.id in funcs:
                out.add(node.func.id)
            if isinstance(node.func, ast.Attribute) and node.func.attr == "submit":
                task = _first_str_arg(node)
                if task in workers:
                    out.add(workers[task])
        edges[name] = out
    changed = True
    while changed:
        changed = False
        for name, out in edges.items():
            if name not in reaches and out & reaches:
                reaches.add(name)
                changed = True
    found = []
    for name, fn in funcs.items():
        deco = _decorator(fn, "route")
        if deco is None or name not in reaches:
            continue
        rule = _first_str_arg(deco) or name
        found.append((rule, deco.lineno, _route_hides(deco)))
    return found


def check_exec_routes(repo_root: Path, report: bool = False) -> List[str]:
    """Returns one message per violation; with report=True also reports each through the fitness reporter."""
    violations: List[Tuple[str, int, str]] = []
    seen_reviewed: Set[str] = set()
    for fp in sorted((Path(repo_root) / "insetu").rglob("*.py")):
        if "vendor" in fp.parts or "__pycache__" in fp.parts:
            continue
        rel = fp.relative_to(repo_root).as_posix()
        try:
            source = fp.read_text(encoding="utf-8")
            found = scan_module(source)
        except (OSError, SyntaxError):
            continue
        for rule, line, hidden in found:
            key = f"{rel}::{rule}"
            if key in EXEC_ROUTE_REVIEWED:
                seen_reviewed.add(key)
                if hidden:
                    violations.append((rel, line, f"Route '{rule}' is now hidden; remove '{key}' from EXEC_ROUTE_REVIEWED."))
                continue
            if not hidden:
                violations.append((rel, line, (
                    f"Route '{rule}' can run a command but MCP can list and call it and routines can use it. "
                    f"Declare risk=\"exec\" on the route, or, if it is safe to expose, add '{key}' to EXEC_ROUTE_REVIEWED with the reason."
                )))
    for key in sorted(set(EXEC_ROUTE_REVIEWED) - seen_reviewed):
        violations.append((key.split("::", 1)[0], 1, f"'{key}' is in EXEC_ROUTE_REVIEWED but no longer reaches a command (or is gone); remove it."))
    messages = []
    for rel, line, msg in violations:
        messages.append(f"❌ [VIOLATION: {RULE}] {rel}:{line} — {msg}")
        if report:
            from .core import report_violation
            report_violation(RULE, Path(repo_root) / rel, line, msg)
    return messages
