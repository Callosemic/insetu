"""Single SQL writer and reader for test_runs in testing.db."""
import time
from typing import Any, Dict, List, Optional

# A run's command name, with an empty one read as 'unit' (the default every run had before profiles).
_COMMAND_SQL = "COALESCE(NULLIF(command_name, ''), 'unit')"

TESTING_SCHEMA = {
    "test_runs": {
        "run_id": "TEXT PRIMARY KEY",
        "group_id": "TEXT DEFAULT ''",
        "repo": "TEXT NOT NULL",
        "command_name": "TEXT DEFAULT 'unit'",
        "target_kind": "TEXT DEFAULT 'working_tree'",
        "target_digest": "TEXT DEFAULT ''",
        "template_signature": "TEXT DEFAULT ''",
        "selection_json": "TEXT DEFAULT '[]'",
        "started_by": "TEXT DEFAULT ''",
        "requested_by": "TEXT DEFAULT ''",
        "session_id": "TEXT DEFAULT ''",
        "job_id": "TEXT DEFAULT ''",
        "status": "TEXT DEFAULT 'requested'",
        "partial": "INTEGER DEFAULT 0",
        "pinned": "INTEGER DEFAULT 0",
        "counts_json": "TEXT DEFAULT '{}'",
        "result_json": "TEXT DEFAULT '{}'",
        "expected_failures_json": "TEXT DEFAULT '[]'",
        "baseline_run_id": "TEXT DEFAULT ''",
        "log_path": "TEXT DEFAULT ''",
        "xml_path": "TEXT DEFAULT ''",
        "scratch_path": "TEXT DEFAULT ''",
        "created_at": "REAL DEFAULT 0.0",
        "updated_at": "REAL DEFAULT 0.0",
        "finished_at": "REAL DEFAULT 0.0",
    }
}


_VALID_COLUMNS = frozenset(TESTING_SCHEMA["test_runs"].keys())


def _db(ctx):
    return ctx.get_db("testing")


def insert_run_record(ctx, record: Dict[str, Any]) -> None:
    """Inserts a new test_runs row into testing.db."""
    now = time.time()
    row = {k: v for k, v in (record or {}).items() if k in _VALID_COLUMNS}
    row.setdefault("created_at", now)
    row.setdefault("updated_at", now)
    cols = list(row.keys())
    placeholders = ", ".join(["?"] * len(cols))
    db = _db(ctx)
    db.execute(
        f"INSERT INTO test_runs ({', '.join(cols)}) VALUES ({placeholders})",
        tuple(row[c] for c in cols),
    )
    db.commit()


def update_run_record(ctx, run_id: str, fields: Dict[str, Any]) -> None:
    """Updates allowed columns on a test_runs row in testing.db."""
    clean = {k: v for k, v in (fields or {}).items() if k in _VALID_COLUMNS and k != "run_id"}
    if not clean:
        return
    clean["updated_at"] = time.time()
    set_clause = ", ".join(f"{k} = ?" for k in clean)
    db = _db(ctx)
    db.execute(f"UPDATE test_runs SET {set_clause} WHERE run_id = ?", tuple(clean.values()) + (run_id,))
    db.commit()


def get_run_record(ctx, run_id: str) -> Optional[Dict[str, Any]]:
    """Reads a single test_runs row by run_id."""
    row = _db(ctx).execute("SELECT * FROM test_runs WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def delete_run_records(ctx, run_ids: List[str]) -> int:
    """Deletes test_runs rows by run_id (used for rollback on failed grouped testing.request creation)."""
    clean_ids = [str(r) for r in (run_ids or []) if r]
    if not clean_ids:
        return 0
    db = _db(ctx)
    placeholders = ", ".join(["?"] * len(clean_ids))
    db.execute(f"DELETE FROM test_runs WHERE run_id IN ({placeholders})", tuple(clean_ids))
    db.commit()
    return len(clean_ids)


def list_run_records(
    ctx,
    repo: Optional[str] = None,
    limit: int = 50,
    session_id: Optional[str] = None,
    finished_after: Optional[float] = None,
    finished_after_run_id: str = "",
    command_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Lists test_runs rows ordered newest first (or by finished_at ASC, run_id ASC when finished_after is set),
    optionally only one command's (a row with no command name is a 'unit' run)."""
    db = _db(ctx)
    clauses: List[str] = []
    params: List[Any] = []
    if repo:
        clauses.append("repo = ?")
        params.append(repo)
    if command_name:
        clauses.append(_COMMAND_SQL + " = ?")
        params.append(str(command_name))
    if session_id is not None and session_id != "":
        clauses.append("session_id = ?")
        params.append(str(session_id))
    if finished_after is not None:
        fa = float(finished_after)
        if finished_after_run_id:
            clauses.append("(finished_at > ? OR (finished_at = ? AND run_id > ?))")
            params.extend([fa, fa, str(finished_after_run_id)])
        else:
            clauses.append("finished_at > ?")
            params.append(fa)
    where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    order_sql = "finished_at ASC, run_id ASC" if finished_after is not None else "created_at DESC"
    params.append(int(limit))
    rows = db.execute(f"SELECT * FROM test_runs {where_sql}ORDER BY {order_sql} LIMIT ?", tuple(params)).fetchall()
    return [dict(r) for r in rows]


def sweep_old_unpinned_runs(ctx, repo: str, keep: int = 20) -> int:
    """Keeps the `keep` newest finished unpinned runs per repo and command (so a burst of one profile's runs never
    sweeps away another's history); deletes ctx://test_runs/ copies before dropping rows."""
    db = _db(ctx)
    unpinned = db.execute(
        f"SELECT run_id, log_path, xml_path, {_COMMAND_SQL} AS command FROM test_runs WHERE repo = ? AND COALESCE(pinned, 0) = 0 AND status NOT IN ('requested', 'running') ORDER BY created_at DESC",
        (repo,),
    ).fetchall()
    seen: Dict[str, int] = {}
    candidates = []
    for row in unpinned:
        seen[row["command"]] = seen.get(row["command"], 0) + 1
        if seen[row["command"]] > max(0, int(keep)):
            candidates.append(row)
    if not candidates:
        return 0
    to_drop = []
    deleted_any_ctx = False
    for row in candidates:
        failed = False
        for key in ("log_path", "xml_path"):
            uri = str(row[key] or "")
            if uri.startswith("ctx://test_runs/"):
                try:
                    res = ctx.vfs.delete(uri, data={"ignore_ledger": True})
                    body = res[0] if isinstance(res, tuple) else res
                    if isinstance(body, dict) and body.get("status") == "error":
                        failed = True
                        break
                    deleted_any_ctx = True
                except Exception:
                    failed = True
                    break
        if not failed:
            to_drop.append(row["run_id"])
    if deleted_any_ctx:
        ctx.sync_vfs_barrier()
    if not to_drop:
        return 0
    placeholders = ", ".join(["?"] * len(to_drop))
    db.execute(f"DELETE FROM test_runs WHERE run_id IN ({placeholders})", tuple(to_drop))
    db.commit()
    return len(to_drop)
