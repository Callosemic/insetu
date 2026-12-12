"""
insetu.core.llm.llm_pool
~~~~~~~~~~~~~~~~~~~~~~~~
Reads and normalizes the compute endpoint pool and cognitive profiles from settings,
and resolves a `(tier, profile_id)` pair into a concrete execution target.
"""

from typing import Any, Dict, Optional

from insetu.core.utils_core import get_repeater_secret
from .llm_catalog import (
    BUILTIN_WEB_CHAT_ENDPOINT,
    DEFAULT_COMPUTE_ENDPOINTS,
    DEFAULT_LLM_PROFILES,
    DRIVER_TIER_DEFAULTS,
    validate_tier_name,
)


def get_compute_pool_and_profiles(ctx) -> Dict[str, Any]:
    """Returns the normalized compute endpoint pool, configuration profiles, and active_profile_id."""
    raw_endpoints = ctx.settings.get("compute_endpoints", [])
    raw_profiles = ctx.settings.get("llm_profiles", [])

    endpoints = (
        [dict(ep) for ep in raw_endpoints if isinstance(ep, dict)]
        if isinstance(raw_endpoints, list) and len(raw_endpoints) > 0
        else [dict(ep) for ep in DEFAULT_COMPUTE_ENDPOINTS]
    )
    if not any(ep.get("driver") == "web_chat" or ep.get("id") in ("web_chat", "chatbot") for ep in endpoints):
        endpoints.append(dict(BUILTIN_WEB_CHAT_ENDPOINT))
    for ep in endpoints:
        if ep.get("id"):
            ep["has_api_key"] = bool(
                get_repeater_secret("llm", ctx.workspace_id, "compute_endpoints", ep["id"], "api_key", scope="daemon")
                or (isinstance(ep.get("api_key"), str) and ep["api_key"].strip() and not ep["api_key"].startswith("****"))
            )

    profiles = (
        [dict(p) for p in raw_profiles if isinstance(p, dict)]
        if isinstance(raw_profiles, list) and len(raw_profiles) > 0
        else [dict(p) for p in DEFAULT_LLM_PROFILES]
    )
    active_id = str(ctx.settings.get("active_profile_id") or "default").strip()
    if not any(isinstance(p, dict) and p.get("id") == active_id for p in profiles):
        active_id = profiles[0]["id"] if profiles else "default"

    return {
        "endpoints": endpoints,
        "profiles": profiles,
        "active_profile_id": active_id,
        "driver_tier_defaults": DRIVER_TIER_DEFAULTS,
    }


def resolve_tier_execution_target(ctx, tier: Optional[str] = None, profile_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Resolves a semantic cognitive tier + optional profile_id into a concrete execution target dict:
    {
        "endpoint_id": str,
        "provider": str,
        "model": str,
        "api_key": str,
        "base_url": str,
        "max_parallel": int,
        "tier": str,
        "profile_id": str,
        "is_decision_model": bool
    }
    """
    pool_state = get_compute_pool_and_profiles(ctx)
    endpoints_by_id = {ep["id"]: ep for ep in pool_state["endpoints"] if isinstance(ep, dict) and ep.get("id")}
    profiles_by_id = {p["id"]: p for p in pool_state["profiles"] if isinstance(p, dict) and p.get("id")}

    req_profile_id = str(profile_id or pool_state["active_profile_id"] or "default").strip()
    profile = profiles_by_id.get(req_profile_id) or next(iter(profiles_by_id.values()), None) or {}
    tiers_map = profile.get("tiers") if isinstance(profile.get("tiers"), dict) else {}

    norm_tier = validate_tier_name(tier)
    fallback_order = {
        "decision": ("decision", "fast", "standard"),
        "fast": ("fast", "standard"),
        "standard": ("standard", "fast", "thinking"),
        "thinking": ("thinking", "standard", "frontier"),
        "frontier": ("frontier", "thinking", "standard"),
    }.get(norm_tier, ("standard",))

    ep_id = ""
    model_name = ""
    for cand_t in fallback_order:
        raw_val = tiers_map.get(cand_t)
        if isinstance(raw_val, dict):
            cand_ep = str(raw_val.get("endpoint") or raw_val.get("endpoint_id") or "").strip()
            cand_mod = str(raw_val.get("model") or "").strip()
            if cand_ep or cand_mod:
                ep_id = cand_ep or next(iter(endpoints_by_id.keys()), "")
                model_name = cand_mod
                break
        elif isinstance(raw_val, str) and raw_val.strip():
            target_spec = raw_val.strip()
            if "::" in target_spec:
                ep_id, model_name = target_spec.split("::", 1)
                ep_id = ep_id.strip()
                model_name = model_name.strip()
            else:
                ep_id = next(iter(endpoints_by_id.keys()), "")
                model_name = target_spec
            break

    ep = endpoints_by_id.get(ep_id) or next(iter(endpoints_by_id.values()), None) or DEFAULT_COMPUTE_ENDPOINTS[0]
    ep_id = str(ep.get("id") or "anthropic_main")
    prov = str(ep.get("driver") or "anthropic").strip().lower()
    ep_models = ep.get("custom_models") or ep.get("models") or []
    default_tier_model = DRIVER_TIER_DEFAULTS.get(prov, {}).get(norm_tier) or "claude-3-5-sonnet-latest"
    model_resolved = model_name or (ep_models[0] if ep_models else default_tier_model)
    raw_ep_key = ep.get("api_key") if isinstance(ep.get("api_key"), str) and not ep.get("api_key", "").startswith("****") else ""
    api_key = get_repeater_secret("llm", ctx.workspace_id, "compute_endpoints", ep_id, "api_key", scope="daemon") or raw_ep_key
    base_url = str(ep.get("base_url") or ("https://openrouter.ai/api/v1" if prov == "openrouter" else "http://127.0.0.1:11434/v1"))
    max_p = int(ep.get("max_parallel", 4) or 4)

    lower_m = (model_resolved or "").strip().lower()
    is_web_chat_model = lower_m in ("chatbot", "web_chat", "web-chat", "manual") or lower_m.startswith("web-chat-")
    effective_prov = "web_chat" if (prov == "web_chat" or is_web_chat_model) else prov
    is_decision_model = (
        effective_prov == "decisions"
        or lower_m.startswith(("typesafe/jev", "jev-", "nace-ai/drex", "liquid/d1"))
    )

    return {
        "endpoint_id": ep_id,
        "provider": "openai_compatible" if effective_prov == "openrouter" and not is_decision_model else effective_prov,
        "raw_driver": effective_prov,
        "model": model_resolved,
        "api_key": api_key,
        "base_url": base_url,
        "max_parallel": max_p,
        "tier": norm_tier,
        "profile_id": profile.get("id") or req_profile_id,
        "is_decision_model": is_decision_model,
        "is_web_chat": (effective_prov == "web_chat"),
    }
