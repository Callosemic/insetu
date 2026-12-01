import hashlib
import os
import re
import sys
import shlex
import subprocess
import shutil
import uuid
import time
from pathlib import Path
from typing import TypedDict, Optional
import insetu.core.attestations as _attestations
from insetu.core.sdk import InSetuExtension
from insetu.core.utils_core import InSetuURI, is_extension_enabled

CRONIC_SCHEMA = {
    "cronic_jobs": {
        "id": "TEXT PRIMARY KEY",
        "filepath": "TEXT NOT NULL",
        "schedule": "TEXT NOT NULL",
        "enabled": "INTEGER DEFAULT 1",
        "last_run": "REAL",
        "last_status": "TEXT"
    }
}
cronic_bp = InSetuExtension(
    'cronic',
    __name__,
    title="Cronic Job Manager",
    description="Schedule scripts and executable files as system cron tasks.",
    schema=CRONIC_SCHEMA,
    external_binaries=["crontab"],
)
__depends__ = []

def has_crontab():
    return shutil.which("crontab") is not None


_CRON_SCHEDULE_CHARS_RE = re.compile(r"^[0-9A-Za-z*/,\- ]+$")
_CRON_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


def validate_cron_schedule(schedule) -> Optional[str]:
    """Returns why a schedule cannot go into a crontab, or None. Only five plain fields: a newline or a shell character would add a crontab line or a command of its own."""
    text = str(schedule or "")
    if not _CRON_SCHEDULE_CHARS_RE.match(text) or len(text.split()) != 5:
        return f"{text!r} is not a cron schedule: use five fields separated by spaces, such as '0 * * * *'."
    return None


def _crontab_unsafe_reason(job, abs_path: str, log_file: str) -> Optional[str]:
    """Returns why a job must stay out of the crontab, or None. Checked where the line is written, so a bad row from any source (an old database, a hand-edited schedules.json) is refused too."""
    reason = validate_cron_schedule(job.get("schedule"))
    if reason:
        return reason
    if not _CRON_JOB_ID_RE.match(str(job.get("id") or "")):
        return f"job id {job.get('id')!r} is not a plain identifier."
    if any(ch in path for path in (abs_path, log_file) for ch in ("\n", "\r", "%")):
        return "its script or log path holds a newline or '%', which cron reads as a new line."
    return None


# Put in front of every crontab line: cron runs the script only if it still has the content a person approved, so an
# edit after approval (by anyone, an agent included) stops the job instead of running code nobody reviewed. It runs
# on the interpreter inSetu runs on and holds no '%' (cron reads '%' as a newline).
_RUNTIME_DIGEST_CHECK = (
    "import hashlib,pathlib,sys;"
    "p=pathlib.Path(sys.argv[1]);"
    "ok=p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==sys.argv[2];"
    "ok or open(sys.argv[3],'a').write('cronic: the script changed since it was approved, so it was not run. Approve it again in inSetu.\\n');"
    "sys.exit(0 if ok else 3)"
)


def _script_digest(abs_path: str) -> Optional[str]:
    """SHA-256 of the script as it is on disk now, or None when it cannot be read."""
    try:
        return hashlib.sha256(Path(abs_path).read_bytes()).hexdigest()
    except OSError:
        return None


def _job_subject(workspace_id: str, job_id: str) -> str:
    return f"{workspace_id}|cronic:{job_id}"


def _job_signature(job_id: str, digest: str) -> str:
    """Approval key for one job running one exact script content."""
    return f"{job_id}:{digest}"


def _is_job_approved(ctx, job_id: str, digest: Optional[str]) -> bool:
    """True only when a person approved this job with exactly this script content. A job is never run otherwise."""
    return bool(digest) and _attestations.is_attested("command", _job_subject(ctx.workspace_id, job_id), _job_signature(job_id, digest))


def _approve_job(ctx, job, digest: str):
    """Records a person's approval of the job's script as it is now. Refused (AttestationRefused) when a model or MCP client asks."""
    _attestations.attest(
        "command", _job_subject(ctx.workspace_id, job["id"]), _job_signature(job["id"], digest),
        {"kind": "cronic", "filepath": job["filepath"], "schedule": job["schedule"], "sha256": digest},
    )


def _job_script(ctx, job):
    """(absolute path, current digest) of a job's script, after pending VFS writes land; ("", None) when it cannot be resolved."""
    ctx.sync_vfs_barrier()
    resolved = ctx.resolve_path(job['filepath'])
    abs_path = str(resolved) if resolved else ""
    return abs_path, (_script_digest(abs_path) if abs_path else None)


def _sync_system_crontab(ctx):
    """Rebuilds system crontab entries specifically for the active workspace: only approved jobs, each checked against its approved digest when it runs."""
    if not has_crontab():
        return
    ctx.sync_vfs_barrier()
    jobs = ctx.db.get_all("cronic_jobs")
    crontab_lines = []
    workspace_tag = f"# managed-by-insetu:cronic:{ctx.workspace_id}:"

    # Read existing non-inSetu entries or entries from other workspaces
    current_text = ""
    try:
        current_cron_res = ctx.exec.run(["crontab", "-l"], check=True)
        current_text = current_cron_res.stdout or ""
        for line in current_text.splitlines():
            if workspace_tag not in line:
                crontab_lines.append(line)
    except Exception:
        pass  # Empty or uninitialized crontab

    # Re-inject active jobs for this workspace
    python_bin = sys.executable
    for job in jobs:
        if not job.get('enabled'):
            continue
        resolved = ctx.resolve_path(job['filepath'])
        abs_path = str(resolved) if resolved else ""
        log_file = Path(ctx.paths["artifacts_base"]).joinpath(f"cronic_{job['id']}.log").as_posix()
        reason = _crontab_unsafe_reason(job, abs_path, log_file) if abs_path else "its file path could not be resolved."
        if reason:
            print(f"⚠️ [Cronic] Left job {job.get('id')!r} out of the crontab: {reason}")
            continue
        digest = _script_digest(abs_path)
        if not _is_job_approved(ctx, job['id'], digest):
            print(f"🔒 [Cronic] Left job {job['id']!r} out of the crontab: its script is not approved as it is now. Approve it in Cronic.")
            continue
        ext = Path(abs_path).suffix.lower()
        if ext == '.py':
            cmd = f'{shlex.quote(python_bin)} {shlex.quote(abs_path)}'
        elif ext == '.sh':
            cmd = f'bash {shlex.quote(abs_path)}'
        else:
            cmd = shlex.quote(abs_path)
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)

        check = f"{shlex.quote(python_bin)} -I -c {shlex.quote(_RUNTIME_DIGEST_CHECK)} {shlex.quote(abs_path)} {digest} {shlex.quote(log_file)}"
        cron_entry = f"{job['schedule']} {check} && {cmd} >> {shlex.quote(log_file)} 2>&1 {workspace_tag}{job['id']}"
        crontab_lines.append(cron_entry)
    new_crontab = "\n".join(crontab_lines) + "\n"
    if new_crontab != current_text:
        ctx.exec.run(["crontab", "-"], input=new_crontab, check=True)
@cronic_bp.route('status', methods=['GET'], docstring="Checks if the underlying OS environment supports crontab scheduling.")
def get_status(ctx):
    """Checks if the underlying OS environment supports crontab scheduling."""
    return {"has_crontab": has_crontab()}
def _ensure_cronic_hydrated(ctx):
    count = ctx.db.execute("SELECT count(*) FROM cronic_jobs").fetchone()[0]
    saved = ctx.store.get("schedules.json", "jobs", None)
    if count == 0 and saved:
        for j in saved:
            if j.get("id") and j.get("filepath"):
                norm_j = dict(j)
                fp = norm_j["filepath"]
                norm_j["filepath"] = str(InSetuURI(fp if "://" in fp else f"vfs://{fp.lstrip('/')}"))
                ctx.db.insert_or_replace("cronic_jobs", norm_j)
    elif count > 0:
        ctx.db.heal_uri_column("cronic_jobs", "filepath", "vfs://")
        if saved is None:
            _flush_cronic_to_json(ctx)

def _flush_cronic_to_json(ctx):
    jobs = ctx.db.get_all("cronic_jobs")
    ctx.store.set("schedules.json", "jobs", jobs)
@cronic_bp.route('list', methods=['GET'], docstring="Lists all configured cronic jobs and their current execution status.")
def list_jobs(ctx):
    """Lists all configured cronic jobs and their current execution status."""
    _ensure_cronic_hydrated(ctx)
    jobs = []
    for job in ctx.db.get_all("cronic_jobs"):
        _abs_path, digest = _job_script(ctx, job)
        jobs.append({**dict(job), "script_sha256": digest, "approved": _is_job_approved(ctx, job["id"], digest)})
    return {"jobs": jobs}
class CronicSchedulePayload(TypedDict):
    filepath: str
    schedule: str
@cronic_bp.route('schedule', methods=['POST'], risk="exec", request_schema=CronicSchedulePayload, docstring="Schedules a script file to execute periodically via the system crontab; scheduling approves the script as it is now. Human-only: hidden from MCP and banned in routines.")
def schedule_job(ctx):
    """Schedules a script file to execute periodically via the system crontab."""
    data = ctx.payload or {}
    filepath = str(data.get("filepath") or "").strip()
    schedule = str(data.get("schedule") or "0 * * * *").strip()
    if not filepath or not (filepath.endswith('.py') or filepath.endswith('.sh')):
        return {"error": "Only .py or .sh files can be scheduled."}, 400
    schedule_error = validate_cron_schedule(schedule)
    if schedule_error:
        return {"error": schedule_error}, 400
    _ensure_cronic_hydrated(ctx)
    filepath = str(InSetuURI(filepath))
    job = {"id": f"job_{uuid.uuid4().hex[:8]}", "filepath": filepath, "schedule": schedule, "enabled": 1, "last_status": "pending"}
    _abs_path, digest = _job_script(ctx, job)
    if not digest:
        return {"error": "The script could not be read, so it cannot be approved and scheduled."}, 400
    try:
        _approve_job(ctx, job, digest)
    except _attestations.AttestationRefused as exc:
        return {"error": str(exc)}, 403
    job_id = job["id"]
    ctx.db.insert_or_replace("cronic_jobs", job)

    _flush_cronic_to_json(ctx)
    _sync_system_crontab(ctx)
    return {"status": "success", "job_id": job_id, "script_sha256": digest}
class CronicTogglePayload(TypedDict):
    job_id: str
    enabled: bool
@cronic_bp.route('toggle', methods=['POST'], risk="exec", request_schema=CronicTogglePayload, docstring="Enables or disables an existing scheduled job; enabling approves its script as it is now. Human-only: hidden from MCP and banned in routines.")
def toggle_job(ctx):
    """Enables or disables an existing scheduled job. Enabling approves the script as it is now, as Resume on a card is a person's choice."""
    data = ctx.payload or {}
    job_id = data.get("job_id")
    enabled = 1 if data.get("enabled") else 0

    _ensure_cronic_hydrated(ctx)
    if enabled:
        job = ctx.db.get_by_id("cronic_jobs", job_id)
        if not job:
            return {"error": "Cronic job record not found."}, 404
        _abs_path, digest = _job_script(ctx, job)
        if not digest:
            return {"error": "The script could not be read, so it cannot be approved."}, 400
        try:
            _approve_job(ctx, job, digest)
        except _attestations.AttestationRefused as exc:
            return {"error": str(exc)}, 403
    ctx.db.update("cronic_jobs", {"enabled": enabled}, "id", job_id)
    _flush_cronic_to_json(ctx)
    _sync_system_crontab(ctx)
    return {"status": "success"}
class CronicApprovePayload(TypedDict):
    job_id: str
    script_sha256: str
@cronic_bp.route('approve', methods=['POST'], risk="exec", request_schema=CronicApprovePayload, docstring="Approves a job's script exactly as the person was shown it (its SHA-256); refused if the script changed since. Human-only: hidden from MCP and banned in routines.")
def approve_job(ctx):
    """Approves a job's script as listed on its card. A script that changed since it was listed is refused (409), so a person never approves content they did not see."""
    data = ctx.payload or {}
    job_id = data.get("job_id")
    shown = str(data.get("script_sha256") or "")
    _ensure_cronic_hydrated(ctx)
    job = ctx.db.get_by_id("cronic_jobs", job_id)
    if not job:
        return {"error": "Cronic job record not found."}, 404
    _abs_path, digest = _job_script(ctx, job)
    if not digest or digest != shown:
        return {"error": "This script changed since it was listed. Reload Cronic, review the script and approve it again."}, 409
    try:
        _approve_job(ctx, job, digest)
    except _attestations.AttestationRefused as exc:
        return {"error": str(exc)}, 403
    _sync_system_crontab(ctx)
    return {"status": "success"}
class CronicIdPayload(TypedDict):
    job_id: str
@cronic_bp.route('delete', methods=['POST'], risk="exec", request_schema=CronicIdPayload, docstring="Permanently removes a job from the schedule.")
def delete_job(ctx):
    """Permanently removes a job from the schedule."""
    data = ctx.payload or {}
    job_id = data.get("job_id")

    _ensure_cronic_hydrated(ctx)
    ctx.db.delete("cronic_jobs", "id", job_id)
    _attestations.revoke("command", _job_subject(ctx.workspace_id, str(job_id)))
    _flush_cronic_to_json(ctx)
    _sync_system_crontab(ctx)
    return {"status": "success"}
@cronic_bp.route('logs', methods=['GET'], docstring="Retrieves the recent execution logs for a specified job ID.")
def get_logs(ctx):
    """Retrieves the recent execution logs for a specified job ID."""
    job_id = ctx.payload.get("job_id")
    if not job_id:
        return {"logs": "No job ID supplied."}, 400
    log_file = Path(ctx.paths["artifacts_base"]).joinpath(f"cronic_{job_id}.log").as_posix()
    content = ctx.vfs.read(log_file, is_absolute_artifact=True)
    if content is not None:
        lines = content.splitlines(keepends=True)
        return {"logs": "".join(lines[-100:])}
    return {"logs": "No execution logs recorded yet."}
@cronic_bp.worker("run_manual_task")
def _run_manual_worker(ctx, cronic_job_id: Optional[str] = None, job_id: Optional[str] = None):
    job = ctx.db.get_by_id("cronic_jobs", cronic_job_id)
    if not job:
        raise ValueError("Cronic job record not found.")
    resolved = ctx.resolve_path(job['filepath'])
    if not resolved:
        raise ValueError(f"File path for job '{cronic_job_id}' could not be resolved.")
    abs_path, digest = _job_script(ctx, job)
    if not _is_job_approved(ctx, job['id'], digest):
        raise PermissionError("This script is not approved as it is now. Review it, then press Approve on its card.")
    ext = Path(abs_path).suffix.lower()
    log_file = Path(ctx.paths["artifacts_base"]).joinpath(f"cronic_{job['id']}.log").as_posix()
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)
    if ext == '.py':
        cmd = f'{shlex.quote(sys.executable)} {shlex.quote(abs_path)}'
    else:
        cmd = f'bash {shlex.quote(abs_path)}'

    # Route output streams directly to the log file at the OS level
    full_cmd = f"{cmd} >> {shlex.quote(log_file)} 2>&1"

    log_content = ctx.vfs.read(log_file, is_absolute_artifact=True) or ""
    log_content += f"\n--- Manual Run Dispatched [{time.ctime()}] ---\n"
    ctx.vfs.save(log_file, log_content, data={"is_absolute_artifact": True, "ignore_ledger": True})
    ctx.sync_vfs_barrier()
    ctx.db.update("cronic_jobs", {"last_run": time.time(), "last_status": "dispatched"}, "id", job['id'])

    # Fire and forget into the OS background, instantly releasing the inSetu worker thread
    ctx.exec.popen(full_cmd, shell=True, start_new_session=(os.name == 'posix'))

    return {"message": "Job dispatched to OS background."}
@cronic_bp.route('run_now', methods=['POST'], risk="exec", request_schema=CronicIdPayload, docstring="Manually dispatches a cronic job to run immediately in the background.")
def run_now(ctx):
    """Manually dispatches a cronic job to run immediately in the background."""
    data = ctx.payload or {}
    job_id = ctx.jobs.submit("run_manual_task", cronic_job_id=data.get("job_id"), job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@cronic_bp.worker("kill_task")
def _kill_task_worker(ctx, cronic_job_id: Optional[str] = None, job_id: Optional[str] = None):
    job = ctx.db.get_by_id("cronic_jobs", cronic_job_id)
    if not job:
        raise ValueError("Cronic job record not found.")
    resolved = ctx.resolve_path(job['filepath'])
    if not resolved:
        raise ValueError(f"File path for job '{cronic_job_id}' could not be resolved.")
    abs_path = str(resolved)
    # Issue a SIGTERM to any process executing this exact script path (pkill -f takes a regex; no shell)
    res = ctx.exec.run(["pkill", "-f", re.escape(str(abs_path))])
    ctx.db.update("cronic_jobs", {"last_status": "terminated"}, "id", job['id'])
    log_file = Path(ctx.paths["artifacts_base"]).joinpath(f"cronic_{job['id']}.log").as_posix()
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    log_content = ctx.vfs.read(log_file, is_absolute_artifact=True) or ""
    log_content += f"\n--- Job Terminated Manually [{time.ctime()}] ---\n"
    ctx.vfs.save(log_file, log_content, data={"is_absolute_artifact": True, "ignore_ledger": True})
    ctx.sync_vfs_barrier()

    # pkill returns 0 if it successfully killed something, 1 if nothing matched
    if res.returncode == 0:
        return {"message": "Termination signal sent to running processes."}
    else:
        return {"message": "No active processes found for this job."}
@cronic_bp.route('kill', methods=['POST'], risk="exec", request_schema=CronicIdPayload, docstring="Terminates any currently running processes executing the specified cronic job script.")
def kill_job(ctx):
    """Terminates any currently running processes executing the specified cronic job script."""
    data = ctx.payload or {}
    job_id = ctx.jobs.submit("kill_task", cronic_job_id=data.get("job_id"), job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@cronic_bp.worker("sweep_logs_task")
def _sweep_logs_worker(ctx):
    """Garbage collect logs older than 30 days."""
    log_dir = ctx.paths.get("artifacts_base")
    if not log_dir or not Path(log_dir).exists():
        return "No logs to sweep."

    cutoff = time.time() - (30 * 86400)
    count = 0
    for f_path_obj in Path(log_dir).glob("cronic_*.log"):
        if f_path_obj.stat().st_mtime < cutoff:
            try:
                ctx.vfs.delete(f_path_obj.as_posix(), data={"is_absolute_artifact": True, "ignore_ledger": True})
                count += 1
            except Exception:
                pass
    return f"Swept {count} old log files."
@cronic_bp.on('topology_boot_complete')
def cronic_workspace_boot(workspace_id=None, **kwargs):
    if not workspace_id or not has_crontab():
        return

    try:
        if not is_extension_enabled("cronic", workspace_id):
            return
        ctx = cronic_bp.get_context(workspace_id)
        _ensure_cronic_hydrated(ctx)
        # 1. Schedule the background log sweeper (Runs once every 24 hours)
        job_id = f"cronic_sweep_{workspace_id}"
        ctx.jobs.schedule("sweep_logs_task", interval_ms=86400000, jitter_ms=3600000, job_id=job_id)

        # 2. Heal state drift & reconstruct missing jobs from system crontab
        try:
            res = ctx.exec.run(["crontab", "-l"], check=True)
            current_cron = res.stdout
        except Exception:
            current_cron = ""

        workspace_tag = f"# managed-by-insetu:cronic:{workspace_id}:"
        active_cron_jobs = {}

        ws_root = ctx.paths["workspace_root"]

        for line in current_cron.splitlines():
            if workspace_tag in line:
                parts = line.split(workspace_tag)
                if len(parts) > 1:
                    c_job_id = parts[1].strip()
                    cron_expr_and_cmd = parts[0].strip()

                    match = re.match(r'^((?:[^\s]+\s+){5})(.*?)(?:\s*>>.*)?$', cron_expr_and_cmd)
                    if match:
                        schedule = match.group(1).strip()
                        cmd = match.group(2).strip()
                        try:
                            # Reads both the old "double-quoted" lines and shlex-quoted ones
                            abs_fp = shlex.split(cmd)[-1] if cmd else ""
                        except ValueError:
                            abs_fp = ""
                        rel_fp = Path(abs_fp).relative_to(ws_root).as_posix() if abs_fp.startswith(ws_root) else abs_fp
                        canon_fp = rel_fp if "://" in rel_fp else f"vfs://{rel_fp.lstrip('/')}"
                        active_cron_jobs[c_job_id] = (schedule, str(InSetuURI(canon_fp)))

        existing_jobs = {j['id']: j for j in ctx.db.get_all("cronic_jobs")}

        reconstructed = 0
        for c_job_id, (sched, rel_fp) in active_cron_jobs.items():
            if c_job_id not in existing_jobs:
                ctx.db.insert_or_replace("cronic_jobs", {
                    "id": c_job_id,
                    "filepath": rel_fp,
                    "schedule": sched,
                    "enabled": 1,
                    "last_status": "reconstructed"
                })
                reconstructed += 1
            elif existing_jobs[c_job_id]['enabled'] == 0:
                ctx.db.update("cronic_jobs", {"enabled": 1}, "id", c_job_id)

        drift_healed = 0
        for j_id, job in existing_jobs.items():
            if job['enabled'] == 1 and j_id not in active_cron_jobs:
                ctx.db.update("cronic_jobs", {"enabled": 0}, "id", j_id)
                drift_healed += 1

        if reconstructed > 0 or drift_healed > 0:
            print(f"⏰ [Cronic] Sync complete: Reconstructed {reconstructed} missing jobs and healed {drift_healed} orphaned jobs.")
        # Rewrite this workspace's lines so each carries the approved-digest check; lines from before approvals
        # existed, or for scripts nobody approved as they are now, leave the crontab here.
        _sync_system_crontab(ctx)
    except Exception as e:
        print(f"⚠️ [Cronic] Boot hook failed: {e}")