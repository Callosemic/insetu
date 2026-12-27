"""A move, an archive or a new file only adds: one onto a name that a file or folder already has is refused, never replacing it."""
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from insetu.core.protected_changes import ABSENT as NEW_FILE  # the base_hash of a save that makes a file
from insetu.core.sdk import (FileIdentity, UnresolvablePath, VFSWriteRefused, authorize_vfs_write, file_identity, get_current_origin,
                             has_pending_vfs_write, is_protected_vfs_target)

MOVES = threading.Lock()  # one request's moves, or new file, at a time are checked and queued, so two can't both find a name free


def _wait_for_earlier_writes(ctx, done: str) -> None:
    """A write still queued takes or frees a name too."""
    try:
        ctx.sync_vfs_barrier()
    except TimeoutError:
        raise VFSWriteRefused({"status": "error", "message": f"Earlier changes are still being written, so nothing was {done}. "
                                                             "Try again in a moment."}, status_code=429)  # the offline queue tries a 429 again


def _plain(text: str) -> str:
    """With the line ends that reading a file from the disk gives it."""
    return str(text).replace("\r\n", "\n").replace("\r", "\n")


def new_file_refusal(ctx, filepath: str, texts: List[str]) -> Optional[Dict[str, Any]]:
    """Why a new file can't have this name, or None. One that holds one of its `texts` is no other file: it is this save, sent again
    because the answer was lost, perhaps with more typed since. Call this, and queue the save, under MOVES."""
    if get_current_origin() == "public" or filepath.startswith("ws://") or not ctx.resolve_path(filepath):
        return None  # the VFS refuses it itself, with its own reason
    try:
        place = file_identity(filepath, ctx.workspace_id)
    except UnresolvablePath:
        return None  # the same
    _wait_for_earlier_writes(ctx, "saved")
    authorize_vfs_write(place)  # who may not write there hears that, not what exists
    if not os.path.exists(place.real) and not has_pending_vfs_write(place.real):  # queued since the wait
        return None
    there = ctx.vfs.read(filepath)  # None for a picture
    if there is not None and _plain(there) in map(_plain, texts):
        return None
    return {"filepath": filepath, "kind": "taken", "reason": f"'{filepath}' was not saved: it already exists."}


def refuse_taken_names(ctx, operations: List[Dict[str, Any]], refused: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The moves of a batch that may go on; the others are added to `refused`. A name is taken by what is there now, even if the batch
    moves it away (that may fail), and by an earlier move of the batch. Call this, and queue what is left, under MOVES."""
    if get_current_origin() == "public" or not operations:
        return operations  # the VFS refuses a public write itself
    _wait_for_earlier_writes(ctx, "moved")
    left = []
    landed: Dict[str, str] = {}  # what each earlier move takes: its new place, and where its file or folder is on disk now
    above: Set[str] = set()  # the folders those places are in
    for op in operations:
        found = _places(ctx, op["filepath"], op["dest_path"])
        if found:
            src, dest = found
            authorize_vfs_write(src, dest)  # who may not write there hears that, not what exists
            if src != dest and src.contains(dest):  # the VFS would skip it, and the rest of the batch with it
                refused.append({"filepath": op["filepath"], "kind": "inside_itself",
                                "reason": f"'{op['filepath']}' was not moved: '{op['dest_path']}' is inside it."})
                continue
            taken = os.path.exists(_on_disk(dest, landed)) or dest in above or has_pending_vfs_write(dest.real)  # queued since the wait
            if taken and dest.real != src.real:  # its own name in another case is free
                refused.append({"filepath": op["filepath"], "kind": "taken",
                                "reason": f"'{op['filepath']}' was not moved: '{op['dest_path']}' already exists."})
                continue
            landed[dest] = _on_disk(src, landed)
            above.update(folder.as_posix() for folder in Path(dest).parents)
        left.append(op)
    return left


def _places(ctx, src: str, dest: str) -> Optional[Tuple[FileIdentity, FileIdentity]]:
    """The files a move names, or None when the VFS will refuse one of them, with its own reason."""
    workspace_id = ctx.workspace_id
    if any(path.startswith("ws://") or not ctx.resolve_path(path) for path in (src, dest)) or is_protected_vfs_target(src, workspace_id):
        return None
    if is_protected_vfs_target(dest, workspace_id) and not os.path.isdir(ctx.resolve_path(dest)):  # a folder there is just taken: it may merely hold one
        return None
    try:
        return file_identity(src, workspace_id), file_identity(dest, workspace_id)
    except UnresolvablePath:
        return None


def _on_disk(place: FileIdentity, landed: Dict[str, str]) -> str:
    """Where what will be at `place` is now: an earlier move of the batch may take a file there, or a folder that holds one."""
    for folder in (Path(place), *Path(place).parents):
        if folder.as_posix() in landed:
            now = landed[folder.as_posix()]
            return now if os.path.isfile(now) else Path(now, *Path(place.real).parts[len(folder.parts):]).as_posix()  # nothing is inside a file
    return place.real
