import os
import time
import hashlib
import subprocess
import json
import shlex
import uuid
import datetime
from pathlib import Path
from typing import TypedDict, Optional
from insetu.core.sdk import ExtensionContext, InSetuExtension, InSetuURI, child_env
import insetu.core.attestations as _attestations

from insetu.core.topology.engine_topology import resolve_file_bucket

HOOKS_SCHEMA = {
    "hooks_rules": {
        "id": "TEXT PRIMARY KEY",
        "name": "TEXT NOT NULL",
        "trigger_type": "TEXT NOT NULL",  # 'repo_update' | 'repo_bucket_update'
        "trigger_target": "TEXT NOT NULL", # 'repo_name' or 'repo_name::bucket_id'
        "command": "TEXT NOT NULL",
        "enabled": "INTEGER DEFAULT 1",
        "created_at": "TEXT NOT NULL"
    }
}
# Unapproved rules already reported in this process, so the notice appears once per command and not on every file event.
_REPORTED_UNAPPROVED: set = set()

hooks_bp = InSetuExtension(
    'hooks', 
    __name__, 
    title="Automation Hooks", 
    description="IFTTT-style event automation for local commands and workflows.", 
    schema=HOOKS_SCHEMA
)
__depends__ = ['gather']


@hooks_bp.on('register_protected_bridge_paths')
def _register_hooks_protected_paths(workspace_id=None, **kwargs):
    return [".insetu/hooks/", ".insetu-data/hooks/", "rules.json"]


@hooks_bp.worker("execute_rule_task")
def _background_execute_rule(
    ctx,
    rule_id: str,
    rule_name: str,
    command: str,
    workspace_id: Optional[str] = None,
):
    """Executes a hook rule's command off-thread to protect Flask event loop responsiveness."""
    ctx.jobs.update_progress(f"Running hook [{rule_name}]: {command}")

    ws_root = str(ctx.paths['workspace_root'])

    # Resolve execution context
    expanded_cmd = command.strip()
    exec_cwd = ws_root
    if expanded_cmd.startswith('~'):
        expanded_cmd = Path(expanded_cmd).expanduser().as_posix()
    # Enforce non-interactive environment
    env = child_env("tool")
    env["PYTHONUNBUFFERED"] = "1"

    use_shell = any(char in expanded_cmd for char in (';', '&&', '||', '|', '>', '<', '&'))
    cmd = expanded_cmd if use_shell else shlex.split(expanded_cmd)

    print(f"🚀 [HOOKS WORKER] Executing command: {expanded_cmd} (cwd: {exec_cwd})")
    try:
        res = ctx.exec.run(
            cmd, 
            shell=use_shell, 
            cwd=exec_cwd, 
            env=env,
            timeout=300
        )
        if res.returncode == 0:
            out_summary = res.stdout.strip() or "Execution finished successfully."
            print(f"✅ [HOOKS WORKER] Command Succeeded:\n{out_summary}")
            return {"message": f"Hook [{rule_name}] succeeded.", "artifact": {"output": out_summary}}
        else:
            err_summary = res.stderr.strip() or res.stdout.strip() or f"Exit code {res.returncode}"
            print(f"❌ [HOOKS WORKER] Command Failed:\n{err_summary}")
            raise RuntimeError(f"Command failed:\n{err_summary}")
    except subprocess.TimeoutExpired as e:
        print(f"❌ [HOOKS WORKER] Command Timed Out")
        raise RuntimeError(f"Command timed out after 300 seconds:\n{e.stdout or ''}\n{e.stderr or ''}".strip())
    except Exception as e:
        print(f"❌ [HOOKS WORKER] Execution Error: {str(e)}")
        raise RuntimeError(f"Execution Error: {str(e)}")
def _in_repo(filepath, repo_dir: str) -> bool:
    """Whether a written file lies in a repository (as the topology names it: '<repo>/<path>')."""
    uri = InSetuURI(str(filepath or ""))
    clean = f"{uri.repo}/{uri.path}".strip("/")
    return clean == repo_dir or clean.startswith(repo_dir + "/")


@hooks_bp.on('topology_resolved', priority=100)
def process_vfs_triggers(dirty_repos=None, dirty_buckets=None, workspace_id=None, events=None, **kwargs):
    """Event Bus Hook: Evaluates active automation rules based on resolved topology boundaries."""
    if not events:
        return
    # Security/Noise Guardrail: Do not trigger automations for system-level ledger-ignored writes
    # (e.g. CODE_INDEX.md cartography, or contexts/ payload generation)
    if not any(not e.get("ignore_ledger") for e in events):
        return
    # Hooks are tier-2 writers: until P18's staging only a person's write starts one (write rules §4, round 4). An
    # agent's, a routine's, the upkeep's or an unknown writer's write starts none, and widens no person's trigger.
    persons = [e for e in events if e.get("writer") == "human" and not e.get("ignore_ledger")]
    if not persons:
        return
    dirty_repos = [r for r in dirty_repos or [] if any(_in_repo(e.get("filepath"), r) for e in persons)]
    dirty_buckets = [b for b in dirty_buckets or [] if b in set(kwargs.get("person_buckets") or ())]
    ctx = hooks_bp.get_context(workspace_id)

    # Fetch enabled rules for this workspace
    try:
        _ensure_hooks_hydrated(ctx)
        active_rules = ctx.db.execute(
            "SELECT * FROM hooks_rules WHERE enabled = 1"
        ).fetchall()
    except Exception as e:
        print(f"⚠️ [Hooks] Could not read the active rules: {e}")
        return

    if not active_rules:
        return

    touched_repos = set(dirty_repos or [])
    touched_buckets = set(dirty_buckets or [])

    # Evaluate rules against touched targets
    for rule in active_rules:
        if not _is_hook_approved(ctx, rule['id'], rule['command']):
            unapproved = (ctx.workspace_id, _hook_signature(rule['id'], rule['command']))
            if unapproved not in _REPORTED_UNAPPROVED:
                _REPORTED_UNAPPROVED.add(unapproved)
                print(f"🔒 [Hooks] Skipping rule '{rule['name']}': its command has not been approved by a person.")
            continue
        r_type = rule['trigger_type']
        r_target = rule['trigger_target']
        should_trigger = False

        if r_type == 'repo_update':
            if r_target == 'ALL' or r_target in touched_repos:
                should_trigger = True
        elif r_type == 'repo_bucket_update':
            if r_target in touched_buckets or (r_target.startswith('ALL::') and any(b.endswith('::' + r_target.split('::')[1]) for b in touched_buckets)):
                should_trigger = True
        if should_trigger:
            try:
                if ctx.jobs.is_in_flight("execute_rule_task", args_like=f'%"rule_id": "{rule["id"]}"%', window_sec=3.0):
                    continue
            except Exception as db_err:
                print(f"⚠️ [Hooks] Warning: Deduplication query failed: {db_err}")
            ctx.jobs.submit(
                "execute_rule_task", 
                rule_id=rule['id'], 
                rule_name=rule['name'], 
                command=rule['command'],
                job_category="system_background"
            )


def _hook_signature(rule_id: str, command: str) -> str:
    """Approval key for one rule running one exact command."""
    return f"{rule_id}:{hashlib.sha256(command.encode('utf-8')).hexdigest()[:16]}"


def _hook_subject(workspace_id: str, rule_id: str) -> str:
    return f"{workspace_id}|hook:{rule_id}"


def _get_approved_hook_ids(ctx) -> set:
    """Signatures of the rules a person approved in this workspace (attestation store, S8)."""
    prefix = f"{ctx.workspace_id}|hook:"
    return {r["digest"] for r in _attestations.list_attestations("command") if str(r.get("subject", "")).startswith(prefix)}


def _is_hook_approved(ctx, rule_id: str, command: str) -> bool:
    """True only when a person approved this rule with exactly this command. A rule is never run otherwise."""
    return _attestations.is_attested("command", _hook_subject(ctx.workspace_id, rule_id), _hook_signature(rule_id, command))


def _mark_hook_approved(ctx, rule_id: str, command: str):
    """Records a person's approval of the rule's command. Refused (AttestationRefused) when a model or MCP client asks."""
    _attestations.attest(
        "command", _hook_subject(ctx.workspace_id, rule_id), _hook_signature(rule_id, command), {"kind": "hook", "command": command},
    )

def _ensure_hooks_hydrated(ctx):
    count = ctx.db.execute("SELECT count(*) FROM hooks_rules").fetchone()[0]
    saved = ctx.store.get("rules.json", "rules", None)
    approved = _get_approved_hook_ids(ctx)

    # Hydration never approves anything. A rule loaded from rules.json or carried over from an older
    # SQLite table stays disabled until a person approves its command (S8): rules.json can arrive from a
    # repository or be written by a tool, so treating its rules as approved would let them run commands.
    if count == 0 and saved:
        for r in saved:
            if r.get("id") and r.get("command"):
                sig = _hook_signature(r["id"], r["command"])
                is_safe = 1 if (r.get("enabled") and sig in approved) else 0
                ctx.db.insert_or_replace("hooks_rules", {
                    "id": r["id"],
                    "name": r.get("name", "Unnamed Rule"),
                    "trigger_type": r.get("trigger_type", "repo_update"),
                    "trigger_target": r.get("trigger_target", "ALL"),
                    "command": r["command"],
                    "enabled": is_safe,
                    "created_at": r.get("created_at", datetime.datetime.now().isoformat())
                })
    elif count > 0 and saved is None:
        _flush_hooks_to_json(ctx)

def _flush_hooks_to_json(ctx):
    rules = ctx.db.get_all("hooks_rules", order_by="created_at DESC")
    ctx.store.set("rules.json", "rules", rules)

@hooks_bp.route('list', methods=['GET'], docstring="Lists all configured automation rules.")
def list_rules(ctx):
    """Lists all configured automation rules."""
    _ensure_hooks_hydrated(ctx)
    rules = ctx.db.get_all("hooks_rules", order_by="created_at DESC")
    for r in rules:
        r["approved"] = _is_hook_approved(ctx, r["id"], r["command"])
    return {"rules": rules}
class HookSavePayload(TypedDict, total=False):
    name: str
    trigger_type: str
    trigger_target: str
    command: str
    id: Optional[str]
    enabled: Optional[bool]
@hooks_bp.route('save', methods=['POST'], request_schema=HookSavePayload, mcp_expose=False, docstring="[sync] Creates or updates a local automation rule; saving approves its command. Human-only: hidden from MCP and banned in routines (S8).")
def save_rule(ctx):
    """Creates or updates a local automation rule."""
    data = ctx.payload or {}
    rule_id = data.get('id') or f"rule_{uuid.uuid4().hex[:8]}"
    name = str(data.get('name') or '').strip()
    trigger_type = data.get('trigger_type', 'repo_update')
    trigger_target = str(data.get('trigger_target') or 'ALL').strip()
    command = str(data.get('command') or '').strip()
    enabled = 1 if data.get('enabled', True) else 0
    now = datetime.datetime.now().isoformat()
    if not name or not command:
        return {"error": "Rule name and command are required."}, 400

    _ensure_hooks_hydrated(ctx)
    try:
        _mark_hook_approved(ctx, rule_id, command)
    except _attestations.AttestationRefused as exc:
        return {"error": str(exc)}, 403
    ctx.db.insert_or_replace("hooks_rules", {
        "id": rule_id,
        "name": name,
        "trigger_type": trigger_type,
        "trigger_target": trigger_target,
        "command": command,
        "enabled": enabled,
        "created_at": now
    })
    _flush_hooks_to_json(ctx)
    return {"status": "success", "id": rule_id}
class HookTogglePayload(TypedDict):
    id: str
    enabled: bool
@hooks_bp.route('toggle', methods=['POST'], request_schema=HookTogglePayload, mcp_expose=False, docstring="[sync] Enables or disables an automation rule; enabling approves its command. Human-only: hidden from MCP and banned in routines (S8).")
def toggle_rule(ctx):
    """Enables or disables an automation rule."""
    data = ctx.payload or {}
    rule_id = data.get('id')
    enabled = 1 if data.get('enabled') else 0
    if not rule_id:
        return {"error": "Rule ID required."}, 400

    _ensure_hooks_hydrated(ctx)
    if enabled:
        row = ctx.db.get_by_id("hooks_rules", rule_id)
        if row:
            try:
                _mark_hook_approved(ctx, rule_id, row["command"])
            except _attestations.AttestationRefused as exc:
                return {"error": str(exc)}, 403
    ctx.db.execute("UPDATE hooks_rules SET enabled = ? WHERE id = ?", (enabled, rule_id))
    ctx.db.commit()
    _flush_hooks_to_json(ctx)
    return {"status": "success"}
class HookApprovePayload(TypedDict):
    id: str
    command: str
@hooks_bp.route('approve', methods=['POST'], request_schema=HookApprovePayload, mcp_expose=False, docstring="[sync] Approves a rule's command exactly as the person was shown it, without changing the rule; refused if the command changed since. Human-only: hidden from MCP and banned in routines (S8).")
def approve_rule(ctx):
    """Approves a rule's command as shown on its card. A command that changed since it was shown is refused (409), so a person never approves text they did not see."""
    data = ctx.payload or {}
    rule_id = data.get('id')
    shown_command = str(data.get('command') or '')
    if not rule_id:
        return {"error": "Rule ID required."}, 400

    _ensure_hooks_hydrated(ctx)
    row = ctx.db.get_by_id("hooks_rules", rule_id)
    if not row:
        return {"error": "Rule not found."}, 404
    if row["command"] != shown_command:
        return {"error": "This rule's command changed since it was shown. Reload the Hooks panel and review it again."}, 409
    try:
        _mark_hook_approved(ctx, rule_id, row["command"])
    except _attestations.AttestationRefused as exc:
        return {"error": str(exc)}, 403
    return {"status": "success"}
class HookIdPayload(TypedDict):
    id: str
@hooks_bp.route('execute', methods=['POST'], audience="human", request_schema=HookIdPayload, docstring="Manually executes an automation rule.")
def execute_rule_manual(ctx):
    """Manually executes an automation rule."""
    data = ctx.payload or {}
    rule_id = data.get('id')
    if not rule_id:
        return {"error": "Rule ID required."}, 400

    rule = ctx.db.execute("SELECT name, command FROM hooks_rules WHERE id = ?", (rule_id,)).fetchone()
    if not rule:
        return {"error": "Rule not found."}, 404
    if not _is_hook_approved(ctx, rule_id, rule['command']):
        return {"error": "This rule's command has not been approved yet. Click Approve on its card to review and approve its command."}, 403
    job_id = ctx.jobs.submit(
        "execute_rule_task", 
        rule_id=rule_id, 
        rule_name=rule['name'], 
        command=rule['command'],
        job_category="ui_blocking"
    )
    return {"status": "accepted", "job_id": job_id}, 202
@hooks_bp.route('delete', methods=['POST'], audience="human", request_schema=HookIdPayload, docstring="Permanently deletes an automation rule.")
def delete_rule(ctx):
    """Permanently deletes an automation rule."""
    data = ctx.payload or {}
    rule_id = data.get('id')
    if not rule_id:
        return {"error": "Rule ID required."}, 400

    _ensure_hooks_hydrated(ctx)
    ctx.db.delete("hooks_rules", "id", rule_id)
    _attestations.revoke("command", _hook_subject(ctx.workspace_id, rule_id))
    _flush_hooks_to_json(ctx)
    return {"status": "success"}
@hooks_bp.route('logs', methods=['GET'], docstring="Retrieves logs for executed automation rules.")
def get_logs(ctx):
    """Retrieves logs for executed automation rules."""
    try:
        return {"logs": ctx.jobs.get_recent_logs(limit=20)}
    except Exception as e:
        return {"error": str(e)}, 500