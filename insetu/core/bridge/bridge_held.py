"""A machine's change to a file that holds one of insetu's stored secrets: it waits for a person, untried.

What a patch finds in a file is an answer about the file's text, so a machine gets none here. Its blocks for such a file
are taken out of the batch before anything is applied (`hold`), and the machine is told the same whatever they say. Once
the rest of the batch has landed, the patch's own text goes to the pending changes (`hand_over`). It is applied when a
person opens it (bridge_vfs.read_waiting_patch), to the file as it is then: they see the new text, or why the patch
doesn't fit, and what becomes of the secret. As with any protected change, the ledger holds no row for it.

A delete waits as a protected file's does. A MOVE, ARCHIVE or RELOCATE of such a file is refused, and a RENAME leaves it
out and names it. A person's own patch is applied at once, as before.
"""
from typing import Any, Callable, Dict, List, Tuple

from insetu.core.protected_changes import propose_patch
from insetu.core.sdk import get_current_origin, origin_class
from insetu.core.system.security_io import holds_marker, stored_secrets
from .bridge_transaction import CROSS_FILE_TYPES, PROTECTED_CONFIRMATION_FLAG, BridgeTransaction
from .parser import serialize_blocks_to_yomama

_SCRATCH = "This file holds a stored key, so a patch to it can't be tried in a test run. Send it as a change: it waits for a person."
_REMADE = "This file holds a stored key. To replace it whole, send its new text as one new-file block, without the DELETE_FILE: it waits for a person."
_MARKER = ("A marker like [REDACTED_WORKSPACE_SECRET] stands for a stored key you aren't shown, so a block with one can't fit the file. "
           "Leave that line out: use one block above it and one below.")


def hold(tx: BridgeTransaction, group) -> bool:
    """Takes a group for such a file out of the batch; False when the batch applies it as usual. A header that waits
    for a person anyway (its spelling) is the resolve stage's to answer."""
    uri = group.target_file
    if group.blocks[0].get("type") in CROSS_FILE_TYPES or group.inexact or not tx.holds_key(uri):
        return False
    kept = tx.held.setdefault(uri, [])  # named before any block is kept: the session's rule comes first
    for block in group.blocks:
        why = _refusal(tx, uri, block)
        patch = {"cell_id": block.get("id"), "patch_index": tx.patch_index_of(block), "original_file": uri, "resolved_file": uri,
                 "disk_hash": None, "status": "failed" if why else "resolved", "new_text_helps": False,
                 "resolution_type": None if why else "held", "flags": [], "gate": None, "candidates": [], "syntax_error": None,
                 "error_message": why or None, "available_actions": ["deselect_patch"] if why else []}
        tx.count("total_patches")
        tx.report(patch, patch["status"])
        if not why:
            kept.append((block, patch))
    return True


def _refusal(tx: BridgeTransaction, uri: str, block: Dict[str, Any]) -> str:
    """Why a block isn't kept for a person, by the patch alone, never by the file."""
    if block.get("malformed"):
        return str(block["error"])
    if tx.tree.timeline(uri).transitions:
        return _REMADE
    return _SCRATCH if tx.scratch else _MARKER if holds_marker(serialize_blocks_to_yomama({"": [block]})) else ""


def _patch_text(tx: BridgeTransaction, uri: str) -> str:
    return serialize_blocks_to_yomama({uri: [{k: v for k, v in block.items() if k != "id"} for block, _patch in tx.held[uri]]})


def held_operations(tx: BridgeTransaction) -> List[Dict[str, Any]]:
    """The held patches as `would_refuse` counts them: each takes a place among the pending changes."""
    return [{"action": "save", "filepath": uri, "content": _patch_text(tx, uri), "is_patch": True} for uri, held in tx.held.items() if held]


def given_to(handler: Callable[..., Tuple[Dict[str, Any], int]], *args: Any, **kwargs: Any) -> Dict[str, Any]:
    """The pending changes' answer. One that fails is a refusal, as it is when akasa asks: the rest is written already."""
    try:
        return handler(*args, **kwargs)[0]
    except Exception as exc:
        return {"status": "error", "message": f"The change couldn't be kept for a person ({type(exc).__name__})."}


def hand_over(tx: BridgeTransaction) -> None:
    """Puts the held patches among the pending changes once the rest of the batch is written; a dry run says that it
    would. When the batch stopped, nothing of it is handed over."""
    telemetry = tx.telemetry
    if not tx.held or not telemetry["can_commit"]:
        return
    errors: Dict[str, str] = {}
    for uri, held in tx.held.items():
        if not tx.dry_run:
            answer = given_to(propose_patch, tx.workspace_id, uri, _patch_text(tx, uri), origin=get_current_origin(), source="bridge", reference=tx.pid)
            if answer.get("status") == "pending_confirmation":
                telemetry.setdefault("pending_protected_changes", []).append(
                    {"filepath": uri, **{k: answer.get(k) for k in ("status", "change_id", "message")}})
            else:  # the last place was taken since `ask_protected` counted them
                errors[uri] = str(answer.get("message"))
        for _block, patch in held:
            if uri not in errors and PROTECTED_CONFIRMATION_FLAG not in patch["flags"]:  # a dry run has it already
                patch["flags"] = [*patch["flags"], PROTECTED_CONFIRMATION_FLAG]
    kept = [uri for uri in tx.held if uri not in errors]
    if kept:
        telemetry["warning"] = " ".join(filter(None, [telemetry.get("warning"), (
            f"{', '.join(kept)} holds a stored key, so this change to it wasn't tried: it waits for a person, who sees whether it fits.")]))
    if errors:
        message = "Not handed over: " + "; ".join(f"{uri}: {why}" for uri, why in errors.items())
        telemetry.update(can_commit=False, status="failed", message=message, error=message)
        tx.fail_unwritten({fp for p in telemetry["patches"] for fp in p.get("changed_files") or []} - set(errors), errors)


def unread(ctx, text: str) -> str:
    """`text`, or "" when it holds a stored secret and a machine is asking: what a repair may be tried against."""
    machine = origin_class(get_current_origin()) != "human"
    return "" if machine and any(secret in text for secret in stored_secrets(ctx)) else text


class Unrecorded:
    """A context for a run that leaves nothing behind: a machine can read the error log, and how much the caches hold."""
    unrecorded = True

    def __init__(self, ctx):
        self._ctx = ctx

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)

    def emit_background(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def reading(ctx, telemetry: Dict[str, Any], before: str, after: str) -> Tuple[str, str, str]:
    """What the person is shown of a waiting patch: the file's new text, why it can't be written ("" when it can), and
    what becomes of the stored secret."""
    if not telemetry["can_commit"]:
        told = [str(p["error_message"]) for p in telemetry["patches"] if p.get("error_message") and p.get("status") != "auto_skipped"]
        return before, "This patch doesn't fit the file: " + (telemetry.get("message") or " ".join(dict.fromkeys(told)) or "it was refused."), ""
    if after == before:
        return before, "This patch changes nothing: the file already reads so.", ""
    held = [secret for secret in stored_secrets(ctx) if secret in before]
    if not held:
        return after, "", ""
    return after, "", ("This change changes or removes a stored key in this file. Look at its lines before you confirm."
                       if any(after.count(secret) < before.count(secret) for secret in held)
                       else "This file holds a stored key. All of its text is still there after this change.")
