"""
insetu.core.agent.plan_ledger
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Pure plan state reductions and VFS plan-file (`docs/plans/*.md`) projection helpers.
Contains zero SQL writes and zero database commits; session persistence is owned by
`session_ledger.py` and coordinated atomically by `turn_settlement.py`.
"""

import copy
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.agent.session_errors import SessionActionError
from insetu.core.agent.step_state import first_open_plan_task, format_invalid_kind_summary
from insetu.core.agent.schemas.plan import (
    build_promoted_plan_markdown,
    format_active_plan_meta_projection,
    normalize_plan_uri,
    normalize_plan_uris,
    reduce_plan_actions,
    tick_task_in_plan_markdown,
)
from insetu.core.agent.schemas import strip_query_context_directives, strip_text_search_directives
from insetu.core.agent.schemas.task_manage import extract_task_manage_directives
from insetu.core.bridge.bridge_sandwich import deletes_or_replaces
from insetu.core.bridge.parser import (
    directive_raw_ends,
    inexact_file_uri_reason,
    parse_blocks,
    scope_matcher,
    serialize_block_chunk,
)
from insetu.core.bridge.pasted_text import CUT_MARK, close_cuts, strip_yomama_blocks_keep_prose
from insetu.core.sdk import slugify
from insetu.core.session_writes import register_session_readonly
from insetu.core.utils_core import (
    InSetuURI,
    get_sister_repos,
    interpolate_mustache_chain as _interpolate_all_syntax,
)


def enrich_plan_task_reads(task_dict: Dict[str, Any], candidate_reads: List[str]) -> List[str]:
    """Appends unique read URIs (excluding task targets) onto `task_dict['reads']` and returns the updated list."""
    t_targets = set(normalize_plan_uris(task_dict.get("targets"), strict=False))
    t_reads = [r for r in normalize_plan_uris(task_dict.get("reads"), strict=False) if r not in t_targets]
    seen_reads = set(t_reads)
    for cu in normalize_plan_uris(candidate_reads, strict=False):
        if cu not in t_targets and cu not in seen_reads:
            t_reads.append(cu)
            seen_reads.add(cu)
    task_dict["reads"] = t_reads
    return t_reads


def record_step_read(active_plan: Optional[Dict[str, Any]], uris: List[str]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Records `uris` (excluding targets) on the active task's `reads` list; returns `(active_task, added_read_uris)`."""
    act_t = first_open_plan_task(active_plan)
    if act_t is None or not uris:
        return act_t, []
    before = set(normalize_plan_uris(act_t.get("reads"), strict=False))
    enrich_plan_task_reads(act_t, uris)
    after = set(normalize_plan_uris(act_t.get("reads"), strict=False))
    added = [u for u in normalize_plan_uris(uris, strict=False) if u not in before and u in after]
    return act_t, added


def apply_gather_plan_discoveries(envelope: RoutineEnvelope, discoveries: Optional[Dict[str, Any]]) -> None:
    """Agent-side recorder applying gather's returned plan and read discoveries onto `envelope.active_plan`."""
    if envelope is None or not isinstance(discoveries, dict):
        return
    discovered_plan = discoveries.get("discovered_plan")
    if isinstance(discovered_plan, dict) and discovered_plan.get("tasks"):
        envelope.active_plan = copy.deepcopy(discovered_plan)
    if isinstance(envelope.active_plan, dict) and envelope.active_plan.get("tasks"):
        by_tid = discoveries.get("task_read_discoveries") or {}
        for t_item in envelope.active_plan["tasks"]:
            if not isinstance(t_item, dict):
                continue
            tid = str(t_item.get("id") or "")
            disc_items = by_tid.get(tid) or []
            if disc_items:
                enrich_plan_task_reads(t_item, [d["uri"] for d in disc_items if isinstance(d, dict) and d.get("uri")])
        envelope.active_plan_prompt_block = format_active_plan_meta_projection(envelope.active_plan)


def record_query_context_reads(envelope: RoutineEnvelope, discoveries: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Agent-side recorder applying gather's returned QUERY_CONTEXT read discoveries onto `envelope.active_plan`."""
    if envelope is None or not discoveries:
        return []
    uris = [d["uri"] for d in discoveries if isinstance(d, dict) and d.get("uri")]
    if not uris or not (isinstance(envelope.active_plan, dict) and envelope.active_plan.get("tasks")):
        return []
    act_t, added = record_step_read(envelope.active_plan, uris)
    if act_t is not None:
        envelope.active_plan_prompt_block = format_active_plan_meta_projection(envelope.active_plan)
    return added


def _exact_patch_uri(raw: Any) -> Tuple[str, str]:
    """A patch header or directive end checked with inexact_file_uri_reason, then the strict plan URI rule:
    `(the URI, "")` when it is written exactly as one canonical file URI, else `("", the refusal with a suggested fix)`."""
    reason = inexact_file_uri_reason(raw)
    if reason:
        return "", reason
    try:
        return normalize_plan_uri(raw, strict=True), ""
    except ValueError:
        return "", f"'{raw}' doesn't name one file; name it as a full vfs://<repo>/<path> or ctx://<volume>/<path> URI."


def _rename_scope_hits(raw_scope: str, readonly_set: Set[str]) -> Set[str]:
    """The read-only files a RENAME SCOPE covers, by the bridge's own scope test (parser.scope_matcher), so a scope
    reaches a read-only file here whenever the bridge's resolve_scope_files would rename it. A scope the test can't
    read covers them all."""
    try:
        covers = scope_matcher(raw_scope)
    except Exception:
        return set(readonly_set)
    return {u for u in readonly_set if covers(u)}


def register_session_readonly_for(ctx, envelope: RoutineEnvelope) -> List[str]:
    """Registers the session's read-only set with the write layer (insetu.core.session_writes), which checks every
    machine write of the session against it: the turn's read-only files (the person's reference attachments, run pins
    outside the active targets) and the active step's reads. Returns the set."""
    act_t = first_open_plan_task(envelope.active_plan)
    uris = normalize_plan_uris(list(envelope.readonly_files) + list((act_t or {}).get("reads") or []), strict=False)
    register_session_readonly(ctx.workspace_id, envelope.session_id, uris)
    return uris


def check_patch_against_step_scope(
    patch_text: str,
    *,
    active_plan: Optional[Dict[str, Any]] = None,
    readonly_files: Optional[List[str]] = None,
) -> Tuple[List[str], List[str], str, List[str]]:
    """
    Single Source of Truth read-only and target-scope gate for Yomama patches (both automated routine runs and pasted replies).
    Returns `(refused_readonly_uris, out_of_target_warnings, refusal_error_message, inexact_uris)`. Any refusal refuses
    the whole batch. The two refusal kinds are kept apart: `refused_readonly_uris` lists only read-only files the patch
    would write (by header, directive end, or RENAME scope), and `inexact_uris` lists headers and directive ends not
    written as exact canonical file URIs (each with a suggested fix in the message; the person chooses).
    """
    spellings: Dict[str, List[str]] = {}
    parsed_blocks = parse_blocks(patch_text or "", header_spellings=spellings)  # the parser keys headers canonically
    if not parsed_blocks:
        return [], [], "", []

    act_t = first_open_plan_task(active_plan)
    readonly_set: Set[str] = set(normalize_plan_uris(readonly_files, strict=False))
    if act_t and act_t.get("reads"):
        readonly_set.update(normalize_plan_uris(act_t["reads"], strict=False))
    readonly_set.discard("")

    ro_hits: Set[str] = set()
    inexact: Dict[str, str] = {}
    touched_files: List[str] = []
    for raw_file, blks in parsed_blocks.items():
        is_rename_scope = bool(blks) and all(isinstance(b, dict) and b.get("type") == "rename" for b in blks)
        cf, why = _exact_patch_uri(raw_file) if raw_file and not is_rename_scope else (normalize_plan_uri(raw_file, strict=False), "")
        spelled = spellings.get(raw_file)  # how the patch wrote the header; the key is the parser's canonical form
        if why and not spelled:
            inexact[str(raw_file)] = why
        for raw_header in ([] if is_rename_scope else spelled or []):
            why = _exact_patch_uri(raw_header)[1]
            if why:
                inexact[raw_header] = why
        if cf and cf in readonly_set:
            ro_hits.add(cf)
        if cf and cf not in touched_files and not any(isinstance(b, dict) and b.get("type") == "rename" for b in (blks or [])):
            touched_files.append(cf)
        for blk in (blks or []):
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")
            if btype in ("relocate", "move_file", "archive_file", "delete_file"):
                for raw_end in directive_raw_ends(blk):  # the parser stores ends canonically; check how they were written
                    why = inexact_file_uri_reason(raw_end)
                    if why:
                        inexact[raw_end] = why
                for end_key in ("source_uri", "target_uri"):
                    end_val = blk.get(end_key)
                    if end_val:
                        ce, why = _exact_patch_uri(end_val)
                        if why:
                            inexact[str(end_val)] = why
                        if ce and ce in readonly_set:
                            ro_hits.add(ce)
                        if ce and ce not in touched_files:
                            touched_files.append(ce)
            if btype == "rename":
                scope_val = str(blk.get("scope_prefix") or raw_file or "")
                ro_hits.update(_rename_scope_hits(scope_val, readonly_set))
                canon_scope = normalize_plan_uri(scope_val, strict=False)
                if canon_scope and canon_scope not in touched_files:
                    touched_files.append(canon_scope)

    if ro_hits or inexact:
        parts = []
        if ro_hits:
            parts.append(
                f"it touches read-only file(s) {', '.join(sorted(ro_hits))}; request a move to targets via TASK_MANAGE UPDATE first"
            )
        if inexact:
            parts.append("these file URIs don't resolve exactly: " + " ".join(inexact[k] for k in sorted(inexact)))
        err = f"Refused entire patch batch (including target blocks) because {' and '.join(parts)}"
        err = err if err.endswith(("?", ".")) else err + "."
        return sorted(ro_hits), [], err, sorted(inexact)

    warnings: List[str] = []
    if act_t is not None:
        act_id = act_t.get("id") or "?"
        allowed_targets = set(normalize_plan_uris(act_t.get("targets"), strict=False))
        for tf in touched_files:
            if tf and tf not in allowed_targets:
                warnings.append(f"Patch modifies '{tf}', which is outside active step [{act_id}] targets.")
    return [], warnings, "", []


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
    active_plan: Optional[Dict[str, Any]] = None,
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
    plan_tasks_by_id = {
        str(t.get("id")): t
        for t in ((active_plan.get("tasks") or []) if isinstance(active_plan, dict) else [])
        if isinstance(t, dict) and t.get("id")
    }
    if any(a.get("invalid_kind") is not None or a.get("invalid_uri") is not None for a in task_actions):
        return [], [], ""
    ops_to_apply: List[Dict[str, Any]] = []
    staged_for_ui: List[Dict[str, Any]] = []
    for raw_act in task_actions:
        act = dict(raw_act)
        if act.get("op") in ("update", "add") and act.get("targets"):
            tid = str(act.get("task_id") or "")
            t_cur = plan_tasks_by_id.get(tid)
            if t_cur is not None:
                cur_reads = set(normalize_plan_uris(t_cur.get("reads"), strict=False))
                promoted = [u for u in normalize_plan_uris(act["targets"], strict=False) if u in cur_reads]
                if promoted:
                    act["promote_reads"] = promoted
                    staged_for_ui.append(act)
                    continue
        if act.get("op") in immediate_ops:
            ops_to_apply.append(act)
        else:
            staged_for_ui.append(act)
    return ops_to_apply, staged_for_ui, cleaned_patch_text


_VALID_PLAN_ACTION_OPS = frozenset({"complete", "reopen", "drop", "set_active", "add", "update", "stage_commit"})


def validate_strict_plan_actions(plan_obj: Optional[Dict[str, Any]], actions: List[Dict[str, Any]]) -> None:
    """Validates apply_task_actions ops against `plan_obj` as the batch evolves, raising SessionActionError (400 invalid/missing task_id or completed drop, 404 unknown task)."""
    task_completed: Dict[str, bool] = {
        str(t.get("id")): bool(t.get("completed", False))
        for t in ((plan_obj.get("tasks") or []) if isinstance(plan_obj, dict) else [])
        if isinstance(t, dict) and t.get("id")
    }
    for act in (actions or []):
        if not isinstance(act, dict):
            raise SessionActionError("Each task_action must be a JSON object.", status_code=400)
        op = str(act.get("op") or "").strip().lower()
        if op not in _VALID_PLAN_ACTION_OPS:
            raise SessionActionError(f"Unknown task action op '{op}'.", status_code=400)
        explicit_tid = str(act.get("task_id") or "").strip()
        if op in ("add", "update"):
            if not explicit_tid:
                raise SessionActionError(f"Task action '{op}' requires a 'task_id'.", status_code=400)
            if op == "update":
                if explicit_tid not in task_completed:
                    raise SessionActionError(f"Task '{explicit_tid}' not found in active session plan.", status_code=404)
            else:
                task_completed.setdefault(explicit_tid, False)
            continue
        tid = (
            explicit_tid
            or str(
                (plan_obj.get("pending_commit_task_id") if isinstance(plan_obj, dict) else None)
                or (plan_obj.get("active_task_id") if isinstance(plan_obj, dict) else None)
                or ""
            ).strip()
        )
        if not tid or tid not in task_completed:
            raise SessionActionError(f"Task '{tid}' not found in active session plan.", status_code=404)
        if op == "complete":
            task_completed[tid] = True
        elif op == "reopen":
            task_completed[tid] = False
        elif op == "drop":
            if task_completed[tid]:
                raise SessionActionError(f"Completed task '{tid}' cannot be dropped.", status_code=400)
            del task_completed[tid]


def evaluate_ingested_reply_directives(
    raw_text: str,
    *,
    active_plan: Optional[Dict[str, Any]],
    working_set: List[Dict[str, Any]],
    auto_complete: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str, str, List[str], str, str]:
    """
    Pure pre-transaction gate for pasted/ingested replies: refuses invalid TASK_MANAGE kinds and URIs,
    collects session run pins (minus active targets) as read-only files, and runs `check_patch_against_step_scope`.
    Returns `(ops_to_apply, staged_for_ui, cleaned_patch_text, clean_prose, out_of_target_warnings, ro_err, uri_err)`:
    `ro_err` is set when the patch touches a read-only file, `uri_err` when a file URI isn't exact (each carries the
    gate's whole message, so a patch refused for both reasons sets both).
    """
    extracted_all, _ = extract_task_manage_directives(raw_text or "")
    invalid_uris = [a for a in extracted_all if a.get("invalid_uri") is not None]
    if invalid_uris:
        raise ValueError("; ".join(str(a["invalid_uri"]) for a in invalid_uris))
    invalid_kinds = [dict(a) for a in extracted_all if a.get("invalid_kind") is not None]
    if invalid_kinds:
        return [], [], "", f"⛔ {format_invalid_kind_summary(invalid_kinds)}", [], "", ""
    plan_arg = active_plan if (isinstance(active_plan, dict) and active_plan.get("tasks")) else None
    ops_to_apply, staged_for_ui, cleaned_patch_text = partition_turn_task_directives(
        raw_text, auto_complete=auto_complete, active_plan=plan_arg
    )
    prose_src = cleaned_patch_text
    if "QUERY_CONTEXT" in prose_src or "TEXT_SEARCH" in prose_src:
        prose_src = close_cuts(strip_text_search_directives(strip_query_context_directives(prose_src, CUT_MARK), CUT_MARK))
    clean_prose = strip_yomama_blocks_keep_prose(prose_src)
    act_t = first_open_plan_task(plan_arg)
    act_targets = set(normalize_plan_uris((act_t or {}).get("targets"), strict=False))
    paste_ro_pins = [
        u for u in normalize_plan_uris(
            [w.get("filepath") for w in (working_set or []) if isinstance(w, dict) and w.get("run_pin") and w.get("filepath")],
            strict=False,
        )
        if u not in act_targets
    ]
    ro_hits, out_of_target_warnings, gate_err, inexact = check_patch_against_step_scope(
        cleaned_patch_text, active_plan=plan_arg, readonly_files=paste_ro_pins
    )
    if gate_err:
        cleaned_patch_text = ""
        clean_prose = f"{clean_prose}\n\n⛔ {gate_err}".strip() if clean_prose else f"⛔ {gate_err}"
    ro_err, uri_err = (gate_err if ro_hits else ""), (gate_err if inexact else "")
    return ops_to_apply, staged_for_ui, cleaned_patch_text, clean_prose, out_of_target_warnings, ro_err, uri_err


def reconcile_plan_file_ticks_on_disk(
    ctx,
    plan_obj: Optional[Dict[str, Any]],
    *,
    fallback_filepath: str = "",
    files_to_tick: Optional[List[Tuple[str, str, Optional[str]]]] = None,
) -> None:
    """Projects completed tasks from authoritative `plan_obj` onto the session's backing Markdown plan file via VFS."""
    allowed_plan_files = {
        normalize_plan_uri(p, strict=False)
        for p in (fallback_filepath, plan_obj.get("plan_filepath") if isinstance(plan_obj, dict) else None)
        if p
    }
    allowed_plan_files.discard("")
    if not allowed_plan_files:
        return

    ticks_by_file: Dict[str, Dict[str, Optional[str]]] = {}
    for target_f, tid, tx_val in (files_to_tick or []):
        canon = normalize_plan_uri(target_f, strict=False)
        if canon in allowed_plan_files and tid:
            file_ticks = ticks_by_file.setdefault(canon, {})
            if tid not in file_ticks or (tx_val and not file_ticks[tid]):
                file_ticks[tid] = tx_val

    if isinstance(plan_obj, dict):
        primary_uri = normalize_plan_uri(plan_obj.get("plan_filepath") or fallback_filepath, strict=False)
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
        canon = normalize_plan_uri(explicit_uri)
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


# The one routine that writes without a press on Apply, and only the text the person sent (replacing_claiming_and_sending.md §1).
SENT_PATCH_ROUTINE = "ctx://routines/.templates/agent/yomama.md"


def _is_what_was_sent(patch_text: str, envelope: RoutineEnvelope) -> bool:
    """Whether a patch is the person's own text, whichever way it reached the step."""
    sent = (envelope.user_prompt, (envelope.inputs or {}).get("patch_text"))
    return any(patch_text.strip() in extract_task_manage_directives(str(text))[1] for text in sent if text)


def held_patches(envelope: RoutineEnvelope) -> List[str]:
    """The latest patch of each step that asked to write it and may not, so it has to reach the person's Apply."""
    return [text for ns in envelope.nodes.values() if isinstance(ns, dict) for text in ns.get("held_patches") or []]


def with_held_patches(envelope: RoutineEnvelope, reply: str) -> Tuple[str, bool]:
    """(the reply with each held patch it doesn't show, whether a step held one)."""
    held = held_patches(envelope)
    for patch_text in held:
        if patch_text not in reply:
            reply = f"{reply}\n\n{patch_text}".strip()
    return reply, bool(held)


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
    Executes the `bridge.sync` verification/commit step. Only the built-in /yomama writes, and only what the person
    sent; in any other routine a step is a dry run, and one that asked to write holds its patch for the person's Apply.
    With `run_tests_on_code`, a live commit files a `testing.request` for a person to start; `strict_test_enforcement`
    is refused before writing until P18.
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
    held = not is_validate_only and not (routine.get("filepath") == SENT_PATCH_ROUTINE and _is_what_was_sent(patch_text, envelope))
    is_validate_only = is_validate_only or held
    if not is_validate_only and strict_test_val:
        err_msg = "Strict test enforcement waits on P18 (agent-started test runs); commit refused before writing."
        with context_lock:
            set_node_state_fn(nid, {"status": "failed", "can_commit": False, "failed_cells": [], "error": err_msg})
        return final_response_text, last_transaction_id
    max_self_heal = 1 if not is_ai_assisted else int(node.get("max_retries", 3) or 3)
    asks_first = node_payload.get("unattended") is True  # /yomama: a delete waits for the person, as a replace always does

    for heal_attempt in range(max_self_heal):
        if callable(is_cancelled_fn) and is_cancelled_fn():
            raise RuntimeError("Agent turn cancelled by user.")
        parsed_blocks = parse_blocks(patch_text)
        register_session_readonly_for(ctx, envelope)  # the write point checks this sync (healer blocks included) against it
        ro_hits, out_of_target_warnings, ro_err, inexact = check_patch_against_step_scope(
            patch_text, active_plan=envelope.active_plan, readonly_files=envelope.readonly_files
        )
        if ro_err:
            with context_lock:
                set_node_state_fn(nid, {
                    "status": "failed", "can_commit": False, "refused_readonly": bool(ro_hits),
                    "refused_inexact_uri": bool(inexact), "failed_cells": [], "error": ro_err,
                })
            return final_response_text, last_transaction_id
        target_files = list(parsed_blocks.keys())

        bridge_res = ctx.call(
            "bridge.sync", text=patch_text, active_files=target_files, dry_run=is_validate_only,
            repair_mode="ai_assisted" if (is_ai_assisted and max_self_heal > 1) else "algorithmic",
            auto_heal=(is_ai_assisted and max_self_heal > 1), max_heal_passes=max(1, max_self_heal - 1),
            profile_id=active_profile_id, unattended=asks_first, wait=True,
        )
        if isinstance(bridge_res, dict) and bridge_res.get("healed_payload"):
            patch_text = bridge_res["healed_payload"]
            final_response_text = patch_text
            set_node_state_fn("generate_patch", {"status": "completed", "text": patch_text})

        if isinstance(bridge_res, dict) and bridge_res.get("can_commit"):
            committed_tx_id = bridge_res.get("transaction_id") if not is_validate_only else None
            test_diag_res = None
            requested_test_run_id = None
            if not is_validate_only and run_tests_val:
                ctx.jobs.update_progress(f"Step {cur_step}/{total_nodes} [{nid}]: Requesting post-commit test run...")
                try:
                    req_res = ctx.call("testing.request", repo=primary_repo_name)
                    if isinstance(req_res, dict) and req_res.get("run_id"):
                        requested_test_run_id = req_res["run_id"]
                        test_diag_res = {**req_res, "test_run_id": requested_test_run_id}
                    elif isinstance(req_res, dict):
                        test_diag_res = req_res
                except Exception as test_err:
                    test_diag_res = {"status": "requested_error", "error": str(test_err)}

            waiting = {str(c.get("filepath")) for c in bridge_res.get("pending_protected_changes") or []}  # not written yet
            with context_lock:
                if not is_validate_only:
                    last_transaction_id = committed_tx_id
                    if last_transaction_id and last_transaction_id not in turn_transaction_ids:
                        turn_transaction_ids.append(last_transaction_id)
                    for tf in target_files:
                        if tf not in committed_files and tf not in waiting:
                            committed_files.append(tf)
                    resolved_count = bridge_res.get("summary", {}).get("resolved", 0) - sum(
                        1 for p in bridge_res.get("patches") or [] if waiting and set(p.get("changed_files") or []) & waiting)
                    total_heals = heal_attempt + int(bridge_res.get("healed_attempts") or 0)
                    healed_note = f" (after {total_heals} self-heal pass(es))" if total_heals > 0 else ""
                    if not final_response_text:
                        final_response_text = f"✅ Applied {resolved_count} patch(es) cleanly{healed_note} (`{last_transaction_id}`)."
                    if waiting:
                        final_response_text += f"\n\n🛡️ **Not written yet; these wait for your confirmation: {', '.join(sorted(waiting))}**"
                node_state = {
                    "status": "completed", "can_commit": True, "failed_cells": [],
                    "transaction_id": last_transaction_id, "committed_files": [] if held else [tf for tf in target_files if tf not in waiting],
                    "bridge_telemetry": bridge_res, "test_diagnostics": test_diag_res,
                    "out_of_target_warnings": out_of_target_warnings, "held_patches": [patch_text.strip()] if held else [],
                }
                if requested_test_run_id:
                    node_state["test_run_id"] = requested_test_run_id
                set_node_state_fn(nid, node_state)
            return final_response_text, last_transaction_id

        if isinstance(bridge_res, dict) and bridge_res.get("status") == "not_confirmed":
            # Sent, but akasa didn't confirm the writes in time: they may still land. Never a failed verification, and
            # never sent again here (the owner's call 12-22); the person checks the files before anything is resent.
            err_msg = str(bridge_res.get("message") or "Not confirmed: the writes may still land.")
            if not is_validate_only:
                final_response_text = (final_response_text or patch_text) + f"\n\n⚠️ **{err_msg}**"
            with context_lock:
                set_node_state_fn(nid, {"status": "not_confirmed", "can_commit": False, "failed_cells": [],
                                        "error": err_msg, "bridge_telemetry": bridge_res})
            break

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
        told = bridge_res if isinstance(bridge_res, dict) else {"message": "Patch failed."}
        reasons = [f"- {p.get('resolved_file') or p.get('original_file')}: {p['error_message']}"
                   for p in told.get("patches") or [] if p.get("error_message")]
        if told.get("message"):  # it alone says what was and wasn't written
            reasons.insert(0, str(told["message"]))
        err_details = "\n".join(reasons) or "Patch failed verification."
        if not is_validate_only:
            final_response_text = final_response_text or patch_text
            if asks_first and not told.get("message") and deletes_or_replaces(told):  # with a message, part of it may be on disk
                repaired = "as repaired, " if told.get("healed_payload") else ""
                final_response_text = (f"⚠️ **Nothing was written: {repaired}this patch deletes or replaces a file, so it's staged for you to check and Apply.**\n"
                                       f"```\n{err_details}\n```\n\n{final_response_text}")  # in front: a cut-off last block would take it in
            else:
                final_response_text += f"\n\n⚠️ **Patch Verification Failed After {max_self_heal} Attempts:**\n```\n{err_details}\n```"
        with context_lock:
            set_node_state_fn(nid, {
                "status": "completed" if is_validate_only else "failed", "can_commit": False,
                "failed_cells": failed_cells_list, "error": err_details, "bridge_telemetry": bridge_res,
                "held_patches": [patch_text.strip()] if held else [],
            })
        break
    return final_response_text, last_transaction_id


def not_confirmed_in(sub_res: Dict[str, Any]) -> bool:
    """A sub-routine whose writes akasa didn't confirm: its parent's node says so, so nothing after it runs."""
    nodes = getattr(sub_res.get("envelope"), "nodes", None) or {}
    return any(isinstance(ns, dict) and ns.get("status") == "not_confirmed" for ns in nodes.values())
