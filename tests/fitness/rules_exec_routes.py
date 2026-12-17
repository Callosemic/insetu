"""EXEC_ROUTE_RISK_MANDATE: a route that can run a command is hidden from MCP and banned in routines, or reviewed and listed.

MCP exposure is opt-out today (S5 makes it opt-in by risk class). Until then this rule finds the routes that reach
a command and requires them to say so: `risk="exec"` (or `"ui_only"`, `audience="human"`, `mcp_expose=False`, or a
DELETE-only route with none of these, as `InSetuExtension.route` reads them) hides a route from MCP and bans it in
routines in one place. A route that reaches a command but is safe to expose (a read-only query, a dry run) is listed
in EXEC_ROUTE_REVIEWED with the reason. The list may only shrink: an entry whose route no longer reaches a command, or
no longer exists, is reported so it is removed.

What counts as reaching a command: a call to `ctx.exec.run` or `ctx.exec.popen` (any `.exec.run` or `.exec.popen`),
`execute_binary` or `execute_git` (under any name they are imported as, here or in a module they are imported from), `subprocess.run`/`Popen`/`call`/`check_call`/
`check_output`, or `os.system`/`os.popen` (also through `import subprocess as sp` or `from subprocess import run`);
directly, through a function the route calls, or through a worker it submits
by name (`ctx.jobs.submit("task", ...)` and `@bp.worker("task")`). Functions in other insetu modules are followed
(#129), to a fixpoint across the tree: `from insetu... import name [as x]` and relative imports, at module level or
inside a function; `import insetu... as m` and `from insetu.pkg import module`, then `m.name(...)`; and a name another
module only re-exports, to the module that defines it (whether imported by name or called as `m.name`). Functions under
a top-level `if`, `try` or `with` count as the module's own; a name defined more than once reaches a command if any
definition does, and a function with stacked route decorators is judged under each.

Git is judged by its subcommand (Decisions 12-12 23:38): a git call whose arguments are all strings written in the
code and whose subcommand is one of READ_ONLY_GIT_SUBCOMMANDS doesn't count as running a command, provided every `-c`
sets one of _GIT_SAFE_SETTINGS and no `--config-env` or `--exec-path` appears (many settings make git run a command:
`core.fsmonitor`, `include.path`, `filter.*`, `alias.*`); every other git call counts, including one with any argument
built from a variable. `git diff` (external diff and textconv drivers) and `git fetch` (network)
count, so routes that use them stay review entries. Caveat (#142): a repository's own `.git/config` can name a
command that `status`, `ls-files` and `check-ignore` run; that is closed where `.git/` is written (akasa refuses machine
writes there) and where git runs (`-c core.fsmonitor=false -c safe.bareRepository=explicit` at every call,
test_git_fsmonitor_off.py), not here.

Routes registered outside the capability system (`<name>_bp.bp.route(...)` straight on Flask, a websocket's
`sock.route(...)`) can't declare `risk`; one that reaches a command gets its own message and must be listed
(Decisions 12-12 23:50).

Not followed, so the rule can still miss a route: `ctx.call("ext.cap")` dispatch (each capability is judged on its
own, and akasa checks the callee's audience at runtime); hook events (`emit("event")` to its listeners); class methods;
functions passed as callbacks, assigned to a variable, stored in tables or handed to `start_thread`; `getattr`; star
imports; a bare `import insetu.x.y` with no alias; a module object another module re-exports (`from a import mod`
where `a` only imports `mod`); `os.exec*`. These do hide routes in the tree (paired checks, 2026-12-14). Through
events: `fs.fetch` and `fs.upload` reach #20's `git init` and the hooks extension's runner of approved commands;
`system.workspaces` and the plain `/api/system/panic` reach `tailscale serve ... off` through shutdown and preview
cleanup; `system.config` reaches only #20. Through `ctx.call` to `llm.complete`: `llm.decide`,
`gather.context.assemble`, `cartographer.enrich`, `bridge.sync` and the agent's turn reach the claude CLI driver.
`os.exec*` appears only in the human-only restarts (the lifeboat's and `system.reboot`). Also not followed: git
settings passed in `env=` (`GIT_CONFIG_COUNT` and the like; only a fixed `GIT_SSH_COMMAND` is set today), `os.spawn*`,
`subprocess.getoutput`, `asyncio.create_subprocess_*` and `pty.spawn`. A bare `run(...)` in a module that imports
`subprocess.run` counts even when `run` is a parameter. A review key is `<file>::<rule>`, so two handlers on one rule (GET and POST) share an entry.
"""
import ast
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

RULE = "EXEC_ROUTE_RISK_MANDATE"
SINK_FUNCTION_NAMES = frozenset({"execute_binary", "execute_git"})
SINK_EXEC_METHODS = frozenset({"run", "popen"})
SINK_MODULE_CALLS = {
    "subprocess": frozenset({"run", "Popen", "call", "check_call", "check_output"}),
    "os": frozenset({"system", "popen"}),
}
HIDING_RISKS = frozenset({"exec", "ui_only"})
READ_ONLY_GIT_SUBCOMMANDS = frozenset({"rev-parse", "ls-files", "check-ignore", "status"})
_GIT_OPTIONS_WITH_VALUE = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace"})
# Many settings make even a read-only subcommand run a command (core.fsmonitor, include.path, filter.*, alias.*; #142),
# so a -c keeps a git call read only only when it sets exactly one of these (core.fsmonitor=false turns the monitor
# off, where any other value is a command to run; safe.bareRepository=explicit refuses a planted bare repository).
_GIT_SAFE_SETTINGS = frozenset({"core.quotepath=false", "core.quotepath=true", "core.fsmonitor=false",
                                "safe.barerepository=explicit"})
# Options that hand git a setting or a program from outside the call.
_GIT_UNSAFE_OPTIONS = ("--config-env", "--exec-path")
_STDLIB_SINK = "<stdlib>"  # a sink alias that stands for subprocess.run, os.system and the like

# "<path from the repository root>::<route rule>": why the route may stay visible to MCP and routines until S5.
# Entries starting "#20:" reach a command only through topology's file listing, which runs `git init` in a configured
# folder that isn't a repository (#20, Decisions 12-12 23:46). When git in core replaces that `git init`, the rule
# reports them as stale and they come off.
_GIT_INIT_20 = "#20: reaches a command only through topology's listing, whose git init runs in a configured folder that isn't a repository; machines can't aim it."
_NODE_CHECK = "Runs node -c on a patched JavaScript file to check its syntax: the text goes on stdin and -c parses it without running it; also reaches #20's git init through topology's listing."
_CLAUDE_CLI = "Runs the claude CLI when a tier resolves to that driver: the command and model come from the endpoint profile, which machines can't write; the caller's prompt goes on stdin, never the command line."
EXEC_ROUTE_REVIEWED: Dict[str, str] = {
    "insetu/core/agent/engine_agent.py::routines": _GIT_INIT_20 + " Recheck after A2.8 Parts 2b and 3.",
    "insetu/core/agent/engine_agent.py::messages/<session_id>": _GIT_INIT_20 + " Through the session view's constitution files.",
    "insetu/core/agent/engine_agent.py::prompt": _GIT_INIT_20 + " Through the turn it submits.",
    "insetu/core/agent/engine_agent.py::sessions": _GIT_INIT_20 + " Through the session view's constitution files; the key also covers the POST handler on the same rule.",
    "insetu/core/bridge/engine_bridge.py::sync": _NODE_CHECK,
    "insetu/core/bridge/engine_bridge.py::ast_relocate": _NODE_CHECK + " Through bridge sync.",
    "insetu/core/bridge/engine_bridge.py::ast_rename": _NODE_CHECK + " Through bridge sync.",
    "insetu/core/bridge/engine_bridge.py::compile_telemetry": _GIT_INIT_20 + " Through the code index filename tree.",
    "insetu/core/cartographer/cartographer.py::enrich": _GIT_INIT_20 + " Through its enrich worker.",
    "insetu/core/cartographer/cartographer.py::verify_symbols": "Read only: looks symbols up in the repository.",
    "insetu/core/fs/engine_fs.py::git_diff": "Read only: git diff.",
    "insetu/core/gather/engine_gather.py::context/assemble": _GIT_INIT_20 + " Through the topology clamp.",
    "insetu/core/gather/caller_search.py::caller_search": _GIT_INIT_20 + " Through the topology file list it searches.",
    "insetu/core/gather/engine_gather.py::context/query": _GIT_INIT_20 + " Through the code index filename tree.",
    "insetu/core/llm/engine_llm.py::complete": _CLAUDE_CLI,
    "insetu/core/llm/engine_llm.py::chat/completions": _CLAUDE_CLI,
    "insetu/core/mcp/engine_mcp.py::/api/<workspace_id>/mcp": _GIT_INIT_20 + " The MCP endpoint itself, a plain Flask route: every call runs as origin mcp and reaches only machine-callable capabilities and MCP-exposed routines, each labelled on its own (test_machine_authority.py).",
    "insetu/core/prompts/engine_prompts.py::resolve": _GIT_INIT_20 + " Resolves {{ sys.* }} landmarks; the caller picks the prompt, not the command.",
    "insetu/core/topology/engine_topology.py::overview": _GIT_INIT_20,
    "insetu/core/topology/engine_topology.py::landmarks": _GIT_INIT_20,
    "insetu/core/topology/engine_topology.py::audit_upkeep": _GIT_INIT_20,
    "insetu/extensions/dev/engine_dev.py::logs": "Read only: the daemon's journal.",
    "insetu/extensions/dev/engine_dev.py::logs/download": "Read only: exports the daemon's journal.",
    "insetu/extensions/git/engine_git.py::sweep/status": _GIT_INIT_20,
    "insetu/extensions/git/engine_git.py::compile_diffs": "Read only: git diff; routines use it.",
    "insetu/extensions/git/engine_git.py::status": "Read only: git status.",
    "insetu/extensions/git/engine_git.py::resolve_state": "Read only: git state.",
    "insetu/extensions/git/engine_git.py::fetch_preview": "git fetch: updates remote-tracking refs only, never the working tree or a branch.",
    "insetu/extensions/preview/engine_preview.py::start": "Runs only a preview command a person approved.",
    "insetu/extensions/preview/engine_preview.py::close_lan": "Stops a LAN lease; narrows exposure.",
    "insetu/extensions/preview/engine_preview.py::stop": "Releases a tailscale serve binding on the stored server's port; narrows exposure, like close_lan.",
    "insetu/extensions/publish/engine_publish.py::compile-document": "Converts a document; runs no repository code.",
    "insetu/extensions/term/engine_term.py::/api/<workspace_id>/term/stream": "The terminal's websocket, outside the capability system: MCP and routines can't reach it. It needs the session token like any /api route and opens a login shell for whoever holds it.",
    "insetu/extensions/tracker/engine_tracker.py::files": _GIT_INIT_20 + " Only on the seed walk of an empty cache.",
    "insetu/extensions/update/engine_update.py::preview_bump": "Dry run: semantic-release --noop.",
    "insetu/extensions/update/engine_update.py::preview_publish": "Dry run: semantic-release --noop.",
    "insetu/extensions/update/engine_update.py::status": "Dry run: semantic-release --noop for the version status.",
}


def _git_subcommand(items: List[ast.expr]) -> Optional[str]:
    """The subcommand of a git argument list written out in full, else None. Every argument must be a string
    written in the code (a variable or a starred list anywhere means None), every -c must set one of
    _GIT_SAFE_SETTINGS, and none of _GIT_UNSAFE_OPTIONS may appear."""
    if not all(isinstance(i, ast.Constant) and isinstance(i.value, str) for i in items):
        return None
    idx = 0
    while idx < len(items):
        item = items[idx]
        if item.value.startswith(_GIT_UNSAFE_OPTIONS):
            return None
        if item.value in _GIT_OPTIONS_WITH_VALUE:
            if item.value == "-c" and not (idx + 1 < len(items) and items[idx + 1].value.lower() in _GIT_SAFE_SETTINGS):
                return None
            idx += 2
            continue
        if item.value.startswith("-"):
            idx += 1
            continue
        return item.value
    return None


def _is_read_only_git(call: ast.Call, name: str) -> bool:
    """A git call whose arguments are a literal list and whose subcommand only reads."""
    if name == "execute_git":
        lists = [a for a in call.args if isinstance(a, ast.List)]
        return len(lists) == 1 and lists[0] is call.args[-1] and _git_subcommand(lists[0].elts) in READ_ONLY_GIT_SUBCOMMANDS
    if name == "execute_binary" and call.args and isinstance(call.args[0], ast.List):
        elts = call.args[0].elts
        if elts and isinstance(elts[0], ast.Constant) and elts[0].value == "git":
            return _git_subcommand(elts[1:]) in READ_ONLY_GIT_SUBCOMMANDS
    return False


def _is_sink(call: ast.Call, imported_sinks: frozenset = frozenset(),
             module_sinks: Optional[Dict[str, Set[str]]] = None, sink_aliases: Optional[Dict[str, str]] = None,
             stdlib: Optional[Tuple[Dict[str, str], Set[str]]] = None) -> bool:
    """Whether a call runs a command. `imported_sinks`: local names of imported functions known to reach one;
    `module_sinks`: local module alias -> names in that module known to reach one; `sink_aliases`: local name ->
    the sink name it was imported as (`from ... import execute_git as _git`); `stdlib`: from _stdlib_names."""
    func = call.func
    std_modules, std_names = stdlib or ({}, set())
    if isinstance(func, ast.Name):
        if func.id in SINK_FUNCTION_NAMES:
            return not _is_read_only_git(call, func.id)
        if sink_aliases and func.id in sink_aliases:
            return not _is_read_only_git(call, sink_aliases[func.id])
        return func.id in imported_sinks or func.id in std_names
    if isinstance(func, ast.Attribute):
        owner = func.value
        if func.attr in SINK_FUNCTION_NAMES:
            return not _is_read_only_git(call, func.attr)
        if func.attr in SINK_EXEC_METHODS and isinstance(owner, ast.Attribute) and owner.attr == "exec":
            return True
        if isinstance(owner, ast.Name):
            if func.attr in SINK_MODULE_CALLS.get(std_modules.get(owner.id, owner.id), ()):
                return True
            if module_sinks and func.attr in module_sinks.get(owner.id, ()):
                return True
    return False


def _module_functions(tree: ast.Module) -> Dict[str, List[ast.AST]]:
    """The module's own functions: top level, and under an `if`, `try` or `with` at top level (a route registered
    only when a dependency imports), but not inside another function or a class. A name defined more than once
    (in `if` and `else`, or `try` and `except`) keeps every definition: it reaches a command if any of them does."""
    found: Dict[str, List[ast.AST]] = {}
    pending = list(tree.body)
    while pending:
        node = pending.pop(0)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.setdefault(node.name, []).append(node)
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            pending.extend(node.body)
            pending.extend(getattr(node, "orelse", []))
            pending.extend(getattr(node, "finalbody", []))
            for handler in getattr(node, "handlers", []):
                pending.extend(handler.body)
    return found


def _stdlib_names(tree: ast.Module) -> Tuple[Dict[str, str], Set[str]]:
    """`import subprocess as sp` (local alias -> module) and `from subprocess import run [as r]` (local names that
    run a command), anywhere in the module."""
    modules: Dict[str, str] = {}
    names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in SINK_MODULE_CALLS and alias.asname:
                    modules[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module in SINK_MODULE_CALLS and not node.level:
            names.update(alias.asname or alias.name for alias in node.names if alias.name in SINK_MODULE_CALLS[node.module])
    return modules, names


def _sink_aliases(tree: ast.Module) -> Dict[str, str]:
    """Local names bound to a sink function under another name, anywhere in the module."""
    return {alias.asname: alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
            for alias in node.names if alias.asname and alias.name in SINK_FUNCTION_NAMES}


def _decorators(fn: ast.AST, kind: str) -> List[ast.Call]:
    return [deco for deco in getattr(fn, "decorator_list", [])
            if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.func.attr == kind]


def _is_plain_flask(deco: ast.Call) -> bool:
    """A route registered outside the capability system: anything but `<name>_bp.route(...)` (or `bp.route` in a
    synthetic module), such as `<name>_bp.bp.route(...)` straight on Flask or a websocket's `sock.route(...)`."""
    owner = deco.func.value
    return not (isinstance(owner, ast.Name) and (owner.id == "bp" or owner.id.endswith("_bp")))


def _route_hides(deco: ast.Call) -> bool:
    """Mirrors InSetuExtension.route: these declarations make a route human-only."""
    keywords = {kw.arg: kw.value for kw in deco.keywords if kw.arg}
    risk = keywords.get("risk")
    if isinstance(risk, ast.Constant) and str(risk.value).strip().lower() in HIDING_RISKS:
        return True
    audience = keywords.get("audience")
    if isinstance(audience, ast.Constant) and audience.value == "human":
        return True
    mcp = keywords.get("mcp_expose")
    if isinstance(mcp, ast.Constant) and mcp.value is False:
        return True
    methods = keywords.get("methods")
    if isinstance(methods, (ast.List, ast.Tuple)) and not {"mcp_expose", "audience"} & set(keywords):
        names = {m.value for m in methods.elts if isinstance(m, ast.Constant)}
        return "DELETE" in names
    return False


def _first_str_arg(call: ast.Call) -> Optional[str]:
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return None


def _reaching(tree: ast.Module, imported_sinks: frozenset,
              module_sinks: Optional[Dict[str, Set[str]]] = None,
              imported_sink_aliases: Optional[Dict[str, str]] = None) -> Tuple[Dict[str, List[ast.AST]], Set[str]]:
    """The module's own functions, and the names of those that reach a command. `imported_sink_aliases`: local
    names imported from another module that binds them to a sink (`facade.py: ... import execute_binary as run_cmd`)."""
    funcs = _module_functions(tree)
    aliases = {**(imported_sink_aliases or {}), **_sink_aliases(tree)}
    stdlib = _stdlib_names(tree)
    workers: Dict[str, str] = {}
    for name, defs in funcs.items():
        for fn in defs:
            for deco in _decorators(fn, "worker"):
                task = _first_str_arg(deco)
                if task:
                    workers[task] = name
    reaches: Set[str] = set()
    edges: Dict[str, Set[str]] = {}
    for name, defs in funcs.items():
        out: Set[str] = set()
        for fn in defs:
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                if _is_sink(node, imported_sinks, module_sinks, aliases, stdlib):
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
    return funcs, reaches


def scan_module(source: str, imported_sinks: frozenset = frozenset(),
                module_sinks: Optional[Dict[str, Set[str]]] = None) -> List[Tuple[str, int, bool]]:
    """Returns (route rule, line, hidden) for every capability route in the module that reaches a command.
    `imported_sinks` and `module_sinks` name what the cross-module pass found reaching a command elsewhere."""
    return [(rule, line, hidden) for rule, line, hidden, _plain in _scan(ast.parse(source), frozenset(imported_sinks), module_sinks)]


def _scan(tree: ast.Module, imported_sinks: frozenset, module_sinks: Optional[Dict[str, Set[str]]],
          imported_sink_aliases: Optional[Dict[str, str]] = None) -> List[Tuple[str, int, bool, bool]]:
    funcs, reaches = _reaching(tree, imported_sinks, module_sinks, imported_sink_aliases)
    found = []
    for name, defs in funcs.items():
        if name not in reaches:
            continue
        for fn in defs:
            for deco in _decorators(fn, "route"):
                plain = _is_plain_flask(deco)
                found.append((_first_str_arg(deco) or name, deco.lineno, (not plain) and _route_hides(deco), plain))
    return found


def _resolve_relative(module: str, level: int, target: Optional[str], is_package: bool = False) -> str:
    """`from .x import y` in `module`; a package's own __init__ counts as one level deeper than a module."""
    parts = module.split(".") + ([""] if is_package else [])
    base = parts[:-level] if level else []
    return ".".join([p for p in base if p] + ([target] if target else []))


def _imports(dotted: str, tree: ast.Module, modules: Set[str],
             is_package: bool = False) -> Tuple[Dict[str, Tuple[str, str]], Dict[str, str]]:
    """Every insetu import in the module, at any depth (a function-local import binds a name the same way):
    local name -> (module, name) for imported functions, and local alias -> module for imported modules."""
    names: Dict[str, Tuple[str, str]] = {}
    aliases: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = _resolve_relative(dotted, node.level, node.module, is_package) if node.level else (node.module or "")
            if not source.startswith("insetu"):
                continue
            for alias in node.names:
                local = alias.asname or alias.name
                if f"{source}.{alias.name}" in modules:
                    aliases[local] = f"{source}.{alias.name}"
                else:
                    names[local] = (source, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("insetu.") and alias.asname and alias.name in modules:
                    aliases[alias.asname] = alias.name
    return names, aliases


def check_exec_routes(repo_root: Path, report: bool = False, reviewed: Optional[Dict[str, str]] = None) -> List[str]:
    """Returns one message per violation; with report=True also reports each through the fitness reporter.
    `reviewed` replaces EXEC_ROUTE_REVIEWED (for synthetic trees in tests)."""
    reviewed_list = EXEC_ROUTE_REVIEWED if reviewed is None else reviewed
    modules: Dict[str, Tuple[str, ast.Module]] = {}  # dotted name -> (path from the root, tree)
    packages: Set[str] = set()
    for fp in sorted((Path(repo_root) / "insetu").rglob("*.py")):
        if "vendor" in fp.parts or "__pycache__" in fp.parts:
            continue
        parts = fp.relative_to(repo_root).with_suffix("").parts
        dotted = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        if parts[-1] == "__init__":
            packages.add(dotted)
        try:
            modules[dotted] = (fp.relative_to(repo_root).as_posix(), ast.parse(fp.read_text(encoding="utf-8")))
        except (OSError, SyntaxError):
            continue
    known = set(modules)
    imports = {name: _imports(name, tree, known, name in packages) for name, (_rel, tree) in modules.items()}
    defined = {name: set(_module_functions(tree)) for name, (_rel, tree) in modules.items()}
    reach: Dict[str, Set[str]] = {name: set() for name in modules}
    # Names each module binds to a sink by importing it (execute_* under another name, subprocess/os functions).
    bound_sinks: Dict[str, Dict[str, str]] = {
        name: {**{n: _STDLIB_SINK for n in _stdlib_names(tree)[1]}, **_sink_aliases(tree)} for name, (_rel, tree) in modules.items()
    }

    def origin(mod: str, fn: str) -> Tuple[str, str]:
        """Where an imported name is defined, following re-exports (a module that only imports it)."""
        for _hop in range(20):
            if fn in defined.get(mod, ()) or fn not in imports.get(mod, ({}, {}))[0]:
                return mod, fn
            mod, fn = imports[mod][0][fn]
        return mod, fn

    def bound_sink(mod: str, fn: str) -> Optional[str]:
        """The sink `mod.fn` stands for when some module on its re-export trail binds it to one, else None."""
        for _hop in range(20):
            via = bound_sinks.get(mod, {}).get(fn)
            if via:
                return via
            if fn in defined.get(mod, ()) or fn not in imports.get(mod, ({}, {}))[0]:
                return None
            mod, fn = imports[mod][0][fn]
        return None

    def reaching_names(mod: str) -> Set[str]:
        """Names `mod.<name>` that reach a command: its own, and those it imports (a name both imported and defined,
        as in `try: from x import f` / `except ImportError: def f`, reaches if either does)."""
        names = set(reach.get(mod, ())) | set(bound_sinks.get(mod, ()))
        for local, (src, fn) in imports.get(mod, ({}, {}))[0].items():
            src_mod, src_fn = origin(src, fn)
            if src_fn in reach.get(src_mod, ()) or bound_sink(src, fn):
                names.add(local)
        return names

    def sinks_for(name: str) -> Tuple[frozenset, Dict[str, Set[str]], Dict[str, str]]:
        names, aliases = imports[name]
        imported, sink_aliases = set(), {}
        for local, (mod, fn) in names.items():
            via = bound_sink(mod, fn)
            if via:  # judged like the sink it stands for: git by its subcommand
                sink_aliases[local] = via
            elif fn in reaching_names(mod):
                imported.add(local)
        return frozenset(imported), {local: reaching_names(mod) for local, mod in aliases.items()}, sink_aliases

    changed = True
    while changed:  # which functions reach a command, across imports, until nothing changes
        changed = False
        for name, (_rel, tree) in modules.items():
            now = _reaching(tree, *sinks_for(name))[1]
            if now != reach[name]:
                reach[name], changed = now, True

    violations: List[Tuple[str, int, str]] = []
    seen_reviewed: Set[str] = set()
    for name, (rel, tree) in modules.items():
        for rule, line, hidden, plain in _scan(tree, *sinks_for(name)):
            key = f"{rel}::{rule}"
            if key in reviewed_list:
                seen_reviewed.add(key)
                if hidden:
                    violations.append((rel, line, f"Route '{rule}' is now hidden; remove '{key}' from EXEC_ROUTE_REVIEWED."))
                continue
            if plain:
                violations.append((rel, line, (
                    f"Plain Flask route '{rule}' can run a command and can't declare risk; "
                    f"list '{key}' in EXEC_ROUTE_REVIEWED with the reason it is safe, or move it onto the capability system."
                )))
            elif not hidden:
                violations.append((rel, line, (
                    f"Route '{rule}' can run a command but MCP can list and call it and routines can use it. "
                    f"Declare risk=\"exec\" on the route, or, if it is safe to expose, add '{key}' to EXEC_ROUTE_REVIEWED with the reason."
                )))
    for key in sorted(set(reviewed_list) - seen_reviewed):
        violations.append((key.split("::", 1)[0], 1, f"'{key}' is in EXEC_ROUTE_REVIEWED but no longer reaches a command (or is gone); remove it."))
    messages = []
    for rel, line, msg in violations:
        messages.append(f"❌ [VIOLATION: {RULE}] {rel}:{line} — {msg}")
        if report:
            from .core import report_violation
            report_violation(RULE, Path(repo_root) / rel, line, msg)
    return messages
