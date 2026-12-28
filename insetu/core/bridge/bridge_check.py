"""The check stage: the bridge's write rules, on the files the resolve stage settled.

- A header's refusals before anything is applied: a cross-workspace mount (`ws://`) is read-only; folder forms,
  control-plane and credential files, and paths an extension protects are banned; a repository that isn't pinned
  is locked.
- A new file over an existing one waits for a person (OVERWRITE_EXISTING).
- Before the commit: which changed files are protected (the change will wait for a person, S8), an empty batch, the
  session rule (a machine writes only inside a person's session, never its read-only files), and whether the
  protected-change handler would take every protected change: if it refuses one, nothing of the batch is written.
"""
import os
from typing import Any, Dict, Iterable, Optional, Tuple

from insetu.core.protected_changes import would_refuse
from insetu.core.sdk import is_protected_vfs_target
from insetu.core.system.security_io import markers_over_secrets
from insetu.core.utils_core import InSetuURI
from .bridge_held import held_operations
from .bridge_transaction import PROTECTED_CONFIRMATION_FLAG, BridgeTransaction, compile_operations, op_files
from .confirmations import refuse_session_writes
from .parser import group_folder_form_reason

_BANNED_CONTROL_PLANE_FILENAMES = frozenset({
    "host.json",
    "workspaces.json",
    "secrets.json",
    "master_key.txt",
    "attestations.json",
})


def is_protected(tx: BridgeTransaction, uri: str) -> bool:
    """akasa's answer for a file, asked once per file and batch, with the workspace: some files are protected from
    machines only (prompts, routines, extension code), and akasa finds those by it. A file that holds a stored secret
    is one too, to a machine (bridge_held)."""
    if uri not in tx.protected_answers:
        tx.protected_answers[uri] = is_protected_vfs_target(uri, tx.workspace_id) or tx.holds_key(uri)
    return tx.protected_answers[uri]


def _is_banned_bridge_target(uri: InSetuURI, norm_target: str, extra_protected_substrings: Optional[list] = None) -> Optional[str]:
    base_lower = (uri.basename or "").lower()
    norm_lower = norm_target.replace("\\", "/").lower()
    parts_lower = [p.lower() for p in norm_lower.split("/") if p]
    # Workspace extensions (ctx://extensions) may be written here: a machine's write waits for a person (12-22), and
    # insetu only runs files a person approved (S8).
    if base_lower in _BANNED_CONTROL_PLANE_FILENAMES or ".git" in parts_lower or base_lower == ".env" or base_lower.startswith(".env."):
        return f"Security Guardrail: Control-plane and credential file '{uri}' cannot be modified via the Yomama Bridge."
    for prot in (extra_protected_substrings or []):
        if prot and str(prot).lower() in norm_lower:
            return f"Security Guardrail: Protected extension path '{uri}' cannot be modified via the Yomama Bridge."
    return None


def identity_refusal(tx: BridgeTransaction, identity_uri: str, allow_protected: bool = True) -> Optional[str]:
    """The banned-target rule on a resolved file (its identity's canonical URI, so a link is judged by what it
    names): control-plane and credential files, paths an extension protects, and (for a move, rename or archive)
    protected files. A header with no identity is judged by its canonical URI: it is refused either way."""
    if not allow_protected and is_protected(tx, identity_uri):
        return "Kernel Guardrail (S8): Protected files cannot be moved, renamed or archived. Change them in place; the change waits for your confirmation."
    uri = InSetuURI(identity_uri)
    return _is_banned_bridge_target(uri, f"{uri.repo}/{uri.path}".strip("/") if uri.repo else uri.path, tx.protected_substrings)


def identity_checks(tx: BridgeTransaction, identity_uri: str, ident, allow_protected: bool = True) -> Optional[Tuple[str, str]]:
    """(message, flag) when a resolved file may not be written by this batch, else None: the banned-target rule on its
    identity, then the pinned-repository rule on the repository that holds it. The one check every resolved identity
    passes: FILE headers, every directive end, confirmed candidates, RENAME's scope and files."""
    ban = identity_refusal(tx, identity_uri, allow_protected=allow_protected)
    if ban:
        return ban, "banned_target"
    repo = InSetuURI(ident.volume).volume if ident is not None and ident.volume else None
    if repo in tx.sister_repos and repo not in tx.allowed_repos:
        return (f"Execution Lock Triggered: Target repository '{repo}' is not currently pinned in your UI filters. Unpin the active repository or pin 'ALL' to authorize cross-boundary patching.",
                "execution_locked")
    return None


def header_refusal(tx: BridgeTransaction, group) -> Optional[Tuple[str, str]]:
    """(message, flag) when a group's header is refused before anything is applied, else None. Read-only mounts and
    folder forms are judged by how the header is written; the banned-target and pinned-repository rules by its
    identity (a header with none is refused by the resolve stage, after any ban by its name)."""
    if group.header.startswith("ws://") or group.target_file.startswith("ws://"):
        return ("Security Guardrail: Cross-workspace virtual mounts ('ws://') are strictly read-only and cannot be modified via the Yomama Bridge.",
                "read_only_mount")
    folder_form = group_folder_form_reason(group.header, group.blocks)
    if folder_form:
        return folder_form, "banned_target"
    # A header with no identity is still refused by name here (only ever more refusals): its own refusal follows.
    return identity_checks(tx, group.target_file, group.identity) or not_text(tx, group.target_file, group.identity)


def not_text(tx: BridgeTransaction, uri: str, ident) -> Optional[Tuple[str, str]]:
    """(message, flag) for a file that is on disk but can't be read as text, else None. Its read gives nothing, as for a
    path with no file, so without this it would be written over, with no copy in the ledger."""
    if ident is None or tx.tree.read(uri) is not None or tx.tree.timeline(uri).transitions or not os.path.isfile(ident.real):
        return None
    return f"'{uri}' is on disk but isn't text (UTF-8), so the bridge can't change, move or replace it.", "unresolvable"


def refuse_header(tx: BridgeTransaction, target_file: str, refusal: Tuple[str, str]) -> None:
    message, flag = refusal
    tx.count("total_patches")
    tx.report({
        "patch_index": tx.next_patch_index(),
        "original_file": target_file,
        "resolved_file": target_file,
        "status": "failed",
        "error_message": message,
        "flags": [flag],
        "candidates": [],
        "available_actions": [],
    }, "failed")


def genesis_overwrite_gate(tx: BridgeTransaction, cell_id: Optional[str], target_file: str, patch_tel: Dict[str, Any],
                           resolved_uri: str) -> bool:
    """A new file's block that lands on an existing file waits for a person (OVERWRITE_EXISTING); True when it waits."""
    if not resolved_uri:
        return False
    if tx.tree.read(resolved_uri) is not None and not tx.gate_approved(cell_id, "OVERWRITE_EXISTING", target_file, resolved_uri):
        patch_tel.update({
            "resolved_file": resolved_uri,
            "status": "needs_confirmation",
            "resolution_type": "genesis_overwrite",
            "error_message": f"File '{resolved_uri}' already exists on disk. Confirm to overwrite.",
            "gate": {
                "code": "OVERWRITE_EXISTING",
                "target_uri": resolved_uri,
                "reason": f"File '{resolved_uri}' already exists on disk.",
            },
            "candidates": [{"filepath": resolved_uri, "score": 1.0, "match_type": "overwrite"}],
        })
        patch_tel["flags"].append("confirm-to-overwrite")
        patch_tel["available_actions"].extend(["approve_gate", "confirm_candidate", "deselect_patch"])
        tx.block_commit()
        tx.count("action_required")
        return True
    return False


def record_authorship(tx: BridgeTransaction, patch: Dict[str, Any]) -> None:
    """Authorship (round 4), per block: who wrote its content (the batch's author, or the machine for a block the healer
    rewrote beyond a match fix) and whether a person okayed it: content a person wrote or saw, a candidate file they
    picked included (the owner's call 12-22)."""
    healed = str(patch.get("cell_id") or "") in tx.healed_by_machine
    patch["author"] = "machine" if healed else tx.author
    # A pick okays the file, not content the healer wrote (the r4 checks): a picked candidate is okayed when its
    # content is the person's; the confirmed candidate itself can come only from a person (machine_confirmation_refusal).
    patch["okayed"] = patch["author"] == "person"


def close_checks(tx: BridgeTransaction) -> None:
    """Orders the patches, records the files each one changed (`changed_files`: what a patch is judged by from here on,
    never the one file it is reported on), flags those with a protected file (S8: a person learns before the commit
    which files will wait for their confirmation instead of being written), and fails an empty batch."""
    telemetry = tx.telemetry
    telemetry["patches"].sort(key=lambda p: p.get("patch_index", 0))
    telemetry["author"] = tx.author
    changed = {**tx.tree.files_by_patch(), **{id(patch): [uri] for uri, held in tx.held.items() for _block, patch in held}}
    for patch in telemetry["patches"]:
        record_authorship(tx, patch)
        patch["changed_files"] = changed.get(id(patch), [])
        if patch.get("status") == "resolved" and any(is_protected(tx, fp) for fp in patch["changed_files"]):
            patch["flags"] = list(patch.get("flags") or []) + [PROTECTED_CONFIRMATION_FLAG]
    if telemetry["summary"]["total_patches"] == 0:
        telemetry["can_commit"] = False
        telemetry["status"] = "failed"
        telemetry["message"] = "No valid or active patches detected in transaction payload."


def session_rule(tx: BridgeTransaction) -> None:
    """The session's read-only files, before the ledger."""
    written = [fp for fp, tl in tx.tree.timelines.items() if tl.is_modified] + list(tx.held)
    refusal = refuse_session_writes(tx.telemetry, tx.workspace_id, written, tx.dry_run)
    if refusal:
        tx.refuse(refusal)


def marker_rule(tx: BridgeTransaction) -> None:
    """Refuses a patch that would write the scrub's marker over the key it stands for, in a dry run and live."""
    if tx.telemetry.get("message"):  # an earlier rule already refused the batch
        return
    changed = {fp: tl for fp, tl in tx.tree.timelines.items() if tl.is_modified}
    reasons = markers_over_secrets(tx.ctx, {fp: tl.baseline or "" for fp, tl in changed.items()},
                                   {fp: tl.current or "" for fp, tl in changed.items()})
    if reasons:
        only_waiting(tx)  # nothing waits for a confirmation either
        tx.refuse(f"Refused, so nothing in this patch is written: {'; '.join(f'{fp}: {why}' for fp, why in sorted(reasons.items()))}", reasons)


def only_waiting(tx: BridgeTransaction, waiting: Iterable[str] = ()) -> None:
    """A protected change that wasn't handed to the handler, or that it didn't take, waits for no one: a patch with no
    file in `waiting` loses the flag that says it waits for the person's confirmation (the g3 check)."""
    for patch in tx.telemetry["patches"]:
        if PROTECTED_CONFIRMATION_FLAG in (patch.get("flags") or []) and not set(waiting).intersection(patch["changed_files"]):
            patch["flags"] = [f for f in patch["flags"] if f != PROTECTED_CONFIRMATION_FLAG]


def refused_delete(tx: BridgeTransaction, uri: str) -> Optional[str]:
    """Why a protected file's delete would be refused, asked before a person is asked to confirm it, else None. A file
    only this batch made isn't there for the handler to delete: made and deleted again, it is no change."""
    if tx.scratch or not is_protected(tx, uri) or not tx.tree.timeline(uri).existed_on_disk:
        return None
    return would_refuse(tx.workspace_id, [{"action": "delete", "filepath": uri}]).get(uri)


def ask_protected(tx: BridgeTransaction) -> None:
    """Asks first (ADR 0116): a batch with a protected change the handler would refuse is refused whole, before anything
    is written, in a dry run and live. It comes after the session rule: read-only is decided before protected."""
    telemetry = tx.telemetry
    if tx.scratch or telemetry.get("message"):  # nothing lands on the real tree, or an earlier rule already refused the batch
        return
    protected = [op for op in compile_operations(tx) if any(is_protected(tx, fp) for fp in op_files(op))] + held_operations(tx)
    reasons = would_refuse(tx.workspace_id, protected) if protected else {}
    if not reasons:
        return
    refused = {fp: reasons[op["filepath"]] for op in protected if op["filepath"] in reasons for fp in op_files(op)}
    only_waiting(tx)
    tx.refuse(f"Refused, so nothing in this patch is written: {'; '.join(f'{fp}: {why}' for fp, why in sorted(refused.items()))}", refused)
