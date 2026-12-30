"""
insetu.core.agent.schemas.task_manage
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Pure directive parser extracting `<<<<<<< TASK_MANAGE` blocks and pure Markdown checkbox-flip
`SEARCH/REPLACE` blocks from model text into structured action dictionaries.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from insetu.core.agent.plans.step_kinds import resolve_step_kind
from insetu.core.bridge.parser import blank_example_regions
from insetu.core.bridge.pasted_text import close_cuts, find_blocks, mark_blocks
from .plan import (
    _TASK_LINE_RE,
    _parse_task_metadata,
    normalize_plan_uri,
    normalize_plan_uris,
)


def extract_task_manage_directives(
    raw_text: str,
    *,
    allow_checkbox_search_replace: bool = True,
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Extracts explicit `<<<<<<< TASK_MANAGE` / `<<<<<<< TASKMANAGE` blocks AND (when
    `allow_checkbox_search_replace=True`) auto-detects `SEARCH/REPLACE` blocks on `.md` files
    whose sole change is flipping `- [ ] [ID]` to `- [x] [ID]`.
    Returns `(actions_list, remaining_text_without_task_blocks)`. The remaining text is the patch that gets applied: a
    task block goes with the code fence that held only it, and no other block is changed.
    """
    raw_text = raw_text or ""
    actions: List[Dict[str, Any]] = []

    def _parse_task_manage_body(body_str: str, target_file: str = "") -> None:
        file_uri_err: Optional[str] = None
        if target_file:
            try:
                target_file = normalize_plan_uri(target_file)
            except (ValueError, TypeError) as exc:
                file_uri_err = str(exc)
                target_file = ""

        def _append_act(entry: Dict[str, Any]) -> None:
            if file_uri_err and not entry.get("invalid_uri"):
                entry["invalid_uri"] = file_uri_err
            actions.append(entry)

        for raw_ln in (body_str or "").splitlines():
            ln = raw_ln.strip()
            if not ln or ln.startswith("#"):
                continue
            upper_ln = ln.upper()
            if upper_ln.startswith(("COMPLETE:", "DONE:", "CHECK:")):
                ids_part = ln.split(":", 1)[1].strip()
                for tid in re.split(r'[,\s]+', ids_part):
                    clean_id = tid.strip().strip("[]")
                    if clean_id:
                        _append_act({"op": "complete", "task_id": clean_id, "file": target_file})
            elif upper_ln.startswith(("REOPEN:", "UNCHECK:")):
                ids_part = ln.split(":", 1)[1].strip()
                for tid in re.split(r'[,\s]+', ids_part):
                    clean_id = tid.strip().strip("[]")
                    if clean_id:
                        _append_act({"op": "reopen", "task_id": clean_id, "file": target_file})
            elif upper_ln.startswith("ACTIVE:"):
                clean_id = ln.split(":", 1)[1].strip().strip("[]")
                if clean_id:
                    _append_act({"op": "set_active", "task_id": clean_id, "file": target_file})
            elif upper_ln.startswith("DROP:"):
                clean_id = ln.split(":", 1)[1].strip().strip("[]")
                if clean_id:
                    _append_act({"op": "drop", "task_id": clean_id, "file": target_file})
            elif upper_ln.startswith(("ADD:", "UPDATE:", "EDIT:")):
                op_name = "update" if upper_ln.startswith(("UPDATE:", "EDIT:")) else "add"
                spec_str = ln.split(":", 1)[1].strip()
                parts = [p.strip() for p in spec_str.split("|") if p.strip()]
                if not parts:
                    continue
                new_id = parts[0].strip("[]")
                has_kind_seg = False
                kind_v: Optional[str] = None
                targets_v: Optional[List[str]] = None
                reads_v: Optional[List[str]] = None
                test_v: Optional[str] = None
                desc_parts: List[str] = []
                for seg in parts[1:]:
                    if seg.lower().startswith("kind:"):
                        has_kind_seg = True
                        kind_v = seg.split(":", 1)[1].strip().lower()
                    elif seg.lower().startswith("targets:"):
                        targets_v = [u.strip() for u in re.split(r'[,\s]+', seg.split(":", 1)[1].strip()) if u.strip()]
                    elif seg.lower().startswith("reads:"):
                        reads_v = [u.strip() for u in re.split(r'[,\s]+', seg.split(":", 1)[1].strip()) if u.strip()]
                    elif seg.lower().startswith(("test:", "test_contract:")):
                        test_v = seg.split(":", 1)[1].strip()
                    else:
                        desc_parts.append(seg)
                desc_v = " — ".join(desc_parts) if desc_parts else ("" if op_name == "update" else new_id)
                act_entry: Dict[str, Any] = {
                    "op": op_name,
                    "task_id": new_id,
                    "file": target_file,
                }
                if has_kind_seg:
                    if kind_v is not None and resolve_step_kind(kind_v) is not None:
                        act_entry["kind"] = kind_v
                    else:
                        act_entry["invalid_kind"] = kind_v if kind_v is not None else ""
                elif op_name == "add":
                    act_entry["kind"] = "edit"
                if desc_v:
                    act_entry["description"] = desc_v
                if targets_v is not None:
                    try:
                        act_entry["targets"] = normalize_plan_uris(targets_v)
                    except (ValueError, TypeError) as exc:
                        act_entry["invalid_uri"] = str(exc)
                        act_entry["targets"] = []
                elif op_name == "add":
                    act_entry["targets"] = []
                if reads_v is not None:
                    try:
                        act_entry["reads"] = normalize_plan_uris(reads_v)
                    except (ValueError, TypeError) as exc:
                        act_entry["invalid_uri"] = f"{act_entry['invalid_uri']}; {exc}" if act_entry.get("invalid_uri") else str(exc)
                        act_entry["reads"] = []
                elif op_name == "add":
                    act_entry["reads"] = []
                if test_v is not None or op_name == "add":
                    act_entry["test_contract"] = test_v
                _append_act(act_entry)
            else:
                m_chk = _TASK_LINE_RE.match(ln)
                if m_chk:
                    is_done = m_chk.group("checked").lower() == "x"
                    tid = m_chk.group("id").strip()
                    if is_done:
                        _append_act({"op": "complete", "task_id": tid, "file": target_file})
                    else:
                        targets, reads, test_c, _, parsed_kind = _parse_task_metadata(m_chk.group("meta") or "")
                        chk_uri_err: Optional[str] = None
                        try:
                            norm_targets = normalize_plan_uris(targets)
                            norm_reads = [r for r in normalize_plan_uris(reads) if r not in norm_targets]
                        except (ValueError, TypeError) as exc:
                            chk_uri_err = str(exc)
                            norm_targets, norm_reads = [], []
                        chk_entry: Dict[str, Any] = {
                            "op": "add",
                            "task_id": tid,
                            "description": m_chk.group("desc").strip(),
                            "targets": norm_targets,
                            "reads": norm_reads,
                            "test_contract": test_c,
                            "file": target_file,
                        }
                        if chk_uri_err:
                            chk_entry["invalid_uri"] = chk_uri_err
                        if parsed_kind is None:
                            chk_entry["kind"] = "edit"
                        elif resolve_step_kind(parsed_kind) is not None:
                            chk_entry["kind"] = parsed_kind
                        else:
                            chk_entry["invalid_kind"] = parsed_kind
                        _append_act(chk_entry)

    def _read_checkbox_flip(body: List[str], raw_f: str) -> bool:
        """Records a SEARCH/REPLACE block's flips; False, and nothing recorded, when it changes anything else."""
        seps = [i for i, ln in enumerate(body) if ln.strip() == "======="]
        if len(seps) != 1:
            return False
        s_txt = "".join(body[:seps[0]]).strip()
        r_txt = "".join(body[seps[0] + 1:]).strip()
        s_norm = re.sub(r'^\s*-\s+\[[ xX]\]\s+', '- [ ] ', s_txt, flags=re.MULTILINE)
        r_norm = re.sub(r'^\s*-\s+\[[ xX]\]\s+', '- [ ] ', r_txt, flags=re.MULTILINE)
        r_norm_no_tx = re.sub(r'\s*\(tx_[a-zA-Z0-9_,]+\)', '', r_norm)
        if s_norm != r_norm_no_tx or s_txt == r_txt:
            return False
        s_tasks = {tm.group("id"): (tm.group("checked").lower() == "x") for tm in _TASK_LINE_RE.finditer(s_txt)}
        r_tasks = {tm.group("id"): (tm.group("checked").lower() == "x") for tm in _TASK_LINE_RE.finditer(r_txt)}
        if not r_tasks:
            return False
        flips = [(tid, r_done) for tid, r_done in r_tasks.items() if tid in s_tasks and s_tasks[tid] != r_done]
        if not flips:
            return False
        f_uri, flip_uri_err = "", None
        if raw_f:
            try:
                f_uri = normalize_plan_uri(raw_f)
            except (ValueError, TypeError) as exc:
                flip_uri_err = str(exc)
        for tid, r_done in flips:
            entry: Dict[str, Any] = {"op": "complete" if r_done else "reopen", "task_id": tid, "file": f_uri}
            if flip_uri_err:
                entry["invalid_uri"] = flip_uri_err
            actions.append(entry)
        return True

    blocks, taken = find_blocks(blank_example_regions(raw_text)), []
    for block in blocks:
        if block["kind"] in ("TASK_MANAGE", "TASKMANAGE"):
            _parse_task_manage_body("".join(block["body"]), block["file"])
        elif not (block["kind"] == "SEARCH" and allow_checkbox_search_replace and block["file"].lower().endswith(".md")
                  and _read_checkbox_flip(block["body"], block["file"])):
            continue
        taken.append(block)
    if not taken:
        return [], raw_text
    return actions, close_cuts(mark_blocks(raw_text, blocks, taken)).strip()
