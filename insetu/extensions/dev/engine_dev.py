import functools
import os
import sys
import time
from pathlib import Path
from typing import TypedDict, Optional
from insetu.core.sdk import InSetuExtension, ExtensionContext, get_current_origin
from insetu.core.utils_core import InSetuURI, execute_binary, resolve_system_artifact_path

__depends__ = []

# 1. Define the Extension and Telemetry Schema
dev_bp = InSetuExtension(
    'dev',
    __name__,
    title="Developer Dashboard",
    description="System telemetry and diagnostic dashboard.",
    schema={
        'file_telemetry': {
            'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
            'filepath': 'TEXT',
            'operation': 'TEXT',
            'timestamp': 'REAL'
        },
        'bridge_errors': {
            'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
            'filepath': 'TEXT',
            'error_type': 'TEXT',
            'details': 'TEXT',
            'file_content': 'TEXT',
            'patch_payload': 'TEXT',
            'timestamp': 'REAL'
        },
        'system_errors': {
            'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
            'source': 'TEXT',
            'error_type': 'TEXT',
            'message': 'TEXT',
            'traceback': 'TEXT',
            'payload': 'TEXT',
            'timestamp': 'REAL'
        }
},
    enable_requires_restart=True,
)
# Dev mode switches on only with a restart: workspaces whose boot ran with dev enabled, in this process.
_DEV_ENABLED_AT_BOOT = set()
CLIENT_ERRORS_PER_MINUTE = 60
SYSTEM_ERRORS_ROW_CAP = 2000


@dev_bp.on('workspace_boot')
def record_dev_enabled_at_boot(ctx, workspace_id=None, **kwargs):
    """Runs only where dev is enabled at boot: the event bus skips extensions a workspace has not enabled."""
    _DEV_ENABLED_AT_BOOT.add(workspace_id or ctx.workspace_id)


def _requires_boot_enablement(view):
    """Denies a dev route unless dev was enabled when the workspace booted, and always for the public origin."""
    @functools.wraps(view)
    def gated(ctx, *args, **kwargs):
        if get_current_origin() == "public":
            return {"error": "403 Forbidden: dev routes never serve the public origin."}, 403
        if ctx.workspace_id not in _DEV_ENABLED_AT_BOOT:
            return {"error": "403 Forbidden: the dev extension was enabled after this workspace booted. Restart inSetu to turn it on."}, 403
        return view(ctx, *args, **kwargs)
    return gated
# 2. Intercept Ecosystem Hooks
@dev_bp.on('vfs_mutated')
def log_vfs_telemetry(ctx, mutations=None, workspace_id="default", **kwargs):
    if not mutations: return
    try:
        conn = ctx.db
        now = time.time()
        insert_data = []
        for m in mutations:
            if not m.get("ignore_ledger") and m.get("filepath"):
                uri = InSetuURI(m.get("filepath"))
                if uri.scheme == 'vfs':
                    insert_data.append((str(uri), m.get("operation"), now))

        if insert_data:
            conn.executemany(
                "INSERT INTO file_telemetry (filepath, operation, timestamp) VALUES (?, ?, ?)",
                insert_data
            )
            conn.commit()
    except Exception as e:
        print(f"⚠️ [Dev Dash] Failed to log VFS telemetry: {e}")
@dev_bp.on('bridge_error')
def log_bridge_error(ctx, filepath=None, error_type=None, details=None, file_content=None, patch_payload=None, workspace_id="default", **kwargs):
    if not filepath: return
    try:
        conn = ctx.db
        conn.execute(
            "INSERT INTO bridge_errors (filepath, error_type, details, file_content, patch_payload, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            (
                filepath,
                error_type,
                ctx.scrub_secrets(details),
                ctx.scrub_secrets(file_content),
                ctx.scrub_secrets(patch_payload),
                time.time(),
            )
        )
        conn.commit()
    except Exception as e:
        print(f"⚠️ [Dev Dash] Failed to log bridge error: {e}")
@dev_bp.on('system_error')
def log_system_error(ctx, source="unknown", error_type="Exception", message="", traceback="", payload="", workspace_id="default", **kwargs):
    try:
        conn = ctx.db
        conn.execute(
            "INSERT INTO system_errors (source, error_type, message, traceback, payload, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            (
                source,
                error_type,
                ctx.scrub_secrets(message),
                ctx.scrub_secrets(traceback),
                ctx.scrub_secrets(payload),
                time.time(),
            )
        )
        conn.commit()
    except Exception as e:
        print(f"⚠️ [Dev Dash] Failed to log system error: {e}")

# 3. Rest Route for Metric Aggregation
class CmdExecPayload(TypedDict, total=False):
    command: str
    cwd: Optional[str]
    timeout: Optional[int]

class CmdExecResponse(TypedDict):
    exit_code: int
    stdout: str
    stderr: str
@dev_bp.route('exec', methods=['POST'], request_schema=CmdExecPayload, response_schema=CmdExecResponse, mcp_expose=False, docstring="Executes an arbitrary shell command in the workspace for testing and verification. Hidden from MCP and banned in routines until S5 sets per-surface policy.")
@_requires_boot_enablement
def api_dev_exec(ctx):
    """Executes an arbitrary shell command within the workspace sandbox for testing and verification."""
    data = ctx.payload or {}
    cmd = str(data.get("command") or "").strip()
    if not cmd:
        return {"error": "Command string is required."}, 400

    timeout = min(int(data.get("timeout", 30)), 120)
    cwd = data.get("cwd")

    try:
        res = ctx.exec.run(cmd, shell=True, cwd=cwd, timeout=timeout)
        return {
            "exit_code": res.returncode,
            "stdout": res.stdout or "",
            "stderr": res.stderr or ""
        }
    except Exception as e:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": str(e)
        }, 500
@dev_bp.route('metrics', methods=['GET'], docstring="Retrieves system telemetry metrics, including file thrashing limits and bridge errors.")
@_requires_boot_enablement
def get_dev_metrics(ctx):
    """Retrieves system telemetry metrics, including file thrashing limits and bridge errors."""
    now = time.time()
    cutoff = now - 3600  
    # Fetch all telemetry in the last hour from the correct workers ledger
    w_conn = ctx.get_db("workers")
    raw_telemetry = w_conn.execute("SELECT filepath, timestamp FROM vfs_event_log WHERE timestamp >= ?", (cutoff,)).fetchall()

    file_buckets = {}
    for row in raw_telemetry:
        fp = row['filepath']
        ts = row['timestamp']
        if fp not in file_buckets:
            file_buckets[fp] = [0] * 60

        # Distribute into 60 rolling 1-minute buckets (Index 59 = Current Minute)
        minute_idx = 59 - int((now - ts) / 60)
        if 0 <= minute_idx < 60:
            file_buckets[fp][minute_idx] += 1

    thrashing_data = []
    for fp, buckets in file_buckets.items():
        peak = max(buckets)
        # Redefined Thrashing: >= 3 mutations in a single minute
        if peak >= 3:
            thrashing_data.append({
                "filepath": fp,
                "total_mutations": sum(buckets),
                "peak_mutations": peak,
                "history": buckets
            })

    thrashing_data.sort(key=lambda x: x['peak_mutations'], reverse=True)
    # Previews only: the full content and patch stay in bridge_errors (dev SQL panel), so the list stays small.
    error_rows = ctx.db.execute("""
        SELECT
            GROUP_CONCAT(DISTINCT filepath) as filepath,
            error_type,
            substr(MAX(details), 1, 4000) as details,
            substr(MAX(file_content), 1, 4000) as file_content,
            length(MAX(file_content)) as file_content_length,
            substr(patch_payload, 1, 4000) as patch_payload,
            length(patch_payload) as patch_payload_length,
            MAX(timestamp) as timestamp,
            COUNT(*) as attempt_count
        FROM bridge_errors
        GROUP BY patch_payload, error_type
        ORDER BY timestamp DESC
        LIMIT 50
    """).fetchall()

    system_error_rows = ctx.db.execute("""
        SELECT source, error_type, message, traceback, payload, timestamp
        FROM system_errors
        ORDER BY timestamp DESC
        LIMIT 50
    """).fetchall()
    return {
        "thrashing": thrashing_data,
        "bridge_errors": [dict(r) for r in error_rows],
        "system_errors": [dict(r) for r in system_error_rows]
    }
@dev_bp.route('sql/databases', methods=['GET'], docstring="Lists all available SQLite databases within the tenant cache/db directory.")
@_requires_boot_enablement
def list_sql_databases(ctx):
    """Lists all available SQLite databases within the tenant cache/db directory."""
    db_dir = Path(ctx.paths['control_dir']).joinpath("cache", "db")
    dbs = []
    if db_dir.exists() and db_dir.is_dir():
        for p in db_dir.glob("*.db"):
            dbs.append(p.stem)
    return {"databases": sorted(list(set(dbs)))}
class SqlQueryPayload(TypedDict, total=False):
    db_name: str
    query: str


# SQLite authorizer codes from sqlite3.h (stable C API). Numbers, not the sqlite3 module: only akasa's db.py imports it.
_SQLITE_OK, _SQLITE_DENY = 0, 1
_SQLITE_PRAGMA, _SQLITE_READ, _SQLITE_SELECT, _SQLITE_FUNCTION, _SQLITE_RECURSIVE = 19, 20, 21, 31, 33
_READ_ONLY_ACTIONS = frozenset({_SQLITE_READ, _SQLITE_SELECT, _SQLITE_FUNCTION, _SQLITE_RECURSIVE})
# Pragmas that take a table or index name and only report on it: allowed with their argument.
_REPORTING_PRAGMAS = frozenset({
    "table_info", "table_xinfo", "index_list", "index_info", "index_xinfo", "foreign_key_list", "integrity_check", "quick_check",
})
# Pragmas that report when read but change the database when given a value: allowed only bare.
_SETTING_PRAGMAS_READ_BARE = frozenset({
    "table_list", "database_list", "collation_list", "function_list", "pragma_list", "compile_options", "page_count",
    "page_size", "freelist_count", "user_version", "schema_version", "journal_mode",
})


def _read_only_authorizer(action, arg1, arg2, _db_name, _trigger):
    """Allows reads only: SELECT, reading columns, functions, recursive CTEs, and pragmas that report without changing anything."""
    if action in _READ_ONLY_ACTIONS:
        return _SQLITE_OK
    if action == _SQLITE_PRAGMA:
        name = str(arg1 or "").lower()
        if name in _REPORTING_PRAGMAS or (arg2 is None and name in _SETTING_PRAGMAS_READ_BARE):
            return _SQLITE_OK
    return _SQLITE_DENY


@dev_bp.route('sql/query', methods=['POST'], risk="exec", request_schema=SqlQueryPayload, docstring="Runs one read-only SQL statement against an existing workspace database and returns its rows; writes are refused. Human-only: hidden from MCP and banned in routines.")
@_requires_boot_enablement
def execute_sql_query(ctx):
    """Runs one read-only statement against an existing workspace database. Writes, schema changes, ATTACH and setting pragmas are refused (query_only plus an authorizer), and a database that does not exist is not created."""
    data = ctx.payload or {}
    db_name = str(data.get("db_name") or "workers").strip()
    query = str(data.get("query") or "").strip()
    if not query:
        return {"error": "SQL query string is required."}, 400
    clean_db_name = Path(db_name).stem or "workers"
    if not Path(ctx.paths['control_dir']).joinpath("cache", "db", f"{clean_db_name}.db").is_file():
        return {"status": "error", "database": clean_db_name, "error": f"No database named '{clean_db_name}' in this workspace."}, 404

    conn = ctx.get_db(clean_db_name)
    # The gate lets cleanup run: on Python 3.10, set_authorizer(None) leaves an authorizer that refuses everything.
    gate = {"open": False}
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(lambda *args: _SQLITE_OK if gate["open"] else _read_only_authorizer(*args))
    try:
        t0 = time.time()
        cursor = conn.execute(query)
        columns = [col[0] for col in cursor.description] if cursor.description else []
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        elapsed_ms = round((time.time() - t0) * 1000, 2)
    except Exception as e:
        message = str(e)
        if any(marker in message for marker in ("not authorized", "authorization denied", "readonly")):
            message = f"The SQL console is read-only: {message}"
        return {"status": "error", "database": clean_db_name, "error": message}, 400
    finally:
        # The connection is this thread's pooled one: hand it back writable. Before 3.11 the opened gate stays as an
        # allow-everything authorizer until the next query replaces it.
        gate["open"] = True
        conn.execute("PRAGMA query_only = OFF")
        if sys.version_info >= (3, 11):
            conn.set_authorizer(None)
    return {
        "status": "success",
        "database": clean_db_name,
        "type": "select",
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "elapsed_ms": elapsed_ms
    }
@dev_bp.route('logs', methods=['GET'], docstring="Retrieves the systemd journal logs for the background backend daemon.")
@_requires_boot_enablement
def get_backend_logs(ctx):
    """Retrieves the systemd journal logs for the background backend daemon."""
    try:
        # Query the systemd journal for the user service if running in background
        res = execute_binary(
            ["journalctl", "--user", "-u", "insetu.service", "-n", "200", "--no-pager"], 
            capture_output=True, text=True, timeout=5
        )
        if res.returncode == 0 and res.stdout.strip():
            return {"status": "success", "logs": res.stdout.strip()}
        else:
            return {
                "status": "success", 
                "logs": "No systemd logs found for 'insetu.service'.\nIf you are running via 'insetu serve' directly in your terminal, the logs will print there instead."
            }
    except Exception as e:
        return {"status": "error", "logs": f"Failed to fetch logs: {str(e)}"}
@dev_bp.worker("download_boot_logs_task")
def download_boot_logs_worker(ctx):
    ctx.jobs.update_progress("Extracting current invocation systemd logs...")
    try:
        # 1. Retrieve the unique InvocationID for the current service run
        inv_res = execute_binary(
            ["systemctl", "--user", "show", "-p", "InvocationID", "--value", "insetu.service"],
            capture_output=True, text=True, timeout=5
        )
        inv_id = inv_res.stdout.strip()

        # 2. Filter journalctl strictly by InvocationID if available
        if inv_id and inv_id != "00000000000000000000000000000000":
            cmd = ["journalctl", "--user", f"_SYSTEMD_INVOCATION_ID={inv_id}", "--no-pager"]
        else:
            cmd = ["journalctl", "--user", "-u", "insetu.service", "-n", "5000", "--no-pager"]

        res = execute_binary(
            cmd, capture_output=True, text=True, timeout=15
        )
        log_content = res.stdout.strip() if (res.returncode == 0 and res.stdout.strip()) else "No systemd logs found for current invocation of 'insetu.service'."
    except Exception as e:
        log_content = f"Failed to extract invocation logs: {str(e)}"

    out_file = f"ctx://contexts/insetu_boot_log_{int(time.time())}.txt"
    ctx.vfs.save(out_file, log_content, data={"ignore_ledger": True})
    abs_out_path = resolve_system_artifact_path(out_file, ctx.workspace_id)
    ctx.jobs.register_ephemeral(abs_out_path, ttl_seconds=3600, owner="dev_logs")
    return {
        "message": "Invocation logs exported successfully.",
        "artifact": {
            "file": out_file,
            "url": f"/api/{ctx.workspace_id}/fs/fetch?file={out_file}&download=1"
        }
    }
class ClientErrorPayload(TypedDict, total=False):
    source: str
    error_type: str
    message: str
    traceback: str
    payload: str


@dev_bp.route('client_error', methods=['POST'], request_schema=ClientErrorPayload, mcp_expose=False, docstring="[sync] Records an uncaught frontend JavaScript exception or unhandled promise rejection in system_errors.")
@_requires_boot_enablement
def api_dev_client_error(ctx):
    """Records a client-side JavaScript error into the system_errors ledger for mobile debugging."""
    data = ctx.payload or {}
    source = str(data.get("source") or "Browser:JS").strip()[:120]
    error_type = str(data.get("error_type") or "JSError").strip()[:120]
    message = str(data.get("message") or "").strip()[:4000]
    tb = str(data.get("traceback") or "").strip()[:8000]
    payload_str = str(data.get("payload") or "").strip()[:4000]
    if not message:
        return {"status": "skipped"}, 200
    recent = ctx.db.execute(
        "SELECT COUNT(*) FROM system_errors WHERE source LIKE 'Browser:%' AND timestamp >= ?",
        (time.time() - 60,),
    ).fetchone()[0]
    if recent >= CLIENT_ERRORS_PER_MINUTE:
        return {"status": "throttled"}, 200
    log_system_error(ctx, source=source, error_type=error_type, message=message, traceback=tb, payload=payload_str)
    return {"status": "success"}


class DownloadLogsPayload(TypedDict, total=False):
    pass

@dev_bp.route('logs/download', methods=['POST'], request_schema=DownloadLogsPayload, docstring="Exports the current backend daemon invocation logs to a downloadable text file.")
@_requires_boot_enablement
def api_download_logs(ctx):
    """Exports the current backend daemon invocation logs to a downloadable text file."""
    job_id = ctx.jobs.submit("download_boot_logs_task", job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
# 4. Background Garbage Collection
@dev_bp.worker("sweep_telemetry")
def sweep_telemetry_worker(ctx):
    # Retain 2 hours of telemetry to support the 1-hour dashboard window
    cutoff = time.time() - 7200
    ctx.db.execute("DELETE FROM file_telemetry WHERE timestamp < ?", (cutoff,))
    # Retain bridge errors for up to 7 days for LLM analysis context
    week_cutoff = time.time() - (86400 * 7)
    ctx.db.execute("DELETE FROM bridge_errors WHERE timestamp < ?", (week_cutoff,))
    ctx.db.execute("DELETE FROM system_errors WHERE timestamp < ?", (week_cutoff,))
    ctx.db.execute(
        "DELETE FROM system_errors WHERE id NOT IN (SELECT id FROM system_errors ORDER BY id DESC LIMIT ?)",
        (SYSTEM_ERRORS_ROW_CAP,),
    )

    ctx.db.commit()
    return "Telemetry swept."
@dev_bp.on('topology_boot_complete')
def init_dev_workers(ctx, workspace_id=None, **kwargs):
    try:
        ctx.jobs.schedule("sweep_telemetry", interval_ms=60000, job_id="dev_telemetry_sweeper")
    except Exception:
        pass