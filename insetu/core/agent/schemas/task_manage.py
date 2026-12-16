"""
insetu.core.agent.schemas.task_manage
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Pure directive parser extracting `<<<<<<< TASK_MANAGE` blocks and pure Markdown checkbox-flip
`SEARCH/REPLACE` blocks from model text into structured action dictionaries.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from insetu.core.agent.step_state import EPISTEMIC_MODES
from .plan import (
    _TASK_LINE_RE,
    _parse_task_metadata,
    normalize_plan_uri,
    normalize_plan_uris,
)

_TASK_MANAGE_BLOCK_RE = re.compile(
    r'(?:```(?:text|markdown|md)?[ \t]*\r?\n)?'
    r'(?:<<<<<<<[ \t]*FILE:[ \t]*(?P<file>[^\r\n]+)\r?\n)?'
    r'(?:<<<<<<<[ \t]*ID:[ \t]*[^\r\n]+\r?\n)?'
    r'(?:<<<<<<<[ \t]*COMMENT\r?\n[\s\S]*?\r?\n)?'
    r'<<<<<<<[ \t]*TASK_?MANAGE[ \t]*\r?\n'
    r'(?P<body>[\s\S]*?)\r?\n'
    r'>>>>>>>[ \t]*(?:EXECUTE|REPLACE)[ \t]*'
    r'(?:\r?\n```)?',
    re.IGNORECASE,
)

_CHECKBOX_ONLY_SEARCH_REPLACE_RE = re.compile(
    r'<<<<<<<[ \t]*FILE:[ \t]*(?P<file>[^\r\n]+\.md)\r?\n'
    r'(?:<<<<<<<[ \t]*ID:[ \t]*[^\r\n]+\r?\n)?'
    r'(?:<<<<<<<[ \t]*COMMENT\r?\n[\s\S]*?\r?\n)?'
    r'<<<<<<<[ \t]*SEARCH\r?\n'
    r'(?P<search>[\s\S]*?)\r?\n'
    r'=======\r?\n'
    r'(?P<replace>[\s\S]*?)\r?\n'
    r'>>>>>>>[ \t]*REPLACE',
    re.IGNORECASE,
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
    Returns `(actions_list, remaining_text_without_task_blocks)`.
    """
    if not raw_text or "<<<<<<<" not in raw_text:
        return [], raw_text or ""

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
                    if kind_v in EPISTEMIC_MODES:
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
                        elif parsed_kind in EPISTEMIC_MODES:
                            chk_entry["kind"] = parsed_kind
                        else:
                            chk_entry["invalid_kind"] = parsed_kind
                        _append_act(chk_entry)

    cleaned = _TASK_MANAGE_BLOCK_RE.sub(
        lambda m: (_parse_task_manage_body(m.group("body"), (m.group("file") or "").strip()) or ""),
        raw_text,
    )

    def _check_if_pure_checkbox_flip(m: re.Match) -> str:
        s_txt = (m.group("search") or "").strip()
        r_txt = (m.group("replace") or "").strip()
        s_norm = re.sub(r'^\s*-\s+\[[ xX]\]\s+', '- [ ] ', s_txt, flags=re.MULTILINE)
        r_norm = re.sub(r'^\s*-\s+\[[ xX]\]\s+', '- [ ] ', r_txt, flags=re.MULTILINE)
        r_norm_no_tx = re.sub(r'\s*\(tx_[a-zA-Z0-9_,]+\)', '', r_norm)
        if s_norm != r_norm_no_tx or s_txt == r_txt:
            return m.group(0)
        s_tasks = {tm.group("id"): (tm.group("checked").lower() == "x") for tm in _TASK_LINE_RE.finditer(s_txt)}
        r_tasks = {tm.group("id"): (tm.group("checked").lower() == "x") for tm in _TASK_LINE_RE.finditer(r_txt)}
        if not r_tasks:
            return m.group(0)
        flips = [(tid, r_done) for tid, r_done in r_tasks.items() if tid in s_tasks and s_tasks[tid] != r_done]
        if not flips:
            return m.group(0)
        raw_f = (m.group("file") or "").strip()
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
        return ""

    if allow_checkbox_search_replace:
        cleaned = _CHECKBOX_ONLY_SEARCH_REPLACE_RE.sub(_check_if_pure_checkbox_flip, cleaned)
    cleaned = re.sub(r'```(?:text|markdown|md)?\s*```', '', cleaned)
    return actions, cleaned.strip()
