"""The resolve stage: which file each header, each directive end and each block means.

Every path the batch touches is resolved here, once, to akasa's file identity (`identify`): the real file, links
followed. A FILE header becomes its identity's canonical URI, and the
active-files filter, the banned-target check and the pinned-repository check compare identities. A path with no
identity is refused, never skipped or filled in; a header or end not written as its canonical URI waits for a person
with the canonical URI as its suggestion (the URI model: no silent fixes).

What is written is meant (the owner's ruling, ADR 0113 §2, amending ADR 0103): no header, directive source or RELOCATE
FROM follows a move earlier in the batch; a path names the file at that path now. When a path isn't there because an
earlier move took the file away, the moved path is offered for approval (`moved_away`, `moved_path_offer`): a person
rewrites the path in place, an agent resends the block naming it.

A SEARCH/REPLACE or TEXTEDIT block then goes through the resolvers below, in order, until one handles it: no-op, a
header with no identity (an unknown repository), a person's confirmed candidate (never a moved path: that is
rewritten, not chosen), a new file, the exact path, a moved path, scored path candidates, deep search. Anything other than a URI that names the file exactly waits for a person: only they
choose a candidate.
"""
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from insetu.core.sdk import UnresolvablePath, file_identity
from insetu.core.topology.engine_topology import get_omniscient_workspace_files
from insetu.core.utils_core import InSetuURI
from .bridge_check import genesis_overwrite_gate, identity_checks, not_text
from .bridge_fuzzy import apply_block_in_memory, has_distinctive_anchor_line, is_effectively_identical
from .bridge_transaction import BridgeTransaction
from .parser import directive_raw_ends, folder_form_reason, inexact_file_uri_reason


def identify(tx: BridgeTransaction, uri: str) -> Tuple[Any, str]:
    """(identity, "") for a canonical URI, or (None, why it has none). akasa owns identity; it is asked once per URI
    per transaction. A cross-workspace mount (ws://) is read-only and is never resolved for a write."""
    key = str(uri or "")
    if key not in tx.identities:
        if InSetuURI(key).scheme == "ws":
            tx.identities[key] = (None, f"'{key}' is on a read-only cross-workspace mount")
        else:
            try:
                ident = file_identity(key, tx.workspace_id)
                if not ident.uri:
                    tx.identities[key] = (None, f"'{key}' is outside every volume")
                elif not InSetuURI(ident.volume or "").volume:  # the workspace root's own volume names no repository
                    tx.identities[key] = (None, f"'{key}' is outside every repository (it lands on '{ident.uri}')")
                else:
                    tx.identities[key] = (ident, "")
            except UnresolvablePath as exc:
                tx.identities[key] = (None, str(exc))
    return tx.identities[key]


def identity_uri(tx: BridgeTransaction, uri: str) -> str:
    """The canonical URI of a URI's identity, or the URI itself when it has none (it will be refused)."""
    ident, _why = identify(tx, uri)
    return ident.uri if ident is not None else str(uri or "")


def moved_away(tx: BridgeTransaction, uri: str) -> List[str]:
    """[the path, ..., where its file is now] when a move earlier in the batch took the file at `uri` away, else [].
    The moves are walked in patch order from the first one out of the path (each next one after the last), so a name
    reused and moved again doesn't lead to the wrong file; [] unless each name on the way, the start included, held
    one file until the move took it on (not removed and refilled, nor written over whole by a new-file block), and the
    end still holds it. A name only the patch's own move ever filled counts as one file.
    Nothing is followed with it: it names what to offer."""
    chain, arrived = [identity_uri(tx, uri)], 0  # steps on the current name when the file got there
    for src, dst, src_steps, dst_steps in tx.tree.moves:  # one pass in order: a name visited again is walked again
        if src == chain[-1]:
            if not tx.tree.timeline(src).same_file(arrived, src_steps - 1):
                return []  # the name held two files before this move (removed and refilled, or written over): ambiguous
            chain.append(dst)
            arrived = dst_steps
    end = chain[-1]
    return chain if len(chain) > 1 and tx.tree.read(end) is not None and tx.tree.timeline(end).same_file(arrived) else []


def moved_away_match(tx: BridgeTransaction, block: Dict[str, Any], uri: str) -> List[str]:
    """The guard on offering the moved path for a reused name: the chain when this batch moved a file away from `uri`
    and the block's SEARCH matches exactly once where that file is now (not already applied there), else []."""
    chain = moved_away(tx, uri)
    if not chain:
        return []
    ok, _new, status = apply_block_in_memory(tx.tree.read(chain[-1]), dict(block), silent=True)
    return chain if ok and status not in ("idempotent", "no_op") else []


def moved_path_offer(chain: List[str], what: str, reused: bool = False) -> Dict[str, Any]:
    """The telemetry of a moved path offered for approval: a person rewrites the path in place ("Use This File"), an
    agent resends the block naming it (a machine can't choose for a person)."""
    where = (f"holds another file now: this patch moved the file the block was written for away ({' → '.join(chain)}) "
             "and reused the name" if reused else
             f"isn't there: this patch moved it earlier ({' → '.join(chain)}), and a path names the file at that path now")
    return {"status": "needs_confirmation", "resolution_type": "moved_path", "resolved_file": chain[0],
            "candidates": [{"filepath": chain[-1], "score": 1.0, "match_type": "moved_path", "chain": chain}],
            "error_message": (f"{what} '{chain[0]}' {where}. A person can use the moved path; an agent resends the block "
                              f"naming '{chain[-1]}'.")}


def _spelling_reason(raw: str) -> str:
    """Why a header or end isn't written as its canonical file URI ("" when it is). Folder form is the check stage's
    refusal; every other inexact spelling is flagged here."""
    if folder_form_reason(raw):
        return ""
    return inexact_file_uri_reason(raw)


def _active_identities(tx: BridgeTransaction) -> set:
    """The active files as identity URIs, with each directive's other end (a move's destination goes with its source)."""
    if tx.active_identities is None:
        active = {identity_uri(tx, af) for af in tx.active_uris}
        for _, _, blk in tx.flat_blocks:
            s_u = identity_uri(tx, blk["source_uri"]) if blk.get("source_uri") else ""
            t_u = identity_uri(tx, blk["target_uri"]) if blk.get("target_uri") else ""
            if s_u in active and t_u:
                active.add(t_u)
            elif t_u in active and s_u:
                active.add(s_u)
        tx.active_identities = active
    return tx.active_identities


class FileGroup:
    """One group of blocks and the file its header names, as the resolve stage settled it: `header` as the edge wrote
    it (canonical), `target_file` its identity's URI (the header itself when it has no identity),
    `identity` (None, with `unresolved` saying why, when it has none), and `inexact` when the patch spelled the header
    some other way than its canonical URI."""
    __slots__ = ("raw_target_file", "header", "target_file", "uri", "norm_target", "blocks", "file_level_res",
                 "identity", "unresolved", "inexact")

    def __init__(self, raw_target_file: str, target_file: str, blocks: List[Dict[str, Any]], file_level_res: Dict[str, Any],
                 identity: Any = None, unresolved: str = "", inexact: str = ""):
        self.raw_target_file, self.header, self.target_file, self.blocks = raw_target_file, raw_target_file, target_file, blocks
        self.uri = InSetuURI(target_file)
        self.norm_target = f"{self.uri.repo}/{self.uri.path}".strip('/') if self.uri.repo else self.uri.path
        self.file_level_res = file_level_res
        self.identity, self.unresolved, self.inexact = identity, unresolved, inexact


def resolve_group(tx: BridgeTransaction, raw_target_file: str, blocks: List[Dict[str, Any]]) -> Optional[FileGroup]:
    """The group's file, or None when the request's active files don't name it (or it has no blocks)."""
    if not blocks:
        return None
    ident, why = identify(tx, raw_target_file)
    target_file = ident.uri if ident is not None else str(raw_target_file or "")
    if tx.active_files and target_file not in _active_identities(tx):
        return None
    file_level_res = tx.resolutions.get(target_file) if isinstance(tx.resolutions.get(target_file), dict) else {}
    inexact = next((r for r in map(_spelling_reason, tx.header_spellings.get(raw_target_file, [])) if r), "")
    return FileGroup(raw_target_file, target_file, blocks, file_level_res, identity=ident, unresolved=why, inexact=inexact)


def end_spelling_refusal(group: FileGroup, block: Dict[str, Any]) -> str:
    """Why a directive's ends aren't written as canonical URIs, "" when they are; an end the directive took from its
    FILE header is judged by the header's spelling."""
    raw_ends = directive_raw_ends(block)
    expected = 2 if block.get("type") in ("relocate", "move_file") else 1
    reasons = [_spelling_reason(raw) for raw in raw_ends]
    if len(raw_ends) < expected:
        reasons.append(group.inexact)
    return next((r for r in reasons if r), "")


def resolve_target(tx: BridgeTransaction, uri: str, allow_protected: bool = True) -> Tuple[str, Optional[Tuple[str, str]]]:
    """A path the batch would write, as (identity URI, (message, flag) refusal or None): it must have an identity and
    pass the one check every resolved identity passes (bridge_check.identity_checks). Both ends are taken as written:
    a source names the file there now, and a name moved away can be reused."""
    ident, why = identify(tx, uri)
    key = ident.uri if ident is not None else str(uri or "")
    if ident is None:
        return key, (f"Unresolvable path: {why}. Name the file with the exact URI of a mounted repository.", "unresolvable")
    return key, identity_checks(tx, key, ident, allow_protected=allow_protected)


def resolve_end(tx: BridgeTransaction, uri: str, allow_protected: bool = True) -> Tuple[str, Optional[Tuple[str, str]]]:
    """`resolve_target` for an end of a move, which is also refused when a file that isn't text is there."""
    key, refusal = resolve_target(tx, uri, allow_protected=allow_protected)
    return key, refusal or not_text(tx, key, identify(tx, uri)[0])


class BlockResolution:
    """What the resolvers know about one block, and what they decided: `resolved_path` and `resolution_type`, or a
    telemetry status (failed, needs_confirmation, ...) once `handled`."""

    def __init__(self, tx: BridgeTransaction, group: FileGroup, block: Dict[str, Any], cell_res: Dict[str, Any],
                 patch_tel: Dict[str, Any], search_str: str, replace_str: str, content: Optional[str]):
        self.tx, self.group, self.block, self.cell_res, self.patch_tel = tx, group, block, cell_res, patch_tel
        self.search_str, self.replace_str, self.content = search_str, replace_str, content
        self.is_genesis = not search_str.strip()
        self.deep_search = bool(tx.data.get("allow_deep_search") or cell_res.get("allow_deep_search"))
        self.resolved_path: Optional[str] = None
        self.resolution_type: Optional[str] = None
        self.handled = False

    def settle(self, path: str, resolution_type: str) -> None:
        self.resolved_path, self.resolution_type, self.handled = path, resolution_type, True

    def stop(self, bucket: str, **telemetry: Any) -> None:
        """Ends resolution with a telemetry status, counted under `bucket`."""
        self.patch_tel.update(telemetry)
        if bucket in ("failed", "action_required"):
            self.tx.block_commit()
        self.tx.count(bucket)
        self.handled = True

    def ask_person(self, resolution_type: str, candidates: List[Dict[str, Any]], **telemetry: Any) -> None:
        self.patch_tel["available_actions"].extend(["confirm_candidate", "deselect_patch"])
        self.stop("action_required", status="needs_confirmation", resolution_type=resolution_type, candidates=candidates, **telemetry)


def resolve_noop(r: BlockResolution) -> None:
    if not r.is_genesis and is_effectively_identical(r.search_str.split('\n'), r.replace_str.split('\n')):
        r.stop("auto_skipped", status="auto_skipped", error_message="No-Op: The SEARCH and REPLACE blocks are perfectly identical.")


def resolve_unknown_repository(r: BlockResolution) -> None:
    """A header with no identity is refused, never offered as a candidate: nothing is filled in for a write. 'scheme://'
    is the protocol and the root: 'vfs://core/x' names a repository 'core', which may not be mounted."""
    if r.group.identity is not None:
        return
    tx, uri = r.tx, r.group.uri
    if uri.scheme == "vfs" and uri.repo not in tx.sister_repos:
        norm_target = r.group.norm_target
        hits = [f"vfs://{repo}/{norm_target}" for repo in tx.allowed_repos if tx.tree.read(f"vfs://{repo}/{norm_target}") is not None]
        hint = f"; did you mean '{hits[0]}'?" if len(hits) == 1 else "; name the file as vfs://<repo>/<path>."
        r.stop("failed", status="failed", resolution_type="unknown_repository",
               error_message=f"'{r.group.target_file}' names a repository '{uri.repo}' that isn't mounted{hint}")
        return
    r.patch_tel["flags"].append("unresolvable")
    r.stop("failed", status="failed", resolution_type="unresolvable",
           error_message=f"Unresolvable path: {r.group.unresolved}. Name the file with the exact URI of a mounted repository.")


def resolve_confirmed(r: BlockResolution) -> None:
    tx, target_file = r.tx, r.group.target_file
    confirmed = r.cell_res.get("selected_uri") or r.group.file_level_res.get("selected_uri") or tx.confirmed.get(target_file)
    if not confirmed or confirmed in moved_away(tx, target_file)[-1:]:  # a moved path is rewritten in place, never chosen
        return
    cand_uri, refusal = resolve_target(tx, confirmed)  # the edge made it canonical; checked like any resolved path
    if refusal:
        r.patch_tel["flags"].append(refusal[1])
        r.stop("failed", status="failed", resolution_type="confirmed_candidate", error_message=refusal[0])
        return
    if r.is_genesis:
        r.settle(cand_uri, "confirmed_candidate")
        genesis_overwrite_gate(tx, r.block.get("id"), target_file, r.patch_tel, cand_uri)
        return
    if tx.tree.read(cand_uri) is not None:
        r.settle(cand_uri, "confirmed_candidate")


def resolve_genesis(r: BlockResolution) -> None:
    if not r.is_genesis:
        return
    tx, uri, target_file, norm_target = r.tx, r.group.uri, r.group.target_file, r.group.norm_target
    explicit_repo = uri.repo if uri.repo else (uri.path.partition('/')[0] if '/' in uri.path else None)
    # A new extension file has no repository: ctx://extensions names its one folder, so there is nothing to guess.
    if explicit_repo in tx.allowed_repos or (uri.scheme, uri.volume) == ("ctx", "extensions"):
        r.settle(target_file, "genesis")
        genesis_overwrite_gate(tx, r.block.get("id"), target_file, r.patch_tel, target_file)
        return
    if tx.omniscient_cache is None:
        tx.omniscient_cache = get_omniscient_workspace_files(tx.workspace_id, tx.allowed_repos)
    target_path_obj = Path(norm_target)
    target_dirname = target_path_obj.parent.as_posix()
    if target_dirname == '.':
        target_dirname = ''
    target_basename = target_path_obj.name
    cand_list = []
    if target_dirname:
        known_dirs = set()
        for _, cand_fp in tx.omniscient_cache:
            c_uri = InSetuURI(cand_fp)
            c_rel = f"{c_uri.repo}/{c_uri.path}".strip('/') if c_uri.repo else c_uri.path
            cand_parent = Path(c_rel).parent.as_posix()
            known_dirs.add(cand_parent if cand_parent != '.' else '')
        target_dir_suffix = target_dirname if target_dirname.startswith('/') else '/' + target_dirname
        for kd in known_dirs:
            if kd == target_dirname or kd.endswith(target_dir_suffix):
                cand_list.append({"filepath": f"vfs://{kd}/{target_basename}", "score": 0.9, "match_type": "genesis_guess"})
    if not cand_list and len(tx.allowed_repos) == 1:
        cand_list.append({"filepath": f"vfs://{tx.allowed_repos[0]}/{norm_target}", "score": 1.0, "match_type": "genesis_pinned"})
    if cand_list:
        r.ask_person("genesis_guess", cand_list)
    else:
        r.stop("failed", status="failed", error_message="Genesis patch missing valid repository anchor, and path fragment could not be uniquely matched.")


def resolve_direct_path(r: BlockResolution) -> None:
    if r.content is not None and not r.deep_search:
        r.settle(r.group.target_file, "direct_match")


def resolve_moved_away(r: BlockResolution) -> None:
    """A header path that isn't there because a move earlier in the batch took its file away: the moved path is
    offered. With deep search on, a reused name is too, guarded (`moved_away_match`) as after a failed apply."""
    if r.content is None:
        chain, reused = moved_away(r.tx, r.group.target_file), False
    elif r.deep_search and not r.is_genesis and not apply_block_in_memory(r.content, dict(r.block), silent=True)[0]:
        chain, reused = moved_away_match(r.tx, r.block, r.group.target_file), True
    else:
        return
    if chain:
        offer = moved_path_offer(chain, "File", reused=reused)
        r.patch_tel["available_actions"].append("deselect_patch")  # rewritten in place, never a recorded choice
        r.stop("action_required", **offer)


def resolve_fuzzy_path(r: BlockResolution) -> None:
    if r.deep_search and r.content is not None:
        return
    tx, target_file = r.tx, r.group.target_file
    raw_candidates = tx.ctx.find_path_candidates(target_file, allowed_repos=tx.allowed_repos)
    candidates = [c["filepath"] for c in raw_candidates if c["score"] >= 0.8]
    if not candidates:
        return
    best_search_cand = None
    best_replace_cand = None
    cand_list = []
    for cand in candidates:
        cand_content = tx.tree.read(cand)
        if cand_content is None or tx.holds_key(cand) or (
            not has_distinctive_anchor_line(cand_content, r.search_str)
            and not has_distinctive_anchor_line(cand_content, r.replace_str)
        ):
            continue
        ok_search, _, s_status = apply_block_in_memory(cand_content, dict(r.block), silent=True)
        if ok_search:
            if s_status == "idempotent":
                best_replace_cand = cand
                cand_list.append({"filepath": cand, "score": 1.0, "match_type": "replace_block"})
            else:
                best_search_cand = cand
                cand_list.append({"filepath": cand, "score": 1.0, "match_type": "search_block"})
    if best_search_cand or best_replace_cand:  # even one candidate is a guess: the person chooses
        if best_replace_cand:
            r.patch_tel["flags"].append("already_applied")
        r.ask_person("scored_path", cand_list, error_message=f"'{target_file}' doesn't name an existing file; a person chooses among {', '.join(c['filepath'] for c in cand_list)}, or resend the patch with the exact URI.")


def resolve_deep_search(r: BlockResolution) -> None:
    tx = r.tx
    if not r.deep_search:
        r.patch_tel["available_actions"].extend(["offer_deep_search", "deselect_patch"])
        r.stop("action_required", status="offer_deep_search")
        return
    s_lines = [l for l in r.search_str.split('\n') if len(l.strip()) > 5 and not l.strip().startswith(('import ', 'from ', '{', '}', 'return'))]
    if not s_lines:
        return
    longest_line = max(s_lines, key=len).strip()
    if tx.omniscient_cache is None:
        tx.omniscient_cache = get_omniscient_workspace_files(tx.workspace_id, tx.allowed_repos)
    cand_list = []
    for _cand_basename, cand_fp in tx.omniscient_cache:
        cand_uri = str(InSetuURI(cand_fp))
        cand_content = tx.tree.read(cand_uri)
        if cand_content and longest_line in cand_content and not tx.holds_key(cand_uri):
            ok_search, _, s_status = apply_block_in_memory(cand_content, dict(r.block), silent=True)
            if ok_search and s_status != "idempotent":
                cand_list.append({"filepath": cand_uri, "score": 1.0, "match_type": "deep_search"})
    if cand_list:
        r.ask_person("deep_search", cand_list)


BLOCK_RESOLVERS: List[Callable[[BlockResolution], None]] = [
    resolve_noop,
    resolve_unknown_repository,
    resolve_confirmed,
    resolve_genesis,
    resolve_direct_path,
    resolve_moved_away,
    resolve_fuzzy_path,
    resolve_deep_search,
]


def _person_confirmed(r: BlockResolution) -> bool:
    return bool(r.cell_res.get("selected_uri") or r.group.file_level_res.get("selected_uri") or r.tx.confirmed.get(r.group.target_file))


def _flag_inexact_header(r: BlockResolution) -> None:
    """The edge's rule: a header the patch didn't write as its canonical URI waits for a person, who confirms the
    suggested URI (or resends the patch with it). Nothing is fixed silently."""
    tx, group = r.tx, r.group
    if group.identity is not None:
        candidates = [{"filepath": group.target_file, "score": 1.0, "match_type": "canonical_uri"}]
    else:
        candidates = [{"filepath": c["filepath"], "score": c["score"], "match_type": "scored_path"}
                      for c in tx.ctx.find_path_candidates(group.header, allowed_repos=tx.allowed_repos) if c["score"] >= 0.8]
    r.ask_person("inexact_uri", candidates, error_message=group.inexact)


def resolve_block(r: BlockResolution) -> BlockResolution:
    if r.group.inexact and not _person_confirmed(r):
        _flag_inexact_header(r)
        return r
    for resolver in BLOCK_RESOLVERS:
        resolver(r)
        if r.handled:
            break
    return r
