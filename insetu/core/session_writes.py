"""A session's read-only paths, and the one check every machine write of a workspace file passes (Decisions 12-18 Q1).

Read-only belongs to the session: it came in with the chat and the agent, not with the plan alone. The agent registers
each session's read-only URIs here (the active step's reads, run pins outside the active targets, the person's
reference attachments); this module knows those sets, not steps or plans. The rule, in the write-rules order, on
each path's identity (akasa's: `==` and `contains`, never a spelling):

- A person ('ui' or 'cli') writes without a session, and their direct writes are theirs: nothing here refuses them.
- Read-only (rule 3): a write touching a file of the open session's read-only set (or a folder holding one, or a file
  in a read-only folder) is refused. Nothing is exempt from this rule: not a protected file, not a control folder, not
  the host's own upkeep ('system').
- Protected (rule 4): a protected path is left to akasa's protected-change handler, which holds it for a person or
  refuses it. It is judged path by path: one protected path never exempts the rest of a write. akasa sends a
  machine's write in a protected volume (ctx://prompts, ctx://routines) to the same handler, after this rule.
- No session (rule 5): any other origin (a missing one included) writes a workspace file only inside a write session
  that a person's turn opened (`open_write_session`). A machine can't open one, so MCP and scheduled runs write no
  workspace file. The host's upkeep skips this rule. "Workspace file" means any path outside the real control folders
  (the daemon's and the workspace's: host data, settings and caches, governed by akasa's configuration gate); a folder
  that only has their name is a workspace folder. The check never loads config: it runs inside config saves, where
  that deadlocks.

Leases (write-rules model §3, approved 12-20 16:16 ET; the lease itself is akasa's, ADR 0020): a session's
read-only set is held under the session's lease (`session:<id>` in its workspace). Only activity renews it: opening
the session's writes for a turn, registering a step's set, and the session's own allowed writes. After the idle
timeout (the agent's `session_lease_idle_minutes` setting, default 30, as its last turn read it) it lapses. A set counts only while its
lease instance is live. A finished turn releases the lease at once, unless work the turn started (which carries the
lease) still holds it; the set ends with the lease. A machine write whose session's lease instance has ended is
refused, and never sooner. A session whose lease lapsed takes a new instance on its next activity, its set is
re-registered under it, and `resume_session_lease` names the held files that changed meanwhile.

Where it is checked: `install()` chains `authorize_session_write` into akasa's VFS write gate, after akasa's own
configuration gate. akasa calls that gate once per write or batch with the identity of every path it touches, so a new
write route can't skip the check. Writers that record something before their files are flushed (bridge.revert) and
the bridge's dry runs also call `session_write_refusal`, which applies the same rule to URIs.
"""
import contextlib
import os
import threading
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, Iterator, List, NamedTuple, Optional, Tuple

from insetu.core.sdk import (AuthorityRefusal, FileIdentity, UnresolvablePath, acquire_lease, carry_lease, current_leases, execution_frame,
                             file_identity, get_control_dir_name, get_current_baggage, get_current_frame,
                             get_current_origin, get_daemon_cwd, get_tenant_control_dir, hooks,
                             is_protected_vfs_target, lease_is_live, origin_class, path_identity,
                             register_state_reset, release_lease, renew_lease, require_config_write_permission,
                             set_vfs_write_authorizer)

WRITE_SESSION_KEY = "write_session"
TURN_KEY = "session_turn"  # in the baggage of a turn's work: which turn of its session registers a set
DEFAULT_IDLE_MINUTES = 30
_NO_ORIGIN = object()
_LOCK = threading.Lock()


class _Held(NamedTuple):
    lease_id: str  # the lease instance the set is held under
    uris: FrozenSet[str]
    prints: Dict[str, Optional[Tuple]]  # what each held file looked like when registered, to name what changed
    settled: bool  # its turn finished: the set ends with the lease (a paused session keeps it to resume)
    turn: Optional[str] = None  # the turn that holds it ("" or None: unknown, so any turn's end ends it)


_READONLY: Dict[Tuple[str, str], _Held] = {}
_SESSION_LOCKS: Dict[Tuple[str, str], "threading.RLock"] = {}


def _session_lock(workspace_id: str, session_id: str):
    """One session's lease decisions, one thread at a time: a turn's end decides "mine" and releases under it, so a
    step can't register under the instance being released (bc-r3r-O-01, round 4). Taken before _LOCK, never inside
    it. Reentrant: a lookup under it can run hooks, and one that registers in the same thread must not deadlock."""
    with _LOCK:
        return _SESSION_LOCKS.setdefault((workspace_id, session_id), threading.RLock())


def _reset_state() -> None:
    with _LOCK:
        _READONLY.clear()
        _IDLE_MINUTES.clear()
        _SESSION_LOCKS.clear()


register_state_reset(_reset_state)


class SessionWriteRefused(AuthorityRefusal):
    """A machine write the session rule refuses: a read-only file of its session, or a workspace file with no session."""


class UpkeepHeld(SessionWriteRefused):
    """The host's own upkeep ('system') refused because a session's read-only set holds files it would write: `held`
    names them (identity URIs). The writer records them as stale, rebuild pending (insetu.core.upkeep_stale)."""

    def __init__(self, message: str, held: List[str], session_id: str):
        super().__init__(message)
        self.held, self.session_id = held, session_id


def _lease_name(session_id: str) -> str:
    """The session's lease name; a '/' or '#' in its id (which a lease name may not hold) is percent-encoded."""
    return "session:" + str(session_id).replace("%", "%25").replace("/", "%2F").replace("#", "%23")


_IDLE_MINUTES: Dict[str, float] = {}  # workspace -> the agent's idle timeout setting, as its last turn read it


def _idle_seconds(workspace_id: str) -> float:
    """The session lease's idle timeout in seconds (default 30 minutes)."""
    return _IDLE_MINUTES.get(workspace_id, DEFAULT_IDLE_MINUTES) * 60.0


def _set_idle_minutes(workspace_id: str, minutes) -> None:
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        return
    if 0 < minutes < 1e9:
        with _LOCK:
            _IDLE_MINUTES[workspace_id] = minutes


def _take_lease(workspace_id: str, session_id: str) -> str:
    """Activity in the session: its live lease instance, renewed, or a new one when it has none."""
    return acquire_lease(_lease_name(session_id), workspace_id=workspace_id, idle_timeout=_idle_seconds(workspace_id))


def _print(uri: str, workspace_id: str) -> Optional[Tuple]:
    """What a held file looks like now, to tell whether it changed: its (mtime_ns, size); for a folder, those of every
    file in it. None when it can't be found."""
    ident = _identity_of(uri, workspace_id)
    real = getattr(ident, "real", None) if ident is not None else None
    try:
        found = os.stat(real or "")
    except OSError:
        return None
    if not Path(real).is_dir():
        return (found.st_mtime_ns, found.st_size)
    inside = []
    for path in Path(real).rglob("*"):
        try:
            st = path.stat()
        except OSError:
            continue
        if path.is_file():
            inside.append((path.relative_to(real).as_posix(), st.st_mtime_ns, st.st_size))
    return tuple(sorted(inside))


def _live(key: Tuple[str, str]) -> Optional[_Held]:
    """The session's set while its lease instance is live; a set whose lease ended and whose turn finished is gone."""
    with _LOCK:
        held = _READONLY.get(key)
    if held is None:
        return None
    if lease_is_live(held.lease_id):
        return held
    if held.settled:
        with _LOCK:
            if _READONLY.get(key) is held:
                del _READONLY[key]
    return None


@contextlib.contextmanager
def session_turn(turn_id: str) -> Iterator[None]:
    """Runs a turn's work as that turn: the sets it registers are its own, so another turn's end leaves them alone."""
    with execution_frame(baggage={TURN_KEY: str(turn_id or "")}):
        yield


def _current_turn() -> str:
    return str(get_current_baggage().get(TURN_KEY) or "")


def register_session_readonly(workspace_id: str, session_id: str, uris: Iterable[str]) -> None:
    """Sets a session's read-only URIs, replacing the earlier set, held under the session's lease (taken or renewed:
    registering is activity), as the current turn's. The agent calls this before each step it runs. A held file is
    looked at once per hold, not on every step. Redoes no held upkeep: that is the backgrounder's
    (insetu.core.upkeep_stale), so a step that moves on doesn't start a redo storm."""
    if session_id:
        wid = workspace_id or "default"
        with _session_lock(wid, session_id):
            lease_id = _take_lease(wid, session_id)
            frozen = frozenset(str(u) for u in uris or [] if u)
            with _LOCK:
                prior = _READONLY.get((wid, session_id))
            known = prior.prints if prior is not None and prior.lease_id == lease_id and not prior.settled else {}
            prints = {uri: known[uri] if uri in known else _print(uri, wid) for uri in frozen}
            with _LOCK:
                _READONLY[(wid, session_id)] = _Held(lease_id, frozen, prints, False, _current_turn())


def unregister_session_readonly(workspace_id: str, session_id: str, turn: Optional[str] = None) -> None:
    """The session's turn finished (settled, cancelled, failed) or the session ended: its lease is released once no
    work the turn started holds it, and the set ends with the lease (at once when nothing holds it). Held upkeep the
    end frees is redone then (here, or when the lease's end is announced). `turn`: the turn that ended; it ends only
    its own set, or a finished turn's set its lease took back, never a later turn's (a cancelled turn's thread can end
    after the next turn started). None (a cancel, the session archived or deleted) ends whatever the session holds."""
    wid = workspace_id or "default"
    with _session_lock(wid, session_id or ""):  # decided and released as one step (bc-r3r-O-01)
        with _LOCK:
            held = _READONLY.get((wid, session_id or ""))
            mine = held is not None and (turn is None or not held.turn or held.turn == turn or held.settled)
            if mine:
                _READONLY[(wid, session_id or "")] = held._replace(settled=True)
        if not mine:
            return
        release_lease(held.lease_id, wait_for_work=True)
    if _live((wid, session_id or "")) is None:
        from insetu.core.upkeep_stale import release_due as _release_due
        _release_due(wid)


def resume_session_lease(workspace_id: str, session_id: str, idle_minutes=None, turn: Optional[str] = None) -> List[str]:
    """Activity at the start of a session's turn: its lease is taken or renewed. When its earlier instance ended while
    the session kept a set (a paused turn left idle past the timeout), the set is held again under the new instance,
    and the held files that changed meanwhile are returned (identity URIs as registered), so the agent can be told
    its context may be stale. A live session gets []. `idle_minutes` is the agent's idle timeout setting. The turn
    (`turn`, else the current one) takes over a paused turn's set, so its own end ends it."""
    wid = workspace_id or "default"
    turn = _current_turn() if turn is None else turn
    if idle_minutes is not None:
        _set_idle_minutes(wid, idle_minutes)
    if not session_id:
        return []
    with _session_lock(wid, session_id):  # never between a turn end's decision and its release
        return _resume(wid, session_id, turn)


def _resume(wid: str, session_id: str, turn: str) -> List[str]:
    with _LOCK:
        held = _READONLY.get((wid, session_id))
    if held is not None and held.settled and not lease_is_live(held.lease_id):
        _live((wid, session_id))  # a finished turn's set ended with its lease: never held again
        held = None
    lease_id = _take_lease(wid, session_id)
    if held is not None and held.lease_id == lease_id:
        with _LOCK:
            if turn and _READONLY.get((wid, session_id)) is held and not held.settled:
                _READONLY[(wid, session_id)] = held._replace(turn=turn)
        return []
    if held is None:
        return []
    prints = {uri: _print(uri, wid) for uri in held.uris}  # looked at outside the lock: a lookup can run hooks
    with _LOCK:
        if _READONLY.get((wid, session_id)) is not held:
            return []  # changed meanwhile (a step registered): nothing to hold again
        _READONLY[(wid, session_id)] = _Held(lease_id, held.uris, prints, False, turn or held.turn)
    return sorted(uri for uri in held.uris if prints[uri] != held.prints.get(uri))


@contextlib.contextmanager
def turn_lease(workspace_id: str, session_id: str) -> Iterator[str]:
    """Around the submit of a session's turn: the session's lease (taken or renewed: a turn is activity) is carried, so
    the turn's own run holds it until it ends, as any work the session starts does."""
    wid = workspace_id or "default"
    # Under the session's lock until the submit (the run's hold) is in: a turn's end can't release the instance
    # between the take and the hold (the r4 check). The submit only queues the turn, so the lock is short.
    with _session_lock(wid, session_id or ""):
        lease_id = _take_lease(wid, session_id)  # the turn itself resumes a lapsed set and says what changed
        with carry_lease(lease_id):              # (`resume_session_lease`)
            yield lease_id


def session_lease_id(workspace_id: str, session_id: str) -> str:
    """The lease instance the session's set is held under ("" when it has none)."""
    with _LOCK:
        held = _READONLY.get((workspace_id or "default", session_id or ""))
    return held.lease_id if held is not None else ""


def readonly_sets(workspace_id: str) -> List[FrozenSet[str]]:
    """Every live read-only set of the workspace's sessions."""
    with _LOCK:
        keys = [key for key in _READONLY if key[0] == (workspace_id or "default")]
    return [held.uris for held in (_live(key) for key in keys) if held is not None]


def holds(workspace_id: str, ident: FileIdentity) -> bool:
    """Whether any live read-only set of the workspace holds the identity (the file, or a folder over it)."""
    for uris in readonly_sets(workspace_id):
        for uri in uris:
            ro_ident = _identity_of(uri, workspace_id)
            if ro_ident is not None and _overlaps(ro_ident, ident):
                return True
    return False


def session_readonly(workspace_id: str, session_id: str) -> Optional[FrozenSet[str]]:
    """A session's live read-only URIs, or None when it has none (never registered, or its lease ended)."""
    held = _live((workspace_id or "default", session_id or ""))
    return held.uris if held is not None else None


@hooks.on("lease_ended")
def _session_lease_ended(lease_id=None, name=None, workspace_id=None, **_kwargs):
    """A session's lease ended (found by a call, a sweep or the backgrounder): a finished turn's set goes with it, and
    held upkeep it freed is redone. A paused session keeps its set, to resume under a new instance."""
    if not str(name or "").startswith("session:"):
        return
    wid = workspace_id or "default"
    with _LOCK:
        keys = [key for key, held in _READONLY.items() if held.lease_id == lease_id]
    for key in keys:
        _live(key)
    from insetu.core.upkeep_stale import release_due as _release_due
    _release_due(wid)


@contextlib.contextmanager
def open_write_session(session_id: Optional[str]) -> Iterator[None]:
    """Opens `session_id`'s writes for the machine work a person's turn starts (frame baggage, inherited by threads
    and jobs), carrying the session's lease (taken or renewed: a turn is activity), so the jobs, background hooks and
    queued writes the turn starts hold it until they end. Only a person opens one: under any other origin this keeps
    whatever session is already open, or none."""
    if session_id and origin_class(get_current_origin()) == "human":
        frame = get_current_frame()
        wid = (frame.workspace_id if frame is not None else None) or "default"
        with contextlib.ExitStack() as held:
            with _session_lock(wid, str(session_id)):  # a turn's end can't release the instance before it is carried
                resume_session_lease(wid, str(session_id))  # a lapsed session's set is held again under its new instance
                lease_id = session_lease_id(wid, str(session_id)) or _take_lease(wid, str(session_id))
                held.enter_context(carry_lease(lease_id))
            with execution_frame(baggage={WRITE_SESSION_KEY: str(session_id)}):
                yield
    else:
        yield


def current_write_session() -> str:
    """The write session open in this frame, or ""."""
    return str(get_current_baggage().get(WRITE_SESSION_KEY) or "")


def _identity_of(uri: str, workspace_id: str) -> Optional[FileIdentity]:
    try:
        return file_identity(uri, workspace_id)
    except UnresolvablePath:
        return None


def _overlaps(a: FileIdentity, b: FileIdentity) -> bool:
    """A write to one touches the other: the same file, or one is a folder holding the other (both ways)."""
    return a.contains(b) or b.contains(a)


def _control_folders(workspace_id: str) -> List[FileIdentity]:
    """The real control folders a write may meet: the daemon's and the workspace's."""
    folders = []
    for folder in {Path(get_daemon_cwd()).joinpath(get_control_dir_name()), Path(get_tenant_control_dir(workspace_id))}:
        try:
            folders.append(path_identity(folder.resolve().as_posix(), workspace_id))
        except (UnresolvablePath, OSError, RuntimeError):
            continue
    return folders


def _holds_for(workspace_id: str, klass: str, session_id: str) -> List[Tuple[str, str, FileIdentity]]:
    """(session, URI, identity) of every read-only file that stops this write. A machine is held by its own session's
    set; the host's upkeep ('system') by every session's set, whoever triggered it and whatever session it runs in."""
    with _LOCK:
        keys = [(wid, sid) for (wid, sid) in _READONLY
                if wid == (workspace_id or "default") and (klass == "system" or sid == session_id)]
    sets = [(key[1], held.uris) for key, held in ((key, _live(key)) for key in keys) if held is not None]
    holds_ = [(sid, uri, _identity_of(uri, workspace_id)) for sid, uris in sorted(sets) for uri in sorted(uris)]
    return [(sid, uri, ident) for sid, uri, ident in holds_ if ident is not None]


def _protected(ident: FileIdentity) -> bool:
    return is_protected_vfs_target(getattr(ident, "real", None) or str(ident))


def _refusal(workspace_id: str, targets: List[Tuple[str, Optional[FileIdentity]]], origin) -> str:
    """targets: (name to report, identity, None when the path has none). The session rule for one write, in the
    write-rules order; "" when it may go ahead."""
    who = get_current_origin() if origin is _NO_ORIGIN else origin
    klass = origin_class(who)
    if klass == "human":
        return ""
    unresolved = sorted(name for name, ident in targets if ident is None)
    if unresolved:  # rule 1: a path that doesn't resolve is refused, not skipped
        return f"Refused: {', '.join(unresolved)} doesn't resolve to a file in a mounted volume."
    sid = current_write_session()
    ended = _ended_lease(workspace_id, sid) if sid and klass == "machine" else ""  # upkeep is never cut by a lease
    if ended:  # the session's lease instance has ended: its writes are refused (and never sooner)
        names = ", ".join(sorted(name for name, _ in targets))
        return (f"Refused: session '{sid}''s lease {ended} has ended (idle past its timeout, and no run of its work "
                f"still holds it), so its writes stop ({names}). The session takes a new lease on its next turn.")
    readonly = session_readonly(workspace_id, sid) if sid else None
    for holder, uri, ro_ident in _holds_for(workspace_id, klass, sid):  # rule 3: nothing is exempt
        for name, ident in targets:
            if _overlaps(ro_ident, ident):
                return (f"Refused: '{uri}' is read-only in session '{holder}' ({name} would write it); request a move to "
                        "targets via TASK_MANAGE UPDATE first.")
    if klass != "machine":  # the host's own upkeep ('system') skips the no-session rule
        return ""
    control = _control_folders(workspace_id)
    # rule 4 path by path: a protected path goes to akasa's handler, which holds or refuses it; rule 5 for the rest
    hits = [(name, ident) for name, ident in targets
            if not _protected(ident) and not any(folder.contains(ident) for folder in control)]
    if not hits:
        return ""
    names = ", ".join(sorted({name for name, _ in hits}))
    if not sid:
        return (f"Refused for origin '{who or 'missing'}': a machine writes workspace files only inside an agent session a "
                f"person started ({names}). "
                "Ask the person to make this change, or make it from their agent session.")
    if readonly is None:
        return f"Refused: session '{sid}' has registered no read-only set, so its writes can't be checked ({names})."
    return ""


def _ended_lease(workspace_id: str, session_id: str) -> str:
    """The session's lease instance this write is made under, when it has ended: the one the writer carries (a turn's
    work carries its session's lease), else the one the session's set is held under. "" when live or none."""
    prefix = f"{workspace_id or 'default'}/{_lease_name(session_id)}#"
    carried = [lid for lid in current_leases() if lid.startswith(prefix)]
    lease_id = carried[-1] if carried else session_lease_id(workspace_id, session_id)
    return lease_id if lease_id and not lease_is_live(lease_id) else ""


def session_write_refusal(workspace_id: str, uris: Iterable[str], origin=_NO_ORIGIN) -> str:
    """The session rule for URIs about to be written, as the write gate will apply it: the refusal, or "".
    `origin` defaults to the active frame's; None stands for a missing origin, which counts as a machine's."""
    wid = workspace_id or "default"
    return _refusal(wid, [(str(u), _identity_of(str(u), wid)) for u in uris or [] if u], origin)


def authorize_session_write(*identities) -> None:
    """akasa's VFS write gate, as installed: akasa's configuration gate first, then the session rule on the identity of
    every path the write touches (akasa passes FileIdentity values; a real path given directly is turned into its
    identity). Raises PermissionError (SessionWriteRefused for the session rule)."""
    require_config_write_permission(*identities)
    frame = get_current_frame()
    workspace_id = (frame.workspace_id if frame is not None else None) or "default"
    targets = []
    for path in (p for p in identities if p):
        try:
            ident = path if isinstance(path, FileIdentity) else path_identity(str(path), workspace_id)
        except UnresolvablePath:
            ident = None
        targets.append((getattr(ident, "uri", None) or str(path), ident))
    refusal = _refusal(workspace_id, targets, _NO_ORIGIN)
    if refusal and origin_class(get_current_origin()) == "system":  # upkeep is stopped by read-only (rule 3) alone
        ro = _holds_for(workspace_id, "system", current_write_session())
        holders = [h for h, _uri, r in ro if any(i is not None and _overlaps(r, i) for _n, i in targets)]
        held = [getattr(i, "uri", None) or n for n, i in targets if i is not None and any(_overlaps(r, i) for _h, _u, r in ro)]
        if held:
            raise UpkeepHeld(refusal, held, holders[0])
    if refusal:
        raise SessionWriteRefused(refusal)
    sid = current_write_session()
    if sid and origin_class(get_current_origin()) == "machine":  # the session's own write is activity: work that
        lease_id = session_lease_id(workspace_id, sid)           # carries its lease (a recurring job carries none)
        if lease_id and lease_id in current_leases():
            renew_lease(lease_id)


def install() -> None:
    """Makes the session rule part of akasa's VFS write gate. Called once at boot (app.py)."""
    set_vfs_write_authorizer(authorize_session_write)


def uninstall() -> None:
    """Puts back akasa's own gate (for tests that install the rule and must leave the process as they found it)."""
    set_vfs_write_authorizer(require_config_write_permission)
