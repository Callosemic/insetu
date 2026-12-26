"""A move or an archive only adds: one onto a name that a file or folder already has is refused, never replacing it."""
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from insetu.core.sdk import (FileIdentity, UnresolvablePath, VFSWriteRefused, authorize_vfs_write, file_identity, get_current_origin,
                             has_pending_vfs_write, is_protected_vfs_target)

MOVES = threading.Lock()  # one request's moves at a time are checked and queued, so two can't both find a name free


def refuse_taken_names(ctx, operations: List[Dict[str, Any]], refused: List[Dict[str, Any]], moves: int = 1) -> List[Dict[str, Any]]:
    """The moves and deletes of a batch that may go on; the others are added to `refused`. A name is taken by what is there now, even if
    the batch moves it away (that may fail), and by an earlier move of the batch. When any of the `moves` that the batch asked for isn't
    done, no delete of it is: it could be of the file that stayed. Call this, and queue what is left, under MOVES."""
    if get_current_origin() == "public" or not moves:
        return operations  # the VFS refuses a public write itself
    try:
        ctx.sync_vfs_barrier()  # a write still queued takes or frees a name too
    except TimeoutError:
        raise VFSWriteRefused({"status": "error", "message": "Earlier changes are still being written, so nothing was moved. "
                                                             "Try again in a moment."}, status_code=429)  # the offline queue tries a 429 again
    left = []
    landed: Dict[str, str] = {}  # what each earlier move takes: its new place, and where its file or folder is on disk now
    above: Set[str] = set()  # the folders those places are in
    for op in operations:
        found = _places(ctx, op["filepath"], op["dest_path"]) if op["action"] == "move" else None
        if found and (found[0] == found[1] or not found[0].contains(found[1])):  # a folder can't go into itself: the VFS skips it
            src, dest = found
            authorize_vfs_write(src, dest)  # who may not write there hears that, not what exists
            taken = os.path.exists(_on_disk(dest, landed)) or dest in above or has_pending_vfs_write(dest.real)  # queued since the wait
            if taken and dest.real != src.real:  # its own name in another case is free
                refused.append({"filepath": op["filepath"], "kind": "taken",
                                "reason": f"'{op['filepath']}' was not moved: '{op['dest_path']}' already exists."})
                continue
            landed[dest] = _on_disk(src, landed)
            above.update(folder.as_posix() for folder in Path(dest).parents)
            moves -= 1
        left.append(op)
    if not moves:
        return left
    refused += [{"filepath": op["filepath"], "kind": "not_moved", "reason": f"'{op['filepath']}' was not deleted: a move in the same batch was not done."}
                for op in left if op["action"] == "delete"]
    return [op for op in left if op["action"] != "delete"]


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
