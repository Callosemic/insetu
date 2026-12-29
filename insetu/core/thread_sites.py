"""Finds where Python code starts threads and timers, and in whose context.

Shared by the thread rule (tests/fitness/rules_threads.py) and by the check of workspace extensions before they load, so
both see the same things. Standard library only.
"""
import ast
from typing import Dict, Iterator, Optional, Tuple

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _context_call_kind(expr: Optional[ast.AST]) -> Optional[str]:
    """'Context' or 'copy_context' for a call of that name, else None."""
    if isinstance(expr, ast.Call):
        fn = expr.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        if name in ("Context", "copy_context"):
            return name
    return None


def _context_variables(scope: ast.AST) -> Dict[str, Optional[str]]:
    """What each simple variable of this scope holds: a kind of context, or None for anything else or a mix.
    Nested functions and classes are scopes of their own and are left out."""
    kinds: Dict[str, Optional[str]] = {}
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Lambda)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name):
                kind = _context_call_kind(node.value)
                kinds[target.id] = kind if kinds.get(target.id, kind) == kind else None
        stack.extend(ast.iter_child_nodes(node))
    if isinstance(scope, _FUNCTIONS):
        # A parameter hides an outer variable of the same name, and what it holds isn't known here.
        a = scope.args
        for arg in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg):
            if arg is not None:
                kinds.setdefault(arg.arg, None)
    return kinds


def find_thread_sites(tree: ast.AST) -> Iterator[Tuple[ast.AST, str, Optional[str]]]:
    """(node, enclosing function name, context kind) for every threading.Thread/Timer construction or subclass, aliases
    included ('import threading as _threading', 'from threading import Thread as T').

    The context kind is 'Context' or 'copy_context' when the target (a Timer's function) is that context's .run, made in
    place or held in a variable of an enclosing scope, else None. The walk keeps its own stack and looks at each scope's
    variables once, because it also reads files nobody has reviewed: neither depth nor length may bring it down.
    """
    modules = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == "threading"}
    imported = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "threading"
                for a in n.names if a.name in ("Thread", "Timer")}
    variables: Dict[ast.AST, Dict[str, Optional[str]]] = {}

    def _is_thread_ref(fn: ast.AST) -> bool:
        return ((isinstance(fn, ast.Attribute) and fn.attr in ("Thread", "Timer") and isinstance(fn.value, ast.Name)
                 and fn.value.id in modules) or (isinstance(fn, ast.Name) and fn.id in imported))

    def _variable_kind(name: str, scope) -> Optional[str]:
        while scope is not None:
            node, outer = scope
            if node not in variables:
                variables[node] = _context_variables(node)
            if name in variables[node]:
                return variables[node][name]
            scope = outer
        return None

    def _target_kind(call: ast.Call, scope) -> Optional[str]:
        targets = [kw.value for kw in call.keywords if kw.arg in ("target", "function")]
        if len(call.args) >= 2:
            targets.append(call.args[1])  # Thread(group, target) and Timer(interval, function)
        for target in targets:
            if isinstance(target, ast.Attribute) and target.attr == "run":
                if isinstance(target.value, ast.Name):
                    return _variable_kind(target.value.id, scope)
                return _context_call_kind(target.value)
        return None

    stack = [(tree, "<module>", (tree, None))]
    while stack:
        node, func_name, scope = stack.pop()
        if isinstance(node, ast.Call) and _is_thread_ref(node.func):
            yield node, func_name, _target_kind(node, scope)
        elif isinstance(node, ast.ClassDef) and any(_is_thread_ref(b) for b in node.bases):
            yield node, func_name, None
        if isinstance(node, _FUNCTIONS):
            func_name, scope = node.name, (node, scope)
        stack.extend((child, func_name, scope) for child in reversed(list(ast.iter_child_nodes(node))))
