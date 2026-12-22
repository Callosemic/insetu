from pathlib import Path
from datetime import datetime
import os
import re
import time
import uuid
import json
import threading
from typing import TypedDict, List, Dict, Any, Optional, Union, Literal, Tuple
from insetu.core.sdk import InSetuExtension, slugify
from insetu.core.utils_core import InSetuURI, get_available_contexts
from .commands import (
    parse_colon_command_tokens as _parse_colon_command_tokens,
    parse_slash_command as _parse_slash_command,
)
from .envelope import RoutineEnvelope
from .plan_ledger import ensure_plan_file_payload as _ensure_plan_file_payload
from .session_errors import SessionActionError, SessionNotFoundError
from .session_json import heal_session_row_in_memory as _heal_session_row_in_memory
from .session_ledger import (
    SessionRewindError,
    get_latest_live_user_message as _get_latest_live_user_message,
    get_session_first_message_ts as _get_session_first_message_ts,
    get_session_row as _get_session_row,
    is_message_superseded as _is_message_superseded,
    list_live_session_messages as _list_live_session_messages,
    list_sessions as _list_sessions,
)
from .session_views import compact_session_history as _compact_session_history
from .session_housekeeping import (
    settle_archive_session,
    settle_bind_active_job,
    settle_budget_ratchet,
    settle_cancel_turn,
    settle_create_session,
    settle_delete_session,
    settle_rename_session,
    settle_worker_error,
)
from insetu.core.session_writes import resume_session_lease, session_turn, turn_lease, unregister_session_readonly
from insetu.core.upkeep_stale import backgrounder_pass
from .turn_settlement import (
    load_session_state,
    settle_committed_transaction,
    settle_completed_turn,
    settle_forward_rewind,
    settle_ingested_reply,
    settle_paused_turn,
    settle_plan_task_action,
    settle_prompt_submission,
    settle_undo,
)
from .schemas.plan import (
    format_active_plan_meta_projection as _format_active_plan_meta,
    normalize_plan_uris as _normalize_plan_uris,
)
from insetu.core.llm.llm_telemetry import (
    resolve_session_budget_state as _resolve_session_budget_state,
    telemetry_session_scope as _telemetry_session_scope,
)
from .routine_loader import (
    approve_routine_uri_fix_payload as _approve_routine_uri_fix_payload,
    delete_routine_override_payload as _delete_routine_override_payload,
    list_available_routines,
    load_routine_definition,
    save_routine_definition_payload as _save_routine_definition_payload,
)
from insetu.core.agent.routine_check import attach_routine_problems, forget_routine_problems
from insetu.core.gather.context_assemble import discover_constitution_files
from insetu.core.step_timer import StepTimer
from .orchestrator import execute_declarative_routine

AGENT_SETTINGS_SCHEMA = [
    {
        "id": "helper_mode", "label": "Substrate Helper Mode (RAG Scout, History Compaction & Patch Healer)",
        "type": "select", "scope": "workspace", "default": "ai_assisted",
        "options": [
            {"value": "deterministic", "label": "Deterministic Only (0-Token AST Blast Radius, Receipts & Sandwich Healer)"},
            {"value": "ai_assisted", "label": "AI-Assisted (Fast-Tier LLM Context Scout, Compactor & Patch Auto-Healer)"}
        ],
        "description": "Single switch governing whether RAG scouting, rolling history compaction, and Yomama patch repair use 0-token deterministic algorithms or Fast-tier LLM assistance."
    },
    {
        "id": "run_tests_on_code", "label": "Request Test Run After Live-Writing Routine Commits",
        "type": "boolean", "scope": "workspace", "default": False,
        "description": "Requests a test run (testing.request) after live-writing routine commits; applies only to routines that write live until P18."
    },
    {
        "id": "strict_test_enforcement", "label": "Strict Test Gate Enforcement (Refused Until P18)",
        "type": "boolean", "scope": "workspace", "default": False,
        "description": "Refuses live routine commits before writing until P18 enables agent-started test runs."
    },
    {
        "id": "budget_limit_usd", "label": "Initial Session Budget Checkpoint ($X_0 in USD)",
        "type": "number", "scope": "workspace", "default": 1.0,
        "description": "Initial cumulative session spend threshold ($X) before pausing an automated API turn for confirmation."
    },
    {
        "id": "budget_step_usd", "label": "Session Budget Increment Step (+$Y in USD)",
        "type": "number", "scope": "workspace", "default": 1.0,
        "description": "Amount (+$Y) added to the session budget ceiling (X_new = X_old + Y) each time you confirm Resume Turn or complete a Web-Chat handoff past the watermark."
    },
    {
        "id": "auto_complete_plan_tasks", "label": "Auto-Complete Plan Steps on Apply",
        "type": "boolean", "scope": "workspace", "default": False,
        "description": "When enabled, Apply marks the active plan step complete and drafts the next step into the composer for you to send. A step with a test contract stays open until its tests are reported."
    },
    {
        "id": "session_lease_idle_minutes", "label": "Session Lease Idle Timeout (minutes)", "type": "number", "scope": "workspace", "default": 30,
        "description": "A session's read-only holds lapse after this long with no activity (a turn, a step, its own writes); work its turns started keeps them until it ends."
    }
]

AGENT_SCHEMA = {
    "chat_sessions": {
        "session_id": "TEXT PRIMARY KEY", "title": "TEXT", "updated_at": "REAL", "last_transaction_id": "TEXT",
        "active_job_id": "TEXT", "summary": "TEXT DEFAULT ''", "compacted_view_json": "TEXT DEFAULT '{}'",
        "web_chat_state_json": "TEXT DEFAULT '{}'", "working_set_json": "TEXT DEFAULT '[]'",
        "token_ledger_json": "TEXT DEFAULT '{}'", "active_plan_path": "TEXT DEFAULT ''",
        "active_plan_json": "TEXT DEFAULT '{}'", "checkpoint_json": "TEXT DEFAULT 'null'",
        "seq_counter": "INTEGER DEFAULT 0", "archived": "INTEGER DEFAULT 0"
    },
    "chat_messages": {
        "message_id": "TEXT PRIMARY KEY", "session_id": "TEXT", "seq": "INTEGER DEFAULT 0", "role": "TEXT",
        "content": "TEXT", "raw_content": "TEXT", "receipt": "TEXT DEFAULT ''", "transaction_id": "TEXT DEFAULT ''",
        "compacted_into_id": "TEXT DEFAULT ''", "timestamp": "REAL", "turn_index": "INTEGER DEFAULT 0",
        "context_hashes_json": "TEXT DEFAULT '{}'", "superseded_by": "TEXT DEFAULT ''"
    },
    "session_json_quarantine": {
        "quarantine_id": "TEXT PRIMARY KEY", "session_id": "TEXT NOT NULL", "column_name": "TEXT NOT NULL",
        "raw_value": "TEXT", "error_message": "TEXT DEFAULT ''", "restored_from_msg_id": "TEXT DEFAULT ''",
        "restored_from_seq": "INTEGER DEFAULT 0", "quarantined_at": "REAL NOT NULL"
    }
}

_CANCELLED_SESSIONS = set()
_CANCEL_LOCK = threading.Lock()
TURN_RUN_DEADLINE_SECONDS = 6 * 3600  # a turn's run deadline (ADR 0020): a placeholder until measured
agent_bp = InSetuExtension(
    'agent', __name__, title="Agent Harness",
    description="Autonomous LLM agent and declarative Markdown-as-Code / YAML routine orchestrator.",
    core=True, schema=AGENT_SCHEMA, settings_schema=AGENT_SETTINGS_SCHEMA,
    volumes={"routines": {"scheme": "ctx", "tier": "data", "path_key": "routines_dir", "module_subdir": "routines", "legacy_dirs": ["routines", "data/agent/routines"]}},
)
__depends__ = ['topology', 'llm', 'gather', 'bridge']


@agent_bp.on('pre_file_save')
def _handle_routine_response_pre_save(workspace_id=None, filepath=None, content=None, data=None, **kwargs):
    forget_routine_problems(workspace_id, filepath or "")
    if not data or not filepath or "{date}" not in str(data.get("original_response_path") or "") or not data.get("archive_path"):
        return
    ctx = agent_bp.get_context(workspace_id)
    file_uri = InSetuURI(filepath)
    prefix = Path(data["original_response_path"]).name.split("{date}")[0]
    logical_dir = str(file_uri.parent_uri)
    archive_uri = file_uri.resolve_sibling_uri(data["archive_path"])
    for walk_path in ctx.vfs.walk(logical_dir):
        if walk_path != str(file_uri) and str(InSetuURI(walk_path).parent_uri) == logical_dir and InSetuURI(walk_path).basename.startswith(prefix):
            old_c = ctx.vfs.read(walk_path)
            if old_c is not None:
                ctx.vfs.save(str(archive_uri.join(InSetuURI(walk_path).basename)), old_c)
                ctx.vfs.delete(walk_path, data={"ignore_ledger": True})


ChatSessionPayload = TypedDict("ChatSessionPayload", {"title": str})
ChatSessionManagePayload = TypedDict("ChatSessionManagePayload", {"session_id": str, "title": str, "archived": bool}, total=False)


def _synthesize_session_title_from_prompt(raw_prompt: str) -> str:
    """Derives a concise, human-readable conversation title from the first user prompt."""
    cleaned = re.sub(r'^/(?:user:[a-zA-Z0-9_:-]+|[a-zA-Z0-9_:-]+)\s*', '', (raw_prompt or '').strip())
    if not cleaned or cleaned.startswith("<<<<<<<"):
        return ""
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
    first_line = re.sub(r'vfs://[A-Za-z0-9_./-]+/([A-Za-z0-9_.-]+)', r'\1', first_line)
    if len(first_line) > 54:
        first_line = first_line[:51].rstrip() + "..."
    return first_line
ChatPromptPayload = TypedDict("ChatPromptPayload", {
    "session_id": str, "prompt": str, "mode": str, "profile_id": str, "attached_files": List[str],
    "read_only_files": List[str], "pinned_repos": List[str], "routine_id": str, "transport": str,
    "web_chat_window_mode": str, "handoff_responses": Dict[str, str], "resume_checkpoint": bool,
    "pill": str, "epistemic_mode": str, "scope_mode": str,
}, total=False)
AgentSessionActionPayload = TypedDict("AgentSessionActionPayload", {"session_id": str, "transaction_id": str, "committed_files": List[str], "action": str, "task_id": str, "repo": str, "task_actions": List[Dict[str, Any]]}, total=False)


@agent_bp.route('record_transaction', methods=['POST'], request_schema=AgentSessionActionPayload, risk="ui_only", mcp_expose=False, docstring="[sync] Records a committed Yomama Bridge transaction and its modified files on the active chat session so /undo, plan steps, and working-set TTL stay synchronized.")
def api_record_session_transaction(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    tx_id = str(data.get("transaction_id") or "").strip()
    if not session_id or not tx_id:
        return {"error": "session_id and transaction_id are required"}, 400
    raw_cf = data.get("committed_files")
    if raw_cf is not None and (not isinstance(raw_cf, list) or not all(isinstance(f, str) for f in raw_cf)):
        return {"error": "'committed_files' must be a list of file URI strings."}, 400
    try:
        return settle_committed_transaction(ctx, session_id, tx_id, raw_cf or [])
    except SessionNotFoundError as exc:
        return {"error": exc.message}, exc.status_code


@agent_bp.route('plan_task', methods=['POST'], request_schema=AgentSessionActionPayload, risk="ui_only", mcp_expose=False, docstring="[sync] Marks an active plan task complete and advances to the next step, applies TASK_MANAGE directives, or promotes an ephemeral session plan into a canonical docs/plans/*.md file.")
def api_agent_plan_task(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    action = str(data.get("action") or "complete_and_advance").strip().lower()
    if not session_id:
        return {"error": "session_id is required"}, 400
    try:
        return settle_plan_task_action(
            ctx,
            session_id=session_id,
            action=action,
            task_id=data.get("task_id"),
            transaction_id=data.get("transaction_id"),
            repo=data.get("repo"),
            task_actions=data.get("task_actions"),
        )
    except (SessionNotFoundError, SessionActionError) as exc:
        return {"error": exc.message}, exc.status_code
    except (ValueError, TypeError) as exc:
        return {"error": str(exc)}, 400


@agent_bp.route('routines', methods=['GET'], docstring="[sync] Lists all available declarative Markdown-as-Code (.md) and YAML (.yaml) routines with wavefront metadata and available contexts/prompts.")
def get_routines(ctx):
    timer = StepTimer()
    routines = timer.mark("check_routines", attach_routine_problems(ctx, timer.mark("list_routines", list_available_routines(ctx))))
    expected_contexts = timer.mark("contexts", get_available_contexts(ctx.workspace_id, exclusion_flags=["exclude_from_context"], exclude_types=["diff"]))
    is_base = lambda n: bool(n and isinstance(n, str) and not re.search(r'_part\d+\.txt$', n))
    return {
        "routines": routines,
        "available_contexts": sorted([c for c in expected_contexts if is_base(c)]),
        "available_diffs": sorted([d for d in set(timer.mark("diffs", ctx.emit_merge_list('request_available_diffs'))) if is_base(d)]),
        "available_prompts": sorted([p for p in timer.mark("prompts", ctx.emit_merge_list('request_available_prompts')) if isinstance(p, str)]),
        "timings_ms": timer.ms,
    }


RoutineSavePayload = TypedDict("RoutineSavePayload", {
    "id": str, "title": str, "name": str, "domain": str, "description": str, "slash_command": str,
    "scope": str, "transport": str, "original_id": Optional[str], "includes": Optional[List[str]],
    "show_if_exists": Optional[List[str]], "show_if_missing": Optional[List[str]], "include_prompt": Optional[str],
    "response_path": Optional[str], "archive_path": Optional[str], "nodes": Optional[List[Dict[str, Any]]],
    "routine": Optional[Dict[str, Any]], "raw_content": Optional[str], "markdown_text": Optional[str],
}, total=False)


@agent_bp.route('routines/save', methods=['POST'], request_schema=RoutineSavePayload, docstring="[sync] Validates and saves or forks a declarative routine in ctx://routines/ or ctx://routines/.templates/user/.")
def api_save_routine(ctx):
    return _save_routine_definition_payload(ctx, ctx.payload or {})


RoutineDeletePayload = TypedDict("RoutineDeletePayload", {"id": str, "filepath": Optional[str], "scope": Optional[str]}, total=False)


@agent_bp.route('routines/delete', methods=['POST'], request_schema=RoutineDeletePayload, docstring="[sync] Deletes a workspace or user-template routine override (reverting to the built-in template if one exists).")
def api_delete_routine(ctx):
    return _delete_routine_override_payload(ctx, ctx.payload or {})


RoutineApproveUriFixPayload = TypedDict("RoutineApproveUriFixPayload", {
    "filepath": str, "field": str, "raw_uri": str, "proposed_fix": str, "expected_hash": str,
}, total=False)


@agent_bp.route('routines/approve_uri_fix', methods=['POST'], request_schema=RoutineApproveUriFixPayload, audience="human", risk="ui_only", mcp_expose=False, docstring="[sync] Human-only: applies an approved canonical URI fix to a refused routine file through bridge.sync after verifying expected_hash.")
def api_approve_routine_uri_fix(ctx):
    return _approve_routine_uri_fix_payload(ctx, ctx.payload or {})


EnsurePlanFilePayload = TypedDict("EnsurePlanFilePayload", {"repo": Optional[str], "title": Optional[str], "plan_uri": Optional[str]}, total=False)


@agent_bp.route('ensure_plan_file', methods=['POST'], request_schema=EnsurePlanFilePayload, docstring="[sync] Resolves or creates a canonical Markdown plan file URI for the /plan routine.")
def api_ensure_plan_file(ctx):
    try:
        return _ensure_plan_file_payload(ctx, ctx.payload or {})
    except ValueError as exc:
        return {"error": str(exc)}, 400




@agent_bp.route('sessions', methods=['GET'], docstring="[sync] Retrieves lightweight metadata for all chat sessions in the active workspace.")
def get_sessions(ctx):
    return {"sessions": _list_sessions(ctx), "constitution_files": discover_constitution_files(ctx)}

@agent_bp.route('sessions', methods=['POST'], request_schema=ChatSessionPayload, docstring="[sync] Creates a new chat session.")
def create_session(ctx):
    raw_title = str((ctx.payload or {}).get("title") or "").strip()
    session_id = f"ses_{uuid.uuid4().hex[:12]}"
    title = f"New Conversation ({datetime.now().strftime('%Y-%m-%d %H:%M')})" if (not raw_title or raw_title == "New Conversation") else raw_title
    return settle_create_session(ctx, session_id, title)


@agent_bp.route('sessions/rename', methods=['POST'], request_schema=ChatSessionManagePayload, risk="ui_only", docstring="[sync] Renames an existing chat session.")
def api_rename_session(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    new_title = str(data.get("title") or "").strip()
    if not session_id or not new_title:
        return {"error": "session_id and title are required"}, 400
    try:
        return settle_rename_session(ctx, session_id, new_title)
    except SessionNotFoundError as exc:
        return {"error": exc.message}, exc.status_code


@agent_bp.route('sessions/archive', methods=['POST'], request_schema=ChatSessionManagePayload, risk="ui_only", docstring="[sync] Archives or unarchives a chat session.")
def api_archive_session(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    if not session_id:
        return {"error": "session_id is required"}, 400
    archived_arg = data["archived"] if "archived" in data else None
    try:
        return settle_archive_session(ctx, session_id, archived=archived_arg)
    except SessionNotFoundError as exc:
        return {"error": exc.message}, exc.status_code


@agent_bp.route('sessions/<session_id>', methods=['DELETE'], risk="ui_only", docstring="[sync] Permanently deletes a chat session and its associated transcript messages.")
def api_delete_session(ctx, session_id):
    clean_sid = str(session_id or "").strip()
    if not clean_sid:
        return {"error": "session_id is required"}, 400
    return settle_delete_session(ctx, clean_sid)


AgentIngestReplyPayload = TypedDict("AgentIngestReplyPayload", {"session_id": str, "role": str, "raw_text": str}, total=False)
INGEST_REPLY_ROLES = frozenset({"assistant", "user"})


@agent_bp.route('ingest_reply', methods=['POST'], request_schema=AgentIngestReplyPayload, risk="ui_only", docstring="[sync] Unified reply ingestion pipeline: compiles a standalone Quickpack for any <<<<<<< QUERY_CONTEXT blocks, strips Yomama patch/probe blocks, and records any conversational prose in chat_messages.")
def api_ingest_reply(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    raw_text = str(data.get("raw_text") or data.get("content") or "").strip()
    if not raw_text:
        return {"error": "raw_text is required"}, 400
    if str(data.get("message_id") or "").strip():
        # Message ids are issued here, never by the client, so one msg:// address means one message for good.
        return {"error": "message_id is issued by the server; leave it out."}, 400
    role = str(data.get("role") or "assistant").strip()
    if role not in INGEST_REPLY_ROLES:
        return {"error": f"role must be one of {sorted(INGEST_REPLY_ROLES)}."}, 400
    if session_id and not _get_session_row(ctx, session_id):
        return {"error": f"Session '{session_id}' not found."}, 404
    try:
        return settle_ingested_reply(ctx, session_id=session_id, role=role, raw_text=raw_text)
    except SessionNotFoundError as exc:
        return {"error": exc.message}, exc.status_code
    except ValueError as exc:
        return {"error": str(exc)}, 400


@agent_bp.route('messages/<message_id>', methods=['DELETE'], risk="ui_only", docstring="[sync] Forward-rewinds a session to before message_id (superseding message_id and later rows without deleting them or restoring the composer).")
def delete_chat_message(ctx, message_id):
    if not message_id:
        return {"error": "message_id is required"}, 400
    try:
        return settle_forward_rewind(ctx, message_id=message_id, restore_composer=False)
    except (SessionRewindError, SessionNotFoundError) as exc:
        return {"error": exc.message}, exc.status_code


AgentRewindPayload = TypedDict("AgentRewindPayload", {"message_id": str, "session_id": str, "restore_composer": bool}, total=False)


@agent_bp.route('rewind', methods=['POST'], request_schema=AgentRewindPayload, risk="ui_only", mcp_expose=False, docstring="[sync] Forward-rewinds a chat session to before message_id (superseding rows without deleting them and restoring working set, plan, delta hashes, and composer).")
def api_rewind_session(ctx):
    data = ctx.payload or {}
    msg_id = str(data.get("message_id") or "").strip() or None
    ses_id = str(data.get("session_id") or "").strip() or None
    if not msg_id and not ses_id:
        return {"error": "message_id or session_id is required"}, 400
    restore_comp = bool(data["restore_composer"]) if "restore_composer" in data else True
    try:
        return settle_forward_rewind(ctx, message_id=msg_id, session_id=ses_id, restore_composer=restore_comp)
    except (SessionRewindError, SessionNotFoundError) as exc:
        return {"error": exc.message}, exc.status_code


@agent_bp.route('messages/<session_id>', methods=['GET'], docstring="[sync] Retrieves canonical message history (annotated with active compaction tier), compacted view ledger, working-set state, token ledger, and plan contracts for a specific chat session.")
def get_messages(ctx, session_id):
    return load_session_state(ctx, session_id)
@agent_bp.route('cancel', methods=['POST'], request_schema=AgentSessionActionPayload, docstring="[sync] Signals an active agent turn to abort before the next LLM call or VFS mutation, and clears any paused handoff checkpoint.")
def cancel_agent_turn(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    if not session_id:
        return {"error": "session_id required"}, 400
    with _CANCEL_LOCK:
        _CANCELLED_SESSIONS.add((ctx.workspace_id, session_id))
    row = _get_session_row(ctx, session_id)
    if row and row.get("active_job_id"):
        w_conn = ctx.get_db("workers")
        w_conn.execute(
            "UPDATE immediate_jobs SET status='failed', status_message='Cancelled by user.' WHERE id=?",
            (row["active_job_id"],),
        )
        w_conn.commit()
    settle_cancel_turn(ctx, session_id)
    return {"status": "cancelled", "session_id": session_id}


@agent_bp.route('undo', methods=['POST'], request_schema=AgentSessionActionPayload, docstring="[sync] Reverts the most recent Yomama Bridge transaction for this chat session.")
def undo_last_agent_turn(ctx):
    data = ctx.payload or {}
    session_id = str(data.get("session_id") or "").strip()
    tx_id = str(data.get("transaction_id") or "").strip()
    if not tx_id and session_id:
        row = _get_session_row(ctx, session_id)
        if row:
            tx_id = row.get("last_transaction_id") or ""
    if not tx_id:
        return {"error": "No recorded transaction found to undo for this session."}, 404
    tx_list = [t.strip() for t in tx_id.split(",") if t.strip()]
    rev_res = {}
    with _telemetry_session_scope(session_id, ctx.workspace_id):
        for single_tx in reversed(tx_list):
            rev_res = ctx.call("bridge.revert", transaction_id=single_tx, target_state="initial", wait=True)
    return settle_undo(ctx, session_id=session_id, transaction_id=tx_id, revert_result=rev_res)


@agent_bp.route('prompt', methods=['POST'], request_schema=ChatPromptPayload, docstring="Dispatches a new user prompt into the background declarative agent worker chain.")
def submit_prompt(ctx):
    data = ctx.payload or {}
    session_id = data.get("session_id")
    raw_prompt = str(data.get("prompt") or "").strip()
    explicit_mode = str(data.get("mode") or "").strip().lower().lstrip("/")
    if explicit_mode == "undo" or raw_prompt.lower() == "/undo":
        return ctx.call("agent.undo", session_id=session_id, transaction_id=data.get("transaction_id"))
    try:
        attached_files = _normalize_plan_uris(data.get("attached_files"))
        read_only_files = _normalize_plan_uris(data.get("read_only_files"))
    except (ValueError, TypeError) as exc:
        return {"error": str(exc)}, 400
    is_checkpoint_resume = bool(data.get("resume_checkpoint"))
    routine_id = str(data.get("routine_id") or "workspace_turn").strip()
    if not raw_prompt and routine_id and routine_id != "workspace_turn":
        raw_prompt = f"/{routine_id}"
    if not raw_prompt and is_checkpoint_resume:
        raw_prompt = "Resume from budget checkpoint"
    if not session_id or not raw_prompt:
        return {"error": "session_id and prompt are required"}, 400
    parsed_colon = _parse_colon_command_tokens(raw_prompt)
    if parsed_colon["target"] and parsed_colon["target"] not in ("auto", "code", "plan", "ask", "yomama", "undo"):
        cand_target = parsed_colon["target"]
        for r_summary in list_available_routines(ctx):
            r_slash = str(r_summary.get("slash_command") or "").lstrip("/").lower()
            if cand_target in (r_summary.get("id", "").lower(), r_slash):
                routine_id = r_summary["id"]
                break
    try:
        routine_def = load_routine_definition(ctx, routine_id)
    except Exception:
        routine_def = None
    resolved_mode, clean_prompt = _parse_slash_command(raw_prompt, data.get("mode"), routine=routine_def)
    if resolved_mode == "undo":
        return ctx.call("agent.undo", session_id=session_id, transaction_id=data.get("transaction_id"))

    with _CANCEL_LOCK:
        _CANCELLED_SESSIONS.discard((ctx.workspace_id, session_id))

    now = time.time()
    is_handoff_resume = isinstance(data.get("handoff_responses"), dict) and len(data["handoff_responses"]) > 0
    is_resume = bool(is_handoff_resume or is_checkpoint_resume)
    user_env_snap: Optional[Dict[str, Any]] = None
    auto_title = ""
    if not is_resume:
        pre_s_row = _get_session_row(ctx, session_id)
        pre_ws, pre_plan, pre_hashes, pre_handoff_test_ts, pre_handoff_test_rid = [], None, {}, 0.0, ""
        pre_plan_path = str((pre_s_row.get("active_plan_path") if pre_s_row else "") or "").strip()
        if pre_s_row:
            healed_pre = _heal_session_row_in_memory(
                pre_s_row,
                lambda: _list_live_session_messages(ctx, session_id, role="assistant"),
            )
            pre_ws = [w for w in healed_pre["working_set"] if isinstance(w, dict) and w.get("filepath")]
            p_loaded = healed_pre["active_plan"]
            pre_plan = p_loaded if (isinstance(p_loaded, dict) and p_loaded.get("tasks")) else None
            wc_loaded = healed_pre["web_chat_state"]
            pre_hashes = wc_loaded.get("sent_hashes") or {}
            pre_handoff_test_ts = float(wc_loaded.get("last_handoff_test_ts") or 0.0)
            pre_handoff_test_rid = str(wc_loaded.get("last_handoff_test_run_id") or "")
        prev_by_fp = {w["filepath"]: w for w in pre_ws if isinstance(w, dict) and w.get("filepath")}
        reconciled_pre_ws: List[Dict[str, Any]] = []
        seen_pre_fp = set()
        for tier_name, default_upin, uri_list in (("pinned", True, attached_files or []), ("reference", False, read_only_files or [])):
            for raw_u in uri_list:
                try:
                    norm_u = str(InSetuURI(raw_u))
                    if norm_u not in seen_pre_fp:
                        prev_e = prev_by_fp.get(norm_u) or {}
                        reconciled_pre_ws.append({
                            "filepath": norm_u,
                            "tier": tier_name,
                            "idle_turns": int(prev_e.get("idle_turns") or 0),
                            "user_pinned": bool(prev_e.get("user_pinned", default_upin)),
                            "run_pin": bool(prev_e.get("run_pin", False)),
                        })
                        seen_pre_fp.add(norm_u)
                except Exception:
                    pass
        for prev_e in pre_ws:
            fp_rp = prev_e.get("filepath")
            if prev_e.get("run_pin") and fp_rp and fp_rp not in seen_pre_fp:
                reconciled_pre_ws.append({
                    "filepath": fp_rp,
                    "tier": prev_e.get("tier") or "pinned",
                    "idle_turns": int(prev_e.get("idle_turns") or 0),
                    "user_pinned": bool(prev_e.get("user_pinned", False)),
                    "run_pin": True,
                })
                seen_pre_fp.add(fp_rp)
        pre_ws = reconciled_pre_ws
        scope_str = str(parsed_colon.get("scope") or data.get("scope") or "").strip()
        cmd_pill = (
            f"/{routine_id}{':' + scope_str if scope_str else ''}"
            if (resolved_mode == "user" and routine_id and routine_id != "workspace_turn")
            else f"/{resolved_mode or 'auto'}"
        )
        user_env_snap = {
            "mode": resolved_mode or "auto",
            "routine_id": routine_id or "workspace_turn",
            "scope": scope_str,
            "command_pill": cmd_pill,
            "prompt_clean": clean_prompt,
            "working_set": pre_ws,
            "active_plan": pre_plan,
            "active_plan_path": pre_plan_path,
            "sent_hashes": pre_hashes,
            "last_handoff_test_ts": pre_handoff_test_ts,
            "last_handoff_test_run_id": pre_handoff_test_rid,
        }
        if pre_s_row and str(pre_s_row.get("title") or "").startswith("New Conversation"):
            auto_title = _synthesize_session_title_from_prompt(clean_prompt or raw_prompt)

    extra_turn_inputs: Dict[str, Any] = {}
    if parsed_colon["scope"]:
        extra_turn_inputs["scope"] = parsed_colon["scope"]
        extra_turn_inputs["target"] = parsed_colon["scope"]
    if parsed_colon["stage"]:
        extra_turn_inputs["stage"] = parsed_colon["stage"]
    if data.get("scope"):
        extra_turn_inputs["scope"] = str(data["scope"])
    if data.get("stage"):
        extra_turn_inputs["stage"] = str(data["stage"])
    if isinstance(data.get("pinned_repos"), list) and data["pinned_repos"]:
        extra_turn_inputs["pinned_repos"] = [str(r) for r in data["pinned_repos"] if r]
    if data.get("profile_id"):
        extra_turn_inputs["profile_id"] = str(data["profile_id"]).strip()
    if data.get("transport"):
        extra_turn_inputs["transport"] = data["transport"]
    if data.get("web_chat_window_mode"):
        extra_turn_inputs["web_chat_window_mode"] = str(data["web_chat_window_mode"]).strip()
    for step_k in ("pill", "epistemic_mode", "scope_mode"):
        if data.get(step_k):
            extra_turn_inputs[step_k] = str(data[step_k]).strip()
    if is_handoff_resume:
        extra_turn_inputs["is_handoff_resume"] = True
    if isinstance(data.get("handoff_responses"), dict):
        extra_turn_inputs["handoff_responses"] = data["handoff_responses"]
    if data.get("resume_checkpoint"):
        # Resume from the server's own checkpoint (chat_sessions.checkpoint_json); the browser never sends chain state.
        extra_turn_inputs["resume_checkpoint"] = True

    pending_job_token = f"pending_{uuid.uuid4().hex[:12]}"
    appended_msg_id = settle_prompt_submission(
        ctx,
        session_id=session_id,
        is_resume=is_resume,
        prompt_content=clean_prompt or raw_prompt,
        raw_prompt=raw_prompt,
        envelope_snapshot=user_env_snap,
        auto_title=auto_title,
        job_id=pending_job_token,
        now=now,
    )
    user_msg_id = appended_msg_id or f"msg_{uuid.uuid4().hex[:12]}"
    # The prompt this turn answers: the new message, or for a resume the latest live one. Settlement skips the turn
    # if a rewind supersedes it before the turn finishes.
    turn_message_id = appended_msg_id or str((_get_latest_live_user_message(ctx, session_id) or {}).get("message_id") or "")

    try:
        with turn_lease(ctx.workspace_id, session_id):  # the turn's run holds the session's lease (write rules §3)
            job_id = ctx.jobs.submit(
                "agent_turn_task",
                job_category="ui_blocking",
                run_deadline=TURN_RUN_DEADLINE_SECONDS,
                session_id=session_id,
                user_prompt=clean_prompt,
                mode=resolved_mode,
                attached_files=attached_files,
                read_only_files=read_only_files,
                routine_id=routine_id,
                extra_inputs=extra_turn_inputs,
                retry_count=0,
                turn_message_id=turn_message_id,
            )
    except Exception:
        settle_worker_error(ctx, session_id, ran=False)  # the turn never ran: a paused set stays held (the owner, 12-21)
        raise

    settle_bind_active_job(
        ctx,
        session_id=session_id,
        job_id=job_id,
        expected_current=pending_job_token,
        now=now,
    )

    return {"status": "accepted", "job_id": job_id, "message_id": user_msg_id, "mode": resolved_mode}, 202
@agent_bp.worker("agent_turn_task")
def _execute_agent_turn(
    ctx,
    job_id: Optional[str] = None,
    session_id: Optional[str] = None,
    user_prompt: str = "",
    mode: str = "auto",
    attached_files: Optional[List[str]] = None,
    read_only_files: Optional[List[str]] = None,
    routine_id: str = "workspace_turn",
    extra_inputs: Optional[Dict[str, Any]] = None,
    retry_count: int = 0,
    turn_message_id: str = "",
):
    if turn_message_id and _is_message_superseded(ctx, turn_message_id):
        # Rewound before the worker started: run nothing, record nothing.
        return {
            "message": "This turn's prompt was rewound before the turn started, so it did not run.",
            "artifact": {"session_id": session_id, "status": "superseded", "superseded": True, "message_id": "", "unapplied_patches": ""},
        }
    s_row = _get_session_row(ctx, session_id or "")
    raw_rows = _list_live_session_messages(ctx, session_id or "", include_events=False)
    healed_turn = _heal_session_row_in_memory(s_row, raw_rows) if s_row else {}
    cv_repaired = "compacted_view_json" in (healed_turn.get("repaired_columns") or [])
    existing_summary = "" if cv_repaired else ((s_row.get("summary") if s_row else "") or "")
    existing_compacted_view = dict(healed_turn.get("compacted_view") or {})
    existing_web_chat_state = dict(healed_turn.get("web_chat_state") or {})
    existing_token_ledger: Dict[str, Any] = dict(healed_turn.get("token_ledger") or {})
    saved_checkpoint = None
    if s_row:
        try:
            saved_checkpoint = json.loads(s_row.get("checkpoint_json") or "null")
        except Exception:
            saved_checkpoint = None

    latest_user_msg_id = turn_message_id or next(
        (str(r["message_id"]) for r in reversed(raw_rows) if r.get("role") == "user" and r.get("message_id")),
        "",
    )
    with _telemetry_session_scope(session_id, ctx.workspace_id, turn_msg_id=latest_user_msg_id):
        history_messages, updated_summary, updated_compacted_view = _compact_session_history(
            ctx, session_id or "default", raw_rows, existing_summary, existing_compacted_view
        )
    if not history_messages and user_prompt:
        history_messages = [{"role": "user", "content": user_prompt}]

    def _is_cancelled() -> bool:
        with _CANCEL_LOCK:
            return (ctx.workspace_id, session_id) in _CANCELLED_SESSIONS

    first_ts = _get_session_first_message_ts(ctx, session_id or "")
    since_ts = (first_ts - 1.0) if first_ts else -1.0
    routine_inputs = dict(extra_inputs or {})
    is_handoff_resume = bool(extra_inputs and extra_inputs.get("is_handoff_resume"))
    is_budget_resume = bool(routine_inputs.get("resume_checkpoint"))
    resolved_budget = _resolve_session_budget_state(
        ctx,
        session_id,
        existing_token_ledger,
        since_ts=since_ts,
        ratchet=is_handoff_resume,
        force_ratchet=is_budget_resume,
    )
    if (is_budget_resume or is_handoff_resume) and session_id:
        settle_budget_ratchet(ctx, session_id, resolved_budget)

    routine_inputs.setdefault("session_cost_usd", resolved_budget["total_cost_usd"])
    routine_inputs.setdefault("budget_limit_usd", resolved_budget["budget_limit_usd"])
    routine_inputs.setdefault("budget_step_usd", resolved_budget["budget_step_usd"])

    resumed_envelope: Optional[RoutineEnvelope] = None
    if (is_handoff_resume or (isinstance(saved_checkpoint, dict) and is_budget_resume)) and isinstance(saved_checkpoint, dict):
        resumed_envelope = RoutineEnvelope.from_checkpoint(saved_checkpoint)
        if resumed_envelope.user_prompt and (not user_prompt or user_prompt in ("Resume Routine Handoff", "Resume from budget checkpoint")):
            user_prompt = resumed_envelope.user_prompt
        if resumed_envelope.mode and mode == "auto":
            mode = resumed_envelope.mode
        if resumed_envelope.routine_id:
            routine_id = resumed_envelope.routine_id
        if not routine_inputs.get("profile_id") and resumed_envelope.profile_id:
            routine_inputs["profile_id"] = resumed_envelope.profile_id
        if not attached_files and resumed_envelope.editable_files:
            attached_files = resumed_envelope.editable_files
        if not read_only_files and resumed_envelope.readonly_files:
            read_only_files = resumed_envelope.readonly_files
    if "web_chat_sent_hashes" not in routine_inputs and isinstance(existing_web_chat_state.get("sent_hashes"), dict):
        routine_inputs["web_chat_sent_hashes"] = existing_web_chat_state["sent_hashes"]
    if "web_chat_window_mode" not in routine_inputs and existing_web_chat_state.get("window_mode"):
        routine_inputs["web_chat_window_mode"] = existing_web_chat_state["window_mode"]
    existing_ws_list: List[Dict[str, Any]] = list(healed_turn.get("working_set") or [])
    saved_plan = healed_turn.get("active_plan")
    if isinstance(saved_plan, dict) and saved_plan.get("tasks"):
        routine_inputs["active_plan"] = saved_plan
        routine_inputs["active_plan_prompt_block"] = _format_active_plan_meta(saved_plan)
    if "run_pinned_files" not in routine_inputs and existing_ws_list:
        hydrated_rp = [
            str(w["filepath"])
            for w in existing_ws_list
            if isinstance(w, dict) and w.get("run_pin") and w.get("filepath")
        ]
        if hydrated_rp:
            routine_inputs["run_pinned_files"] = hydrated_rp

    turn = str(job_id or "")  # the sets this turn registers are its own: another turn's end leaves them alone
    changed_held = resume_session_lease(ctx.workspace_id, session_id or "default",  # a turn is activity (write rules §3)
                                        idle_minutes=ctx.settings.get("session_lease_idle_minutes", 30), turn=turn)
    if changed_held:  # the session's lease lapsed while it was idle: say which held files changed meanwhile
        routine_inputs["held_files_changed"] = changed_held
        user_prompt = (f"{user_prompt}\n\n[This session was idle past its lease timeout. These files it holds read-only "
                       f"changed meanwhile, so what you knew of them may be stale: {', '.join(changed_held)}]")
    try:
        with _telemetry_session_scope(session_id, ctx.workspace_id, turn_msg_id=latest_user_msg_id), session_turn(turn):
            routine_result = execute_declarative_routine(
                ctx,
                session_id=session_id or "default",
                user_prompt=user_prompt,
                mode=mode,
                attached_files=attached_files or [],
                read_only_files=read_only_files or [],
                history_messages=history_messages,
                routine_id=routine_id,
                inputs=routine_inputs,
                envelope=resumed_envelope,
                is_cancelled_fn=_is_cancelled,
            )
    except Exception:
        settle_worker_error(ctx, session_id, turn=turn)
        if not session_id:  # the routine ran as session 'default': its hold ends under that id
            unregister_session_readonly(ctx.workspace_id, "default", turn=turn)
        raise

    paused = routine_result.get("status") in ("paused_for_user", "paused_for_budget")
    if paused:
        settled = settle_paused_turn(
            ctx,
            session_id=session_id,
            routine_id=routine_id,
            routine_result=routine_result,
            existing_ws_list=existing_ws_list,
            existing_web_chat_state=existing_web_chat_state,
            attached_files=attached_files,
            read_only_files=read_only_files,
            updated_summary=updated_summary,
            updated_compacted_view=updated_compacted_view,
            turn_message_id=turn_message_id,
        )
    else:
        settled = settle_completed_turn(
            ctx,
            session_id=session_id,
            s_row=s_row,
            user_prompt=user_prompt,
            mode=mode,
            attached_files=attached_files,
            read_only_files=read_only_files,
            existing_ws_list=existing_ws_list,
            existing_web_chat_state=existing_web_chat_state,
            updated_summary=updated_summary,
            updated_compacted_view=updated_compacted_view,
            routine_result=routine_result,
            turn_message_id=turn_message_id,
        )
    if not paused:  # a finished turn's hold ends; a paused one keeps it, under its lease (the safety net, §3)
        unregister_session_readonly(ctx.workspace_id, session_id or "default", turn=turn)
    return settled


@agent_bp.worker("upkeep_backgrounder_task")
def _upkeep_backgrounder(ctx):
    """The upkeep backgrounder (write-rules model §3): finds ended leases and redoes held upkeep that is due."""
    return backgrounder_pass(ctx.workspace_id)


@agent_bp.on('topology_boot_complete')
def _schedule_upkeep_backgrounder(ctx, workspace_id=None, **kwargs):
    ctx.jobs.schedule("upkeep_backgrounder_task", interval_ms=60000, job_id="upkeep_backgrounder")