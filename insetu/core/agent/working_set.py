"""Pure working-set TTL lifecycle, message micro-receipt synthesis, and point-in-time context hash capture."""

from typing import Any, Dict, List, Optional

from insetu.core.utils_core import InSetuURI, compute_vfs_sha256


def reconcile_working_set_ttl(
    existing_ws: List[Dict[str, Any]],
    *,
    pinned_this_turn: Optional[List[str]] = None,
    user_pinned_uris: Optional[List[str]] = None,
    referenced_this_turn: Optional[List[str]] = None,
    committed_this_turn: Optional[List[str]] = None,
    active_plan_targets: Optional[List[str]] = None,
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
            "idle_turns": int(ws_entry.get("idle_turns") or 0), "user_pinned": bool(ws_entry.get("user_pinned", False)),
        }

    if active_plan_targets:
        target_set = {str(InSetuURI(u)) for u in active_plan_targets if u}
        for fp_k, ws_entry in ws_map.items():
            if fp_k not in target_set:
                ws_entry["tier"] = "reference"
                ws_entry["user_pinned"] = False
        pinned_this_turn = list(dict.fromkeys(list(pinned_this_turn or []) + list(target_set)))

    if advance_turn_age:
        for ws_entry in ws_map.values():
            if not ws_entry.get("user_pinned"):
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
            ws_map[norm_rf] = {"filepath": norm_rf, "tier": "reference", "idle_turns": 0, "user_pinned": False}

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
        ws_map[norm_af] = {"filepath": norm_af, "tier": "pinned", "idle_turns": 0, "user_pinned": was_pinned}

    for cf in (committed_this_turn or []):
        if not cf:
            continue
        try:
            norm_cf = str(InSetuURI(cf))
        except Exception:
            continue
        was_user_pinned = bool(ws_map.get(norm_cf, {}).get("user_pinned", False))
        ws_map[norm_cf] = {"filepath": norm_cf, "tier": "pinned", "idle_turns": 0, "user_pinned": was_user_pinned}

    return [
        ws_entry for ws_entry in ws_map.values()
        if ws_entry.get("user_pinned") or ws_entry.get("idle_turns", 0) < 9
    ]


def build_message_receipt(
    role: str,
    content: str,
    transaction_id: Optional[str] = None,
    committed_files: Optional[List[str]] = None,
) -> str:
    """Synthesizes a deterministic 1-line micro-receipt for a canonical chat_messages row."""
    first_line = next((ln.strip() for ln in (content or "").splitlines() if ln.strip()), "")[:180]
    tx_part = f" [tx: {transaction_id}]" if transaction_id else ""
    files_part = f" [files: {', '.join(InSetuURI(f).basename for f in committed_files[:4])}]" if committed_files else ""
    return f"{first_line}{tx_part}{files_part}".strip()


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
