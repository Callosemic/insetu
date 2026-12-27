"""Pure working-set TTL lifecycle, message micro-receipt synthesis, and point-in-time context hash capture."""

from typing import Any, Callable, Dict, List, Optional

from insetu.core.agent.schemas.plan import normalize_plan_uris
from insetu.core.agent.step_state import first_open_plan_task
from insetu.core.utils_core import InSetuURI, compute_vfs_sha256


def mount_run_pins_on_envelope(envelope: Any, run_pins: List[str], active_plan: Optional[Dict[str, Any]] = None) -> List[str]:
    """Shared working-set helper mounting ctx:// and vfs:// run pins read-only at full lens (unless active step target) across both assembly paths."""
    pins = normalize_plan_uris(run_pins, strict=False)
    if not pins or envelope is None:
        return []
    envelope.run_pinned_files = list(dict.fromkeys(list(envelope.run_pinned_files or []) + pins))
    act_t = first_open_plan_task(active_plan if active_plan is not None else getattr(envelope, "active_plan", None))
    act_target_set = set(normalize_plan_uris((act_t or {}).get("targets"), strict=False))
    for rp_uri in pins:
        if rp_uri in act_target_set:
            envelope.reference_targets = [r for r in envelope.reference_targets if r.filepath != rp_uri]
            envelope.apply_working_set_delta(add=[rp_uri], source="run_pin")
        else:
            envelope.add_reference_target(rp_uri, reason="run_pin", lens="full", source="run_pin")
    return pins


def plan_has_open_tasks(plan_obj: Optional[Dict[str, Any]]) -> bool:
    """True when `plan_obj` has at least one incomplete task."""
    return bool(
        isinstance(plan_obj, dict)
        and any(isinstance(t, dict) and not t.get("completed") for t in (plan_obj.get("tasks") or []))
    )


def _is_plan_replaced(prev_plan: Optional[Dict[str, Any]], final_plan: Optional[Dict[str, Any]]) -> bool:
    if not (isinstance(prev_plan, dict) and prev_plan.get("tasks")):
        return False
    if not (isinstance(final_plan, dict) and final_plan.get("tasks")):
        return True
    old_src = str(prev_plan.get("source_uri") or "").strip()
    new_src = str(final_plan.get("source_uri") or "").strip()
    if old_src != new_src:
        return True
    old_fp = str(prev_plan.get("plan_filepath") or "").strip()
    new_fp = str(final_plan.get("plan_filepath") or "").strip()
    if old_fp and new_fp and old_fp != new_fp:
        return True
    old_ids = {str(t.get("id")) for t in (prev_plan.get("tasks") or []) if isinstance(t, dict) and t.get("id")}
    new_ids = {str(t.get("id")) for t in (final_plan.get("tasks") or []) if isinstance(t, dict) and t.get("id")}
    return bool(old_ids and new_ids and not (old_ids & new_ids))


def resolve_active_run_pins(
    base_ws: List[Dict[str, Any]],
    final_plan: Optional[Dict[str, Any]],
    *,
    prev_plan: Optional[Dict[str, Any]] = None,
    env_run_pins: Optional[List[str]] = None,
) -> List[str]:
    """Returns run pins active for `final_plan`; releases all old run pins when the run ends or the plan is replaced."""
    if not plan_has_open_tasks(final_plan):
        return []
    old_src = str((prev_plan or {}).get("source_uri") or "").strip() if isinstance(prev_plan, dict) else ""
    new_src = str((final_plan or {}).get("source_uri") or "").strip() if isinstance(final_plan, dict) else ""
    old_ws_pins = [str(w["filepath"]) for w in (base_ws or []) if isinstance(w, dict) and w.get("run_pin") and w.get("filepath")]
    if _is_plan_replaced(prev_plan, final_plan):
        old_run_set = set(old_ws_pins) | ({old_src} if old_src else set())
        return list(dict.fromkeys(([new_src] if new_src else []) + [u for u in (env_run_pins or []) if u and u not in old_run_set]))
    return list(dict.fromkeys(old_ws_pins + list(env_run_pins or []) + ([new_src] if new_src else [])))


def reconcile_working_set_ttl(
    existing_ws: List[Dict[str, Any]],
    *,
    pinned_this_turn: Optional[List[str]] = None,
    user_pinned_uris: Optional[List[str]] = None,
    referenced_this_turn: Optional[List[str]] = None,
    committed_this_turn: Optional[List[str]] = None,
    active_plan_targets: Optional[List[str]] = None,
    active_plan_reads: Optional[List[str]] = None,
    run_pins: Optional[List[str]] = None,
    sync_run_pins: bool = False,
    advance_turn_age: bool = True,
) -> List[Dict[str, Any]]:
    """
    Single Source of Truth for Session Working-Set Lifecycle (5-Turn TTL Decay & Eviction):
    - When `advance_turn_age=False` (e.g., mid-turn `paused_for_user`), records active pinned/reference files without aging.
    - When `advance_turn_age=True` (end of turn), increments `idle_turns` on non-user-pinned items,
      demotes `pinned` -> `reference` (`full` -> `slice`) at `idle_turns >= 6`, and evicts at `idle_turns >= 9`.
    """
    ws_map: Dict[str, Dict[str, Any]] = {}
    for ws_entry in (existing_ws or []):
        if not isinstance(ws_entry, dict):
            continue
        raw_fp = ws_entry.get("filepath") or ws_entry.get("uri") or ""
        if not raw_fp:
            continue
        try:
            norm_fp = str(InSetuURI(raw_fp))
        except Exception:
            continue
        ws_map[norm_fp] = {
            "filepath": norm_fp, "tier": ws_entry.get("tier") or "pinned",
            "idle_turns": int(ws_entry.get("idle_turns") or 0),
            "user_pinned": bool(ws_entry.get("user_pinned", False)),
            "run_pin": bool(ws_entry.get("run_pin", False)),
        }

    is_rotating = (active_plan_targets is not None) or (active_plan_reads is not None)
    target_set = {InSetuURI.canonicalize(str(u).strip()) for u in (active_plan_targets or []) if str(u or "").strip()}
    read_list = [InSetuURI.canonicalize(str(u).strip()) for u in (active_plan_reads or []) if str(u or "").strip()]
    run_pin_set = {InSetuURI.canonicalize(str(u).strip()) for u in (run_pins or []) if str(u or "").strip()}

    if sync_run_pins:
        for fp_k, ws_entry in ws_map.items():
            if fp_k not in run_pin_set:
                ws_entry["run_pin"] = False

    for rp in run_pin_set:
        if rp in ws_map:
            ws_map[rp]["tier"] = "pinned"
            ws_map[rp]["run_pin"] = True
            ws_map[rp]["idle_turns"] = 0
        else:
            ws_map[rp] = {"filepath": rp, "tier": "pinned", "idle_turns": 0, "user_pinned": False, "run_pin": True}

    if is_rotating:
        for fp_k, ws_entry in ws_map.items():
            if ws_entry.get("run_pin") or fp_k in run_pin_set:
                ws_entry["tier"] = "pinned"
                ws_entry["run_pin"] = True
                ws_entry["idle_turns"] = 0
            elif ws_entry.get("user_pinned"):
                ws_entry["tier"] = "pinned"
                ws_entry["idle_turns"] = 0
            elif fp_k not in target_set:
                ws_entry["tier"] = "reference"
                ws_entry["user_pinned"] = False
                ws_entry["run_pin"] = False
        if target_set:
            pinned_this_turn = list(dict.fromkeys(list(pinned_this_turn or []) + list(target_set)))
        for norm_rd in read_list:
            if norm_rd in ws_map:
                ws_map[norm_rd]["idle_turns"] = 0
            else:
                ws_map[norm_rd] = {"filepath": norm_rd, "tier": "reference", "idle_turns": 0, "user_pinned": False, "run_pin": False}

    if advance_turn_age:
        for ws_entry in ws_map.values():
            if not ws_entry.get("user_pinned") and not ws_entry.get("run_pin"):
                ws_entry["idle_turns"] = ws_entry.get("idle_turns", 0) + 1
                if ws_entry["idle_turns"] >= 6 and ws_entry.get("tier") == "pinned":
                    ws_entry["tier"] = "reference"

    for rf in (referenced_this_turn or []):
        if not rf:
            continue
        try:
            norm_rf = str(InSetuURI(rf))
        except Exception:
            continue
        if norm_rf not in ws_map:
            ws_map[norm_rf] = {"filepath": norm_rf, "tier": "reference", "idle_turns": 0, "user_pinned": False, "run_pin": False}

    explicit_user_pins = {str(InSetuURI(u)) for u in (user_pinned_uris or []) if u}
    for af in (pinned_this_turn or []):
        if not af:
            continue
        try:
            norm_af = str(InSetuURI(af))
        except Exception:
            continue
        was_pinned = bool(
            (norm_af in explicit_user_pins)
            or ws_map.get(norm_af, {}).get("user_pinned", False)
        )
        was_run_pin = bool(ws_map.get(norm_af, {}).get("run_pin", False) or (norm_af in run_pin_set))
        ws_map[norm_af] = {"filepath": norm_af, "tier": "pinned", "idle_turns": 0, "user_pinned": was_pinned, "run_pin": was_run_pin}

    for cf in (committed_this_turn or []):
        if not cf:
            continue
        try:
            norm_cf = str(InSetuURI(cf))
        except Exception:
            continue
        was_user_pinned = bool(ws_map.get(norm_cf, {}).get("user_pinned", False))
        was_run_pin = bool(ws_map.get(norm_cf, {}).get("run_pin", False) or (norm_cf in run_pin_set))
        ws_map[norm_cf] = {"filepath": norm_cf, "tier": "pinned", "idle_turns": 0, "user_pinned": was_user_pinned, "run_pin": was_run_pin}

    return [
        ws_entry for ws_entry in ws_map.values()
        if ws_entry.get("user_pinned") or ws_entry.get("run_pin") or ws_entry.get("idle_turns", 0) < 9
    ]


def _receipt_excerpt(content: str) -> str:
    return next((ln.strip() for ln in (content or "").splitlines() if ln.strip()), "")[:180]


def build_message_receipt(
    role: str,
    content: str,
    transaction_id: Optional[str] = None,
    committed_files: Optional[List[str]] = None,
) -> str:
    """Synthesizes a deterministic 1-line micro-receipt for a canonical chat_messages row."""
    first_line = _receipt_excerpt(content)
    tx_part = f" [tx: {transaction_id}]" if transaction_id else ""
    files_part = f" [files: {', '.join(InSetuURI(f).basename for f in committed_files[:4])}]" if committed_files else ""
    return f"{first_line}{tx_part}{files_part}".strip()


def scrubbed_message_receipt(message: Dict[str, Any], scrub: Callable[[str], str]) -> str:
    """
    A chat_messages row's receipt for text that leaves the workspace: its excerpt is taken from the scrubbed message,
    not from the stored receipt, because only a whole secret is recognized.
    """
    content, stored = str(message.get("content") or ""), str(message.get("receipt") or "").strip()
    if not stored:
        return build_message_receipt(str(message.get("role") or ""), scrub(content), message.get("transaction_id"))
    excerpt = _receipt_excerpt(content).rstrip()
    if not stored.startswith(excerpt):
        return scrub(stored)
    return f"{_receipt_excerpt(scrub(content)).rstrip()}{scrub(stored[len(excerpt):])}".strip()


def capture_turn_context_hashes(ctx, uris: List[str], limit: int = 64) -> Dict[str, Optional[str]]:
    """Records the content hash of each file a turn worked with, as it stood when the turn ended."""
    hashes: Dict[str, Optional[str]] = {}
    for raw in uris or []:
        if len(hashes) >= limit:
            break
        if not raw:
            continue
        try:
            uri = str(InSetuURI(raw))
        except Exception:
            continue
        if uri in hashes or not uri.startswith(("vfs://", "ctx://")):
            continue
        try:
            content = ctx.vfs.read(uri)
        except Exception:
            content = None
        hashes[uri] = compute_vfs_sha256(content) if content is not None else None
    return hashes
