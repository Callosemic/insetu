"""A session's read-only paths, and the one check every machine write of a workspace file passes (Decisions 12-18 Q1).

Read-only belongs to the session: it came in with the chat and the agent, not with the plan alone. The agent registers
each session's read-only URIs here (the active step's reads, run pins outside the active targets, the person's
reference attachments); this module knows those sets, not steps or plans. The rule:

- A person ('ui' or 'cli') writes without a session, and their direct writes are theirs: nothing here refuses them.
- A machine (any other origin, a missing one included) writes a workspace file only inside a write session that a
  person's turn opened (`open_write_session`), and never a file in that session's read-only set (or a folder holding
  one, for a move or delete). A machine can't open a write session, so MCP and scheduled runs write no workspace file.
- "Workspace file" means any path outside a control folder (the host's data, settings and caches, governed by akasa's
  configuration gate): the repositories and anything else the workspace holds. The check never loads config: it runs
  inside config saves, where that deadlocks. A write touching a protected file is left to akasa's protected-change
  handler, which holds it for a person or refuses it: nothing is written.

Where it is checked: `install()` chains `authorize_session_write` into akasa's VFS write gate, after akasa's own
configuration gate. Every save, move, delete and bulk write passes that gate with the physical paths it will actually
write, so a new write route can't skip the check. Writers that record something before their files are flushed (the
bridge's ledger, bridge.revert) also call `session_write_refusal` first, for a clean refusal with nothing recorded.
"""
import contextlib
import threading
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, Iterator, List, Optional, Tuple

from insetu.core.sdk import (execution_frame, get_control_dir_name, get_current_baggage, get_current_frame, get_current_origin,
                             is_protected_vfs_target, origin_class, register_state_reset, require_config_write_permission,
                             resolve_physical_path, set_vfs_write_authorizer)

WRITE_SESSION_KEY = "write_session"
_NO_ORIGIN = object()
_LOCK = threading.Lock()
_READONLY: Dict[Tuple[str, str], FrozenSet[str]] = {}


def _reset_state() -> None:
    with _LOCK:
        _READONLY.clear()


register_state_reset(_reset_state)


class SessionWriteRefused(PermissionError):
    """A machine write the session rule refuses: a read-only file of its session, or a workspace file with no session."""


def register_session_readonly(workspace_id: str, session_id: str, uris: Iterable[str]) -> None:
    """Sets a session's read-only URIs, replacing the earlier set. The agent calls this before each step it runs."""
    if session_id:
        with _LOCK:
            _READONLY[(workspace_id or "default", session_id)] = frozenset(str(u) for u in uris or [] if u)


def session_readonly(workspace_id: str, session_id: str) -> Optional[FrozenSet[str]]:
    """A session's registered read-only URIs, or None when the session has registered none."""
    with _LOCK:
        return _READONLY.get((workspace_id or "default", session_id or ""))


@contextlib.contextmanager
def open_write_session(session_id: Optional[str]) -> Iterator[None]:
    """Opens `session_id`'s writes for the machine work a person's turn starts (frame baggage, inherited by threads
    and jobs). Only a person opens one: under any other origin this keeps whatever session is already open, or none."""
    if session_id and origin_class(get_current_origin()) == "human":
        with execution_frame(baggage={WRITE_SESSION_KEY: str(session_id)}):
            yield
    else:
        yield


def current_write_session() -> str:
    """The write session open in this frame, or ""."""
    return str(get_current_baggage().get(WRITE_SESSION_KEY) or "")


def _physical(uri: str, workspace_id: str) -> str:
    try:
        resolved = resolve_physical_path(uri, workspace_id)
    except Exception:
        return ""
    return Path(resolved).as_posix() if resolved else ""


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _refusal(workspace_id: str, targets: List[Tuple[str, str]], origin) -> str:
    """targets: (name to report, physical path). The session rule for one write; "" when it may go ahead."""
    who = get_current_origin() if origin is _NO_ORIGIN else origin
    if origin_class(who) != "machine":  # a person, or the host's own upkeep ('system'); a missing origin is a machine's
        return ""
    if any(path and is_protected_vfs_target(path) for _name, path in targets):
        return ""  # akasa hands a write touching a protected file to its handler, which holds or refuses it: nothing is written
    control = get_control_dir_name()  # host data and caches; every other path a write touches is the workspace's files
    hits = [(name, path) for name, path in targets if path and control not in Path(path).parts]
    if not hits:
        return ""
    names = ", ".join(sorted({name for name, _ in hits}))
    sid = current_write_session()
    if not sid:
        return (f"Refused for origin '{who or 'missing'}': a machine writes workspace files only inside an agent session a "
                f"person started ({names}). "
                "Ask the person to make this change, or make it from their agent session.")
    readonly = session_readonly(workspace_id, sid)
    if readonly is None:
        return f"Refused: session '{sid}' has registered no read-only set, so its writes can't be checked ({names})."
    for uri in sorted(readonly):
        ro_path = _physical(uri, workspace_id)
        for name, path in hits:
            if ro_path and _within(ro_path, path):
                return (f"Refused: '{uri}' is read-only in session '{sid}' ({name} would write it); request a move to "
                        "targets via TASK_MANAGE UPDATE first.")
    return ""


def session_write_refusal(workspace_id: str, uris: Iterable[str], origin=_NO_ORIGIN) -> str:
    """The session rule for URIs about to be written, as the write gate will apply it: the refusal, or "".
    `origin` defaults to the active frame's; None stands for a missing origin, which counts as a machine's."""
    return _refusal(workspace_id, [(str(u), _physical(str(u), workspace_id)) for u in uris or [] if u], origin)


def authorize_session_write(*physical_paths) -> None:
    """akasa's VFS write gate, as installed: akasa's configuration gate first, then the session rule on the physical
    paths the write touches. Raises PermissionError (SessionWriteRefused for the session rule)."""
    require_config_write_permission(*physical_paths)
    frame = get_current_frame()
    workspace_id = (frame.workspace_id if frame is not None else None) or "default"
    paths = [Path(str(p)).as_posix() for p in physical_paths if p]
    refusal = _refusal(workspace_id, [(p, p) for p in paths], _NO_ORIGIN)
    if refusal:
        raise SessionWriteRefused(refusal)


def install() -> None:
    """Makes the session rule part of akasa's VFS write gate. Called once at boot (app.py)."""
    set_vfs_write_authorizer(authorize_session_write)


def uninstall() -> None:
    """Puts back akasa's own gate (for tests that install the rule and must leave the process as they found it)."""
    set_vfs_write_authorizer(require_config_write_permission)
