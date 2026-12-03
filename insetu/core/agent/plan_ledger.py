"""
insetu.core.agent.plan_ledger
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Pure plan state reductions and VFS plan-file (`docs/plans/*.md`) projection helpers.
Contains zero SQL writes and zero database commits; session persistence is owned by
`session_ledger.py` and coordinated atomically by `turn_settlement.py`.
"""

from datetime import datetime
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.schemas.plan import (
    build_promoted_plan_markdown,
    extract_task_manage_directives,
    reduce_plan_actions,
    tick_task_in_plan_markdown,
)
from insetu.core.bridge.parser import (
    collect_live_files_for_patch_healing as _collect_live_files_for_patch_healing,
    parse_blocks,
    serialize_block_chunk,
)
from insetu.core.sdk import slugify
from insetu.core.utils_core import (
    InSetuURI,
    get_sister_repos,
    interpolate_mustache_chain as _interpolate_all_syntax,
)


AGENT_TEST_HEAL_ORIGIN_PREFIX = "agent.test_heal"


def _canon_plan_uri(raw_uri: Any) -> str:
    try:
        return InSetuURI.canonicalize(str(raw_uri)) if raw_uri else ""
    except Exception:
        return str(raw_uri or "")


def apply_task_manage_to_plan(
    plan_obj: Optional[Dict[str, Any]],
    actions: List[Dict[str, Any]],
    *,
    default_tx_id: Optional[str] = None,
    fallback_filepath: str = "",
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], Optional[Dict[str, Any]], List[Tuple[str, str, Optional[str]]]]:
    """Pure plan-state reducer wrapper over `reduce_plan_actions` with zero SQL or VFS I/O."""
    if not isinstance(plan_obj, dict):
        plan_obj = {}
    if not (plan_obj.get("tasks") or any(isinstance(a, dict) and a.get("op") == "add" for a in (actions or []))):
        return None, None, None, []
    return reduce_plan_actions(
        plan_obj,
        actions,
        default_tx_id=default_tx_id,
        fallback_filepath=fallback_filepath,
    )


def partition_turn_task_directives(
    raw_text: str,
    *,
    preset_actions: Optional[List[Dict[str, Any]]] = None,
    auto_complete: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Extracts `TASK_MANAGE` directives and partitions them into `(immediate_ops, staged_for_ui, cleaned_patch_text)`."""
    extracted_actions, cleaned_patch_text = extract_task_manage_directives(raw_text or "")
    task_actions = list(extracted_actions or preset_actions or [])
    if not task_actions:
        return [], [], cleaned_patch_text
    has_uncommitted_patches = bool(parse_blocks(cleaned_patch_text or ""))
    has_complete_op = any(a.get("op") == "complete" for a in task_actions)
    if has_uncommitted_patches and has_complete_op:
        immediate_ops = ("add", "update")
    elif auto_complete:
        immediate_ops = ("add", "update", "set_active", "complete", "reopen", "drop")
    else:
        immediate_ops = ("add", "update") if has_complete_op else ("add", "update", "set_active")
    ops_to_apply = [a for a in task_actions if a.get("op") in immediate_ops]
    staged_for_ui = [a for a in task_actions if a.get("op") not in immediate_ops]
    return ops_to_apply, staged_for_ui, cleaned_patch_text


def reconcile_plan_file_ticks_on_disk(
    ctx,
    plan_obj: Optional[Dict[str, Any]],
    *,
    fallback_filepath: str = "",
    files_to_tick: Optional[List[Tuple[str, str, Optional[str]]]] = None,
) -> None:
    """Projects completed tasks from authoritative `plan_obj` onto the session's backing Markdown plan file via VFS."""
    allowed_plan_files = {
        _canon_plan_uri(p)
        for p in (fallback_filepath, plan_obj.get("plan_filepath") if isinstance(plan_obj, dict) else None)
        if p
    }
    allowed_plan_files.discard("")
    if not allowed_plan_files:
        return

    ticks_by_file: Dict[str, Dict[str, Optional[str]]] = {}
    for target_f, tid, tx_val in (files_to_tick or []):
        canon = _canon_plan_uri(target_f)
        if canon in allowed_plan_files and tid:
            file_ticks = ticks_by_file.setdefault(canon, {})
            if tid not in file_ticks or (tx_val and not file_ticks[tid]):
                file_ticks[tid] = tx_val

    if isinstance(plan_obj, dict):
        primary_uri = _canon_plan_uri(plan_obj.get("plan_filepath") or fallback_filepath)
        if primary_uri in allowed_plan_files:
            file_ticks = ticks_by_file.setdefault(primary_uri, {})
            for t in (plan_obj.get("tasks") or []):
                if isinstance(t, dict) and t.get("completed") and t.get("id"):
                    tid = str(t["id"])
                    tx_val = t.get("transaction_id")
                    if tid not in file_ticks or (tx_val and not file_ticks[tid]):
                        file_ticks[tid] = tx_val

    for target_uri, tick_map in ticks_by_file.items():
        if not target_uri.startswith("vfs://"):
            continue
        raw_md = ctx.vfs.read(target_uri)
        if not isinstance(raw_md, str) or not raw_md:
            continue
        updated_md = raw_md
        for tid, tx_val in tick_map.items():
            updated_md = tick_task_in_plan_markdown(updated_md, tid, tx_val)
        if updated_md != raw_md:
            ctx.vfs.save(target_uri, updated_md)


def resolve_canonical_plan_uri(
    ctx,
    title: str,
    repo: Optional[str] = None,
    tasks: Optional[List[Dict[str, Any]]] = None,
    default_slug: str = "plan",
) -> Tuple[str, str]:
    """Single Source of Truth resolver for canonical `vfs://<repo>/docs/plans/<date>-<slug>.md` URIs."""
    repos = list(get_sister_repos(ctx.workspace_id) or [])
    inferred_repo = repo or next(
        (
            InSetuURI(u).repo
            for t in (tasks or [])
            if isinstance(t, dict)
            for u in (t.get("targets") or [])
            if str(u).startswith("vfs://") and InSetuURI(u).repo in repos
        ),
        None,
    )
    target_repo = str(inferred_repo or (repos[0] if repos else "global")).strip()
    folder = f"vfs://{target_repo}/docs/plans" if (target_repo != "global" and target_repo in repos) else "ctx://contexts"
    slug = slugify(title)[:40] or default_slug
    plan_uri = f"{folder.rstrip('/')}/{datetime.now().strftime('%Y-%m-%d')}-{slug}.md"
    return plan_uri, target_repo


def ensure_plan_file_payload(ctx, data: Dict[str, Any]) -> Dict[str, Any]:
    """Resolves or creates a canonical Markdown plan file URI for the `/plan` routine."""
    explicit_uri = str(data.get("plan_uri") or "").strip()
    if explicit_uri and explicit_uri not in ("None", "null"):
        canon = InSetuURI.canonicalize(explicit_uri)
        existing = ctx.vfs.read(canon) or ""
        return {"plan_uri": canon, "existing_content": existing}

    title = str(data.get("title") or "Architecture Plan").strip()
    plan_uri, repo = resolve_canonical_plan_uri(ctx, title, repo=data.get("repo"), default_slug="plan")
    existing = ctx.vfs.read(plan_uri)
    if existing is None:
        safe_title = title.replace('"', "'")
        now_iso = datetime.now().isoformat(timespec="seconds")
        init_content = (
            f"---\n"
            f'title: "{safe_title}"\n'
            f"repo: {repo}\n"
            f"created_at: {now_iso}\n"
            f"tags: [plan, rfc]\n"
            f"---\n\n"
            f"# {title}\n\n"
            f"## 1. Architectural Context & Objective\n\n"
            f"## 2. File-Level Execution Plan\n"
        )
        ctx.vfs.save(plan_uri, init_content)
        existing = init_content
    return {"plan_uri": plan_uri, "existing_content": existing}


def build_promoted_plan_state(
    ctx,
    session_id: str,
    plan_obj: Dict[str, Any],
    repo: Optional[str] = None,
) -> Tuple[str, Dict[str, Any], str]:
    """Computes the promoted plan URI, updated plan dictionary, and canonical Markdown body without writing SQL or VFS."""
    title = str(plan_obj.get("title") or "Execution Plan").strip()
    plan_uri, _ = resolve_canonical_plan_uri(
        ctx, title, repo=repo, tasks=plan_obj.get("tasks"), default_slug="execution-plan"
    )
    updated_plan = {
        **plan_obj,
        "plan_filepath": plan_uri,
        "is_ephemeral": False,
        "recommend_file_upgrade": False,
    }
    markdown_body = build_promoted_plan_markdown(updated_plan, session_id)
    return plan_uri, updated_plan, markdown_body


def execute_bridge_sync_and_test_gate(
    ctx,
    node: Dict[str, Any],
    routine: Dict[str, Any],
    routine_id: str,
    envelope: RoutineEnvelope,
    context_lock,
    *,
    cur_step: int,
    total_nodes: int,
    user_prompt: str,
    has_raw_patches: bool,
    is_ai_assisted: bool,
    active_profile_id: Optional[str],
    primary_repo_name: str,
    run_tests_val: bool,
    strict_test_val: bool,
    history_messages: Optional[List[Dict[str, str]]],
    final_response_text: str,
    last_transaction_id: Optional[str],
    turn_transaction_ids: List[str],
    committed_files: List[str],
    is_cancelled_fn: Optional[Callable[[], bool]],
    set_node_state_fn: Callable[[str, Dict[str, Any]], Dict[str, Any]],
) -> Tuple[str, Optional[str]]:
    """
    Executes the `bridge.sync` verification/commit step with bounded `n-1` test-failure self-healing
    and transactional rollback under `strict_test_enforcement`.
    Returns `(updated_final_response_text, updated_last_transaction_id)`.
    """
    nid = node["id"]
    node_payload = node.get("args") or node.get("payload") or {}
    raw_payload_arg = node_payload.get("text")
    arg_patch_text = _interpolate_all_syntax(raw_payload_arg, envelope.to_scope_dict(ctx)) if raw_payload_arg else ""
    gen_out = envelope.get_node("generate_patch") or {}
    raw_sync_text = arg_patch_text or gen_out.get("text") or final_response_text or (user_prompt if has_raw_patches else "")
    tm_acts, patch_text = extract_task_manage_directives(raw_sync_text)
    if tm_acts:
        with context_lock:
            envelope.staged_task_actions = list(tm_acts)
    if "<<<<<<< " not in patch_text:
        with context_lock:
            set_node_state_fn(nid, {"status": "skipped", "can_commit": True, "failed_cells": [], "reason": "No patch blocks in payload"})
        return final_response_text, last_transaction_id

    raw_dry_flag = node_payload.get("validate_only") if "validate_only" in node_payload else node_payload.get("dry_run")
    is_validate_only = (raw_dry_flag.strip().lower() in ("true", "1", "yes")) if isinstance(raw_dry_flag, str) else bool(raw_dry_flag)
    max_self_heal = 1 if not is_ai_assisted else int(node.get("max_retries", 3) or 3)

    for heal_attempt in range(max_self_heal):
        if callable(is_cancelled_fn) and is_cancelled_fn():
            raise RuntimeError("Agent turn cancelled by user.")
        parsed_blocks = parse_blocks(patch_text)
        readonly_set = set(envelope.readonly_files)

        def _is_readonly(raw_uri: Any) -> bool:
            if not raw_uri:
                return False
            try:
                return raw_uri in readonly_set or InSetuURI.canonicalize(str(raw_uri)) in readonly_set
            except Exception:
                return raw_uri in readonly_set

        # A cross-file op makes the bridge accept both of its ends, so neither end may be a read-only file.
        ro_cross_files = sorted({
            str(blk.get(end_key))
            for blks in parsed_blocks.values() for blk in (blks or [])
            if isinstance(blk, dict) and blk.get("type") in ("relocate", "rename", "move_file", "archive_file", "delete_file")
            for end_key in ("source_uri", "target_uri")
            if _is_readonly(blk.get(end_key))
        })
        if ro_cross_files:
            with context_lock:
                set_node_state_fn(nid, {
                    "status": "failed", "can_commit": False, "failed_cells": [],
                    "error": f"The patch moves content into or out of read-only file(s) {', '.join(ro_cross_files)}; nothing was applied.",
                })
            return final_response_text, last_transaction_id
        target_files = [f for f in parsed_blocks.keys() if not _is_readonly(f)]
        if parsed_blocks and not target_files:
            with context_lock:
                set_node_state_fn(nid, {
                    "status": "failed", "can_commit": False, "failed_cells": [],
                    "error": "The patch targets only read-only files; nothing was applied.",
                })
            return final_response_text, last_transaction_id

        bridge_res = ctx.call(
            "bridge.sync", text=patch_text, active_files=target_files, dry_run=is_validate_only,
            repair_mode="ai_assisted" if (is_ai_assisted and max_self_heal > 1) else "algorithmic",
            auto_heal=(is_ai_assisted and max_self_heal > 1), max_heal_passes=max(1, max_self_heal - 1),
            profile_id=active_profile_id, wait=True,
        )
        if isinstance(bridge_res, dict) and bridge_res.get("healed_payload"):
            patch_text = bridge_res["healed_payload"]
            final_response_text = patch_text
            set_node_state_fn("generate_patch", {"status": "completed", "text": patch_text})

        if isinstance(bridge_res, dict) and bridge_res.get("can_commit"):
            committed_tx_id = bridge_res.get("transaction_id") if not is_validate_only else None
            test_diag_res = None
            if not is_validate_only and (run_tests_val or strict_test_val):
                ctx.jobs.update_progress(f"Step {cur_step}/{total_nodes} [{nid}]: Running post-commit test gate...")
                try:
                    test_diag_res = ctx.call("bridge.test", repo=primary_repo_name, target_files=target_files, wait=True)
                except Exception as test_err:
                    test_diag_res = {"status": "ERROR", "exit_code": -1, "raw_tail": str(test_err), "failures": []}
                if isinstance(test_diag_res, dict):
                    with context_lock:
                        envelope.sys["last_exit_code"] = int(test_diag_res.get("exit_code", 0) or 0)
                        envelope.sys["test_failure_count"] = int(test_diag_res.get("failed_count", 0) or 0)
                if isinstance(test_diag_res, dict) and test_diag_res.get("status") not in ("PASSED", "passed"):
                    fail_tail = test_diag_res.get("raw_tail") or json.dumps(test_diag_res.get("failures") or [])
                    if strict_test_val and heal_attempt + 1 < max_self_heal:
                        ctx.jobs.update_progress(f"Step {cur_step}/{total_nodes} [{nid}]: Test gate failed; self-healing ({heal_attempt + 1}/{max_self_heal})...")
                        if committed_tx_id and committed_tx_id not in turn_transaction_ids:
                            turn_transaction_ids.append(committed_tx_id)
                        live_disk_context = _collect_live_files_for_patch_healing(ctx, parsed_blocks, envelope.readonly_files)
                        feedback_body = (
                            f"[TEST GATE FAILURE FEEDBACK]: Your patch applied cleanly, but the test suite failed:\n{fail_tail}\n\n"
                            f"{live_disk_context}\n\nPlease fix the regression and output a Yomama patch block against the current file on disk."
                        )
                        heal_messages = list(history_messages or []) + [
                            {"role": "assistant", "content": patch_text},
                            {"role": "user", "content": feedback_body},
                        ]
                        heal_llm = ctx.call(
                            "llm.complete", messages=heal_messages,
                            system="You are the inSetu Yomama Patch Healer. Repair the test regression against the exact disk content provided.",
                            tier="fast", profile_id=active_profile_id, output_schema="yomama_patch",
                            caller_tag=f"{AGENT_TEST_HEAL_ORIGIN_PREFIX}.{routine.get('id', routine_id)}", wait=True,
                        )
                        patch_text = heal_llm.get("text", "") if isinstance(heal_llm, dict) else str(heal_llm)
                        final_response_text = patch_text
                        set_node_state_fn("generate_patch", {"status": "completed", "text": patch_text})
                        continue
                    elif strict_test_val:
                        txs_to_revert = list(turn_transaction_ids) + ([committed_tx_id] if committed_tx_id and committed_tx_id not in turn_transaction_ids else [])
                        for rev_tx in reversed(txs_to_revert):
                            try:
                                ctx.call("bridge.revert", transaction_id=rev_tx, target_state="initial", wait=True)
                            except Exception:
                                pass
                        turn_transaction_ids.clear()
                        committed_files.clear()
                        last_transaction_id = None
                        final_response_text = (
                            (final_response_text or patch_text)
                            + f"\n\n⏪ **Strict Test Gate Failed — Rolled Back Transaction (`{committed_tx_id}`):**\n```\n{fail_tail[:1500]}\n```"
                        )
                        with context_lock:
                            set_node_state_fn(nid, {
                                "status": "failed", "can_commit": False, "rolled_back": True,
                                "test_diagnostics": test_diag_res, "error": f"Strict test gate failed: {fail_tail[:500]}",
                            })
                        return final_response_text, last_transaction_id

            with context_lock:
                if not is_validate_only:
                    last_transaction_id = committed_tx_id
                    if last_transaction_id and last_transaction_id not in turn_transaction_ids:
                        turn_transaction_ids.append(last_transaction_id)
                    for tf in target_files:
                        if tf not in committed_files:
                            committed_files.append(tf)
                    resolved_count = bridge_res.get("summary", {}).get("resolved", 0)
                    total_heals = heal_attempt + int(bridge_res.get("healed_attempts") or 0)
                    healed_note = f" (after {total_heals} self-heal pass(es))" if total_heals > 0 else ""
                    if not final_response_text:
                        final_response_text = f"✅ Applied {resolved_count} patch(es) cleanly{healed_note} (`{last_transaction_id}`)."
                set_node_state_fn(nid, {
                    "status": "completed", "can_commit": True, "failed_cells": [],
                    "transaction_id": last_transaction_id, "committed_files": list(target_files),
                    "bridge_telemetry": bridge_res, "test_diagnostics": test_diag_res,
                })
            return final_response_text, last_transaction_id

        failed_cells_list = []
        for p in (bridge_res.get("patches", []) if isinstance(bridge_res, dict) else []):
            if p.get("status") not in ("resolved", "auto_skipped"):
                orig_fp = p.get("original_file") or p.get("resolved_file") or ""
                file_blks = parsed_blocks.get(orig_fp) or []
                matched_blk = next((fb for fb in file_blks if p.get("cell_id") and fb.get("id") == p.get("cell_id")), file_blks[0] if file_blks else None)
                raw_blk_str = serialize_block_chunk(matched_blk, filepath=orig_fp, include_file_header=True) if matched_blk else ""
                failed_cells_list.append({
                    "cell_id": p.get("cell_id"), "resolved_file": p.get("resolved_file") or orig_fp,
                    "error_message": p.get("error_message") or p.get("status"), "raw_block": raw_blk_str,
                })
        err_details = "\n".join(
            f"- {p.get('resolved_file') or p.get('original_file')}: {p.get('error_message', '')}"
            for p in (bridge_res.get("patches", []) if isinstance(bridge_res, dict) else [])
            if p.get("error_message")
        ) or (bridge_res.get("message", "Patch failed verification.") if isinstance(bridge_res, dict) else "Patch failed.")
        if not is_validate_only:
            final_response_text = (final_response_text or patch_text) + f"\n\n⚠️ **Patch Verification Failed After {max_self_heal} Attempts:**\n```\n{err_details}\n```"
        with context_lock:
            set_node_state_fn(nid, {
                "status": "completed" if is_validate_only else "failed", "can_commit": False,
                "failed_cells": failed_cells_list, "error": err_details, "bridge_telemetry": bridge_res,
            })
        break
    return final_response_text, last_transaction_id
