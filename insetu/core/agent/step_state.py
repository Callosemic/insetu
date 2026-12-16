"""Pure zero-I/O step-state vocabulary, mode-floor enforcement, and deterministic mode/scope settlement."""

from typing import Any, Dict, List, Optional, Tuple

from insetu.core.llm.llm_catalog import COGNITIVE_TIERS, validate_tier_name

EPISTEMIC_MODES: Tuple[str, ...] = ("explore", "plan", "edit", "verify", "audit", "explain")
SCOPE_MODES: Tuple[str, ...] = ("step", "plan", "turn", "dirty", "backlog")

TIER_RANK: Dict[str, int] = {tier_name: idx for idx, tier_name in enumerate(COGNITIVE_TIERS)}

MODE_FLOOR_TIER: Dict[str, str] = {
    "explore": "decision",
    "plan": "thinking",
    "edit": "thinking",
    "verify": "standard",
    "audit": "frontier",
    "explain": "standard",
}

MODE_DEFAULT_TIER: Dict[str, str] = {
    "explore": "fast",
    "plan": "thinking",
    "edit": "thinking",
    "verify": "standard",
    "audit": "frontier",
    "explain": "standard",
}


def _coerce_bool_flag(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() not in ("", "false", "0", "no", "off")
    return bool(val)


def _node_parents(node: Dict[str, Any]) -> List[str]:
    raw = node.get("parents") or node.get("depends_on") or []
    if isinstance(raw, str):
        return [p.strip() for p in raw.split(",") if p.strip()]
    return [str(p).strip() for p in raw if str(p).strip()]


def node_carries_step_mode(node: Dict[str, Any], routine: Optional[Dict[str, Any]] = None) -> bool:
    """Returns True when a routine's LLM node carries the active step's epistemic mode and its tier floor."""
    if not isinstance(node, dict) or str(node.get("type", "llm")).lower() != "llm":
        return False
    if "carries_step_mode" in node and node["carries_step_mode"] is not None:
        return _coerce_bool_flag(node["carries_step_mode"])
    nid = str(node.get("id") or "").strip()
    if not nid:
        return False
    top_nodes = (routine.get("nodes") or []) if isinstance(routine, dict) else []
    if any(
        isinstance(n, dict) and "carries_step_mode" in n and n["carries_step_mode"] is not None and _coerce_bool_flag(n["carries_step_mode"])
        for n in top_nodes
    ):
        return False
    if top_nodes:
        if not any(isinstance(n, dict) and str(n.get("id") or "").strip() == nid for n in top_nodes):
            return False
        llm_nodes = [n for n in top_nodes if isinstance(n, dict) and str(n.get("type", "llm")).lower() == "llm"]
        if len(llm_nodes) > 1:
            parents_by_id = {
                str(n["id"]).strip(): _node_parents(n)
                for n in top_nodes
                if isinstance(n, dict) and str(n.get("id") or "").strip()
            }
            for other in llm_nodes:
                other_id = str(other.get("id") or "").strip()
                if not other_id or other_id == nid:
                    continue
                stack = list(parents_by_id.get(other_id, ()))
                seen = set()
                while stack:
                    cur = stack.pop()
                    if cur == nid:
                        return False
                    if cur not in seen:
                        seen.add(cur)
                        stack.extend(parents_by_id.get(cur, ()))
    if str(node.get("output_schema") or "").strip().lower() == "intent_classification":
        return False
    return True


def resolve_and_check_node_tier(
    node: Dict[str, Any],
    routine: Optional[Dict[str, Any]],
    epistemic_mode: str,
    explicit_tier: Optional[str] = None,
) -> str:
    """Resolves a node's effective tier role and enforces the active mode's floor when the node carries the step's mode."""
    mode_clean = str(epistemic_mode or "edit").strip().lower()
    if mode_clean not in MODE_FLOOR_TIER:
        raise ValueError(
            f"Unknown epistemic mode '{epistemic_mode}'. Valid modes are: {', '.join(EPISTEMIC_MODES)}."
        )
    raw_tier = (
        explicit_tier
        if explicit_tier is not None
        else (node.get("tier") if isinstance(node, dict) else None)
    )
    carries = node_carries_step_mode(node, routine)
    if raw_tier is None or str(raw_tier).strip() == "":
        return MODE_DEFAULT_TIER[mode_clean] if carries else "standard"
    resolved = validate_tier_name(raw_tier)
    if carries:
        floor_tier = MODE_FLOOR_TIER[mode_clean]
        if TIER_RANK[resolved] < TIER_RANK[floor_tier]:
            nid = node.get("id", "unknown") if isinstance(node, dict) else "unknown"
            raise ValueError(
                f"Node '{nid}' declares tier '{resolved}', which is below the '{floor_tier}' floor for mode '{mode_clean}'."
            )
    return resolved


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


def clamp_mode_for_routine(epistemic_mode: str, routine: Optional[Dict[str, Any]]) -> str:
    """Falls back to the routine's default_epistemic_mode when `epistemic_mode` is outside its declared mode_sections/default."""
    req = required_modes_for_routine(routine)
    if req and epistemic_mode not in req:
        declared = str((routine.get("default_epistemic_mode") if isinstance(routine, dict) else "") or "").strip().lower()
        return declared if declared in EPISTEMIC_MODES else req[0]
    return epistemic_mode


def _routine_for_epistemic_mode(epistemic_mode: str, routine_map: Dict[str, Any]) -> Optional[str]:
    if epistemic_mode in ("edit", "verify") and "code" in routine_map.values():
        return "code"
    if epistemic_mode in ("explore", "plan", "audit", "explain") and "ask" in routine_map.values():
        return "ask"
    return None


def resolve_auto_sub_routine(node: Dict[str, Any], envelope: Any, resolved_key: str) -> Optional[str]:
    """Picks the sub-routine for a `type: routine` dispatch node: under /auto, a pill or explicit epistemic_mode picks the routine first, then the open step's kind, then classifier intent."""
    routine_map = node.get("routine_map") or {}
    if str(getattr(envelope, "mode", "") or "").strip().lower() == "auto" and routine_map:
        inp = getattr(envelope, "inputs", None) or {}
        pill = str(inp.get("pill") or "").strip().lower() if isinstance(inp, dict) else ""
        exp_mode = str(inp.get("epistemic_mode") or "").strip().lower() if isinstance(inp, dict) else ""
        if pill in ("review", "explain", "whats_next", "what_next", "backlog") or exp_mode in EPISTEMIC_MODES:
            settled = str(getattr(envelope, "epistemic_mode", "") or "").strip().lower()
            chosen = _routine_for_epistemic_mode(settled, routine_map)
            if chosen:
                return chosen
        open_task = first_open_plan_task(getattr(envelope, "active_plan", None))
        if open_task is not None:
            t_kind = str(open_task.get("kind") or "edit").strip().lower()
            chosen = _routine_for_epistemic_mode(t_kind, routine_map)
            if chosen:
                return chosen
    return (
        routine_map.get(str(resolved_key))
        or node.get("routine")
        or (routine_map.get("EDIT_CODE") if routine_map else None)
    )


def resolve_step_state(
    *,
    mode: str = "auto",
    routine_id: str = "workspace_turn",
    routine: Optional[Dict[str, Any]] = None,
    active_plan: Optional[Dict[str, Any]] = None,
    inputs: Optional[Dict[str, Any]] = None,
    has_raw_patches: bool = False,
    piggybacked_mode: str = "",
    piggybacked_scope: str = "",
) -> Tuple[str, str]:
    """Deterministically settles (epistemic_mode, scope_mode) from pills, explicit modes/commands, active plan (/auto only), piggybacked fast-call guess, and declared routine defaults."""
    def _settle(m_val: str, sc_val: str) -> Tuple[str, str]:
        return clamp_mode_for_routine(m_val, routine), sc_val

    inp = inputs if isinstance(inputs, dict) else {}
    pill = str(inp.get("pill") or "").strip().lower()
    if pill == "review":
        return _settle("audit", "plan")
    if pill == "explain":
        return _settle("explain", "plan")
    if pill in ("whats_next", "what_next", "backlog"):
        return _settle("explain", "backlog")

    exp_mode = str(inp.get("epistemic_mode") or "").strip().lower()
    exp_scope = str(inp.get("scope_mode") or "").strip().lower()
    if exp_mode in EPISTEMIC_MODES:
        default_sc = "step" if first_open_plan_task(active_plan) is not None else "turn"
        return _settle(exp_mode, exp_scope if exp_scope in SCOPE_MODES else default_sc)

    clean_m = str(mode or "auto").strip().lower().lstrip("/")
    clean_r = str(routine_id or "").strip().lower().lstrip("/")
    if clean_m == "ask":
        return _settle("explain", "turn")
    if clean_m == "plan":
        return _settle("plan", "turn")
    if clean_m == "audit":
        return _settle("audit", "turn")
    if clean_m in ("code", "yomama"):
        return _settle("edit", "turn")

    if clean_m == "auto" and isinstance(active_plan, dict) and active_plan.get("tasks"):
        tasks = [t for t in active_plan["tasks"] if isinstance(t, dict)]
        act_task = first_open_plan_task(active_plan)
        if act_task is not None:
            t_kind = str(act_task.get("kind") or "edit").strip().lower()
            return _settle(t_kind if t_kind in EPISTEMIC_MODES else "edit", "step")
        if tasks and all(bool(t.get("completed")) for t in tasks) and clean_r in ("", "workspace_turn"):
            return _settle("explain", "plan")

    pb_mode = str(piggybacked_mode or "").strip().lower()
    pb_scope = str(piggybacked_scope or "").strip().lower()
    if pb_mode in EPISTEMIC_MODES:
        return _settle(pb_mode, pb_scope if pb_scope in SCOPE_MODES else "turn")

    declared = str((routine.get("default_epistemic_mode") if isinstance(routine, dict) else "") or "").strip().lower()
    if declared in EPISTEMIC_MODES:
        return declared, (pb_scope if pb_scope in SCOPE_MODES else "turn")
    if clean_r == "ask":
        return _settle("explain", "turn")
    if clean_r == "plan":
        return _settle("plan", "turn")
    if clean_r == "audit":
        return _settle("audit", "turn")
    if clean_r in ("code", "bugfix", "implement", "refactor", "yomama"):
        return _settle("edit", "turn")
    if has_raw_patches:
        return _settle("edit", "turn")
    if clean_r and clean_r != "workspace_turn":
        return _settle("explain", "turn")
    return _settle("edit", "turn")


def apply_piggybacked_step_state(
    envelope: Any,
    parsed_payload: Any,
    routine: Optional[Dict[str, Any]] = None,
) -> None:
    """Stores valid epistemic_mode and scope_mode piggybacked on a fast LLM node's JSON output in dedicated envelope fields (ranked below pills, commands, and active step kind)."""
    if not isinstance(parsed_payload, dict) or envelope is None:
        return
    p_mode = str(parsed_payload.get("epistemic_mode") or "").strip().lower()
    p_scope = str(parsed_payload.get("scope_mode") or "").strip().lower()
    if p_mode in EPISTEMIC_MODES:
        envelope.piggybacked_epistemic_mode = p_mode
    if p_scope in SCOPE_MODES:
        envelope.piggybacked_scope_mode = p_scope
    if p_mode in EPISTEMIC_MODES or p_scope in SCOPE_MODES:
        new_mode, new_scope = resolve_step_state(
            mode=str(getattr(envelope, "mode", "auto") or "auto"),
            routine_id=str(getattr(envelope, "routine_id", "workspace_turn") or "workspace_turn"),
            routine=routine,
            active_plan=getattr(envelope, "active_plan", None),
            inputs=getattr(envelope, "inputs", None),
            has_raw_patches=bool(getattr(envelope, "has_raw_patches", False)),
            piggybacked_mode=getattr(envelope, "piggybacked_epistemic_mode", ""),
            piggybacked_scope=getattr(envelope, "piggybacked_scope_mode", ""),
        )
        envelope.epistemic_mode = new_mode
        envelope.scope_mode = new_scope


def required_modes_for_routine(routine: Optional[Dict[str, Any]]) -> Tuple[str, ...]:
    """Returns the modes declared in frontmatter `mode_sections: [...]` (or `default_epistemic_mode`) that a mode-sectioned routine must cover."""
    if not isinstance(routine, dict):
        return ()
    raw_sections = routine.get("mode_sections")
    if isinstance(raw_sections, list):
        declared_list = tuple(
            str(m).strip().lower() for m in raw_sections if str(m).strip().lower() in EPISTEMIC_MODES
        )
        if declared_list:
            return declared_list
    declared = str(routine.get("default_epistemic_mode") or "").strip().lower()
    if declared in EPISTEMIC_MODES:
        return (declared,)
    return ()


def format_invalid_kind_feedback(invalid_items: List[Dict[str, Any]]) -> str:
    """Formats a same-hop refusal note listing invalid TASK_MANAGE kinds and the six valid kinds."""
    lines = ["=== INVALID TASK KIND FEEDBACK ==="]
    for item in invalid_items:
        tid = item.get("task_id") or "?"
        bad = item.get("invalid_kind", "")
        lines.append(f"- Task [{tid}] declared invalid kind {bad!r}; nothing from that reply was staged or applied.")
    lines.append(f"Valid kinds are strictly: {', '.join(EPISTEMIC_MODES)}.")
    lines.append("Please re-emit your corrected reply using one of the six valid kinds.")
    return "\n".join(lines)


def format_invalid_uri_feedback(invalid_items: List[Dict[str, Any]]) -> str:
    """Formats a same-hop refusal note listing invalid TASK_MANAGE URIs."""
    lines = ["=== INVALID TASK URI FEEDBACK ==="]
    for item in invalid_items:
        tid = item.get("task_id") or "?"
        bad = item.get("invalid_uri", "")
        lines.append(f"- Task [{tid}] declared invalid URI ({bad}); nothing from that reply was staged or applied.")
    lines.append("Use canonical vfs://, ctx://, or ws:// URIs with no '..' traversal segments.")
    lines.append("Please re-emit your corrected reply with valid URIs.")
    return "\n".join(lines)
