"""The bridge transaction: the one object the stages pass along (parse -> resolve -> check -> apply -> commit).

It holds the request as read once, the parsed blocks and their groups, the identities the resolve stage settles, the
per-file timelines of the apply stage's overlay (`BridgeWorkingTree`), the results (telemetry, deferred failures),
and two facts about the whole batch: the surface that sent it (the Yomama bridge, agent chat) and its author (who
wrote its content: the authorship model, judged per block since round 4). The stages assume nothing else about the
caller.
"""
import random
from typing import Any, Dict, List, Optional, Set, Tuple

from insetu.core.sdk import get_current_origin, origin_class
from insetu.core.utils_core import InSetuURI, compute_vfs_sha256
from .parser import LEDGER_CHUNK_TYPES

REPAIR_MODES = ("off", "algorithmic", "ai_assisted")
CROSS_FILE_TYPES = ("relocate", "rename", "move_file", "archive_file", "delete_file")


class FileTimeline:
    """
    Single Source of Truth for one file's state progression B_0 -> B_1 -> ... -> B_m across a Bridge transaction.
    Every buffer state B_k is Optional[str]:
        - None: file does not exist (absent on disk, or deleted by DELETE_FILE / MOVE_FILE).
        - "":   a 0-byte file exists.
        - str:  a file with content exists.
    """
    __slots__ = ("uri", "baseline", "baseline_hash", "current", "transitions")

    def __init__(self, uri: str, baseline: Optional[str]):
        self.uri: str = uri
        self.baseline: Optional[str] = baseline
        self.baseline_hash: Optional[str] = compute_vfs_sha256(baseline) if baseline is not None else None
        self.current: Optional[str] = baseline
        self.transitions: List[Dict[str, Any]] = []

    @property
    def existed_on_disk(self) -> bool:
        return self.baseline is not None

    @property
    def exists_now(self) -> bool:
        return self.current is not None

    @property
    def is_deleted(self) -> bool:
        return self.current is None

    @property
    def descends_from_baseline(self) -> bool:
        """The file now is the file on disk, changed: it was never removed in this batch (a name reused holds another).
        A file moved onto the name is the working tree's to tell (`BridgeWorkingTree.rebase_base`)."""
        return self.baseline is not None and self.kept(0)

    def kept(self, start: int, end: Optional[int] = None) -> bool:
        """Whether no step in transitions[start:end] removed the file at this name."""
        return all(t["post_state"] is not None for t in self.transitions[start:end])

    def same_file(self, start: int, end: Optional[int] = None) -> bool:
        """Whether the name held one file through transitions[start:end]: nothing removed it, and nothing was written
        over it whole (a new-file block, an empty SEARCH, or another file moved onto it). The moved-path offer's test
        only: a rebase goes by `kept`, so a patch with no moves rebases as it always did."""
        before = [self.baseline] + [t["post_state"] for t in self.transitions]  # what the name held before each step
        stop = len(self.transitions) if end is None else end
        return self.kept(start, end) and not any(
            t["ledger_chunk"]["type"] == "exact" and before[i] is not None and not str(t["block"].get("search", "x")).strip()
            for i, t in enumerate(self.transitions[:stop]) if i >= start)

    @property
    def is_modified(self) -> bool:
        return self.current != self.baseline

    def record_step(
        self,
        post_buf: Optional[str],
        block: Dict[str, Any],
        patch_tel: Dict[str, Any],
        raw_target_file: str = "",
        block_index: int = 0,
        ledger_type: Optional[str] = None,
        ledger_search: Optional[str] = None,
        ledger_replace: Optional[str] = None,
    ) -> None:
        b_type = ledger_type or block.get("type", "exact")
        if b_type not in LEDGER_CHUNK_TYPES:
            raise ValueError(f"Unknown ledger chunk type '{b_type}'. Expected one of {sorted(LEDGER_CHUNK_TYPES)}.")
        pre_str = self.current or ""
        post_str = post_buf or ""
        if ledger_search is not None:
            s_val = ledger_search
        elif b_type in ("exact", "regex", "textedit"):
            s_val = block.get("search", "")
        else:
            s_val = pre_str

        if ledger_replace is not None:
            r_val = ledger_replace
        elif b_type in ("exact", "regex", "textedit"):
            r_val = block.get("replace", "")
        else:
            r_val = post_str

        self.transitions.append({
            "order": block.get("order", patch_tel.get("patch_index", 0)),
            "block": block,
            "block_index": block_index,
            "patch_tel": patch_tel,
            "pre_buffer": pre_str,
            "post_buffer": post_str,
            "post_state": post_buf,
            "cell_id": block.get("id"),
            "target_file": str(InSetuURI(raw_target_file)) if raw_target_file else self.uri,
            "raw_target_file": raw_target_file or self.uri,
            "ledger_chunk": {
                "comment": block.get("comment", ""),
                "type": b_type,
                "search": s_val,
                "replace": r_val,
                **({"patch_body": block["patch_body"]} if block.get("patch_body") else {}),
            },
        })
        self.current = post_buf


class BridgeWorkingTree:
    """
    Speculative VFS overlay for a single Bridge transaction.
    Owns all per-file FileTimeline instances and transitive move pointer redirects (src_uri -> dst_uri).
    """

    def __init__(self, vfs):
        self.vfs = vfs
        self.timelines: Dict[str, FileTimeline] = {}
        self.redirects: Dict[str, str] = {}
        # every move in patch order: (src, dst, steps on src, steps on dst) after it, what the moved-path offer walks
        self.moves: List[Tuple[str, str, int, int]] = []

    def resolve_pointer(self, uri_str: str) -> str:
        cur = uri_str
        seen = set()
        while cur in self.redirects and cur not in seen:
            seen.add(cur)
            cur = self.redirects[cur]
        return cur

    def timeline(self, filepath: str) -> FileTimeline:
        tl = self.timelines.get(filepath)
        if tl is None:
            disk_content = self.vfs.read(filepath)
            tl = FileTimeline(filepath, disk_content)
            self.timelines[filepath] = tl
        return tl

    def read(self, filepath: str) -> Optional[str]:
        return self.timeline(filepath).current

    def disk_hash(self, filepath: str) -> Optional[str]:
        return self.timeline(filepath).baseline_hash

    def baseline(self, filepath: str) -> Optional[str]:
        return self.timeline(filepath).baseline

    def rebase_base(self, filepath: str) -> Optional[str]:
        """The disk text a failed block may be rebased on: only when the file now is that file, changed (never removed
        nor replaced by a file moved onto its name in this batch)."""
        tl = self.timeline(filepath)
        moved_onto = any(dst == filepath for _src, dst, _s, _d in self.moves)
        return tl.baseline if tl.descends_from_baseline and not moved_onto else None

    def apply_step(
        self,
        filepath: str,
        post_buf: Optional[str],
        block: Dict[str, Any],
        patch_tel: Dict[str, Any],
        raw_target_file: str = "",
        block_index: int = 0,
        ledger_type: Optional[str] = None,
        ledger_search: Optional[str] = None,
        ledger_replace: Optional[str] = None,
    ) -> FileTimeline:
        tl = self.timeline(filepath)
        tl.record_step(
            post_buf=post_buf,
            block=block,
            patch_tel=patch_tel,
            raw_target_file=raw_target_file,
            block_index=block_index,
            ledger_type=ledger_type,
            ledger_search=ledger_search,
            ledger_replace=ledger_replace,
        )
        return tl

    def to_buffer_dict(self) -> Dict[str, str]:
        """Projects touched timelines to {uri: str} (with "" for deleted files) for backward-compatible callers."""
        return {fp: (tl.current if tl.current is not None else "") for fp, tl in self.timelines.items()}


class BridgeTransaction:
    """One batch of patch text on its way through the stages. Built from the request by `__init__`; filled in by the
    stages in order: `parsed`/`groups` (parse), the group and block resolutions (resolve), refusals (check), the
    timelines in `tree` (apply), the ledger and the writes (commit)."""

    def __init__(self, vfs, workspace_id: str, data: Dict[str, Any], sister_repos, ws_root, ctx,
                 surface: str = "bridge", author: Optional[str] = None):
        self.vfs, self.workspace_id, self.data, self.ctx, self.ws_root = vfs, workspace_id, data, ctx, ws_root
        self.surface = surface
        # Who wrote the content (authorship model, round 4): as the caller says, else the caller's class. Blocks the
        # healer rewrote beyond a match fix are the machine's (`healed_by_machine`, from the heal passes).
        self.author = author or ("person" if origin_class(get_current_origin()) == "human" else "machine")
        self.healed_by_machine: Set[str] = {str(c) for c in data.get("healed_by_machine") or []}
        self.sister_repos = sister_repos
        self.active_files = data.get("active_files", [])
        self.dry_run = data.get("dry_run", False)
        pinned_repos_raw = data.get("pinned_repos", ["ALL"])
        self.allowed_repos = sister_repos if "ALL" in pinned_repos_raw else [r for r in sister_repos if r in pinned_repos_raw]
        self.resolutions: Dict[str, Any] = data.get("resolutions") or {}
        self.confirmed: Dict[str, Any] = data.get("confirmed_candidates") or {}
        self.unattended = bool(data.get("unattended", False))
        repair_mode = str(data.get("repair_mode") or "").strip().lower()
        if repair_mode not in REPAIR_MODES:
            repair_mode = "ai_assisted" if data.get("auto_heal") else "algorithmic"
        self.repair_mode = repair_mode
        self.allow_algo_heal = repair_mode != "off"
        self.pid = f"tx_{random.getrandbits(32):08x}".lower()
        self.telemetry: Dict[str, Any] = {
            "transaction_id": self.pid,
            "mode": "dry_run" if self.dry_run else "live",
            "status": "action_required",
            "can_commit": True,
            "summary": {"total_patches": 0, "resolved": 0, "auto_skipped": 0, "action_required": 0, "failed": 0},
            "patches": [],
        }
        self.tree = BridgeWorkingTree(vfs)
        self.deferred_failures: List[Dict[str, Any]] = []
        self.protected_substrings: List[str] = []
        self.omniscient_cache = None
        # Filled in by the parse stage.
        self.parsed: Dict[str, List[Dict[str, Any]]] = {}
        self.header_spellings: Dict[str, List[str]] = {}
        self.flat_blocks: List[Tuple[str, int, Dict[str, Any]]] = []
        self.active_uris: Set[str] = set()
        self.cross_file = False
        self.groups: List[Tuple[str, List[Dict[str, Any]]]] = []
        # Filled in by the resolve stage: each canonical URI's (identity, refusal), asked of akasa once.
        self.identities: Dict[str, Tuple[Any, str]] = {}
        self.active_identities: Optional[Set[str]] = None
        # Filled in by the apply stage.
        self.all_touched: Set[str] = set()
        self.patch_index = 0

    # --- the request ---
    def flag(self, name: str) -> bool:
        return bool(self.data.get(name))

    def ignore_syntax(self) -> bool:
        return bool(self.data.get("ignore_syntax") or self.data.get("ignore_syntax_errors"))

    def cell_resolution(self, cell_id: Optional[str], file_key: str) -> Dict[str, Any]:
        """A person's answer for a block (by its id) or for its file, else {}."""
        if cell_id and cell_id in self.resolutions and isinstance(self.resolutions[cell_id], dict):
            return self.resolutions[cell_id]
        if file_key in self.resolutions and isinstance(self.resolutions[file_key], dict):
            return self.resolutions[file_key]
        return {}

    def gate_approved(self, cell_id: Optional[str], gate_code: str, *file_keys: str) -> bool:
        if self.data.get("force"):
            return True
        if gate_code == "SYNTAX_ERROR" and self.ignore_syntax():
            return True
        approved = self.cell_resolution(cell_id, file_keys[0] if file_keys else "").get("approved_gate")
        if approved in (gate_code, "*"):
            return True
        return any(fk and fk in self.confirmed for fk in file_keys)

    # --- the results ---
    def next_patch_index(self) -> int:
        index = self.patch_index
        self.patch_index += 1
        return index

    def count(self, bucket: str) -> None:
        self.telemetry["summary"][bucket] += 1

    def block_commit(self) -> None:
        self.telemetry["can_commit"] = False

    def report(self, patch_tel: Dict[str, Any], bucket: Optional[str] = None) -> None:
        """Adds a patch's telemetry, counting it under `bucket`; 'failed' and 'action_required' stop the commit."""
        if bucket:
            self.count(bucket)
            if bucket in ("failed", "action_required"):
                self.block_commit()
        self.telemetry["patches"].append(patch_tel)

    def touched(self, *uris: str, group: Optional[Set[str]] = None) -> None:
        if group is not None:
            group.update(uris)
        self.all_touched.update(uris)
