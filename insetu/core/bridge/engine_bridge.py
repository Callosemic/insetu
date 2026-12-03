import hashlib, json, re, time, traceback, uuid, zlib
from typing import Any, Dict, List, Literal, Optional, Tuple, TypedDict, Union
from insetu.core.sdk import InSetuExtension
from insetu.core.system.security_io import approve_command
from insetu.core.utils_core import InSetuURI, compute_vfs_sha256, get_sister_repos, get_workspace_physics
from insetu.core.languages import format_interleaved_file_diff
from .parser import LEDGER_CHUNK_TYPES, parse_blocks, serialize_block_chunk, serialize_blocks_to_yomama as _serialize_blocks_to_yomama
from .bridge_fuzzy import apply_block_in_memory, apply_json_patch_in_memory, apply_textedit_in_memory
from .bridge_window import extract_windowed_buffer_context as _extract_windowed_buffer_context
from .bridge_vfs import execute_bridge_sync, process_sync_transaction, validate_buffer_syntax as _validate_buffer_syntax
from .bridge_ast import generate_commit_message_from_ledger
from insetu.core.prompts.engine_prompts import resolve_prompt_text
from .bridge_telemetry import BRIDGE_HEAL_ORIGIN_PREFIX, build_session_telemetry_zip_payload, compile_ai_telemetry_context, log_bridge_heal_audit, validate_bridge_session_id
from .bridge_test import run_repo_test_diagnostics
from insetu.core.llm.llm_telemetry import get_active_telemetry_session_id, telemetry_session_scope

BRIDGE_HEALER_SYSTEM_PROMPT = "You are the inSetu Fast-Tier Yomama Patch Healer. Preceding patches (0 .. n-1) have already been applied to the file buffer provided. Output ONLY the repaired Yomama patch block ('<<<<<<< FILE:' / '<<<<<<< SEARCH' / '=======' / '>>>>>>> REPLACE') that applies cleanly on top of the provided n-1 buffer."

BRIDGE_SCHEMA = {
    "bridge_ledger": {
        "patch_id": "TEXT PRIMARY KEY", "transaction_id": "TEXT", "session_id": "TEXT DEFAULT ''",
        "repo": "TEXT", "filepath": "TEXT",
        "search_block": "TEXT", "replace_block": "TEXT", "post_patch_hash": "TEXT",
        "is_snapshot": "INTEGER DEFAULT 0", "compressed_state": "BLOB", "timestamp": "REAL",
        "ttl_expires_at": "REAL", "patch_count": "INTEGER DEFAULT 1", "chunks_json": "TEXT",
    },
    "bridge_heal_audit": {
        "heal_id": "TEXT PRIMARY KEY", "timestamp": "REAL", "transaction_id": "TEXT",
        "session_id": "TEXT DEFAULT ''", "filepath": "TEXT",
        "cell_id": "TEXT", "pass_number": "INTEGER DEFAULT 1", "failure_type": "TEXT",
        "original_error": "TEXT", "original_block": "TEXT", "windowed_context_sent": "TEXT",
        "instructions_sent": "TEXT", "healer_raw_output": "TEXT", "healed_block": "TEXT",
        "verification_status": "TEXT", "verification_error": "TEXT", "model": "TEXT", "latency_ms": "INTEGER DEFAULT 0",
    },
}

bridge_bp = InSetuExtension("bridge", __name__, title="Sync Bridge", description="Yomama Patch Protocol and AST Validation Engine.", schema=BRIDGE_SCHEMA, core=True)
__depends__ = ["topology", "cartographer"]

class BridgeLedgerRecord(TypedDict):
    patch_id: str; transaction_id: str; repo: str; filepath: str; search_block: str; replace_block: str
    post_patch_hash: str; is_snapshot: int; timestamp: float; ttl_expires_at: float; patch_count: int; chunks_json: str

class BridgeHistoryResponse(TypedDict):
    history: List[BridgeLedgerRecord]

# 2. REST API Routes (Formerly in routes_bridge.py)
@bridge_bp.route('history', methods=['GET'], response_schema=BridgeHistoryResponse, docstring="Returns up to 100 historical patch and transaction receipts from the bridge ledger.")
def bridge_history(ctx):
    """Phase C: Returns the ephemeral ledger history for the UI."""
    # Explicitly exclude the 'compressed_state' BLOB to prevent JSON serialization crashes
    records = ctx.db.execute("SELECT patch_id, transaction_id, repo, filepath, search_block, replace_block, post_patch_hash, is_snapshot, timestamp, ttl_expires_at, patch_count, chunks_json FROM bridge_ledger ORDER BY timestamp DESC LIMIT 100").fetchall()
    return {"history": [dict(r) for r in records]}
def _replay_ledger_chunks_in_memory(filepath: str, base_content: Optional[str], patch_rows: List[Any]) -> Optional[str]:
    """
    Single Source of Truth forward-replay engine for bridge_ledger records.
    Operates over Optional[str] buffer states (None = file absent on disk, "" = 0-byte file, str = content)
    and replays exact, regex, textedit, json_patch, relocate, rename, and delete_file chunks deterministically.
    """
    content: Optional[str] = base_content
    for p in (patch_rows or []):
        chunks = []
        raw_chunks_json = p["chunks_json"] if isinstance(p, dict) or hasattr(p, "__getitem__") else None
        if raw_chunks_json:
            try:
                chunks = json.loads(raw_chunks_json)
            except Exception:
                pass
        if not chunks:
            chunks = [{"search": p["search_block"], "replace": p["replace_block"]}]
        for block in chunks:
            b_type = block.get("type", "exact")
            if b_type not in LEDGER_CHUNK_TYPES:
                raise ValueError(f"Unknown ledger chunk type '{b_type}'. Expected one of {sorted(LEDGER_CHUNK_TYPES)}.")
            if b_type == "delete_file":
                content = None
            elif b_type in ("relocate", "rename", "move_file", "archive_file", "revert"):
                if block.get("replace") is not None:
                    content = block["replace"]
            elif b_type == "textedit":
                ok, new_content, _ = apply_textedit_in_memory(content or "", block, silent=True)
                if ok:
                    content = new_content
            elif b_type == "json_patch":
                if block.get("patch_body"):
                    ok, new_content, _ = apply_json_patch_in_memory(filepath, content or "", block, silent=True)
                    if ok:
                        content = new_content
                elif block.get("replace") is not None:
                    content = block["replace"]
            else:
                ok, new_content, _ = apply_block_in_memory(content or "", block, silent=True)
                if ok:
                    content = new_content
    return content


class BridgeRevertPayload(TypedDict, total=False):
    patch_id: str
    transaction_id: str
    target_state: Literal['initial', 'final']

@bridge_bp.route('revert', methods=['POST'], request_schema=BridgeRevertPayload, docstring="Reverts a single patch or entire transaction to a specific state ('initial' or 'final').")
def bridge_revert(ctx):
    """Phase 5: Forward-replay reversion. Handles both single-file and multi-file atomic transactions."""
    data = ctx.payload or {}
    patch_id = data.get("patch_id")
    transaction_id = data.get("transaction_id")
    if not patch_id and not transaction_id: 
        return {"error": "patch_id or transaction_id required"}, 400

    targets = []
    if patch_id:
        record = ctx.db.execute("SELECT * FROM bridge_ledger WHERE patch_id=?", (patch_id,)).fetchone()
        if not record: return {"error": "Patch not found"}, 404
        targets.append(record)
    else:
        records = ctx.db.execute("SELECT * FROM bridge_ledger WHERE transaction_id=?", (transaction_id,)).fetchall()
        if not records: return {"error": "Transaction not found"}, 404
        seen = set()
        for r in records:
            if r['filepath'] not in seen:
                targets.append(r)
                seen.add(r['filepath'])
    new_tx_id = f"tx_rev_{uuid.uuid4().hex[:8]}"
    reverted_count = 0
    with ctx.vfs as vfs:
        target_state = data.get("target_state", "final")
        is_initial = target_state == "initial"

        for target in targets:
            filepath = target['filepath']
            target_ts = target['timestamp']
            # 1. Find nearest preceding snapshot
            # Always use '<=' because the target transaction itself may contain the pre-patch snapshot.
            snap = ctx.db.execute("SELECT timestamp, compressed_state FROM bridge_ledger WHERE filepath=? AND is_snapshot=1 AND timestamp <= ? ORDER BY timestamp DESC LIMIT 1", (filepath, target_ts)).fetchone()

            if snap is not None:
                base_state: Optional[str] = (
                    zlib.decompress(snap['compressed_state']).decode('utf-8')
                    if snap['compressed_state'] is not None else None
                )
                start_ts = snap['timestamp']
            else:
                base_state = None
                start_ts = 0

            # 2. Replay patches forward in memory via unified SSOT helper (None = absent, "" = 0-byte, str = content)
            patch_op = "<" if is_initial else "<="
            patches = ctx.db.execute(f"SELECT search_block, replace_block, chunks_json FROM bridge_ledger WHERE filepath=? AND timestamp >= ? AND timestamp {patch_op} ? ORDER BY timestamp ASC", (filepath, start_ts, target_ts)).fetchall()
            content = _replay_ledger_chunks_in_memory(filepath, base_state, patches)

            # 3. Snapshot current state and save reconstructed state as a new transaction
            raw_on_disk = vfs.read(filepath)
            current_on_disk = raw_on_disk or ""
            if content is None:
                if raw_on_disk is None:
                    continue
                compressed_state = zlib.compress(raw_on_disk.encode('utf-8'))
                new_patch_id = f"ptc_{uuid.uuid4().hex[:12]}"
                uri = InSetuURI(filepath)
                repo = uri.repo if uri.repo else (uri.path.partition('/')[0] if '/' in uri.path else "")
                del_chunks_json = json.dumps([{"type": "delete_file", "search": raw_on_disk, "replace": ""}])
                active_sid = get_active_telemetry_session_id(ctx.workspace_id)
                ctx.db.execute('''
                    INSERT INTO bridge_ledger (patch_id, transaction_id, session_id, repo, filepath, search_block, replace_block, post_patch_hash, is_snapshot, compressed_state, timestamp, ttl_expires_at, patch_count, chunks_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (new_patch_id, new_tx_id, active_sid, repo, filepath, f"<<<<<<< REVERT DELETE {target['transaction_id']}", "", "", 1, compressed_state, time.time(), time.time() + 172800.0, 1, del_chunks_json))
                vfs.delete(filepath)
                reverted_count += 1
                continue

            if raw_on_disk is not None and raw_on_disk == content:
                continue
            compressed_state = zlib.compress(raw_on_disk.encode('utf-8')) if raw_on_disk is not None else None
            post_patch_hash = compute_vfs_sha256(content)
            new_patch_id = f"ptc_{uuid.uuid4().hex[:12]}"

            uri = InSetuURI(filepath)
            repo = uri.repo if uri.repo else (uri.path.partition('/')[0] if '/' in uri.path else "")
            rev_chunks_json = json.dumps([{"type": "revert", "search": current_on_disk, "replace": content}])

            active_sid = get_active_telemetry_session_id(ctx.workspace_id)
            ctx.db.execute('''
                INSERT INTO bridge_ledger (patch_id, transaction_id, session_id, repo, filepath, search_block, replace_block, post_patch_hash, is_snapshot, compressed_state, timestamp, ttl_expires_at, patch_count, chunks_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (new_patch_id, new_tx_id, active_sid, repo, filepath, f"<<<<<<< REVERT TO {target['transaction_id']}", content, post_patch_hash, 1, compressed_state, time.time(), time.time() + 172800.0, 1, rev_chunks_json))

            vfs.save(filepath, content)
            reverted_count += 1
        ctx.db.commit()
    return {"status": "success", "message": f"Atomic revert complete. Reverted {reverted_count} file(s)."}
class PatchResolution(TypedDict, total=False):
    selected_uri: str
    approved_gate: str
    allow_deep_search: bool
class BridgeSyncPayload(TypedDict, total=False):
    text: str; active_files: List[str]; dry_run: bool; pinned_repos: List[str]; allow_deep_search: bool
    ignore_syntax: bool; confirmed_candidates: Dict[str, str]; resolutions: Dict[str, PatchResolution]
    unattended: bool; force: bool; repair_mode: Literal['off', 'algorithmic', 'ai_assisted']
    auto_heal: bool; max_heal_passes: int; target_cell_id: str; profile_id: str; session_id: Optional[str]
@bridge_bp.route('sync', methods=['POST'], request_schema=BridgeSyncPayload, docstring=(
    "Applies modifications to the VFS using the 'Yomama' Patch Protocol.\n\n"
    "The 'text' parameter MUST strictly follow this exact format:\n"
    "<<<<<<< FILE: path/to/file.ext\n"
    "<<<<<<< SEARCH\n"
    "[exact lines to match]\n"
    "=======\n"
    "[new lines to insert]\n"
    ">>>>>>> REPLACE\n\n"
    "Leave the SEARCH block blank for a genesis file. You MUST also provide the "
    "'active_files' array containing the filepaths you are modifying."
))
def bridge_sync(ctx):
    """Receives Yomama payloads from the UI and dispatches the sync."""
    try:
        raw_data = ctx.payload or {}
        ok_sid, sid_or_err = validate_bridge_session_id(raw_data.get("session_id"))
        if not ok_sid:
            return {"error": sid_or_err}, 400
        safe_kwargs = {
            k: v for k, v in raw_data.items()
            if k not in ("task_name", "coalesce", "job_category", "job_id", "session_id")
        }
        with telemetry_session_scope(sid_or_err, workspace_id=ctx.workspace_id):
            job_id = ctx.jobs.submit("sync_task", coalesce="args", job_category="ui_blocking", **safe_kwargs)
        return {"status": "accepted", "job_id": job_id}, 202
    except Exception as e:
        traceback.print_exc()
        return {"error": f"Bridge Dispatch Error ({type(e).__name__}): {str(e)}"}, 500


class BridgeAstRelocatePayload(TypedDict, total=False):
    symbol: str
    source_uri: str
    target_uri: str
    dry_run: bool
    comment: str


@bridge_bp.route('ast_relocate', methods=['POST'], request_schema=BridgeAstRelocatePayload, docstring="Byte-exact AST symbol relocation from source_uri to target_uri with syntax validation and ledger snapshot recording.")
def bridge_ast_relocate(ctx):
    data = ctx.payload or {}
    symbol = str(data.get("symbol") or "").strip()
    source_uri = str(data.get("source_uri") or "").strip()
    target_uri = str(data.get("target_uri") or "").strip()
    dry_run = bool(data.get("dry_run", False))
    comment = str(data.get("comment") or f"Relocate {symbol} from {source_uri} to {target_uri}").strip()

    if not symbol or not source_uri or not target_uri:
        return {"error": "symbol, source_uri, and target_uri are required."}, 400

    synth_text = (
        f"<<<<<<< COMMENT\n{comment}\n"
        f"<<<<<<< RELOCATE\nSYMBOL: {symbol}\nFROM: {source_uri}\nTO: {target_uri}\n>>>>>>> EXECUTE"
    )
    job_id = ctx.jobs.submit(
        "sync_task",
        coalesce="args",
        job_category="ui_blocking",
        text=synth_text,
        active_files=[source_uri, target_uri],
        dry_run=dry_run,
    )
    return {"status": "accepted", "job_id": job_id}, 202


class BridgeAstRenamePayload(TypedDict, total=False):
    target_symbol: str
    new_symbol: str
    scope_prefix: str
    dry_run: bool
    comment: str


@bridge_bp.route('ast_rename', methods=['POST'], request_schema=BridgeAstRenamePayload, docstring="Token-aware AST symbol rename across matching VFS files within scope_prefix, ignoring string literals and comments.")
def bridge_ast_rename(ctx):
    data = ctx.payload or {}
    target_symbol = str(data.get("target_symbol") or "").strip()
    new_symbol = str(data.get("new_symbol") or "").strip()
    scope_prefix = str(data.get("scope_prefix") or "vfs://").strip()
    dry_run = bool(data.get("dry_run", False))
    comment = str(data.get("comment") or f"Rename {target_symbol} to {new_symbol}").strip()

    if not target_symbol or not new_symbol:
        return {"error": "target_symbol and new_symbol are required."}, 400

    synth_text = (
        f"<<<<<<< COMMENT\n{comment}\n"
        f"<<<<<<< RENAME\nTARGET: {target_symbol}\nREPLACE_WITH: {new_symbol}\nSCOPE: {scope_prefix}\n>>>>>>> EXECUTE"
    )
    job_id = ctx.jobs.submit(
        "sync_task",
        coalesce="args",
        job_category="ui_blocking",
        text=synth_text,
        active_files=[scope_prefix],
        dry_run=dry_run,
    )
    return {"status": "accepted", "job_id": job_id}, 202


class BridgeCommitMessageQuery(TypedDict, total=False):
    repo: str
    transaction_id: str
    limit: int
class BridgeTestPayload(TypedDict, total=False):
    repo: Optional[str]
    command: Optional[str]
    target_files: Optional[List[str]]
    timeout: Optional[int]


class BridgeTestApprovePayload(TypedDict):
    """Request schema for a person approving one custom test command for a repository (P5)."""
    repo: str
    command: str


MAX_TEST_TIMEOUT_SECONDS = 600


@bridge_bp.route('test', methods=['POST'], request_schema=BridgeTestPayload, docstring="[sync] Executes the post-syntax test diagnostic gate (JUnit XML primary + exit-code tail fallback) and returns a unified test_diagnostic schema.")
def bridge_run_test_gate(ctx):
    data = ctx.payload or {}
    repos = get_sister_repos(ctx.workspace_id)
    repo = str(data.get("repo") or (repos[0] if repos else "")).strip()
    res = run_repo_test_diagnostics(
        ctx,
        repo=repo,
        command_override=data.get("command"),
        target_files=data.get("target_files"),
        timeout=max(1, min(int(data.get("timeout") or 120), MAX_TEST_TIMEOUT_SECONDS)),
    )
    if res.get("status") == "needs_approval":
        return res, 403
    return res


@bridge_bp.route('test/approve', methods=['POST'], request_schema=BridgeTestApprovePayload, mcp_expose=False, docstring="[sync] Records a person's approval of a custom repository test command. Not exposed over MCP and banned in routines, so agents cannot approve their own commands (P5).")
def bridge_approve_test_command(ctx):
    """Records a person's approval of a custom repository test command; hidden from MCP and banned in routines (P5)."""
    data = ctx.payload or {}
    repo = str(data.get("repo") or "").strip()
    command = str(data.get("command") or "").strip()
    if not repo or not command:
        return {"status": "error", "error": "Both 'repo' and 'command' are required."}, 400
    if repo not in get_sister_repos(ctx.workspace_id):
        return {"status": "error", "error": f"Unknown repository '{repo}'."}, 400
    return {"status": "approved", "repo": repo, "command": command, "signature": approve_command(ctx.workspace_id, "test", repo, command)}


@bridge_bp.route('commit_message', methods=['GET'], request_schema=BridgeCommitMessageQuery, docstring="[sync] Generates a Conventional Commit message and Transaction-ID trailers from bridge_ledger intent comments.")
def bridge_commit_message(ctx):
    data = ctx.payload or {}
    repo = str(data.get("repo") or "").strip() or None
    tx_id = str(data.get("transaction_id") or "").strip() or None
    limit = int(data.get("limit") or 10)
    return generate_commit_message_from_ledger(ctx, repo=repo, transaction_id=tx_id, limit=limit)


class BridgeTurnDiffPayload(TypedDict, total=False):
    transaction_ids: Union[str, List[str]]


@bridge_bp.route('turn_diff', methods=['GET', 'POST'], request_schema=BridgeTurnDiffPayload, docstring="[sync] Collects unified diffs and current file contents for all files modified across one or more bridge_ledger transaction_ids.")
def bridge_turn_diff(ctx):
    data = ctx.payload or {}
    raw_txs = data.get("transaction_ids") or data.get("transaction_id") or []
    if isinstance(raw_txs, str):
        tx_ids = [t.strip() for t in raw_txs.split(",") if t.strip()]
    elif isinstance(raw_txs, list):
        tx_ids = [str(t).strip() for t in raw_txs if str(t).strip()]
    else:
        tx_ids = []

    if not tx_ids:
        latest = ctx.db.execute("SELECT transaction_id FROM bridge_ledger ORDER BY timestamp DESC LIMIT 1").fetchone()
        if latest and latest["transaction_id"]:
            tx_ids = [latest["transaction_id"]]

    if not tx_ids:
        return {"files": [], "diff_text": "", "transaction_ids": []}

    placeholders = ",".join(["?"] * len(tx_ids))
    rows = ctx.db.execute(
        f"SELECT filepath, timestamp FROM bridge_ledger WHERE transaction_id IN ({placeholders}) ORDER BY timestamp ASC",
        tuple(tx_ids),
    ).fetchall()

    earliest_ts_by_file: Dict[str, float] = {}
    for r in rows:
        fp = r["filepath"]
        ts = float(r["timestamp"] or 0.0)
        if fp and (fp not in earliest_ts_by_file or ts < earliest_ts_by_file[fp]):
            earliest_ts_by_file[fp] = ts

    diff_blocks: List[str] = []
    touched_files: List[str] = []
    for fp, first_ts in earliest_ts_by_file.items():
        touched_files.append(fp)
        snap = ctx.db.execute(
            "SELECT timestamp, compressed_state FROM bridge_ledger WHERE filepath=? AND is_snapshot=1 AND timestamp <= ? ORDER BY timestamp DESC LIMIT 1",
            (fp, first_ts),
        ).fetchone()
        if snap is not None:
            init_base: Optional[str] = (
                zlib.decompress(snap["compressed_state"]).decode("utf-8")
                if snap["compressed_state"] is not None else None
            )
            prior_patches = ctx.db.execute(
                "SELECT search_block, replace_block, chunks_json FROM bridge_ledger WHERE filepath=? AND timestamp >= ? AND timestamp < ? ORDER BY timestamp ASC",
                (fp, snap["timestamp"], first_ts),
            ).fetchall()
            base_content = _replay_ledger_chunks_in_memory(fp, init_base, prior_patches) or ""
        else:
            base_content = ""

        current_content = ctx.vfs.read(fp)
        if current_content is None:
            diff_blocks.append(f"=== DELETED FILE: {fp} ===")
            continue
        if not base_content.strip():
            diff_blocks.append(f"=== NEW FILE: {fp} ===\n{current_content}")
            continue
        interleaved = format_interleaved_file_diff(fp, base_content, current_content)
        diff_blocks.append(f"=== MODIFIED FILE (INTERLEAVED AST DIFF): {fp} ===\n{interleaved}")

    return {
        "transaction_ids": tx_ids,
        "files": touched_files,
        "diff_text": "\n\n".join(diff_blocks),
    }


class BridgeCompileTelemetryPayload(TypedDict, total=False):
    limit: Optional[int]
    session_id: Optional[str]
    turn_msg_id: Optional[str]
    latest_turn_only: Optional[bool]


@bridge_bp.route('compile_telemetry', methods=['GET', 'POST'], risk='read', request_schema=BridgeCompileTelemetryPayload, docstring="[sync] Compiles session overview, per-turn routine/LLM dossiers, and Yomama Patch Auto-Heal case studies into ctx://contexts/ai_telemetry_context.txt.")
def api_bridge_compile_telemetry(ctx):
    data = ctx.payload or {}
    return compile_ai_telemetry_context(
        ctx,
        limit=int(data.get("limit") or 40),
        session_id=data.get("session_id"),
        turn_msg_id=data.get("turn_msg_id"),
        latest_turn_only=bool(data.get("latest_turn_only", False)),
    )


@bridge_bp.route('telemetry_zip', methods=['GET', 'POST'], mcp_expose=False, request_schema=BridgeCompileTelemetryPayload, docstring="[sync] Builds a .zip archive containing 00_session_overview.txt and individual turn_<NNN>_dossier.txt files for a session.")
def api_bridge_telemetry_zip(ctx):
    return build_session_telemetry_zip_payload(ctx, ctx.payload)


# 3. Background Workers
@bridge_bp.worker("sync_task")
def _background_bridge_sync(
    ctx,
    text: str = "",
    active_files: Optional[List[str]] = None,
    dry_run: bool = False,
    pinned_repos: Optional[List[str]] = None,
    confirmed_candidates: Optional[Dict[str, str]] = None,
    resolutions: Optional[Dict[str, Dict[str, Any]]] = None,
    unattended: bool = False,
    allow_deep_search: bool = False,
    force: bool = False,
    ignore_syntax: bool = False,
    ignore_syntax_errors: bool = False,
    repair_mode: str = "",
    auto_heal: bool = False,
    max_heal_passes: int = 2,
    target_cell_id: Optional[str] = None,
    profile_id: Optional[str] = None,
    job_id: Optional[str] = None,
):
    """
    Executes the bridge matrix off-thread with Two-Tier Signature Memoization.
    When auto_heal=True and one or more patches fail, applies all valid chunks in memory first
    and heals failed chunks in parallel per-file using windowed context against post_valid_buffers.
    If target_cell_id is specified, scopes AI repair strictly to that single patch cell.
    """
    ctx.jobs.update_progress("Analyzing patch matrices and running AST validation...")
    effective_repair_mode = str(repair_mode or "").strip().lower()
    if effective_repair_mode not in ("off", "algorithmic", "ai_assisted"):
        effective_repair_mode = "ai_assisted" if auto_heal else "algorithmic"
    effective_auto_heal = bool(auto_heal or effective_repair_mode == "ai_assisted")
    current_text = text
    sync_payload = {
        "text": current_text, "active_files": active_files or [], "dry_run": dry_run,
        "pinned_repos": pinned_repos or ["ALL"], "confirmed_candidates": confirmed_candidates or {},
        "resolutions": resolutions or {}, "unattended": unattended, "allow_deep_search": allow_deep_search,
        "force": force, "ignore_syntax": ignore_syntax, "ignore_syntax_errors": ignore_syntax_errors,
        "repair_mode": effective_repair_mode,
    }
    sister_repos = get_sister_repos(ctx.workspace_id)
    _, ws_root = get_workspace_physics(ctx.workspace_id)

    try:
        with ctx.vfs as vfs:
            sync_data, post_valid_buffers, deferred_failures = process_sync_transaction(
                vfs, ctx.workspace_id, sync_payload, sister_repos, ws_root, return_buffers=True, ctx=ctx
            )

        effective_max_passes = max(1, int(max_heal_passes or 2)) if effective_auto_heal else 0
        heal_attempt = 0
        attempted_cell_ids = set()
        healed_cells_map: Dict[str, Any] = {}

        while heal_attempt < effective_max_passes and not sync_data.get("can_commit") and deferred_failures:
            scoped_failures = [
                df for df in deferred_failures
                if (not target_cell_id or df["block"].get("id") == target_cell_id)
                and df["block"].get("id") not in attempted_cell_ids
            ]
            if not scoped_failures:
                break

            heal_attempt += 1
            ctx.jobs.update_progress(
                f"✨ AI-Repairing {len(scoped_failures)} failed chunk(s) in parallel (pass {heal_attempt}/{effective_max_passes})..."
            )

            parsed_all = parse_blocks(current_text)
            all_blocks_by_file: Dict[str, List[Dict[str, Any]]] = {}
            for raw_fp, blks in parsed_all.items():
                canon_fp = str(InSetuURI(raw_fp))
                all_blocks_by_file.setdefault(canon_fp, []).extend(blks)

            # Select the first unattempted failed patch n per file so it is healed against its exact n-1 buffer state
            first_failure_by_file: Dict[str, Dict[str, Any]] = {}
            for df in scoped_failures:
                fp_canon = str(InSetuURI(df["filepath"]))
                if fp_canon not in first_failure_by_file:
                    first_failure_by_file[fp_canon] = df
                    if df["block"].get("id"):
                        attempted_cell_ids.add(df["block"]["id"])

            def _heal_single_file(item: Tuple[str, Dict[str, Any]]) -> Tuple[str, Optional[List[Tuple[str, Dict[str, Any]]]], Optional[str]]:
                fp_key, df_entry = item
                f_blk = df_entry["block"]
                n_minus_1_text = df_entry.get("pre_buffer")
                if n_minus_1_text is None:
                    n_minus_1_text = post_valid_buffers.get(fp_key)
                if n_minus_1_text is None:
                    n_minus_1_text = ctx.vfs.read(fp_key)
                if n_minus_1_text is None:
                    return fp_key, None, f"Target file '{fp_key}' not found for healing."

                err_msg = df_entry["patch_tel"].get("error_message") or df_entry["patch_tel"].get("status") or "Anchor mismatch"
                p_status = df_entry["patch_tel"].get("status") or ""
                focus_lines: List[int] = list(df_entry["patch_tel"].get("ambiguous_lines") or [])
                for m_ln in re.findall(
                    r'(?:\b[Ll]ine\s+(\d+)\b|\[stdin\]:(\d+)|\.(?:py|js|mjs|cjs|ts|tsx|jsx|rs|json|yaml|yml|md):(\d+)\b)',
                    str(err_msg),
                ):
                    for grp in m_ln:
                        if grp and grp.isdigit() and int(grp) > 0:
                            focus_lines.append(int(grp))

                post_buf_for_syn = df_entry.get("post_buffer") if p_status == "syntax_error" else None
                if p_status == "syntax_error" and isinstance(post_buf_for_syn, str):
                    post_lines = post_buf_for_syn.splitlines()
                    err_ln = focus_lines[0] if focus_lines else max(1, len(post_lines) // 2)
                    rep_str = (f_blk.get("replace") or "").strip()
                    rep_lines = [l.strip() for l in rep_str.splitlines() if l.strip()]
                    join_idx = None
                    if len(rep_lines) >= 2:
                        tail_pair = (rep_lines[-2], rep_lines[-1])
                        for i_p in range(len(post_lines) - 1):
                            if post_lines[i_p].strip() == tail_pair[0] and post_lines[i_p + 1].strip() == tail_pair[1]:
                                join_idx = i_p + 1
                                break
                    windows_to_show = [(max(0, err_ln - 35), min(len(post_lines), err_ln + 35))]
                    if join_idx is not None:
                        j_win = (max(0, join_idx - 20), min(len(post_lines), max(join_idx + 140, err_ln + 25)))
                        windows_to_show.append(j_win)
                    windows_to_show.sort(key=lambda w: w[0])
                    merged_wins: List[Tuple[int, int]] = []
                    for w_s, w_e in windows_to_show:
                        if merged_wins and w_s <= merged_wins[-1][1] + 5:
                            merged_wins[-1] = (merged_wins[-1][0], max(merged_wins[-1][1], w_e))
                        else:
                            merged_wins.append((w_s, w_e))
                    excerpt_parts = []
                    for w_s, w_e in merged_wins:
                        excerpt_parts.append(
                            f"--- Lines {w_s + 1}..{w_e} of {fp_key} (POST-PATCH BUFFER) ---\n"
                            + "\n".join(file_ln for file_ln in post_lines[w_s:w_e])
                        )
                    windowed_snippet = (
                        f"=== BROKEN POST-PATCH BUFFER EXCERPTS AROUND SYNTAX ERROR (Line {err_ln}: {err_msg}) ===\n\n"
                        + "\n\n".join(excerpt_parts)
                    )
                else:
                    windowed_snippet = _extract_windowed_buffer_context(
                        fp_key, n_minus_1_text, [f_blk], extra_focus_lines=focus_lines
                    )

                failed_yomama = _serialize_blocks_to_yomama({fp_key: [f_blk]})
                if len(failed_yomama) > 4000 and p_status == "syntax_error":
                    f_s_lines = (f_blk.get("search") or "").splitlines()
                    f_r_lines = (f_blk.get("replace") or "").splitlines()
                    failed_yomama = (
                        f"<<<<<<< FILE: {fp_key}\n"
                        f"<<<<<<< SEARCH (first 15 / last 15 of {len(f_s_lines)} lines)\n"
                        + "\n".join(f_s_lines[:15] + ["..."] + f_s_lines[-15:])
                        + f"\n======= (first 15 / last 20 of {len(f_r_lines)} lines)\n"
                        + "\n".join(f_r_lines[:15] + ["..."] + f_r_lines[-20:])
                        + "\n>>>>>>> REPLACE"
                    )
                extra_instructions = (
                    "Rewrite ONLY the failed Yomama patch block above so its SEARCH block matches the exact lines in the "
                    "'FILE STATE AFTER APPLYING VALID PATCHES' (n-1) buffer while preserving its intended changes."
                )
                if p_status == "syntax_error":
                    extra_instructions = (
                        f"CRITICAL: The patch above ALREADY applied to produce the 'POST-PATCH BUFFER' shown above, "
                        f"which currently has a syntax error at Line {focus_lines[0] if focus_lines else '?'}: {err_msg}\n"
                        "(Typically caused by an unconsumed tail of the old function/class left immediately after the replacement end boundary, or an extra/missing closing `}`).\n"
                        "DO NOT rewrite the entire giant patch! Instead, emit a small, surgical `<<<<<<< FILE:` / `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE` patch block "
                        "whose `<<<<<<< SEARCH` matches the broken/duplicate lines in the `POST-PATCH BUFFER` excerpts above and removes or fixes them so the `POST-PATCH BUFFER` becomes syntactically valid."
                    )
                elif df_entry["patch_tel"].get("resolution_type") == "ambiguous_anchor":
                    extra_instructions = (
                        f"This SEARCH block matched multiple locations ({err_msg}). "
                        "Use the comment/intent and the excerpts above to identify the intended location, and include 2-4 additional unchanged surrounding lines in SEARCH so it matches uniquely."
                    )
                elif f_blk.get("type") == "relocate":
                    extra_instructions = (
                        f"The AST RELOCATE directive failed ({err_msg}) — for example, because the symbol is a const/variable assignment rather than a function/class, or was already moved. "
                        "Rewrite it as standard '<<<<<<< FILE:' + '<<<<<<< SEARCH' / '=======' / '>>>>>>> REPLACE' block(s) against the source (and destination, if needed) buffers above."
                    )
                file_heal_prompt = resolve_prompt_text(
                    ctx, target_uri="ctx://prompts/.templates/bridge/patch_healer.md",
                    extra_context={"filepath": fp_key, "error_message": str(err_msg), "failed_yomama": failed_yomama, "windowed_snippet": windowed_snippet, "extra_instructions": extra_instructions},
                ) or f"All preceding patches (0 .. n-1) for this file have been applied in memory.\n- {fp_key}: {err_msg}\n\n--- FAILED PATCH BLOCK TO REPAIR ---\n{failed_yomama}\n\n{windowed_snippet}\n\n{extra_instructions}"
                t_heal_start = time.time()
                failure_kind = (
                    "syntax_error"
                    if p_status == "syntax_error"
                    else (df_entry["patch_tel"].get("resolution_type") or f_blk.get("type") or "anchor_failed")
                )
                h_text = ""
                h_model = ""

                def _log_heal_audit(ver_status: str, ver_err: str = "", healed_yomama_str: str = "") -> None:
                    log_bridge_heal_audit(
                        ctx, t_heal_start=t_heal_start, transaction_id=sync_data.get("transaction_id") or "",
                        filepath=fp_key, cell_id=str(f_blk.get("id") or ""), pass_number=heal_attempt,
                        failure_type=str(failure_kind), original_error=str(err_msg), original_block=failed_yomama,
                        windowed_context_sent=windowed_snippet, instructions_sent=extra_instructions,
                        healer_raw_output=h_text, healed_block=healed_yomama_str,
                        verification_status=ver_status, verification_error=ver_err, model=h_model,
                    )

                try:
                    h_res = ctx.call(
                        "llm.complete",
                        messages=[{"role": "user", "content": file_heal_prompt}],
                        system=BRIDGE_HEALER_SYSTEM_PROMPT,
                        tier="fast",
                        profile_id=profile_id,
                        output_schema="yomama_patch",
                        caller_tag=f"{BRIDGE_HEAL_ORIGIN_PREFIX}.{failure_kind}",
                        wait=True,
                    )
                    h_text = h_res.get("text", "") if isinstance(h_res, dict) else str(h_res)
                    h_model = (h_res.get("model") or "") if isinstance(h_res, dict) else ""
                    h_parsed = parse_blocks(h_text)
                    repaired_pairs: List[Tuple[str, Dict[str, Any]]] = []
                    for r_fp, r_blks in h_parsed.items():
                        canon_r_fp = str(InSetuURI(r_fp)) if r_fp else fp_key
                        for rb in r_blks:
                            repaired_pairs.append((canon_r_fp, dict(rb)))
                    if not repaired_pairs:
                        _log_heal_audit("failed_parse", "LLM healer returned no valid Yomama blocks.")
                        return fp_key, None, "LLM healer returned no valid Yomama blocks."

                    base_cell_id = f_blk.get("id")
                    verified_pairs: List[Tuple[str, Dict[str, Any]]] = []
                    running_buffers: Dict[str, str] = {fp_key: n_minus_1_text}

                    for idx_r, (target_r_fp, rep_b) in enumerate(repaired_pairs):
                        if base_cell_id:
                            rep_b["id"] = base_cell_id if len(repaired_pairs) == 1 else f"{base_cell_id}__part_{idx_r + 1}"
                        if not rep_b.get("comment") and f_blk.get("comment"):
                            rep_b["comment"] = f_blk["comment"]

                        buf_for_target = running_buffers.get(target_r_fp)
                        if buf_for_target is None:
                            buf_for_target = (post_valid_buffers or {}).get(target_r_fp) or ctx.vfs.read(target_r_fp) or ""

                        # Immediate In-Memory Verification Gate against B_{k-1} (or against post_buffer for surgical syntax_error repairs):
                        rep_type = rep_b.get("type", "exact")
                        if rep_type in ("exact", "regex", "textedit", "json_patch"):
                            if rep_type == "json_patch":
                                ok_cand, cand_buf, cand_stat = apply_json_patch_in_memory(target_r_fp, buf_for_target, dict(rep_b), silent=True)
                            elif rep_type == "textedit":
                                ok_cand, cand_buf, cand_stat = apply_textedit_in_memory(buf_for_target, dict(rep_b), silent=True)
                            else:
                                ok_cand, cand_buf, cand_stat = apply_block_in_memory(buf_for_target, dict(rep_b), silent=True)

                            # If this is a syntax_error repair and the healer emitted a surgical delta against post_buffer,
                            # apply it to post_buffer and fold the resulting span back into a single clean block against n_minus_1_text!
                            if p_status == "syntax_error" and target_r_fp == fp_key and isinstance(post_buf_for_syn, str):
                                ok_post, post_healed_buf, post_stat = apply_block_in_memory(post_buf_for_syn, dict(rep_b), silent=True)
                                if (
                                    ok_post
                                    and post_stat not in ("no_op", "idempotent")
                                    and post_healed_buf.strip() != n_minus_1_text.strip()
                                    and (not ok_cand or len(cand_buf) < len(post_healed_buf) - 500)
                                ):
                                    n1_lines, ph_lines = n_minus_1_text.splitlines(), post_healed_buf.splitlines()
                                    top_k, bot_k = 0, 0
                                    while top_k < min(len(n1_lines), len(ph_lines)) and n1_lines[top_k] == ph_lines[top_k]:
                                        top_k += 1
                                    while bot_k < min(len(n1_lines) - top_k, len(ph_lines) - top_k) and n1_lines[len(n1_lines) - 1 - bot_k] == ph_lines[len(ph_lines) - 1 - bot_k]:
                                        bot_k += 1
                                    s_start, b_trim = max(0, top_k - 2), max(0, bot_k - 2)
                                    n1_end = max(s_start, len(n1_lines) - b_trim)
                                    ph_end = max(s_start, len(ph_lines) - b_trim)
                                    folded_search = "\n".join(n1_lines[s_start:n1_end])
                                    folded_replace = "\n".join(ph_lines[s_start:ph_end])
                                    if folded_search.strip() and folded_search != folded_replace:
                                        rep_b.update({"type": "exact", "search": folded_search, "replace": folded_replace})
                                        ok_cand, cand_buf, cand_stat = apply_block_in_memory(buf_for_target, dict(rep_b), silent=True)

                            if not ok_cand or cand_stat == "no_op":
                                fail_reason = f"Healer candidate failed verification on {target_r_fp} ({cand_stat})."
                                _log_heal_audit(f"failed_{cand_stat}", fail_reason, h_text)
                                return fp_key, None, fail_reason
                            running_buffers[target_r_fp] = cand_buf
                        verified_pairs.append((target_r_fp, rep_b))

                    if p_status == "syntax_error":
                        check_buf = running_buffers.get(fp_key, n_minus_1_text)
                        orig_idx_for_syn = df_entry.get("block_index")
                        file_all_blks = all_blocks_by_file.get(fp_key) or []
                        if isinstance(orig_idx_for_syn, int) and orig_idx_for_syn + 1 < len(file_all_blks):
                            for tail_b in file_all_blks[orig_idx_for_syn + 1:]:
                                t_type = tail_b.get("type", "exact")
                                if t_type == "textedit":
                                    ok_t, next_b, _ = apply_textedit_in_memory(check_buf, dict(tail_b), silent=True)
                                elif t_type == "json_patch":
                                    ok_t, next_b, _ = apply_json_patch_in_memory(fp_key, check_buf, dict(tail_b), silent=True)
                                else:
                                    ok_t, next_b, _ = apply_block_in_memory(check_buf, dict(tail_b), silent=True)
                                if ok_t:
                                    check_buf = next_b
                        has_syn, syn_msg = _validate_buffer_syntax(ctx, fp_key, check_buf)
                        if has_syn:
                            fail_reason = f"Healer candidate still has syntax error ({syn_msg})."
                            _log_heal_audit("failed_syntax", fail_reason, h_text)
                            return fp_key, None, fail_reason

                    _log_heal_audit("verified", "", h_text)
                    return fp_key, verified_pairs, None
                except Exception as exc:
                    _log_heal_audit("exception", str(exc), h_text)
                    return fp_key, None, str(exc)

            file_items = list(first_failure_by_file.items())
            if not file_items:
                break

            healed_results = (
                [_heal_single_file(file_items[0])]
                if len(file_items) == 1
                else ctx.jobs.map_parallel(_heal_single_file, file_items)
            )

            any_repaired = False
            heal_errors: List[str] = []
            merged_by_file: Dict[str, List[Dict[str, Any]]] = {
                fp: [dict(b) for b in blks] for fp, blks in all_blocks_by_file.items()
            }
            for fp_key, verified_pairs, err_str in healed_results:
                if err_str or not verified_pairs:
                    if err_str:
                        heal_errors.append(err_str)
                    continue
                df_entry = first_failure_by_file[fp_key]
                orig_blk = df_entry["block"]
                orig_idx = df_entry.get("block_index")
                cell_id = orig_blk.get("id")
                orig_serialized = serialize_block_chunk(orig_blk, filepath=fp_key, include_file_header=False, include_id=False)
                primary_r_fp, primary_rep_blk = verified_pairs[0]
                base_order = orig_blk.get("order")
                if base_order is not None:
                    for idx_vp, (_, vp_blk) in enumerate(verified_pairs):
                        vp_blk["order"] = base_order + (idx_vp * 0.001)

                raw_fp_key = str(InSetuURI(df_entry.get("raw_target_file") or fp_key))
                if raw_fp_key != fp_key and raw_fp_key in merged_by_file:
                    moved_blks = merged_by_file.pop(raw_fp_key)
                    merged_by_file.setdefault(fp_key, []).extend(moved_blks)
                file_blks = merged_by_file.setdefault(fp_key, [])

                replaced_in_place = False
                if cell_id:
                    for target_list in ([file_blks] + [blks for k, blks in merged_by_file.items() if k != fp_key]):
                        for i_b, cand_b in enumerate(target_list):
                            if cand_b.get("id") == cell_id:
                                new_serialized = serialize_block_chunk(primary_rep_blk, filepath=primary_r_fp, include_file_header=False, include_id=False)
                                if orig_serialized != new_serialized or len(verified_pairs) > 1 or primary_r_fp != fp_key:
                                    any_repaired = True
                                same_file_reps = [rb for r_fp, rb in verified_pairs if r_fp == fp_key]
                                target_list[i_b : i_b + 1] = same_file_reps
                                for extra_fp, extra_rb in verified_pairs:
                                    if extra_fp != fp_key:
                                        merged_by_file.setdefault(extra_fp, []).append(extra_rb)
                                replaced_in_place = True
                                break
                        if replaced_in_place:
                            break
                if not replaced_in_place and isinstance(orig_idx, int) and 0 <= orig_idx < len(file_blks):
                    new_serialized = serialize_block_chunk(primary_rep_blk, filepath=primary_r_fp, include_file_header=False, include_id=False)
                    if orig_serialized != new_serialized or len(verified_pairs) > 1 or primary_r_fp != fp_key:
                        any_repaired = True
                    same_file_reps = [rb for r_fp, rb in verified_pairs if r_fp == fp_key]
                    file_blks[orig_idx : orig_idx + 1] = same_file_reps
                    for extra_fp, extra_rb in verified_pairs:
                        if extra_fp != fp_key:
                            merged_by_file.setdefault(extra_fp, []).append(extra_rb)
                    replaced_in_place = True
                if replaced_in_place and cell_id:
                    serialized_cells = [
                        {
                            "id": rb.get("id") or cell_id,
                            "file": r_fp,
                            "content": serialize_block_chunk(rb, filepath=r_fp, include_file_header=False, include_id=False),
                        }
                        for r_fp, rb in verified_pairs
                    ]
                    healed_cells_map[cell_id] = serialized_cells[0] if len(serialized_cells) == 1 else serialized_cells

            if not any_repaired:
                if heal_errors:
                    sync_data["heal_error"] = "; ".join(heal_errors)
                break

            current_text = _serialize_blocks_to_yomama(merged_by_file)
            sync_payload["text"] = current_text
            sync_payload["active_files"] = list(merged_by_file.keys())

            with ctx.vfs as vfs:
                sync_data, post_valid_buffers, deferred_failures = process_sync_transaction(
                    vfs, ctx.workspace_id, sync_payload, sister_repos, ws_root, return_buffers=True, ctx=ctx
                )
            sync_data["healed_attempts"] = heal_attempt
            sync_data["healed_payload"] = current_text
            if healed_cells_map:
                sync_data["healed_cells"] = dict(healed_cells_map)
            if target_cell_id:
                break

        if not sync_data.get("can_commit") and deferred_failures:
            n_minus_1_buffers: Dict[str, str] = {}
            for df in deferred_failures:
                fp = df.get("filepath")
                pre_buf = df.get("pre_buffer")
                if fp and fp not in n_minus_1_buffers and isinstance(pre_buf, str):
                    n_minus_1_buffers[fp] = pre_buf
            for fp, buf in (post_valid_buffers or {}).items():
                if fp not in n_minus_1_buffers and isinstance(buf, str):
                    n_minus_1_buffers[fp] = buf
            if n_minus_1_buffers:
                sync_data["post_valid_buffers"] = n_minus_1_buffers

        if sync_data.get("status") == "committed":
            ctx.jobs.update_progress("Awaiting VFS disk settlement...")
            ctx.sync_vfs_barrier(timeout=5.0)
        return {"message": "Transaction evaluated.", "artifact": sync_data}
    except Exception as e:
        tb_str = traceback.format_exc()
        try:
            ctx.emit_background(
                "system_error",
                source="Bridge:SyncWorker",
                error_type=type(e).__name__,
                message=str(e),
                traceback=tb_str,
                payload="",
            )
        except Exception:
            pass
        err_tel = json.loads(execute_bridge_sync(ctx.workspace_id, sync_payload, ctx=ctx))
        err_tel["worker_error"] = f"{type(e).__name__}: {e}"
        err_tel["heal_error"] = err_tel.get("heal_error") or f"{type(e).__name__}: {e}"
        return {"message": err_tel.get("message", f"Transaction failed ({type(e).__name__}: {e})."), "artifact": err_tel}


@bridge_bp.worker("sweep_ledger")
def _sweep_ledger_worker(ctx, job_id: Optional[str] = None):
    """Metronome TTL Housekeeping: Purges historical rows older than 48 hours and bounds bridge_heal_audit."""
    now = time.time()
    try:
        ctx.db.execute("DELETE FROM bridge_ledger WHERE ttl_expires_at IS NOT NULL AND ttl_expires_at < ?", (now,))
        ctx.db.execute(
            "DELETE FROM bridge_heal_audit WHERE heal_id NOT IN (SELECT heal_id FROM bridge_heal_audit ORDER BY timestamp DESC LIMIT 250)"
        )
        ctx.db.commit()
        ctx.jobs.update_progress("Ledger swept successfully.")
    except Exception as e:
        ctx.jobs.update_progress(f"Ledger sweep failed: {e}")