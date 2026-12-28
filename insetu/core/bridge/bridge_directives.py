"""The apply stage's directive effects, in memory: RELOCATE and RENAME (on inSetu's syntax trees), MOVE, ARCHIVE
(a move into an `archived` folder beside the file) and DELETE, and JSON_PATCH. Each records its steps on the files'
timelines; nothing is written until the commit stage."""
from typing import Any, Dict

from .bridge_ast import AlreadyThere, apply_ast_relocate_in_memory, apply_ast_rename_to_content, resolve_scope_files
from insetu.core.utils_core import InSetuURI
from .bridge_check import is_protected, refused_delete
from .bridge_fuzzy import apply_json_patch_in_memory
from .bridge_resolve import FileGroup, end_spelling_refusal, moved_away, moved_path_offer, resolve_end, resolve_target
from .bridge_transaction import NOT_WRITTEN_FLAG, BridgeTransaction
from .parser import scope_matcher

DIRECTIVE_TYPES = ("relocate", "rename", "move_file", "archive_file", "delete_file", "json_patch")


def _fail(tx: BridgeTransaction, patch_tel: Dict[str, Any], **fields: Any) -> None:
    patch_tel.update({"status": "failed", **fields})
    tx.report(patch_tel, "failed")


def apply_directive(tx: BridgeTransaction, group: FileGroup, block: Dict[str, Any], b_idx: int,
                    patch_tel: Dict[str, Any], touched: set) -> None:
    """Applies one directive block (its type is in DIRECTIVE_TYPES) and reports its telemetry."""
    block_type = block.get("type", "exact")
    if block_type in ("relocate", "move_file", "archive_file", "delete_file"):
        spelling = end_spelling_refusal(group, block)  # the edge's rule: a person resends it with the exact URI
        if spelling:
            _fail(tx, patch_tel, resolved_file=block.get("source_uri") or group.target_file, resolution_type=block_type,
                  error_message=spelling, flags=["inexact_uri"], available_actions=["deselect_patch"])
            return
    if block_type == "relocate":
        _relocate(tx, group, block, b_idx, patch_tel, touched)
    elif block_type == "rename":
        _rename(tx, group, block, b_idx, patch_tel, touched)
    elif block_type == "json_patch":
        _json_patch(tx, group, block, b_idx, patch_tel, touched)
    else:
        _move_archive_delete(tx, group, block, b_idx, patch_tel, touched)


def _unresolvable(tx, patch_tel, uri, block_type, why) -> None:
    _fail(tx, patch_tel, resolved_file=uri, resolution_type=block_type, error_message=why, flags=["unresolvable"],
          available_actions=["deselect_patch"])


def _refused(tx, patch_tel, uri, block_type, refusal) -> None:
    """A resolved end that may not be written: unresolvable, banned or in an unpinned repository."""
    message, flag = refusal
    _fail(tx, patch_tel, resolved_file=uri, resolution_type=block_type, error_message=message, flags=[flag],
          **({"available_actions": ["deselect_patch"]} if flag == "unresolvable" else {}))


def _offer_moved_path(tx, patch_tel, src_uri, what="Source file") -> bool:
    """A path that isn't there because a move earlier in the batch took its file away: the moved path is offered."""
    chain = moved_away(tx, src_uri)
    if chain:
        patch_tel.update(moved_path_offer(chain, what))
        patch_tel["available_actions"].append("deselect_patch")  # rewritten in place, never a recorded choice
        tx.report(patch_tel, "action_required")
    return bool(chain)


def _already_there(tx, patch_tel, uri, dst_uri, block_type, why) -> None:
    """A move only adds. What to do with the one that is there is a choice, not a repair, so no repair is offered: done
    another way, the move could delete it. With a delete of the whole target waiting above it, the move waits too."""
    if any((p.get("gate") or {}).get("target_uri") == dst_uri and p.get("resolution_type") == "confirm_delete" for p in tx.telemetry["patches"]):
        patch_tel.update(resolved_file=uri, target_uri=dst_uri, status="needs_confirmation", resolution_type=block_type, available_actions=["deselect_patch"],
                         error_message=f"Waits for the delete above: once you confirm that '{dst_uri}' goes, this move takes its place.")
        tx.report(patch_tel, "action_required")
        return
    _fail(tx, patch_tel, resolved_file=uri, resolution_type=block_type, error_message=why, flags=["already_there"],
          available_actions=["deselect_patch"])


def _relocate(tx, group, b, b_idx, patch_tel, touched):
    src_uri, refusal = resolve_end(tx, b.get("source_uri") or group.target_file)
    dst_uri, refusal_dst = resolve_end(tx, b.get("target_uri") or "")
    if refusal or refusal_dst:
        _refused(tx, patch_tel, src_uri if refusal else dst_uri, "ast_relocate", refusal or refusal_dst)
        return
    if src_uri == dst_uri:
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type="ast_relocate", available_actions=["deselect_patch"],
              error_message=f"RELOCATE moves between two files, and FROM and TO are the same file: '{src_uri}'.")
        return
    sym_name = b.get("symbol", "")
    if tx.holds_key(src_uri) or tx.holds_key(dst_uri):  # refused before the symbol is looked up
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type="ast_relocate", flags=["banned_target"], available_actions=["deselect_patch"],
              error_message=_split_by_protection(tx, src_uri, dst_uri, sym_name))
        return
    src_content = tx.tree.read(src_uri)
    if src_content is None:
        if not _offer_moved_path(tx, patch_tel, src_uri):
            _fail(tx, patch_tel, resolved_file=src_uri, resolution_type="ast_relocate", error_message=f"Source file '{src_uri}' not found.",
                  available_actions=["deselect_patch"])
        return
    try:
        ok_rel, new_src, new_dst, rel_status = apply_ast_relocate_in_memory(
            src_content, tx.tree.read(dst_uri), src_uri, dst_uri, sym_name, comment=b.get("comment")
        )
    except AlreadyThere as refused:
        _already_there(tx, patch_tel, src_uri, dst_uri, "ast_relocate", str(refused))
        return
    if not ok_rel:
        patch_tel.update({
            "resolved_file": src_uri,
            "status": "failed",
            "resolution_type": "ast_relocate",
            "error_message": rel_status,
            "available_actions": ["deselect_patch"],
        })
        tx.defer(patch_tel, src_uri, group.raw_target_file, b, b_idx, src_content)
        tx.report(patch_tel, "failed")
        return
    if rel_status == "idempotent":
        patch_tel.update({
            "resolved_file": dst_uri,
            "status": "auto_skipped",
            "resolution_type": "ast_relocate",
            "flags": ["already_applied"],
            "error_message": f"Already Relocated: '{sym_name}' is already present in '{dst_uri}'.",
        })
        tx.report(patch_tel, "auto_skipped")
        return
    split = _split_by_protection(tx, src_uri, dst_uri, sym_name)
    if split:
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type="ast_relocate", error_message=split,
              flags=["banned_target"], available_actions=["deselect_patch"])
        return
    tx.tree.apply_step(src_uri, new_src, b, patch_tel, group.raw_target_file, b_idx)
    tx.tree.apply_step(dst_uri, new_dst, b, patch_tel, group.raw_target_file, b_idx)
    tx.touched(src_uri, dst_uri, group=touched)
    patch_tel.update({
        "resolved_file": src_uri,
        "target_uri": dst_uri,
        "symbol": sym_name + rel_status.removeprefix("success"),  # with the names its statement took along
        "status": "resolved",
        "resolution_type": "ast_relocate",
        "flags": ["ast_relocate"],
    })
    tx.report(patch_tel, "resolved")


def _split_by_protection(tx, src_uri: str, dst_uri: str, symbol: str) -> str:
    """Why a RELOCATE with a protected end is refused, else "" (ADR 0116). The protected half would wait for a person's
    answer on its own, so until then the symbol is in neither file, or in both. A scratch copy waits for no one."""
    if (tx.scratch and not any(tx.holds_key(uri) for uri in (src_uri, dst_uri))) or not any(is_protected(tx, uri) for uri in (src_uri, dst_uri)):
        return ""
    protected = dst_uri if is_protected(tx, dst_uri) else src_uri
    return (f"'{protected}' is protected, so its half of this RELOCATE would wait for your confirmation on its own. "
            f"Send it as two patches: add '{symbol}' to '{dst_uri}', and once it is there, remove it from '{src_uri}'.")


def _rename(tx, group, b, b_idx, patch_tel, touched):
    scope_prefix = b.get("scope_prefix") or group.raw_target_file
    target_sym = b.get("target_symbol", "")
    new_sym = b.get("new_symbol", "")
    if not target_sym or not new_sym:
        _fail(tx, patch_tel, resolved_file=scope_prefix, resolution_type="ast_rename",
              error_message="RENAME requires TARGET and REPLACE_WITH fields.", available_actions=["deselect_patch"])
        return
    if scope_prefix and "://" not in scope_prefix and scope_prefix.strip() != "*":  # the edge's rule: no silent fix
        _fail(tx, patch_tel, resolved_file=scope_prefix, resolution_type="ast_rename", flags=["inexact_uri"],
              error_message=f"'{scope_prefix}' isn't a URI; did you mean '{group.header}'? Resend the RENAME with the exact SCOPE.",
              available_actions=["deselect_patch"])
        return
    if _plain_scope(scope_prefix):  # a scope that names one folder or file is resolved and checked like any path
        scope_uri, refusal = resolve_target(tx, scope_prefix)
        if refusal:
            _refused(tx, patch_tel, scope_prefix, "ast_rename", refusal)
            return
        if not scope_uri.endswith("/") and tx.tree.read(scope_uri) is None and _offer_moved_path(tx, patch_tel, scope_uri, "Scope"):
            return
    covers = scope_matcher(scope_prefix)  # the files as they are now in the batch: listed on disk, or a listed file moved here
    listed = set(resolve_scope_files(tx.workspace_id, "*", allowed_repos=tx.allowed_repos)) if tx.tree.moves else set()
    moved_in = []
    for src, dst, _s, _d in tx.tree.moves:
        if src in listed:
            listed.add(dst)
            moved_in += [dst] if covers(dst) else []
    scoped_files = list(dict.fromkeys(resolve_scope_files(tx.workspace_id, scope_prefix, allowed_repos=tx.allowed_repos) + moved_in))
    modified_in_rename, held = [], []
    for s_fp in scoped_files:
        s_fp, refusal = resolve_target(tx, s_fp)
        if refusal:
            _refused(tx, patch_tel, s_fp, "ast_rename", refusal)
            return
        if tx.holds_key(s_fp):  # left out and named, whether or not the name is in it
            held += [s_fp] if s_fp not in held else []
            continue
        s_content = tx.tree.read(s_fp)
        if not s_content or target_sym not in s_content:
            continue
        renamed_content = apply_ast_rename_to_content(s_fp, s_content, target_sym, new_sym)
        if renamed_content != s_content:
            tx.tree.apply_step(s_fp, renamed_content, b, patch_tel, group.raw_target_file, b_idx)
            tx.touched(s_fp, group=touched)
            modified_in_rename.append(s_fp)
    skipped = _unpinned_holders(tx, scope_prefix, target_sym, new_sym)  # the owner's call: a pinned RENAME skips the rest, and says so
    if skipped:
        patch_tel["skipped_unpinned"] = skipped
    note = f" Skipped in repositories not pinned: {', '.join(skipped)}." if skipped else ""
    if held:
        patch_tel["skipped_held"] = held
        note += f" Not looked at, since each holds a stored secret: {', '.join(held)}. Send a patch for each, which waits for a person."
    if not modified_in_rename:
        patch_tel.update({
            "resolved_file": scope_prefix,
            "status": "auto_skipped",
            "resolution_type": "ast_rename",
            "error_message": f"No occurrences of '{target_sym}' found within scope '{scope_prefix}'.{note}",
        })
        tx.report(patch_tel, "auto_skipped")
        return
    patch_tel.update({
        "resolved_file": modified_in_rename[0] if len(modified_in_rename) == 1 else scope_prefix,
        "symbol": target_sym,
        "renamed_count": len(modified_in_rename),
        "status": "resolved",
        "resolution_type": "ast_rename",
        "flags": ["ast_rename"] + (["skipped_unpinned"] if skipped else []) + (["skipped_held"] if held else []),  # a warning tag, not an error line
    })
    tx.report(patch_tel, "resolved")


def _unpinned_holders(tx, scope_prefix: str, target_sym: str, new_sym: str) -> list:
    """The files in the RENAME's scope, in repositories the batch may not write (not pinned), that the rename would
    change, by its own test. A banned file is never read, so never named."""
    unpinned = [r for r in tx.sister_repos if r not in tx.allowed_repos]
    if not unpinned:
        return []
    held = []
    for fp in resolve_scope_files(tx.workspace_id, scope_prefix, allowed_repos=unpinned):
        _uri, refusal = resolve_target(tx, fp)  # judged by what it names (a link to a credential file is one)
        if refusal and refusal[1] != "execution_locked":  # banned, or outside every repository (the control folder): never read
            continue
        text = "" if tx.holds_key(fp) else tx.tree.read(fp) or ""
        if target_sym in text and apply_ast_rename_to_content(fp, text, target_sym, new_sym) != text:
            held.append(fp)
    return sorted(held)


def _plain_scope(scope: str) -> bool:
    """A RENAME scope that names one path: not every file ('', '*', 'vfs://', 'vfs://*') and not a glob."""
    return bool(scope) and scope.strip() not in ("*", "vfs://", "vfs://*") and not any(c in scope for c in "*?[")


def _archive_destination(src_uri_obj) -> str:
    parent_path = src_uri_obj.path.rpartition('/')[0] if '/' in src_uri_obj.path else ''
    new_rel = f"archived/{src_uri_obj.basename}" if not parent_path or parent_path == '.' else f"{parent_path}/archived/{src_uri_obj.basename}"
    scheme = src_uri_obj.scheme or "vfs"
    return f"{scheme}://{src_uri_obj.repo}/{new_rel}" if src_uri_obj.repo else f"{scheme}://{new_rel}"


def _move_archive_delete(tx, group, b, b_idx, patch_tel, touched):
    block_type = b.get("type")
    src_uri, refusal = resolve_end(tx, b.get("source_uri") or group.target_file, allow_protected=block_type == "delete_file")
    if refusal:
        _refused(tx, patch_tel, src_uri, block_type, refusal)
        return
    src_content = tx.tree.read(src_uri)
    if src_content is None and _offer_moved_path(tx, patch_tel, src_uri):
        return
    if src_content is None:
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type=block_type,
              error_message=f"Source file '{src_uri}' not found on disk.", available_actions=["deselect_patch"])
        return
    if block_type == "delete_file":
        _delete(tx, group, b, b_idx, patch_tel, src_uri, src_content)
        return
    dst_raw = _archive_destination(InSetuURI(src_uri)) if block_type == "archive_file" else (b.get("target_uri") or "")
    if not dst_raw:
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type=block_type,
              error_message=f"{block_type.upper()} requires a valid destination URI.", available_actions=["deselect_patch"])
        return
    dst_uri, refusal = resolve_end(tx, dst_raw, allow_protected=False)
    if refusal:
        _refused(tx, patch_tel, dst_uri, block_type, refusal)
        return
    if dst_uri == src_uri:
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type=block_type,
              error_message=f"{block_type.upper()} requires a valid destination URI.", available_actions=["deselect_patch"])
        return
    if tx.tree.read(dst_uri) is not None:
        _already_there(tx, patch_tel, src_uri, dst_uri, block_type, f"'{dst_uri}' already exists, and a move only adds, it never replaces. "
                       "Delete or move that file first, in a block above this one, or choose another path.")
        return
    tx.tree.apply_step(
        src_uri, None, b, patch_tel, group.raw_target_file, b_idx,
        ledger_type="delete_file", ledger_search=src_content, ledger_replace=""
    )
    tx.tree.apply_step(
        dst_uri, src_content, b, patch_tel, group.raw_target_file, b_idx,
        ledger_type="exact", ledger_search="", ledger_replace=src_content
    )
    tx.tree.redirects[src_uri] = dst_uri
    tx.tree.moves.append((src_uri, dst_uri, len(tx.tree.timeline(src_uri).transitions), len(tx.tree.timeline(dst_uri).transitions)))
    tx.touched(dst_uri, group=touched)
    patch_tel.update({
        "resolved_file": src_uri,
        "target_uri": dst_uri,
        "status": "resolved",
        "resolution_type": block_type,
        "flags": [block_type],
    })
    tx.report(patch_tel, "resolved")


def _delete(tx, group, b, b_idx, patch_tel, src_uri, src_content):
    never = refused_delete(tx, src_uri)
    if never:
        _fail(tx, patch_tel, resolved_file=src_uri, resolution_type="delete_file", error_message=never,
              flags=["delete_file", NOT_WRITTEN_FLAG], available_actions=["deselect_patch"])
        return
    timeline = tx.tree.timeline(src_uri)
    only_its_own_text = not timeline.existed_on_disk and all(
        step["block"].get("type", "exact") in ("exact", "regex", "textedit", "json_patch") for step in timeline.transitions)
    # Interactive UI commits (unattended=False) where the operator explicitly staged and clicked Patch
    # are pre-authorized; unattended agent turns or dry-run previews surface the DESTRUCTIVE_DELETE gate.
    is_confirmed_del = only_its_own_text or (not tx.unattended and not tx.dry_run and not tx.data.get("require_delete_confirmation", False)) or tx.gate_approved(
        b.get("id"), "DESTRUCTIVE_DELETE", group.target_file, src_uri
    )
    if not is_confirmed_del:
        patch_tel.update({
            "resolved_file": src_uri,
            "status": "needs_confirmation",
            "resolution_type": "confirm_delete",
            "error_message": f"High-Consequence Action: Confirm permanent deletion of '{src_uri}' (snapshot will be saved in bridge_ledger for /undo).",
            "flags": ["confirm_delete"],
            "gate": {
                "code": "DESTRUCTIVE_DELETE",
                "target_uri": src_uri,
                "reason": f"Confirm permanent deletion of '{src_uri}'.",
            },
            "available_actions": ["approve_gate", "deselect_patch"],
        })
        tx.report(patch_tel, "action_required")
        return
    tx.tree.apply_step(
        src_uri, None, b, patch_tel, group.raw_target_file, b_idx,
        ledger_type="delete_file", ledger_search=src_content, ledger_replace=""
    )
    patch_tel.update({
        "resolved_file": src_uri,
        "status": "resolved",
        "resolution_type": "delete_file",
        "flags": ["delete_file"],
    })
    tx.report(patch_tel, "resolved")


def _json_patch(tx, group, b, b_idx, patch_tel, touched):
    target_file = group.target_file
    if group.inexact:  # JSON_PATCH takes no confirmed candidate: a person resends it with the exact URI
        _fail(tx, patch_tel, resolved_file=target_file, resolution_type="json_patch", error_message=group.inexact,
              flags=["inexact_uri"], available_actions=["deselect_patch"])
        return
    if group.identity is None:
        _unresolvable(tx, patch_tel, target_file, "json_patch", f"Unresolvable path: {group.unresolved}.")
        return
    content = tx.tree.read(target_file)
    if content is None and _offer_moved_path(tx, patch_tel, target_file, "File"):
        return
    if content is None:
        _fail(tx, patch_tel, resolved_file=target_file, resolution_type="json_patch",
              error_message=f"Target file '{target_file}' not found for JSON_PATCH.", available_actions=["deselect_patch"])
        return
    ok_jp, new_jp_content, jp_status = apply_json_patch_in_memory(target_file, content, b, silent=True)
    if not ok_jp:
        tx.defer(patch_tel, target_file, group.raw_target_file, b, b_idx, content)
        _fail(tx, patch_tel, resolved_file=target_file, resolution_type="json_patch", error_message=jp_status,
              available_actions=["deselect_patch"])
        return
    if jp_status == "idempotent":
        patch_tel.update({
            "resolved_file": target_file,
            "status": "auto_skipped",
            "resolution_type": "json_patch",
            "flags": ["already_applied"],
            "error_message": "Already Applied: Target object tree already matches JSON_PATCH state.",
        })
        tx.report(patch_tel, "auto_skipped")
        return
    tx.tree.apply_step(
        target_file, new_jp_content, b, patch_tel, group.raw_target_file, b_idx,
        ledger_type="json_patch", ledger_search=content, ledger_replace=new_jp_content
    )
    tx.touched(target_file, group=touched)
    patch_tel.update({
        "resolved_file": target_file,
        "status": "resolved",
        "resolution_type": "json_patch",
        "flags": ["json_patch"],
    })
    tx.report(patch_tel, "resolved")
