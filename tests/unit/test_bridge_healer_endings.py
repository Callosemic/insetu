"""Unit tests verifying the Bridge AI patch healer treats a cut-off llm.complete reply as a heal exception."""

from unittest.mock import patch

from insetu.core.bridge.engine_bridge import bridge_bp
from insetu.core.llm.llm_telemetry import select_session_llm_calls
from insetu.core.topology.engine_topology import force_topology_scan

from .workspace_fixtures import make_sse_response


def test_bridge_healer_records_exception_on_cutoff(agent_workspace, seed_api_llm_profile):
    """The Bridge AI patch healer treats a cut-off reply as a heal exception and stages nothing from the truncated output."""
    (agent_workspace["repo"] / "mod_a.py").write_text("X = 1\nY = 2\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default", driver="anthropic")
    bridge_ctx = bridge_bp.get_context("default")

    c_open, c_sep, c_rep = "<" * 7, "=" * 7, ">" * 7 + " REPLACE"
    bad_patch = (
        f"{c_open} FILE: vfs://alpha/mod_a.py\n"
        f"{c_open} SEARCH\nX = 999\n{c_sep}\nX = 2\n{c_rep}"
    )
    cutoff_healed_patch = (
        f"{c_open} FILE: vfs://alpha/mod_a.py\n"
        f"{c_open} SEARCH\nX = 1\n{c_sep}\nX = 2\n{c_rep}"
    )

    with patch("insetu.core.llm.llm_drivers.open_fetch_stream", return_value=make_sse_response("anthropic", "cut_off", text=cutoff_healed_patch)):
        sync_res = bridge_ctx.call(
            "bridge.sync",
            text=bad_patch,
            active_files=["vfs://alpha/mod_a.py"],
            dry_run=True,
            repair_mode="ai_assisted",
            auto_heal=True,
            max_heal_passes=1,
            wait=True,
        )

    assert not sync_res.get("can_commit"), f"Cut-off healer reply must not verify/commit: {sync_res!r}"
    assert not sync_res.get("healed_cells"), f"Cut-off healer reply must not stage healed cells: {sync_res!r}"
    audit_rows = bridge_ctx.db.execute(
        "SELECT verification_status, verification_error FROM bridge_heal_audit ORDER BY timestamp DESC LIMIT 1"
    ).fetchall()
    assert audit_rows, "Expected a bridge_heal_audit row"
    assert audit_rows[0]["verification_status"] == "exception", (
        f"Expected verification_status='exception' on cut-off reply, got {dict(audit_rows[0])!r}"
    )
    llm_rows = select_session_llm_calls(bridge_ctx, None, limit=1, newest_first=True)
    assert llm_rows
    assert dict(llm_rows[0])["attempts"] == 1 and dict(llm_rows[0])["ended"] == "cut_off"
