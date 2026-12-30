"""
insetu.core.agent.schemas.plan
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Pure standard-library Hierarchical Plan Protocol schema and markdown parser.
Enforces the Epic -> Sprint -> Task + Test Contract invariant for multi-turn plans.
"""

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Literal, Optional, Tuple

from insetu.core.agent.plans.step_kinds import (
    format_invalid_step_kind_error,
    resolve_step_kind,
    resolve_step_mode,
    step_kinds_prompt_text,
)
from insetu.core.utils_core import InSetuURI, parse_frontmatter, update_frontmatter

PLAN_TIERS = ("epic", "sprint")


_ALLOWED_PLAN_SCHEMES = frozenset({"vfs", "ctx", "ws"})


def normalize_plan_uri(raw: Any, *, strict: bool = True) -> str:
    """Normalizes a single plan target, read, or file URI via InSetuURI.from_external_input; raises ValueError on invalid URIs when strict=True (ingress)."""
    clean = str(raw or "").strip()
    if not clean:
        return ""
    try:
        uri_obj = InSetuURI.from_external_input(clean, default_scheme="vfs")
        norm = str(uri_obj)
        scheme_l = (uri_obj.scheme or "").lower()
        rest = norm.split("://", 1)[1] if "://" in norm else ""
        segs = [s for s in rest.split("/") if s]
        if scheme_l not in _ALLOWED_PLAN_SCHEMES or not segs or ".." in segs or any(":" in s for s in segs):
            raise ValueError(f"Invalid plan URI '{clean}'.")
        return norm
    except Exception as exc:
        if strict:
            raise ValueError(f"Invalid plan URI '{clean}': {exc}") from exc
        return clean


def normalize_plan_uris(uris: Any, *, strict: bool = True) -> List[str]:
    """Normalizes and deduplicates a list or tuple of plan URI strings; raises TypeError on wrong types when strict=True, and tolerantly skips/returns [] when strict=False."""
    if uris is None:
        return []
    if not isinstance(uris, (list, tuple)):
        if strict:
            raise TypeError(f"normalize_plan_uris expects a list or tuple of URI strings, got {type(uris).__name__}.")
        return []
    out: List[str] = []
    for u in uris:
        if not isinstance(u, str):
            if strict:
                raise TypeError(f"normalize_plan_uris expects string items, got {type(u).__name__}.")
            continue
        norm = normalize_plan_uri(u, strict=strict)
        if norm and norm not in out:
            out.append(norm)
    return out


def first_open_plan_task(active_plan: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Returns the active open task (by active_task_id if incomplete, else the first incomplete task), or None."""
    if not isinstance(active_plan, dict) or not active_plan.get("tasks"):
        return None
    tasks = [t for t in active_plan["tasks"] if isinstance(t, dict)]
    act_id = active_plan.get("active_task_id")
    if act_id:
        match = next((t for t in tasks if t.get("id") == act_id and not t.get("completed")), None)
        if match is not None:
            return match
    return next((t for t in tasks if not t.get("completed")), None)


@dataclass
class PlanTask:
    """Atomic executable task with mandatory targets, read-only files, and test verification contract."""
    id: str
    description: str
    completed: bool = False
    transaction_id: Optional[str] = None
    targets: List[str] = field(default_factory=list)
    reads: List[str] = field(default_factory=list)
    test_contract: Optional[str] = None
    kind: str = "edit"

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["mode"] = resolve_step_mode(self.kind)
        return data


@dataclass
class PlanSprint:
    """Sequential grouping of atomic tasks within an epic."""
    id: str
    title: str
    tasks: List[PlanTask] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PlanDocument:
    """Top-level structured representation of an active plan artifact."""
    tier: Literal["epic", "sprint"]
    title: str
    description: str = ""
    sprints: List[PlanSprint] = field(default_factory=list)
    tasks: List[PlanTask] = field(default_factory=list)
    active_task_id: Optional[str] = None
    raw_markdown: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


_TASK_LINE_RE = re.compile(
    r'^\s*-\s+\[(?P<checked>[ xX])\]\s+\[(?P<id>[a-zA-Z0-9_.-]+)\]\s+(?P<desc>[^<\n]+)(?:<!--\s*(?P<meta>.*?)\s*-->)?',
    re.MULTILINE,
)
_SPRINT_HEADING_RE = re.compile(
    r'^##\s+(?:Sprint\s+(?P<sprint_idx>\d+):\s*)?(?P<title>.+)$',
    re.MULTILINE,
)


def _parse_task_metadata(meta_str: str) -> Tuple[List[str], List[str], Optional[str], Optional[str], Optional[str]]:
    targets: List[str] = []
    reads: List[str] = []
    test_contract: Optional[str] = None
    tx_id: Optional[str] = None
    kind_val: Optional[str] = None
    if not meta_str:
        return targets, reads, test_contract, tx_id, kind_val

    for pair in meta_str.split(","):
        if ":" not in pair:
            continue
        key, val = pair.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k == "targets":
            targets = [t.strip() for t in v.split() if t.strip()]
        elif k == "reads":
            reads = [r.strip() for r in v.split() if r.strip()]
        elif k == "kind":
            kind_val = v.lower()
        elif k in ("test_contract", "test"):
            test_contract = v
        elif k in ("tx", "tx_id", "transaction_id"):
            tx_id = v
    return targets, reads, test_contract, tx_id, kind_val


def parse_plan_markdown(raw_text: str) -> Tuple[bool, Optional[PlanDocument], str]:
    """Parses plan.md YAML frontmatter and markdown task checklists into a PlanDocument."""
    if not raw_text or not raw_text.strip():
        return False, None, "Plan content is empty."

    meta, body, _ = parse_frontmatter(raw_text)
    tier_val = str(meta.get("tier") or "sprint").strip().lower()
    if tier_val not in PLAN_TIERS:
        tier_val = "sprint"

    title_val = str(meta.get("title") or "Architectural Plan").strip()
    desc_val = str(meta.get("description") or "").strip()

    sprints: List[PlanSprint] = []
    flat_tasks: List[PlanTask] = []
    current_sprint: Optional[PlanSprint] = None

    lines = body.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        sprint_m = _SPRINT_HEADING_RE.match(line)
        if sprint_m and tier_val == "epic":
            s_idx = sprint_m.group("sprint_idx") or str(len(sprints) + 1)
            s_title = sprint_m.group("title").strip()
            current_sprint = PlanSprint(id=f"S{s_idx}", title=s_title)
            sprints.append(current_sprint)
            i += 1
            continue

        task_m = _TASK_LINE_RE.match(line)
        if task_m:
            checked = task_m.group("checked").lower() == "x"
            t_id = task_m.group("id").strip()
            desc = task_m.group("desc").strip()
            meta_tag = task_m.group("meta") or ""
            targets, reads, test_contract, tx_id, parsed_kind = _parse_task_metadata(meta_tag)
            if parsed_kind is not None and resolve_step_kind(parsed_kind) is None:
                return False, None, format_invalid_step_kind_error(t_id, parsed_kind)

            tx_match = re.search(r'\(tx_([a-f0-9]+)\)', desc)
            if tx_match and not tx_id:
                tx_id = f"tx_{tx_match.group(1)}"

            try:
                canon_targets = normalize_plan_uris(targets)
                canon_t_set = set(canon_targets)
                canon_reads = [r for r in normalize_plan_uris(reads) if r not in canon_t_set]
            except (ValueError, TypeError) as exc:
                return False, None, f"Task '{t_id}' has invalid URI: {exc}"
            task = PlanTask(
                id=t_id,
                description=desc,
                completed=checked,
                transaction_id=tx_id,
                targets=canon_targets,
                reads=canon_reads,
                test_contract=test_contract,
                kind=(parsed_kind if parsed_kind is not None else "edit"),
            )
            if current_sprint is not None and tier_val == "epic":
                current_sprint.tasks.append(task)
            else:
                flat_tasks.append(task)
        i += 1

    all_tasks = [t for s in sprints for t in s.tasks] if tier_val == "epic" else flat_tasks
    active_id = next((t.id for t in all_tasks if not t.completed), None)

    plan_doc = PlanDocument(
        tier=tier_val,  # type: ignore[arg-type]
        title=title_val,
        description=desc_val,
        sprints=sprints,
        tasks=flat_tasks,
        active_task_id=active_id,
        raw_markdown=raw_text,
    )
    return True, plan_doc, ""


def serialize_plan_markdown(plan: PlanDocument) -> str:
    """Serializes a PlanDocument back to canonical markdown with frontmatter."""
    fm_meta = {
        "tier": plan.tier,
        "title": plan.title,
    }
    if plan.description:
        fm_meta["description"] = plan.description
    if plan.active_task_id:
        fm_meta["active_task_id"] = plan.active_task_id

    body_lines = [f"# {plan.title}\n"]
    if plan.description:
        body_lines.append(f"{plan.description}\n")

    def _render_task_line(t: PlanTask) -> str:
        box = "x" if t.completed else " "
        tx_str = f" ({t.transaction_id})" if (t.completed and t.transaction_id) else ""
        meta_pairs = []
        if t.kind and t.kind != "edit":
            meta_pairs.append(f"kind: {t.kind}")
        if t.targets:
            meta_pairs.append(f"targets: {' '.join(t.targets)}")
        if t.reads:
            meta_pairs.append(f"reads: {' '.join(t.reads)}")
        if t.test_contract:
            meta_pairs.append(f"test_contract: {t.test_contract}")
        meta_comment = f" <!-- {', '.join(meta_pairs)} -->" if meta_pairs else ""
        return f"- [{box}] [{t.id}] {t.description}{tx_str}{meta_comment}"

    if plan.tier == "epic" and plan.sprints:
        for s in plan.sprints:
            body_lines.append(f"\n## Sprint {s.id.lstrip('S')}: {s.title}\n")
            for t in s.tasks:
                body_lines.append(_render_task_line(t))
    else:
        for t in plan.tasks:
            body_lines.append(_render_task_line(t))

    return update_frontmatter("\n".join(body_lines) + "\n", fm_meta)


def get_plan_schema_directive(step_kinds_text: Optional[str] = None) -> str:
    """Returns the prompt instruction directive for hierarchical plan generation."""
    kinds_block = (step_kinds_text or step_kinds_prompt_text()).strip()
    return (
        "Respond with a valid inSetu Architectural Plan using markdown and YAML frontmatter:\n"
        "```markdown\n"
        "---\n"
        "tier: \"epic\" | \"sprint\"\n"
        "title: \"Title of Initiative\"\n"
        "---\n\n"
        "# Title\n\n"
        "## Sprint 1: Focus Area Title\n"
        "- [ ] [S1.T1] Task description <!-- kind: edit, targets: vfs://repo/file.py, reads: vfs://repo/ref.py, test_contract: vfs://repo/tests/test_file.py::test_case -->\n"
        "```\n"
        f"{kinds_block}\n"
        "Declare `targets:` (editable vfs:// files), `reads:` (read-only reference vfs:// files), and `test_contract:` (unit test to verify the change)."
    )


def validate_plan_response(raw_text: str) -> Tuple[bool, Any, str]:
    """Validates an LLM output against the hierarchical plan contract."""
    ok, plan_doc, err = parse_plan_markdown(raw_text)
    if not ok or plan_doc is None:
        return False, None, err
    tasks = [t for s in plan_doc.sprints for t in s.tasks] if plan_doc.tier == "epic" else plan_doc.tasks
    if not tasks:
        return False, None, "Plan must contain at least one task item matching '- [ ] [ID] Description'."
    missing_contracts = [t.id for t in tasks if not t.targets or not t.test_contract]
    if missing_contracts:
        return (
            False,
            None,
            f"Tasks missing mandatory targets or test_contract metadata: {', '.join(missing_contracts)}",
        )
    return True, plan_doc.to_dict(), ""


def should_recommend_file_upgrade(tasks: List[Dict[str, Any]], is_ephemeral: bool = True) -> bool:
    """Returns True when an ephemeral plan is complex enough (>= 4 tasks or >= 6 target files or multi-repo) to suggest promoting to a file."""
    if not is_ephemeral or not tasks:
        return False
    if len(tasks) >= 4:
        return True
    all_targets = [t for task in tasks for t in (task.get("targets") or []) if isinstance(t, str)]
    if len(set(all_targets)) >= 6:
        return True
    repos = {t.split("/")[2] for t in all_targets if t.startswith("vfs://") and len(t.split("/")) > 3}
    return len(repos) > 1 and len(tasks) >= 3


def normalize_active_plan_dict(
    raw_tasks: List[Dict[str, Any]],
    *,
    title: str = "Execution Plan",
    source_uri: str = "",
    plan_filepath: str = "",
    is_ephemeral: bool = True,
    existing_plan: Optional[Dict[str, Any]] = None,
    clamp_fn=None,
) -> Optional[Dict[str, Any]]:
    """Normalizes raw LLM or markdown task dicts into a canonical active_plan ledger, preserving completed tasks from existing_plan."""
    if not raw_tasks or not isinstance(raw_tasks, list):
        return existing_plan if isinstance(existing_plan, dict) and existing_plan.get("tasks") else None

    completed_by_id: Dict[str, Dict[str, Any]] = {}
    if isinstance(existing_plan, dict):
        for et in (existing_plan.get("tasks") or []):
            if isinstance(et, dict) and et.get("id") and et.get("completed"):
                completed_by_id[str(et["id"])] = et

    norm_tasks: List[Dict[str, Any]] = []
    seen_ids = set()
    for idx, rt in enumerate(raw_tasks):
        if not isinstance(rt, dict):
            continue
        desc = str(rt.get("description") or rt.get("title") or "").strip()
        if not desc:
            continue
        raw_id = str(rt.get("id") or rt.get("step_id") or f"T{idx + 1}").strip()
        t_id = raw_id if raw_id not in seen_ids else f"T{idx + 1}"
        seen_ids.add(t_id)
        if t_id in completed_by_id:
            norm_tasks.append(dict(completed_by_id[t_id]))
            continue
        raw_kind = str(rt["kind"] if "kind" in rt and rt["kind"] is not None else "edit").strip().lower()
        if resolve_step_kind(raw_kind) is None:
            raise ValueError(format_invalid_step_kind_error(t_id, raw_kind))
        kind_val = raw_kind
        raw_targets = normalize_plan_uris(rt.get("targets") or rt.get("target_files") or rt.get("files") or [])
        targets = clamp_fn(raw_targets) if callable(clamp_fn) and raw_targets else raw_targets
        raw_reads = normalize_plan_uris(rt.get("reads") or [])
        reads = clamp_fn(raw_reads) if callable(clamp_fn) and raw_reads else raw_reads
        reads = [r for r in reads if r not in targets]
        test_c = str(rt.get("test_contract") or "").strip() or None
        norm_tasks.append(
            PlanTask(
                id=t_id,
                description=desc,
                completed=bool(rt.get("completed", False)),
                transaction_id=rt.get("transaction_id"),
                targets=targets,
                reads=reads,
                test_contract=test_c,
                kind=kind_val,
            ).to_dict()
        )

    for cid, ctask in completed_by_id.items():
        if cid not in seen_ids:
            norm_tasks.insert(0, dict(ctask))

    if not norm_tasks:
        return None

    active_id = next((t["id"] for t in norm_tasks if not t.get("completed")), None)
    norm_src = normalize_plan_uri(source_uri) if source_uri else (existing_plan.get("source_uri", "") if isinstance(existing_plan, dict) else "")
    norm_fp = normalize_plan_uri(plan_filepath) if plan_filepath else (existing_plan.get("plan_filepath", "") if isinstance(existing_plan, dict) else "")
    return {
        "title": title or (existing_plan.get("title") if isinstance(existing_plan, dict) else "Execution Plan"),
        "source_uri": norm_src,
        "plan_filepath": norm_fp,
        "is_ephemeral": bool(is_ephemeral and not plan_filepath),
        "recommend_file_upgrade": should_recommend_file_upgrade(norm_tasks, is_ephemeral=bool(is_ephemeral and not plan_filepath)),
        "active_task_id": active_id,
        "pending_commit_tx": (existing_plan.get("pending_commit_tx") if isinstance(existing_plan, dict) else None),
        "pending_commit_task_id": (existing_plan.get("pending_commit_task_id") if isinstance(existing_plan, dict) else None),
        "tasks": norm_tasks,
    }


def format_active_plan_meta_projection(active_plan: Optional[Dict[str, Any]]) -> str:
    """
    Projects `active_plan` for Bucket 3 (`meta`) and node prompts using Foveated Lens Decay:
    - The active task (`active_task_id`) is projected at `full` lens (complete description, targets, and test contract).
    - Completed tasks (`[x]`) and deferred future tasks (`[ ]`) are projected at `outline` lens (1-line coordinates),
      explicitly instructing the model to execute ONLY the active step in this turn.
    """
    if not isinstance(active_plan, dict) or not active_plan.get("tasks"):
        return ""
    tasks = active_plan["tasks"]
    if len(tasks) <= 1 and resolve_step_mode(tasks[0].get("kind")) == "edit" and not tasks[0].get("reads"):
        return ""
    active_task = first_open_plan_task(active_plan)
    if not active_task:
        return ""

    raw_active_kind = active_task.get("kind")
    active_kind = "edit" if raw_active_kind is None else str(raw_active_kind).strip().lower()
    active_info = resolve_step_kind(active_kind)
    active_mode = resolve_step_mode(raw_active_kind)
    kind_label = f"kind: {active_kind}" if active_kind else "kind: unknown"
    total = len(tasks)
    active_idx = next((i + 1 for i, t in enumerate(tasks) if t.get("id") == active_task.get("id")), 1)
    lines = [
        "============================================================",
        f"ACTIVE MULTI-STEP EXECUTION PLAN ({active_plan.get('title') or 'Plan'} — Step {active_idx} of {total})",
        "============================================================",
        f"🎯 CURRENT ACTIVE STEP [{active_task['id']}] ({kind_label} — EXECUTE ONLY THIS STEP IN THIS TURN):",
        f"   Description: {active_task.get('description')}",
    ]
    if active_info is not None and active_info.is_talk:
        lines.append(f"   Step Kind: {active_kind} ({active_info.kind} / {active_info.side}) — respond in {active_mode} mode.")
    if active_task.get("targets"):
        lines.append(f"   Target Files (Full Lens): {', '.join(active_task['targets'])}")
    if active_task.get("reads"):
        lines.append(f"   Read-Only Files (Full Lens — Do NOT Patch): {', '.join(active_task['reads'])}")
    if active_task.get("test_contract"):
        lines.append(f"   Verification Contract: {active_task['test_contract']}")
    if active_mode == "explore":
        lines.append(
            "   Exploratory Output Note: After inspecting the codebase, include any newly discovered implementation steps "
            "or refined target files in your response so the plan can be updated for the next turn."
        )

    other_lines = []
    for t in tasks:
        tid = t.get("id")
        if tid == active_task.get("id"):
            continue
        status_mark = f"[x] (Done: {t.get('transaction_id')})" if t.get("completed") else "[ ] (DEFERRED — Do NOT implement in this turn)"
        other_lines.append(f"  - {status_mark} [{tid}] {t.get('description')}")
    if other_lines:
        lines.append("\nOTHER PLAN STEPS (Outline Lens — Context Only, Do NOT Implement in This Turn):")
        lines.extend(other_lines)
    lines.append("============================================================\n")
    return "\n".join(lines)


def build_promoted_plan_markdown(plan_obj: Dict[str, Any], session_id: str) -> str:
    """Serializes an ephemeral `active_plan` dictionary into canonical `PlanDocument` Markdown."""
    title = str(plan_obj.get("title") or "Execution Plan").strip()
    src = f" (source: `{plan_obj.get('source_uri')}`)" if plan_obj.get("source_uri") else ""
    plan_doc = PlanDocument(
        tier="sprint",
        title=title,
        description=f"Promoted from session `{session_id}`{src}",
        tasks=[
            PlanTask(
                id=str(t.get("id") or f"T{i + 1}"),
                description=str(t.get("description") or ""),
                completed=bool(t.get("completed", False)),
                transaction_id=t.get("transaction_id"),
                targets=list(t.get("targets") or []),
                reads=list(t.get("reads") or []),
                test_contract=t.get("test_contract"),
                kind=t.get("kind") or "edit",
            )
            for i, t in enumerate(plan_obj.get("tasks") or [])
            if isinstance(t, dict)
        ],
        active_task_id=plan_obj.get("active_task_id"),
    )
    return serialize_plan_markdown(plan_doc)


def tick_task_in_plan_markdown(raw_markdown: str, task_id: str, transaction_id: Optional[str] = None) -> str:
    """Marks `- [ ] [task_id]` as `- [x] [task_id] (tx_...)` in-place inside a Markdown plan document."""
    if not raw_markdown or not task_id:
        return raw_markdown
    tx_suffix = f" ({transaction_id})" if transaction_id else ""
    pattern = re.compile(
        rf'^(\s*-\s+\[)[ xX](\]\s+\[{re.escape(task_id)}\]\s+.+?)(\s*\(tx_[a-zA-Z0-9_,]+\))?(\s*<!--.*?-->)?\s*$',
        re.MULTILINE,
    )
    if pattern.search(raw_markdown):
        return pattern.sub(rf'\g<1>x\g<2>{tx_suffix}\g<4>', raw_markdown, count=1)
    return raw_markdown


def reduce_plan_actions(
    plan_obj: Optional[Dict[str, Any]],
    actions: List[Dict[str, Any]],
    *,
    default_tx_id: Optional[str] = None,
    fallback_filepath: str = "",
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]], List[Tuple[str, str, Optional[str]]]]:
    """
    Pure in-memory reducer over `active_plan` dictionary state.
    Applies `complete`, `reopen`, `add`, `drop`, `set_active`, and `stage_commit` sequentially in memory
    without any database or VFS side effects, preventing nested read-modify-write clobbering.
    Returns `(updated_plan_dict, last_completed_task, next_active_task, files_to_tick_list)`.
    """
    state: Dict[str, Any] = dict(plan_obj or {})
    tasks: List[Dict[str, Any]] = [dict(t) for t in (state.get("tasks") or []) if isinstance(t, dict)]
    explicit_active_id: Optional[str] = None
    last_completed: Optional[Dict[str, Any]] = None
    files_to_tick: List[Tuple[str, str, Optional[str]]] = []
    default_file = str(state.get("plan_filepath") or fallback_filepath or "").strip()

    for act in (actions or []):
        if not isinstance(act, dict):
            continue
        if act.get("invalid_uri") is not None:
            raise ValueError(f"Task '{act.get('task_id') or '?'}' has invalid URI: {act['invalid_uri']}")
        op = str(act.get("op") or "").lower()
        tid = str(
            act.get("task_id")
            or state.get("pending_commit_task_id")
            or state.get("active_task_id")
            or ""
        ).strip()
        tx_val = str(act.get("transaction_id") or state.get("pending_commit_tx") or default_tx_id or "").strip() or None
        target_f = str(act.get("file") or default_file or "").strip()

        if op == "stage_commit" and tid and tx_val:
            state["pending_commit_tx"] = tx_val
            state["pending_commit_task_id"] = tid
            for t in tasks:
                if t.get("id") == tid:
                    t["transaction_id"] = tx_val
                    break
        elif op == "complete" and tid:
            for t in tasks:
                if t.get("id") == tid:
                    t["completed"] = True
                    if tx_val:
                        t["transaction_id"] = tx_val
                    last_completed = t
                    break
            state["pending_commit_tx"] = None
            state["pending_commit_task_id"] = None
            if target_f and target_f.startswith("vfs://"):
                files_to_tick.append((target_f, tid, tx_val))
        elif op == "reopen" and tid:
            for t in tasks:
                if t.get("id") == tid:
                    t["completed"] = False
        elif op == "drop" and tid:
            tasks = [t for t in tasks if not (t.get("id") == tid and not t.get("completed"))]
        elif op == "set_active" and tid:
            explicit_active_id = tid
        elif op in ("add", "update") and tid:
            if act.get("invalid_kind") is not None:
                raise ValueError(format_invalid_step_kind_error(tid, act["invalid_kind"]))
            clean_k: Optional[str] = None
            if "kind" in act and act["kind"] is not None:
                raw_k = str(act["kind"]).strip().lower()
                if resolve_step_kind(raw_k) is None:
                    raise ValueError(format_invalid_step_kind_error(tid, act["kind"]))
                clean_k = raw_k
            existing_t = next((t for t in tasks if t.get("id") == tid), None)
            if existing_t is not None:
                if act.get("description"):
                    existing_t["description"] = str(act["description"])
                if act.get("targets") is not None:
                    new_targets = normalize_plan_uris(act["targets"])
                    existing_t["targets"] = new_targets
                    target_set = set(new_targets)
                    if existing_t.get("reads"):
                        existing_t["reads"] = [r for r in normalize_plan_uris(existing_t["reads"], strict=False) if r not in target_set]
                if act.get("reads") is not None:
                    cur_t = set(normalize_plan_uris(existing_t.get("targets"), strict=False))
                    existing_t["reads"] = [r for r in normalize_plan_uris(act["reads"]) if r not in cur_t]
                if act.get("test_contract") is not None:
                    existing_t["test_contract"] = act["test_contract"]
                if clean_k is not None:
                    existing_t["kind"] = clean_k
                    existing_t["mode"] = resolve_step_mode(clean_k)
            else:
                new_t_list = normalize_plan_uris(act.get("targets"))
                new_t_set = set(new_t_list)
                new_r_list = [r for r in normalize_plan_uris(act.get("reads")) if r not in new_t_set]
                new_task_dict = PlanTask(
                    id=tid,
                    description=str(act.get("description") or tid),
                    completed=False,
                    targets=new_t_list,
                    reads=new_r_list,
                    test_contract=act.get("test_contract"),
                    kind=clean_k if clean_k is not None else "edit",
                ).to_dict()
                cur_act_id = explicit_active_id or state.get("active_task_id")
                act_idx = next((i for i, t in enumerate(tasks) if t.get("id") == cur_act_id), -1)
                if act_idx != -1 and tid.startswith(str(cur_act_id)) and len(tid) > len(str(cur_act_id)):
                    insert_pos = act_idx + 1
                    while insert_pos < len(tasks) and str(tasks[insert_pos].get("id") or "").startswith(str(cur_act_id)):
                        insert_pos += 1
                    tasks.insert(insert_pos, new_task_dict)
                else:
                    tasks.append(new_task_dict)

    if not state.get("title"):
        state["title"] = "Execution Plan"
    if "is_ephemeral" not in state:
        state["is_ephemeral"] = not bool(default_file)
    state["tasks"] = tasks
    has_stage_only = any(a.get("op") == "stage_commit" for a in (actions or [])) and not any(
        a.get("op") in ("complete", "reopen", "drop", "add") for a in (actions or [])
    )
    if explicit_active_id and any(t.get("id") == explicit_active_id for t in tasks):
        state["active_task_id"] = explicit_active_id
    elif not has_stage_only:
        state["active_task_id"] = next((t["id"] for t in tasks if not t.get("completed")), None)
    state["recommend_file_upgrade"] = should_recommend_file_upgrade(
        tasks, is_ephemeral=bool(state.get("is_ephemeral", not default_file))
    )
    next_task = next((t for t in tasks if t.get("id") == state.get("active_task_id")), None)
    return state, last_completed, next_task, files_to_tick
