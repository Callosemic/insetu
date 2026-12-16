"""Pure, zero-I/O strict JSON decoding and lazy in-memory snapshot healing for chat_sessions columns."""

import copy
import json
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

MsgRowsSource = Union[List[Dict[str, Any]], Callable[[], List[Dict[str, Any]]]]


def _copy_default(default: Any) -> Any:
    if isinstance(default, dict):
        return dict(default)
    if isinstance(default, list):
        return list(default)
    return default


def parse_strict_json_field(raw: Any, default: Any) -> Tuple[Any, Optional[str]]:
    """Parses a JSON column strictly against `type(default)`; returns `(value, error_or_none)`."""
    if raw is None or (isinstance(raw, str) and raw.strip() in ("", "null")):
        return _copy_default(default), None
    if type(raw) is type(default):
        return copy.deepcopy(raw), None
    try:
        val = json.loads(raw)
    except Exception as exc:
        return None, f"invalid JSON ({exc})"
    if type(val) is not type(default):
        return None, f"expected {type(default).__name__}, got {type(val).__name__}"
    return val, None


def parse_json_field(row: Any, key: str, default: Any) -> Any:
    """Decodes a JSON column from chat_sessions, returning a copy of `default` on missing or corrupt JSON."""
    raw = row.get(key) if row else None
    val, err = parse_strict_json_field(raw, default)
    return val if err is None else _copy_default(default)


def _find_newest_snapshot_value(
    msg_rows: List[Dict[str, Any]],
    column_name: str,
) -> Tuple[Any, str, int, bool]:
    """Finds the newest parseable assistant-turn `__envelope__` snapshot value for `column_name`."""
    for m in reversed(msg_rows or []):
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        if str(m.get("superseded_by") or "").strip():
            continue
        raw_ch = m.get("context_hashes_json")
        if not raw_ch:
            continue
        try:
            parsed_ch = json.loads(raw_ch) if isinstance(raw_ch, str) else raw_ch
        except Exception:
            continue
        if not isinstance(parsed_ch, dict):
            continue
        env_snap = parsed_ch.get("__envelope__")
        if not isinstance(env_snap, dict):
            continue
        mid = str(m.get("message_id") or "")
        seq = int(m.get("seq") or 0)
        if column_name == "working_set_json" and isinstance(env_snap.get("working_set"), list):
            return copy.deepcopy(env_snap["working_set"]), mid, seq, True
        if column_name == "active_plan_json" and "active_plan" in env_snap:
            if isinstance(env_snap["active_plan"], dict):
                return copy.deepcopy(env_snap["active_plan"]), mid, seq, True
            if env_snap["active_plan"] is None:
                return {}, mid, seq, True
        if column_name == "web_chat_state_json" and isinstance(env_snap.get("sent_hashes"), dict):
            restored_wc: Dict[str, Any] = {
                "window_mode": "same_window",
                "sent_hashes": copy.deepcopy(env_snap["sent_hashes"]),
            }
            if "last_handoff_test_ts" in env_snap:
                restored_wc["last_handoff_test_ts"] = float(env_snap.get("last_handoff_test_ts") or 0.0)
                restored_wc["last_handoff_test_run_id"] = str(env_snap.get("last_handoff_test_run_id") or "")
            return restored_wc, mid, seq, True
    return None, "", 0, False


def heal_field_in_memory(
    row: Optional[Dict[str, Any]],
    column_name: str,
    default: Any,
    msg_rows: Optional[MsgRowsSource],
) -> Tuple[Any, Optional[Dict[str, Any]]]:
    """Validates `row[column_name]` strictly; on corruption returns `(restored_value, repair_record)` without DB writes.

    When `msg_rows` is a callable, it is invoked only if the column fails to parse and requires a snapshot lookup.
    """
    raw = row.get(column_name) if row else None
    val, err = parse_strict_json_field(raw, default)
    if err is None:
        return val, None

    restored_from_msg_id = ""
    restored_from_seq = 0
    if column_name == "token_ledger_json":
        restored = _copy_default(default)
        notice = f"Reset corrupt {column_name} to default ({err})."
    elif column_name == "compacted_view_json":
        restored = {"compacted_up_to_seq": 0, "blocks": []}
        notice = f"Reset corrupt {column_name} to empty ({err}); history will re-compact on the next turn."
    else:
        rows_list = (msg_rows() if callable(msg_rows) else msg_rows) or []
        snap_val, mid, seq, found = _find_newest_snapshot_value(rows_list, column_name)
        if found:
            restored = snap_val
            restored_from_msg_id = mid
            restored_from_seq = seq
            notice = f"Restored corrupt {column_name} from Turn #{seq} ({mid})."
        else:
            restored = _copy_default(default)
            notice = f"Reset corrupt {column_name} to default ({err}; no parseable assistant snapshot found)."

    return restored, {
        "column_name": column_name,
        "raw_value": str(raw if raw is not None else ""),
        "error_message": err,
        "restored_from_msg_id": restored_from_msg_id,
        "restored_from_seq": restored_from_seq,
        "notice": notice,
    }


def heal_session_row_in_memory(
    row: Optional[Dict[str, Any]],
    msg_rows: Optional[MsgRowsSource],
) -> Dict[str, Any]:
    """Validates all five chat_sessions JSON columns in memory (zero DB writes), lazily loading snapshots at most once on corruption."""
    cached_rows: List[List[Dict[str, Any]]] = []

    def _lazy_rows() -> List[Dict[str, Any]]:
        if not cached_rows:
            loaded = (msg_rows() if callable(msg_rows) else msg_rows) or []
            cached_rows.append(loaded)
        return cached_rows[0]

    defaults = (
        ("working_set_json", "working_set", []),
        ("token_ledger_json", "token_ledger", {}),
        ("compacted_view_json", "compacted_view", {"compacted_up_to_seq": 0, "blocks": []}),
        ("active_plan_json", "active_plan", {}),
        ("web_chat_state_json", "web_chat_state", {}),
    )
    out: Dict[str, Any] = {"repair_notices": [], "repaired_columns": []}
    for col_name, out_key, default_val in defaults:
        val_h, rep_h = heal_field_in_memory(row, col_name, default_val, _lazy_rows)
        out[out_key] = val_h
        if rep_h is not None:
            out["repair_notices"].append(rep_h["notice"])
            out["repaired_columns"].append(col_name)
    return out
