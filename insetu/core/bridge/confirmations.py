"""The bridge's authority checks: who may confirm a candidate file, and the session's read-only files.

URIs point to files and can't be ambiguous. When a header doesn't name its file exactly, the bridge asks
(`needs_confirmation`) and the person chooses a candidate; the choice comes back as `confirmed_candidates` or as a
`resolutions[...].selected_uri`. A machine (an agent, a routine, an MCP client) can't make that choice for a person.

Before it records anything, the bridge also applies the session rule (insetu.core.session_writes) to the files it is
about to write, so a refusal leaves no ledger entry; akasa's write gate applies the same rule again when files are written.
"""
from typing import Any, Dict, List

from insetu.core.sdk import get_current_baggage, get_current_origin, origin_class
from insetu.core.session_writes import current_write_session, session_readonly, session_write_refusal


def machine_confirmation_refusal(data: Dict[str, Any]) -> str:
    """The refusal when a call that a person didn't start (origin 'ui' or 'cli') supplies a confirmation, else "".
    A missing origin counts as a machine's."""
    picks = [k for k, v in (data.get("confirmed_candidates") or {}).items() if v]
    picks += [k for k, v in (data.get("resolutions") or {}).items() if isinstance(v, dict) and v.get("selected_uri")]
    if not picks or origin_class(get_current_origin()) == "human":
        return ""
    return (
        f"Refused: only a person may confirm which file a patch header means ({', '.join(sorted(picks))}). "
        "Send the patch without confirmations and the bridge will ask, or name each file with its exact URI."
    )


def refuse_session_writes(telemetry: Dict[str, Any], workspace_id: str, written: List[str], dry_run: bool) -> None:
    """Fails the transaction (can_commit False, with the reason) when the session rule refuses a file it would write.
    A candidate a person confirmed (only a person may: machine_confirmation_refusal) that is a read-only file of the
    session it was confirmed in goes ahead: read-only stops machines, not the person, and their pick counts as their
    okay (authorship §4; the owner's call 12-22). Its patch is flagged `read_only_okayed` and the answer says the file
    is read-only in this session (the session is the open write session, else the call's session_id). A dry run writes
    nothing, so without a session it is not refused; inside one it reports what the commit would."""
    sid = current_write_session() or str(get_current_baggage().get("session_id") or "")
    refusal = session_write_refusal(workspace_id, written) if (sid or not dry_run) else ""
    readonly = session_readonly(workspace_id, sid) if sid else None
    okayed = sorted({p.get("resolved_file") for p in telemetry.get("patches") or []
                     if p.get("resolution_type") == "confirmed_candidate" and p.get("okayed")} & set(readonly or ()))
    for patch in telemetry.get("patches") or []:
        if patch.get("resolved_file") in okayed and "read_only_okayed" not in (patch.get("flags") or []):
            patch["flags"] = list(patch.get("flags") or []) + ["read_only_okayed"]
    if okayed and not refusal:
        names = ", ".join(f"'{fp}'" for fp in okayed)
        telemetry["warning"] = (f"{names} is read-only in session '{sid}'; it is written because you picked it, as your "
                                "own change.")
    if refusal:
        telemetry.update({"can_commit": False, "status": "failed", "message": refusal, "error": refusal})
