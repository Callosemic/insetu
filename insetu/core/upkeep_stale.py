"""Upkeep a session's read-only set holds: recorded as stale, rebuild pending, never lost and never reported done.

When the host's own upkeep ('system': the Cartographer's CODE_INDEX.md, say) is refused because the active step's
read-only set holds the file (the write rules' rule 3), the writer runs its write through `upkeep_write`: the refusal
is recorded here, keyed by the file's identity URI, in a small list in the workspace's control folder
(`cache/upkeep_stale.json`, written through the VFS), with the hook that redoes it. `is_stale` and the Cartographer's
status show it. `release_due` runs the rebuild of each entry no live read-only set holds any more; the entry stays
until its writer has rebuilt the file (`clear`), so a partial or failed rebuild never drops it. An entry whose file
this workspace can no longer resolve (its repository gone, its volume unmounted) is dropped and reported, never
retried.

The backgrounder (write-rules model §3): `backgrounder_pass`, scheduled about every minute, finds the leases that ended
(announcing them, which frees their sets) and redoes due upkeep. A session's turn ending redoes it too
(session_writes); a step's registration never does, so a session moving through steps starts no redo storm.
"""
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

from insetu.core.sdk import (UnresolvablePath, VFSWriteError, execution_frame, file_identity, get_tenant_control_dir, hooks,
                             load_json_config, save_json_config, sweep_leases, sync_vfs_barrier)
from insetu.core.session_writes import UpkeepHeld, holds

_LOCK = threading.RLock()
LANDING_TIMEOUT_SECONDS = 30.0


def _path(workspace_id: str) -> str:
    return (Path(get_tenant_control_dir(workspace_id)) / "cache" / "upkeep_stale.json").as_posix()


def stale_entries(workspace_id: str) -> Dict[str, Dict[str, Any]]:
    """The recorded entries, by identity URI: {since, session_id, redo}."""
    with _LOCK:
        return dict((load_json_config(_path(workspace_id), {}) or {}).get("stale") or {})


def _save(workspace_id: str, entries: Dict[str, Dict[str, Any]]) -> None:
    with execution_frame(origin="system", workspace_id=workspace_id):  # the host's own bookkeeping, in its control folder
        save_json_config(_path(workspace_id), {"stale": entries}, workspace_id=workspace_id)


def is_stale(workspace_id: str, uri: str) -> bool:
    """Whether a file's upkeep is pending: its last rebuild was held by a session's read-only set."""
    entries = stale_entries(workspace_id)
    try:
        return str(uri) in entries or file_identity(str(uri), workspace_id).uri in entries
    except UnresolvablePath:
        return False


def _record(workspace_id: str, uris: List[str], session_id: str, redo: str) -> None:
    with _LOCK:
        entries = stale_entries(workspace_id)
        for uri in uris:
            entries[uri] = {"since": time.time(), "session_id": session_id, "redo": redo}
        _save(workspace_id, entries)


def upkeep_write(workspace_id: str, write: Callable[[], Any], redo: str, uri: str = "") -> bool:
    """Runs an upkeep write and waits for it to land. True when it landed; False when a read-only set held it, when
    akasa's worker failed to write it, or when its landing wasn't confirmed in time (`uri` names the file then): it is
    recorded as stale, with the hook `redo` that rebuilds it, and the caller must not treat the work as done."""
    try:
        answer = write()
    except UpkeepHeld as held:
        _record(workspace_id, held.held, held.session_id, redo)
        return False
    ticket = answer.get("ticket") if isinstance(answer, dict) else None
    if ticket:
        try:
            sync_vfs_barrier(workspace_id, timeout=LANDING_TIMEOUT_SECONDS, seqs=[ticket])
        except (VFSWriteError, TimeoutError):  # failed, or not confirmed: a rebuild is safe either way
            _record(workspace_id, [_identity_key(workspace_id, uri)] if uri else [], "", redo)
            return False
    return True


def _identity_key(workspace_id: str, uri: str) -> str:
    try:
        return file_identity(str(uri), workspace_id).uri or str(uri)
    except UnresolvablePath:
        return str(uri)


def clear(workspace_id: str, uri: str) -> None:
    """The writer's rebuild of the file landed (or the file was current): its entry, if any, is done."""
    with _LOCK:
        entries = stale_entries(workspace_id)
        key = _identity_key(workspace_id, uri)
        if entries.pop(str(uri), None) is not None or entries.pop(key, None) is not None:
            _save(workspace_id, entries)


def release_due(workspace_id: str) -> List[str]:
    """Runs, as the host's upkeep, the rebuild hook of every entry that no live read-only set holds any more, and
    returns those identity URIs. An entry stays until its writer has rebuilt the file (`clear`): a rebuild that fails or
    is held again is never lost. An entry whose file no longer resolves in this workspace is dropped and reported."""
    with _LOCK:
        entries = stale_entries(workspace_id)
        released, gone = [], []
        for uri in list(entries):
            try:
                ident = file_identity(uri, workspace_id)
            except UnresolvablePath:
                ident = None
            if ident is None:
                gone.append(uri)
            elif not holds(workspace_id, ident):
                released.append(uri)
        hooks_to_run = sorted({entries[u].get("redo") for u in released if entries[u].get("redo")})
        if gone:
            _save(workspace_id, {u: e for u, e in entries.items() if u not in gone})
    with execution_frame(origin="system", workspace_id=workspace_id):
        for uri in gone:
            hooks.emit_system_error(source="Upkeep", error_type="StaleUpkeepDropped",
                                    message=f"Pending upkeep of {uri} was dropped: the file no longer resolves in this "
                                            "workspace (its repository or volume is gone), so it can't be rebuilt.",
                                    workspace_id=workspace_id)
        for hook in hooks_to_run:
            hooks.emit(hook, workspace_id=workspace_id)
    return released


def backgrounder_pass(workspace_id: str) -> List[str]:
    """One pass of the upkeep backgrounder (about every minute): finds the workspace's leases that ended, which
    announces them and frees their sets, then redoes the upkeep that is due. Returns what it redid."""
    sweep_leases(workspace_id)
    return release_due(workspace_id)
