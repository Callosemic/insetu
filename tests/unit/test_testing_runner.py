"""Part 2 1b tests for insetu.core.testing (rows 2.1-2.14 + carry-over item 6 + PYTEST_DISCOVERY_MANDATE)."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

from akasa.db import apply_declarative_schema, get_connection
from akasa.utils import load_config
from akasa.workers import sweep_ephemeral_artifacts
import insetu.core.sdk as insetu_sdk
from insetu.core import protected_changes
from insetu.core.llm.llm_telemetry import telemetry_session_scope
from insetu.core.mcp import engine_mcp
from insetu.core.sdk import (
    create_scratch_dir,
    execute_vfs_save,
    execution_frame,
    get_registered_capabilities,
    is_protected_vfs_target,
    provision_workspace_schemas,
    reset_kernel_state,
)
from insetu.core.system.security_io import child_env
from insetu.core.testing.engine_testing import testing_bp
from insetu.core.testing.run_ledger import TESTING_SCHEMA, get_run_record, insert_run_record, list_run_records, sweep_old_unpinned_runs
from insetu.core.testing.runner import (
    apply_patch_to_scratch,
    classify_run_result,
    compare_runs,
    mark_expected_failures,
    validate_selection,
)
from insetu.core.topology.engine_topology import TOPOLOGY_SCHEMA, force_topology_scan, mount_topology_volumes_dynamically
from tests.fitness.rules_python import check_pytest_discovery_mandate, check_single_test_runner_mandate
from tests.unit.person_entry import as_person


@pytest.fixture
def testing_workspace(tmp_path):
    """Creates an isolated workspace with repo 'alpha' using tmp_path and always resets kernel state."""
    root = tmp_path.resolve()
    ctrl = root / ".insetu"
    (ctrl / "cache" / "db").mkdir(parents=True, exist_ok=True)
    repo = root / "alpha"
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "test_ok.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
    (ctrl / "host.json").write_text(json.dumps({"port": 5005}), encoding="utf-8")
    (ctrl / "workspaces.json").write_text(
        json.dumps({"workspaces": {"default": {"config_path": "config.json"}}, "active_workspace": "default"}),
        encoding="utf-8",
    )
    (ctrl / "config.json").write_text(
        json.dumps({
            "workspace_root": root.as_posix(),
            "extensions": ["config"],
            "target_repos": [{"repo_dir": "alpha", "title": "Alpha", "exts": [".py", ".md", ".toml", ".json"]}],
        }),
        encoding="utf-8",
    )
    reset_kernel_state(cwd=root.as_posix(), control_dir=".insetu")
    provision_workspace_schemas("default")
    apply_declarative_schema("topology", TOPOLOGY_SCHEMA, "default")
    apply_declarative_schema("testing", TESTING_SCHEMA, "default")
    mount_topology_volumes_dynamically(load_config("default"), workspace_id="default")
    force_topology_scan("default")
    try:
        yield root, repo
    finally:
        reset_kernel_state()


@pytest.fixture
def testing_workspace_two_repos(tmp_path):
    """Creates an isolated workspace with both 'alpha' and 'beta' declared before load_config."""
    root = tmp_path.resolve()
    ctrl = root / ".insetu"
    (ctrl / "cache" / "db").mkdir(parents=True, exist_ok=True)
    alpha = root / "alpha"
    beta = root / "beta"
    (alpha / "tests").mkdir(parents=True, exist_ok=True)
    (alpha / "tests" / "test_ok.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
    (beta / "tests").mkdir(parents=True, exist_ok=True)
    (beta / "b.py").write_text("B = 1\n", encoding="utf-8")
    (ctrl / "host.json").write_text(json.dumps({"port": 5005}), encoding="utf-8")
    (ctrl / "workspaces.json").write_text(
        json.dumps({"workspaces": {"default": {"config_path": "config.json"}}, "active_workspace": "default"}),
        encoding="utf-8",
    )
    (ctrl / "config.json").write_text(
        json.dumps({
            "workspace_root": root.as_posix(),
            "extensions": ["config"],
            "target_repos": [
                {"repo_dir": "alpha", "title": "Alpha", "exts": [".py", ".md", ".toml", ".json"]},
                {"repo_dir": "beta", "title": "Beta", "exts": [".py", ".md", ".toml", ".json"]},
            ],
        }),
        encoding="utf-8",
    )
    reset_kernel_state(cwd=root.as_posix(), control_dir=".insetu")
    provision_workspace_schemas("default")
    apply_declarative_schema("topology", TOPOLOGY_SCHEMA, "default")
    apply_declarative_schema("testing", TESTING_SCHEMA, "default")
    mount_topology_volumes_dynamically(load_config("default"), workspace_id="default")
    force_topology_scan("default")
    try:
        yield root, alpha, beta
    finally:
        reset_kernel_state()


@pytest.fixture
def testing_client(testing_workspace):
    app = as_person(Flask(__name__))
    app.register_blueprint(testing_bp.bp)
    return app.test_client()


def _immediate_jobs_count() -> int:
    conn = get_connection("workers", workspace_id="default")
    return int(conn.execute("SELECT COUNT(*) AS cnt FROM immediate_jobs").fetchone()["cnt"])


def _poll_run_final(client, run_id: str, timeout: float = 10.0) -> dict:
    final_states = {"passed", "failed", "errored", "timed_out", "cancelled", "interrupted"}
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        resp = client.get(f"/api/default/testing/run/{run_id}")
        if resp.status_code == 200:
            last = resp.get_json() or {}
            if last.get("status") in final_states and last.get("finished_at"):
                return last
        time.sleep(0.05)
    return last


def _write_testing_md(repo: Path, template: str, name: str = "unit", timeout: int = 60) -> None:
    settings_dir = repo / ".insetu-data" / "settings"
    settings_dir.mkdir(parents=True, exist_ok=True)
    (settings_dir / "testing.md").write_text(
        f"---\ncommands:\n  {name}:\n    template: {json.dumps(template)}\n    timeout: {timeout}\n---\n",
        encoding="utf-8",
    )


def _marker_template(marker_path: Path, with_tests: bool = True) -> str:
    tests_part = " {tests}" if with_tests else ""
    return f"{sys.executable} -c \"open('{marker_path.as_posix()}','w').write('ran')\"{tests_part} --junitxml={{junit_xml}}"


# --- Carry-over Item 6: SDK Re-exports of akasa scratch helpers ---

def test_sdk_reexports_akasa_scratch_helpers():
    """Carry-over Item 6: insetu.core.sdk re-exports akasa's scratch helpers for Part 2's runner."""
    for name in (
        "create_scratch_dir",
        "write_scratch_files",
        "remove_scratch_dir",
        "register_ephemeral_artifact",
        "open_job_output",
        "read_file_range",
    ):
        assert hasattr(insetu_sdk, name), f"insetu.core.sdk must re-export {name}"


# --- Row 2.1 & 2.2: Approval & Template Placeholders ---

def test_approved_template_with_selection(testing_workspace, testing_client):
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest {{tests}} --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        appr = testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    assert appr.status_code == 200
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "selection": ["tests/test_ok.py"]})
    assert resp.status_code == 202
    assert resp.get_json().get("run_id")


def test_junit_xml_filled_only_by_insetu(testing_workspace, testing_client):
    root, repo = testing_workspace
    evil_xml = root / "evil.xml"
    tpl = f"{sys.executable} -m pytest {{tests}} --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        resp = testing_client.post(
            "/api/default/testing/run",
            json={"repo": "alpha", "command_name": "unit", "junit_xml": evil_xml.as_posix()},
        )
    assert resp.status_code == 202
    run_id = resp.get_json()["run_id"]
    settled = _poll_run_final(testing_client, run_id, timeout=10.0)
    assert settled.get("status") == "passed"
    assert not evil_xml.exists(), "Caller-supplied junit_xml path must never be written"
    xml_p = Path(settled.get("xml_path") or "")
    assert xml_p.is_file()
    assert xml_p.resolve().is_relative_to((root / ".insetu" / "cache").resolve())


def test_command_without_tests_placeholder_refuses_selection(testing_workspace, testing_client):
    root, repo = testing_workspace
    marker = root / "no_tests_marker"
    tpl = _marker_template(marker, with_tests=False)
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    before_jobs = _immediate_jobs_count()
    with execution_frame(origin="ui"):
        resp = testing_client.post(
            "/api/default/testing/run",
            json={"repo": "alpha", "command_name": "unit", "selection": ["tests/test_ok.py"]},
        )
    assert resp.status_code == 400
    assert _immediate_jobs_count() == before_jobs
    assert not marker.exists()


def test_edited_template_needs_approval(testing_workspace, testing_client):
    root, repo = testing_workspace
    marker = root / "edited_marker"
    tpl_v1 = _marker_template(marker)
    _write_testing_md(repo, tpl_v1)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl_v1})
    tpl_v2 = tpl_v1 + " -q"
    _write_testing_md(repo, tpl_v2)
    before_jobs = _immediate_jobs_count()
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    assert resp.status_code == 403
    assert resp.get_json().get("status") == "needs_approval"
    assert _immediate_jobs_count() == before_jobs
    assert not marker.exists()


def test_undeclared_repo_needs_approval(testing_workspace, testing_client):
    before_jobs = _immediate_jobs_count()
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha"})
    assert resp.status_code == 403
    body = resp.get_json()
    assert body.get("status") == "needs_approval"
    assert body.get("suggestion")
    assert _immediate_jobs_count() == before_jobs


# --- Row 2.3: Approval Origin & MCP Gating ---

@pytest.mark.parametrize("origin", ["agent", "routine", "mcp", "worker", "internal"])
def test_approve_refuses_non_human_origins(testing_workspace, testing_client, origin):
    with execution_frame(origin=origin):
        resp = testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": "pytest {junit_xml}"})
    assert resp.status_code == 403


def test_approve_hidden_from_mcp():
    """Guard: testing.approve and testing.run are hidden from MCP."""
    spec = get_registered_capabilities().get("testing.approve")
    assert spec is not None
    assert spec.get("mcp_expose") is False
    ctx = type("Ctx", (), {"workspace_id": "default"})()
    names = {t["name"] for t in engine_mcp._build_mcp_tools_list(ctx)}
    assert "testing.approve" not in names
    assert "testing.run" not in names


# --- Row 2.4 & 2.5: Selections ---

UNSAFE_SELECTIONS = [
    "--basetemp=/tmp/evil",
    "-p",
    "/etc/passwd",
    "../outside.py",
    "symlink_out.py",
    "tests/does_not_exist.py",
    "tests/test_ok.py::test_unknown_id",
    "",
]


@pytest.mark.parametrize("bad_sel", UNSAFE_SELECTIONS)
def test_selection_rejects_unsafe_kind(testing_workspace, bad_sel):
    root, repo = testing_workspace
    outside = root.parent / "outside_target.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    sym = repo / "symlink_out.py"
    if not sym.exists():
        os.symlink(outside.as_posix(), sym.as_posix())
    try:
        ctx = testing_bp.get_context("default")
        ok, resolved, err = validate_selection(ctx, "alpha", [bad_sel])
        assert not ok
        assert err != "not_implemented"
        assert resolved == []
    finally:
        outside.unlink(missing_ok=True)


@pytest.mark.parametrize("bad_sel", UNSAFE_SELECTIONS)
def test_run_rejects_unsafe_selection_and_spawns_nothing(testing_workspace, testing_client, bad_sel):
    root, repo = testing_workspace
    marker = root / "unsafe_sel_marker"
    tpl = _marker_template(marker)
    _write_testing_md(repo, tpl)
    outside = root.parent / "outside_target_route.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    sym = repo / "symlink_out.py"
    if not sym.exists():
        os.symlink(outside.as_posix(), sym.as_posix())
    try:
        with execution_frame(origin="ui"):
            testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        before_jobs = _immediate_jobs_count()
        with execution_frame(origin="ui"):
            resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "selection": [bad_sel]})
        assert resp.status_code == 400
        assert _immediate_jobs_count() == before_jobs
        assert not marker.exists(), f"Process must not spawn for unsafe selection {bad_sel!r}"
    finally:
        outside.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "good_sel,kwargs",
    [
        (["tests/test_ok.py"], {}),
        (["tests/test_ok.py::test_one"], {"known_test_ids": ["tests/test_ok.py::test_one"]}),
        (["last_failed"], {"known_test_ids": ["tests/test_ok.py::test_one"], "last_failed_ids": ["tests/test_ok.py::test_one"]}),
        (["patch_touched"], {"patch_touched_files": ["tests/test_ok.py"]}),
    ],
)
def test_selection_accepts_valid_kind_and_marks_partial(testing_workspace, good_sel, kwargs):
    ctx = testing_bp.get_context("default")
    ok, resolved, err = validate_selection(ctx, "alpha", good_sel, **kwargs)
    assert ok, err
    assert len(resolved) == 1


# --- Row 2.6: Origins & Route Split ---

@pytest.mark.parametrize("origin", ["ui", "cli"])
def test_run_starts_for_human_origins(testing_workspace, testing_client, origin):
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest {{tests}} --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    with execution_frame(origin=origin):
        resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    assert resp.status_code == 202


@pytest.mark.parametrize("origin", ["agent", "routine", "mcp", None])
def test_request_creates_requested_run_without_spawning(testing_workspace, testing_client, origin):
    root, repo = testing_workspace
    marker = root / f"req_marker_{origin}"
    tpl = _marker_template(marker)
    _write_testing_md(repo, tpl)
    before_jobs = _immediate_jobs_count()
    if origin is None:
        resp = testing_client.post("/api/default/testing/request", json={"repo": "alpha", "command_name": "unit"})
    else:
        with execution_frame(origin=origin):
            resp = testing_client.post("/api/default/testing/request", json={"repo": "alpha", "command_name": "unit"})
    assert resp.status_code in (200, 201, 202)
    run_id = resp.get_json().get("run_id")
    assert run_id
    rec = get_run_record(testing_bp.get_context("default"), run_id)
    assert rec is not None and rec["status"] == "requested"
    assert _immediate_jobs_count() == before_jobs
    assert not marker.exists()


def test_run_starts_requested_run_by_id(testing_workspace, testing_client):
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest {{tests}} --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    with execution_frame(origin="agent"):
        req_resp = testing_client.post("/api/default/testing/request", json={"repo": "alpha", "command_name": "unit"})
    run_id = req_resp.get_json().get("run_id")
    with execution_frame(origin="ui"):
        start_resp = testing_client.post("/api/default/testing/run", json={"run_id": run_id})
    assert start_resp.status_code == 202


# --- Row 2.7: Protected Targets ---

@pytest.mark.parametrize(
    "rel_target",
    [
        "vfs://alpha/conftest.py",
        "vfs://alpha/tests/conftest.py",
        "vfs://alpha/tests/run_unit_tests.py",
        "vfs://alpha/pyproject.toml",
        "vfs://alpha/.insetu-data/settings/testing.md",
        "vfs://alpha/.insetu-data/settings.local/testing.md",
    ],
)
def test_protected_target_machine_held_editor_allowed(testing_workspace, rel_target):
    protected_changes.install()
    with execution_frame(origin="agent"):
        mach_res = execute_vfs_save("default", rel_target, "# machine edit\n")
    assert isinstance(mach_res, dict) and mach_res.get("status") == "pending_confirmation", f"Expected hold for {rel_target}, got {mach_res}"
    with execution_frame(origin="ui"):
        ed_res = execute_vfs_save("default", rel_target, "# editor edit\n", data={protected_changes.SOURCE_KEY: protected_changes.EDITOR_SOURCE})
    assert isinstance(ed_res, dict) and ed_res.get("status") == "accepted"


def test_approved_entry_script_stays_protected_after_restart(testing_workspace, testing_client):
    from akasa import vfs as _akasa_vfs
    from insetu.core.sdk import hooks as _hooks

    root, repo = testing_workspace
    (repo / "scripts").mkdir(exist_ok=True)
    (repo / "scripts" / "run_custom_tests.py").write_text("print('ok')\n", encoding="utf-8")
    tpl = f"{sys.executable} scripts/run_custom_tests.py --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        appr = testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    assert appr.status_code == 200
    _akasa_vfs._PROTECTED_VFS_TARGETS.discard(("scripts", "run_custom_tests.py"))
    assert not is_protected_vfs_target("vfs://alpha/scripts/run_custom_tests.py")
    _hooks.emit("workspace_boot", workspace_id="default")
    assert is_protected_vfs_target("vfs://alpha/scripts/run_custom_tests.py")

    (repo / "pkg_runner").mkdir(exist_ok=True)
    (repo / "pkg_runner" / "entry.py").write_text("print('m')\n", encoding="utf-8")
    mod_tpl = f"{sys.executable} -m pkg_runner.entry --junitxml={{junit_xml}}"
    _write_testing_md(repo, mod_tpl, name="mod_unit")
    with execution_frame(origin="ui"):
        appr_m = testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "mod_unit", "template": mod_tpl})
    assert appr_m.status_code == 200
    _akasa_vfs._PROTECTED_VFS_TARGETS.discard(("pkg_runner", "entry.py"))
    assert not is_protected_vfs_target("vfs://alpha/pkg_runner/entry.py")
    _hooks.emit("workspace_boot", workspace_id="default")
    assert is_protected_vfs_target("vfs://alpha/pkg_runner/entry.py")


# --- Row 2.8: Jobs Lifecycle ---

def test_run_returns_202_and_streams_log_by_offset(testing_workspace, testing_client):
    root, repo = testing_workspace
    tpl = f'{sys.executable} -c "import time; print(\'step1\', flush=True); time.sleep(0.4); print(\'step2\', flush=True)"'
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    assert resp.status_code == 202
    run_id = resp.get_json()["run_id"]
    time.sleep(0.15)
    log1 = testing_client.get(f"/api/default/testing/run/{run_id}/log?offset=0").get_json()
    time.sleep(0.5)
    log2 = testing_client.get(f"/api/default/testing/run/{run_id}/log?offset={log1['next_offset']}").get_json()
    assert log2["next_offset"] > log1["next_offset"]


def test_run_coalesces_duplicate_request(testing_workspace, testing_client):
    root, repo = testing_workspace
    tpl = f'{sys.executable} -c "import time; time.sleep(1.0)"'
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r1 = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
        r2 = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.get_json()["run_id"] == r2.get_json()["run_id"]


def test_stop_kills_tree_and_marks_cancelled(testing_workspace, testing_client):
    root, repo = testing_workspace
    tpl = f'{sys.executable} -c "import time; time.sleep(15)"'
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
        run_id = r.get_json()["run_id"]
        stop_r = testing_client.post("/api/default/testing/stop", json={"run_id": run_id})
    assert stop_r.status_code == 200
    rec = testing_client.get(f"/api/default/testing/run/{run_id}").get_json()
    assert rec["status"] == "cancelled"


def test_restart_failed_job_reads_interrupted(testing_workspace, testing_client):
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "run_intr_1", "repo": "alpha", "job_id": "job_intr_1", "status": "running"})
    w_conn = get_connection("workers", workspace_id="default")
    w_conn.execute(
        "INSERT OR REPLACE INTO immediate_jobs (id, ext_name, callback_name, status, status_message, created_at, updated_at) VALUES (?, 'testing', 'run_task', 'failed', 'Interrupted by system reboot.', ?, ?)",
        ("job_intr_1", time.time(), time.time()),
    )
    w_conn.commit()
    resp = testing_client.get("/api/default/testing/run/run_intr_1")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "interrupted"
    assert body.get("finished_at", 0) > 0


@pytest.mark.skipif(os.name != "posix", reason="POSIX pid check")
def test_child_survival_across_restart_probe(testing_workspace, testing_client):
    """Starts a sleeping run, simulates worker restart, and asserts status='interrupted' and child_survived boolean recorded."""
    root, repo = testing_workspace
    pid_file = root / "probe_child.pid"
    tpl = f'{sys.executable} -c "import os, time; open({pid_file.as_posix()!r}, \'w\').write(str(os.getpid())); time.sleep(20)"'
    _write_testing_md(repo, tpl)
    child_pid = None
    try:
        with execution_frame(origin="ui"):
            testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
            r = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
        assert r.status_code == 202
        run_id = r.get_json()["run_id"]
        deadline = time.time() + 3.0
        while time.time() < deadline and not (pid_file.exists() and pid_file.read_text(encoding="utf-8").strip()):
            time.sleep(0.05)
        assert pid_file.exists()
        child_pid = int(pid_file.read_text(encoding="utf-8").strip())
        pid_deadline = time.time() + 5.0
        while time.time() < pid_deadline:
            d_pre = testing_client.get(f"/api/default/testing/run/{run_id}").get_json() or {}
            if (d_pre.get("result") or {}).get("child_pid"):
                break
            time.sleep(0.05)
        # Simulate restart: mark in-flight immediate_jobs interrupted as start_workers() does on boot
        w_conn = get_connection("workers", workspace_id="default")
        w_conn.execute("UPDATE immediate_jobs SET status='failed', status_message='Interrupted by system reboot.' WHERE status IN ('pending', 'processing')")
        w_conn.commit()
        detail = testing_client.get(f"/api/default/testing/run/{run_id}").get_json()
        assert detail["status"] == "interrupted"
        assert detail.get("child_survived") is True
    finally:
        if child_pid:
            try:
                os.kill(child_pid, 9)
            except ProcessLookupError:
                pass


def test_two_repos_share_group_id(testing_workspace_two_repos):
    root, alpha, beta = testing_workspace_two_repos
    app = Flask(__name__)
    app.register_blueprint(testing_bp.bp)
    client = app.test_client()
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(alpha, tpl)
    _write_testing_md(beta, tpl)
    with execution_frame(origin="ui"):
        client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        client.post("/api/default/testing/approve", json={"repo": "beta", "command_name": "unit", "template": tpl})
        resp = client.post("/api/default/testing/run", json={"repos": ["alpha", "beta"], "command_name": "unit"})
    assert resp.status_code == 202
    body = resp.get_json()
    assert body.get("group_id")
    assert len(body.get("run_ids") or []) == 2


# --- Row 2.9: Records, Session Attribution & Retention ---

def test_run_session_attribution(testing_workspace, testing_client):
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        with telemetry_session_scope("ses_A", "default"):
            r_ses = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
        assert r_ses.status_code == 202
        _poll_run_final(testing_client, r_ses.get_json()["run_id"], timeout=10.0)
        r_tab = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    assert r_tab.status_code == 202
    assert r_ses.get_json()["run_id"] != r_tab.get_json()["run_id"]
    ctx = testing_bp.get_context("default")
    assert get_run_record(ctx, r_ses.get_json()["run_id"])["session_id"] == "ses_A"
    assert get_run_record(ctx, r_tab.get_json()["run_id"])["session_id"] == ""


def test_run_retention_and_pinned_baseline(testing_workspace):
    """Rule: last 20 unpinned runs are kept; pinned runs do not count toward the 20 and are never swept."""
    ctx = testing_bp.get_context("default")
    # Seed 1 pinned (run_00) + 21 unpinned (run_01..run_21) -> run_01 (oldest unpinned) is swept.
    for idx in range(22):
        insert_run_record(ctx, {"run_id": f"run_{idx:02d}", "repo": "alpha", "status": "passed", "pinned": 1 if idx == 0 else 0, "created_at": float(idx)})
    swept = sweep_old_unpinned_runs(ctx, "alpha", keep=20)
    assert swept == 1
    assert get_run_record(ctx, "run_00") is not None, "Pinned baseline must survive"
    assert get_run_record(ctx, "run_01") is None, "Oldest unpinned run must be swept"
    for idx in range(2, 22):
        assert get_run_record(ctx, f"run_{idx:02d}") is not None


def test_scratch_swept_after_restart(testing_workspace):
    """Guard: expired scratch directory is swept by sweep_ephemeral_artifacts."""
    root, _ = testing_workspace
    expired = root / ".insetu" / "cache" / "expired_test_scratch"
    expired.mkdir(parents=True, exist_ok=True)
    w_conn = get_connection("workers", workspace_id="default")
    old_ts = time.time() - 90000
    w_conn.execute(
        "INSERT INTO ephemeral_artifacts (id, filepath, module_owner, created_at, expires_at) VALUES ('e1', ?, 'testing_scratch', ?, ?)",
        (expired.as_posix(), old_ts, old_ts + 10),
    )
    w_conn.commit()
    sweep_ephemeral_artifacts(workspace_id="default")
    assert not expired.exists()


# --- Row 2.10: Result Classification ---

@pytest.mark.parametrize(
    "exit_code,xml_text,output_tail,timed_out,cancelled,partial,expected_status",
    [
        (0, '<testsuite tests="1"><testcase classname="t" name="a"/></testsuite>', "", False, False, False, "passed"),
        (0, '<testsuite tests="1"><testcase classname="t" name="a"/></testsuite>', "", False, False, True, "passed"),
        (1, '<testsuite tests="1" failures="1"><testcase classname="t" name="a"><failure message="boom">tb</failure></testcase></testsuite>', "", False, False, False, "failed"),
        (2, '<testsuite tests="1" errors="1"><testcase classname="t" name="a"><error message="import">tb</error></testcase></testsuite>', "", False, False, False, "errored"),
        (1, None, "Traceback (most recent call last):\n  File \"x.py\"\nRuntimeError: crash", False, False, False, "errored"),
        (1, '<testsuite tests="1"><testcase classname="t" name="a"/></testsuite>', "", False, False, False, "errored"),
        (-9, None, "", True, False, False, "timed_out"),
        (-9, None, "", False, True, False, "cancelled"),
        (1, None, "FAIL: some_test", False, False, False, "failed"),
        (127, None, "command not found", False, False, False, "errored"),
    ],
)
def test_result_classification(exit_code, xml_text, output_tail, timed_out, cancelled, partial, expected_status):
    res = classify_run_result(
        exit_code=exit_code,
        xml_text=xml_text,
        output_tail=output_tail,
        timed_out=timed_out,
        cancelled=cancelled,
        partial=partial,
    )
    assert res["status"] == expected_status
    assert res["partial"] is partial
    assert "degraded" in res
    if xml_text is None and expected_status == "failed":
        assert res.get("degraded") is True
        assert "no per-test results" in str(res.get("label", "")).lower()


# --- Row 2.11: Comparison & Expectations ---

def test_baseline_comparison_categories():
    base = {"passed_ids": ["t.a", "t.b", "t.c"], "failed_ids": ["t.d", "t.e"]}
    curr = {"passed_ids": ["t.a", "t.d", "t.new"], "failed_ids": ["t.b", "t.e"]}
    cmp_res = compare_runs(base, curr)
    assert cmp_res.get("newly_failing") == ["t.b"]
    assert cmp_res.get("fixed") == ["t.d"]
    assert cmp_res.get("still_failing") == ["t.e"]
    assert cmp_res.get("added") == ["t.new"]
    assert cmp_res.get("removed") == ["t.c"]


def test_partial_run_compares_own_tests_only():
    base = {"passed_ids": ["t.a", "t.b", "t.c"], "failed_ids": []}
    curr = {"passed_ids": ["t.a"], "failed_ids": []}
    cmp_res = compare_runs(base, curr, partial=True)
    assert cmp_res.get("removed") == []


def test_expected_failures_marking():
    curr = {"passed_ids": ["t.a"], "failed_ids": ["t.b", "t.e"], "failures": [{"test_id": "t.b", "message": "m1"}, {"test_id": "t.e", "message": "m2"}]}
    exp = mark_expected_failures(curr, ["t.b", "t.a"])
    assert "t.b" in exp.get("failed_as_expected", [])
    assert "t.a" in exp.get("passed_unexpectedly", [])
    assert "t.e" in exp.get("failed_unexpectedly", [])


# --- Row 2.12: Patch Target, Scratch Cleanup & Ref Refusal ---

@pytest.mark.parametrize(
    "kind,patch_text,expect_ok,scratch_check",
    [
        ("genesis", "<<<<<<< FILE: vfs://alpha/new_gen.py\n<<<<<<< SEARCH\n=======\nX = 1\n>>>>>>> REPLACE", True, ("alpha/new_gen.py", "X = 1")),
        ("delete_file", "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< DELETE_FILE\nFILE: vfs://alpha/tests/test_ok.py\n>>>>>>> EXECUTE", True, ("alpha/tests/test_ok.py", None)),
        ("textedit", "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< TEXTEDIT\ndef test_one():\n    assert {{-True}}{{+1 == 1}}\n>>>>>>> REPLACE", True, ("alpha/tests/test_ok.py", "1 == 1")),
        ("json_patch", '<<<<<<< FILE: vfs://alpha/sample.json\n<<<<<<< JSON_PATCH\n{"a": 2}\n>>>>>>> REPLACE', True, ("alpha/sample.json", '"a": 2')),
        ("move_file", "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< MOVE_FILE\nFROM: vfs://alpha/tests/test_ok.py\nTO: vfs://alpha/tests/test_moved.py\n>>>>>>> EXECUTE", True, ("alpha/tests/test_moved.py", "def test_one")),
        ("rename", "<<<<<<< RENAME\nTARGET: test_one\nREPLACE_WITH: test_renamed\nSCOPE: vfs://alpha/tests/**/*.py\n>>>>>>> EXECUTE", False, None),
        ("relocate", "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< RELOCATE\nSYMBOL: test_one\nFROM: vfs://alpha/tests/test_ok.py\nTO: vfs://alpha/tests/test_reloc.py\n>>>>>>> EXECUTE", True, ("alpha/tests/test_reloc.py", "def test_one")),
        ("non_applying", "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nNO_SUCH_LINE\n=======\nX\n>>>>>>> REPLACE", False, None),
    ],
)
def test_patch_target_kind(testing_workspace, kind, patch_text, expect_ok, scratch_check):
    root, repo = testing_workspace
    (repo / "sample.json").write_text('{"a": 1}\n', encoding="utf-8")
    force_topology_scan("default")
    before_test = (repo / "tests" / "test_ok.py").read_bytes()
    before_json = (repo / "sample.json").read_bytes()
    scratch_root = (root / ".insetu" / "cache" / f"scratch_{kind}").as_posix()
    ok, err, _ = apply_patch_to_scratch(testing_bp.get_context("default"), patch_text, ["alpha"], scratch_root)
    assert ok is expect_ok, err
    if kind == "rename":
        assert "RENAME" in err
    # Real tree must be byte-identical across all files
    assert (repo / "tests" / "test_ok.py").read_bytes() == before_test
    assert (repo / "sample.json").read_bytes() == before_json
    assert not (repo / "new_gen.py").exists()
    assert not (repo / "tests" / "test_moved.py").exists()
    assert not (repo / "tests" / "test_reloc.py").exists()
    # Scratch copy must carry the applied change
    if expect_ok and scratch_check is not None:
        rel_p, expected_sub = scratch_check
        target_in_scratch = Path(scratch_root) / rel_p
        if expected_sub is None:
            assert not target_in_scratch.exists()
        else:
            assert target_in_scratch.is_file()
            assert expected_sub in target_in_scratch.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "outcome,expected_status",
    [("pass", "passed"), ("fail", "failed"), ("stop", "cancelled")],
)
def test_patch_run_removes_scratch_after_pass_fail_or_stop(testing_workspace, testing_client, outcome, expected_status):
    root, repo = testing_workspace
    cache_dir = (root / ".insetu" / "cache").resolve()
    if outcome == "pass":
        tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    elif outcome == "fail":
        tpl = f'{sys.executable} -c "import sys; sys.exit(1)"'
    else:
        tpl = f'{sys.executable} -c "import time; time.sleep(15)"'
    _write_testing_md(repo, tpl)
    patch_text = "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE"
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "target": "patch", "patch_text": patch_text})
    assert r.status_code == 202
    run_id = r.get_json()["run_id"]
    if outcome == "stop":
        deadline = time.time() + 5.0
        running_rec = {}
        while time.time() < deadline:
            resp_d = testing_client.get(f"/api/default/testing/run/{run_id}")
            if resp_d.status_code == 200:
                running_rec = resp_d.get_json() or {}
                if running_rec.get("status") == "running" and running_rec.get("scratch_path"):
                    break
            time.sleep(0.05)
        assert running_rec.get("status") == "running"
        active_scratch = Path(running_rec["scratch_path"]).resolve()
        assert active_scratch.is_relative_to(cache_dir)
        assert active_scratch.is_dir(), "Scratch folder must exist while patch run is active"
        with execution_frame(origin="ui"):
            testing_client.post("/api/default/testing/stop", json={"run_id": run_id})
    settled = _poll_run_final(testing_client, run_id, timeout=10.0)
    assert settled.get("status") == expected_status
    raw_scratch = settled.get("scratch_path") or ""
    assert raw_scratch, "scratch_path must be recorded on the run record"
    scratch_dir = Path(raw_scratch).resolve()
    assert scratch_dir.is_relative_to(cache_dir)
    assert not scratch_dir.exists(), f"Scratch dir must be removed after {outcome}"
    w_conn = get_connection("workers", workspace_id="default")
    row = w_conn.execute("SELECT id FROM ephemeral_artifacts WHERE filepath=?", (scratch_dir.as_posix(),)).fetchone()
    assert row is None


def test_patch_single_repo_resolves_sibling_akasa(testing_workspace):
    root, repo = testing_workspace
    sibling = root / "akasa"
    sibling.mkdir()
    (sibling / "marker.py").write_text("SIB = 1\n", encoding="utf-8")
    patch_text = "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE"
    scratch_root = (root / ".insetu" / "cache" / "scratch_sib").as_posix()
    ok, err, _ = apply_patch_to_scratch(testing_bp.get_context("default"), patch_text, ["alpha"], scratch_root)
    assert ok, err
    assert (Path(scratch_root) / "akasa" / "marker.py").is_file()


def test_patch_two_repos_sees_both_patched_copies(testing_workspace_two_repos):
    root, alpha, beta = testing_workspace_two_repos
    patch_text = (
        "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 2 == 2\n>>>>>>> REPLACE\n"
        "<<<<<<< FILE: vfs://beta/b.py\n<<<<<<< SEARCH\nB = 1\n=======\nB = 2\n>>>>>>> REPLACE"
    )
    scratch_root = (root / ".insetu" / "cache" / "scratch_two").as_posix()
    ok, err, _ = apply_patch_to_scratch(testing_bp.get_context("default"), patch_text, ["alpha", "beta"], scratch_root)
    assert ok, err
    assert "B = 2" in (Path(scratch_root) / "beta" / "b.py").read_text(encoding="utf-8")


def test_patch_touching_protected_file_applies_in_scratch_without_live_hold(testing_workspace):
    root, repo = testing_workspace
    protected_changes.install()
    (repo / "pyproject.toml").write_text('[project]\nname = "alpha"\n', encoding="utf-8")
    force_topology_scan("default")
    patch_text = '<<<<<<< FILE: vfs://alpha/pyproject.toml\n<<<<<<< SEARCH\nname = "alpha"\n=======\nname = "alpha_patched"\n>>>>>>> REPLACE'
    scratch_root = (root / ".insetu" / "cache" / "scratch_prot").as_posix()
    ok, err, _ = apply_patch_to_scratch(testing_bp.get_context("default"), patch_text, ["alpha"], scratch_root)
    assert ok, err
    assert 'name = "alpha_patched"' in (Path(scratch_root) / "alpha" / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "alpha"' in (repo / "pyproject.toml").read_text(encoding="utf-8")
    assert protected_changes.list_pending() == []


def test_a_scratch_run_waits_for_no_one(testing_workspace):
    """What a commit would refuse for the person's sake (a full store, a RELOCATE with a protected end) runs in a scratch
    copy: nothing there waits, and the real tree is left alone."""
    root, repo = testing_workspace
    protected_changes.install()
    (repo / "conftest.py").write_text("K = 1\n", encoding="utf-8")
    (repo / "insetu").mkdir()
    (repo / "insetu" / "cli.py").write_text("z = 1\n", encoding="utf-8")
    (repo / "lib.py").write_text("def mv():\n    return 1\n\n\ndef stay():\n    return 2\n", encoding="utf-8")
    force_topology_scan("default")
    patch_text = (
        "<<<<<<< FILE: vfs://alpha/conftest.py\n<<<<<<< SEARCH\nK = 1\n=======\nK = 2\n>>>>>>> REPLACE\n"
        "<<<<<<< RELOCATE\nSYMBOL: mv\nFROM: vfs://alpha/lib.py\nTO: vfs://alpha/conftest.py\n>>>>>>> EXECUTE\n"
        "<<<<<<< DELETE_FILE\nFILE: vfs://alpha/insetu/cli.py\n>>>>>>> EXECUTE"
    )
    scratch_root = (root / ".insetu" / "cache" / "scratch_waits").as_posix()
    with patch.object(protected_changes, "MAX_PENDING", 0):
        ok, err, _ = apply_patch_to_scratch(testing_bp.get_context("default"), patch_text, ["alpha"], scratch_root)
    assert ok, err
    patched = (Path(scratch_root) / "alpha" / "conftest.py").read_text(encoding="utf-8")
    assert "K = 2" in patched and "def mv" in patched
    assert (repo / "conftest.py").read_text(encoding="utf-8") == "K = 1\n"


def test_patch_ignores_task_manage_and_query_context(testing_workspace):
    root, repo = testing_workspace
    patch_text = (
        "<<<<<<< FILE: ctx://plan/active_plan.md\n<<<<<<< TASK_MANAGE\nCOMPLETE: T1\n>>>>>>> EXECUTE\n"
        "<<<<<<< QUERY_CONTEXT\nvfs://alpha/tests/test_ok.py\n>>>>>>> EXECUTE\n"
        "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 3 == 3\n>>>>>>> REPLACE"
    )
    scratch_root = (root / ".insetu" / "cache" / "scratch_ign").as_posix()
    ok, err, _ = apply_patch_to_scratch(testing_bp.get_context("default"), patch_text, ["alpha"], scratch_root)
    assert ok, err
    assert "assert 3 == 3" in (Path(scratch_root) / "alpha" / "tests" / "test_ok.py").read_text(encoding="utf-8")


def test_ref_target_refused(testing_workspace, testing_client):
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "target": "ref"})
    assert resp.status_code == 400
    assert resp.get_json().get("error_code") == "ref_not_available"


# --- Row 2.13: SINGLE_TEST_RUNNER_MANDATE ---

@pytest.mark.parametrize(
    "rel_path,source",
    [
        ("insetu/core/s1.py", 'from insetu.core.utils_core import execute_binary\ndef f(): return execute_binary(["pytest", "-q"])\n'),
        ("insetu/core/s2.py", 'def f(ctx): return ctx.exec.run(["pytest", "-q"])\n'),
        ("insetu/core/s3.py", 'from insetu.core.utils_core import execute_binary\ndef f(): return execute_binary(["python3", "-m", "unittest"])\n'),
        ("insetu/core/s4.py", 'from insetu.core.utils_core import execute_binary\ndef f(): return execute_binary(["python3", "tests/run_unit_tests.py"])\n'),
        ("insetu/core/s5.py", 'from insetu.core.utils_core import execute_binary as _eb\ndef f(): return _eb(["pytest"])\n'),
        ("insetu/core/s6.py", 'def f(ctx): return ctx.call("bridge.test", repo="alpha")\n'),
        ("insetu/core/s7.py", 'def f(ctx): return ctx.call("agent.run_test", repo="alpha")\n'),
        ("insetu/core/s8.py", "from insetu.core.bridge.bridge_test import run_repo_test_diagnostics\n"),
        ("insetu/core/agent/routines/b1.md", "---\nnodes:\n  - id: r\n    capability: agent.run_test\n---\n"),
        ("insetu/core/agent/routines/b2.md", "---\nnodes:\n  - id: r\n    capability: bridge.test\n---\n"),
        ("insetu/core/u1.js", 'export function f(api) { return api.post("bridge/test", {}); }\n'),
        ("insetu/core/u2.js", 'export function f(api) { return api.post("agent/run_test", {}); }\n'),
    ],
)
def test_single_test_runner_rule_catches_form(rel_path, source):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
        violations = check_single_test_runner_mandate(root, report=False)
        assert any("SINGLE_TEST_RUNNER_MANDATE" in v for v in violations), f"Expected violation on {rel_path}"


@pytest.mark.parametrize(
    "rel_path",
    [
        "tests/unit/sample.py",
        "scripts/sample.py",
        ".github/workflows/sample.py",
        "insetu/core/testing/runner.py",
    ],
)
def test_single_test_runner_rule_exempts_allowed_paths(rel_path):
    """Guard: tests/, scripts/, .github/, and insetu/core/testing/ are exempt."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('from insetu.core.utils_core import execute_binary\ndef f(): return execute_binary(["pytest"])\n', encoding="utf-8")
        assert check_single_test_runner_mandate(root, report=False) == []


# --- PYTEST_DISCOVERY_MANDATE ---

@pytest.mark.parametrize(
    "rel_path,source",
    [
        ("tests/unit/test_a.py", "class Helper:\n    def test_hidden(self):\n        assert True\n"),
        ("tests/unit/test_b.py", "class TestBadInit:\n    def __init__(self):\n        pass\n    def test_one(self):\n        assert True\n"),
        ("tests/unit/not_a_test_name.py", "def test_orphan():\n    assert True\n"),
        ("tests/unit/test_dup.py", "def test_same():\n    assert True\ndef test_same():\n    assert True\n"),
        ("tests/unit/test_empty_param.py", "import pytest\n@pytest.mark.parametrize('x', [])\ndef test_none(x):\n    assert x\n"),
        ("tests/unit/test_empty_file.py", "VALUE = 1\n"),
    ],
)
def test_pytest_discovery_mandate_catches_form(rel_path, source):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
        violations = check_pytest_discovery_mandate(root, report=False)
        assert any("PYTEST_DISCOVERY_MANDATE" in v for v in violations), f"Expected PYTEST_DISCOVERY_MANDATE on {rel_path}"


@pytest.mark.parametrize(
    "rel_path,source",
    [
        ("tests/unit/test_tc.py", "import unittest\nclass CustomCase(unittest.TestCase):\n    def test_ok(self): pass\n"),
        ("tests/unit/conftest.py", "import pytest\n@pytest.fixture\ndef fx(): return 1\n"),
        ("tests/unit/helper_mod.py", "def build_fixture(): return 1\n"),
    ],
)
def test_pytest_discovery_mandate_allows_valid_forms(rel_path, source):
    """Guard: TestCase subclasses with any name, conftest.py, and helper modules are allowed."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
        assert check_pytest_discovery_mandate(root, report=False) == []


# --- Row 2.14: Secret Env Guard ---

def test_requested_patch_run_persists_patch_and_verifies_digest(testing_workspace, testing_client):
    """Item 2i: testing.request stores patch text and digest; testing.run uses stored patch and refuses tampering."""
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    patch_text = "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE"
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    with execution_frame(origin="agent"):
        req = testing_client.post("/api/default/testing/request", json={"repo": "alpha", "command_name": "unit", "target": "patch", "patch_text": patch_text})
    assert req.status_code == 201
    run_id = req.get_json()["run_id"]
    patch_file = root / ".insetu" / "cache" / "test_runs" / f"{run_id}_req" / "patch.txt"
    assert patch_file.is_file()
    patch_file.write_text("tampered", encoding="utf-8")
    with execution_frame(origin="ui"):
        tampered_resp = testing_client.post("/api/default/testing/run", json={"run_id": run_id})
    assert tampered_resp.status_code == 400
    patch_file.write_text(patch_text, encoding="utf-8")
    with execution_frame(origin="ui"):
        ok_resp = testing_client.post("/api/default/testing/run", json={"run_id": run_id})
    assert ok_resp.status_code == 202


def test_plan_ledger_gate_requests_without_failing_and_refuses_strict(testing_workspace):
    """Decision 1a: #53 gate calls testing.request without failing in non-strict mode, and refuses strict mode before commit."""
    import threading as _threading
    from insetu.core.agent.envelope import RoutineEnvelope as _RoutineEnvelope
    from insetu.core.agent.plan_ledger import SENT_PATCH_ROUTINE as _SENT_PATCH_ROUTINE, execute_bridge_sync_and_test_gate as _exec_gate

    patch_text = "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE"
    calls = []
    states = {}

    class _FakeJobs:
        def update_progress(self, msg):
            return None

    class _FakeCtx:
        jobs = _FakeJobs()
        workspace_id = "default"

        def call(self, cap, **kwargs):
            calls.append(cap)
            if cap == "bridge.sync":
                return {"can_commit": True, "transaction_id": "tx_fake1", "summary": {"resolved": 1}}
            if cap == "testing.request":
                return {"status": "requested", "run_id": "run_req_1"}
            return {}

    env = _RoutineEnvelope(session_id="s1", user_prompt=patch_text)
    _exec_gate(
        _FakeCtx(), {"id": "apply"}, {"id": "yomama", "filepath": _SENT_PATCH_ROUTINE}, "yomama", env, _threading.Lock(),
        cur_step=1, total_nodes=1, user_prompt="", has_raw_patches=False, is_ai_assisted=False,
        active_profile_id=None, primary_repo_name="alpha", run_tests_val=True, strict_test_val=False,
        history_messages=[], final_response_text=patch_text, last_transaction_id=None,
        turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None,
        set_node_state_fn=lambda k, v: states.setdefault(k, v),
    )
    assert states["apply"]["status"] == "completed"
    assert states["apply"]["test_run_id"] == "run_req_1"
    assert "testing.request" in calls

    calls.clear()
    states.clear()
    _exec_gate(
        _FakeCtx(), {"id": "apply"}, {"id": "yomama", "filepath": _SENT_PATCH_ROUTINE}, "yomama", env, _threading.Lock(),
        cur_step=1, total_nodes=1, user_prompt="", has_raw_patches=False, is_ai_assisted=True,
        active_profile_id=None, primary_repo_name="alpha", run_tests_val=True, strict_test_val=True,
        history_messages=[], final_response_text=patch_text, last_transaction_id=None,
        turn_transaction_ids=[], committed_files=[], is_cancelled_fn=None,
        set_node_state_fn=lambda k, v: states.setdefault(k, v),
    )
    assert states["apply"]["status"] == "failed"
    assert "P18" in states["apply"]["error"]
    assert "bridge.sync" not in calls
    assert "llm.complete" not in calls


def test_routines_test_and_upkeep_read_no_missing_request_fields(testing_workspace):
    """Decision 1b: /test and /upkeep parse cleanly, use testing.request, and read no exit_code/stdout/stderr from it."""
    from insetu.core.agent.engine_agent import agent_bp as _agent_bp
    from insetu.core.agent.routine_loader import load_routine_definition as _load_routine

    ctx = _agent_bp.get_context("default")
    for rid in ("test", "upkeep"):
        rdef = _load_routine(ctx, rid)
        assert rdef and rdef.get("nodes"), f"Routine '{rid}' failed to parse"
        raw_str = json.dumps(rdef)
        assert "agent.run_test" not in raw_str
        assert "agent.resolve_test_command" not in raw_str
        assert "run_suite.exit_code" not in raw_str


def test_patch_runs_with_different_digests_do_not_coalesce(testing_workspace, testing_client):
    """Issue #1: patch runs with different digests must not coalesce."""
    root, repo = testing_workspace
    tpl = f'{sys.executable} -c "import time; time.sleep(0.8)"'
    _write_testing_md(repo, tpl)
    p1 = "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE"
    p2 = "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 2 == 2\n>>>>>>> REPLACE"
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r1 = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "target": "patch", "patch_text": p1})
        r2 = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "target": "patch", "patch_text": p2})
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.get_json()["run_id"] != r2.get_json()["run_id"]


def test_stop_and_pin_refuse_non_human_origins(testing_workspace, testing_client):
    """Issue #18: stop and pin refuse non-human origins with 403."""
    with execution_frame(origin="agent"):
        assert testing_client.post("/api/default/testing/stop", json={"run_id": "run_x"}).status_code == 403
        assert testing_client.post("/api/default/testing/pin", json={"run_id": "run_x", "pinned": True}).status_code == 403


def test_invalid_repo_target_and_string_list_fields_rejected_400(testing_workspace, testing_client):
    """Issue #17: unknown repo, unknown target, and string list fields return 400."""
    with execution_frame(origin="ui"):
        assert testing_client.post("/api/default/testing/run", json={"repo": "nonexistent"}).status_code == 400
        assert testing_client.post("/api/default/testing/run", json={"repo": "alpha", "target": "bogus"}).status_code == 400
        assert testing_client.post("/api/default/testing/run", json={"repo": "alpha", "selection": "tests/test_ok.py"}).status_code == 400
        assert testing_client.post("/api/default/testing/approve", json={"repo": "nonexistent", "command_name": "unit", "template": "pytest"}).status_code == 400


def test_pin_moves_artifacts_to_data_test_runs_and_unpin_keeps_ctx_paths(testing_workspace, testing_client):
    """Issue #4 & F4: pinning copies log/XML to ctx://test_runs/<id>/; unpinning flips pinned=False and keeps ctx:// paths readable."""
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    run_id = r.get_json()["run_id"]
    _poll_run_final(testing_client, run_id, timeout=10.0)
    with execution_frame(origin="ui"):
        pin_r = testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": True})
    assert pin_r.status_code == 200 and pin_r.get_json()["pinned"] is True
    detail = testing_client.get(f"/api/default/testing/run/{run_id}").get_json()
    assert detail["log_path"].startswith("ctx://test_runs/")
    log_r = testing_client.get(f"/api/default/testing/run/{run_id}/log?offset=0").get_json()
    assert log_r["total_size"] > 0
    with execution_frame(origin="ui"):
        unpin_r = testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": False})
    assert unpin_r.status_code == 200 and unpin_r.get_json()["pinned"] is False
    detail_after = testing_client.get(f"/api/default/testing/run/{run_id}").get_json()
    assert detail_after["log_path"].startswith("ctx://test_runs/")
    log_after = testing_client.get(f"/api/default/testing/run/{run_id}/log?offset=0").get_json()
    assert log_after["total_size"] == log_r["total_size"]


def test_sweep_deletes_unpinned_ctx_artifacts_and_row(testing_workspace, testing_client):
    """F4 follow-up: sweeping a previously pinned, now unpinned run deletes its ctx://test_runs/ files and its row."""
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    run_id = r.get_json()["run_id"]
    _poll_run_final(testing_client, run_id, timeout=10.0)
    with execution_frame(origin="ui"):
        assert testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": True}).status_code == 200
        assert testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": False}).status_code == 200
    ctx = testing_bp.get_context("default")
    rec = get_run_record(ctx, run_id)
    log_uri, xml_uri = rec["log_path"], rec["xml_path"]
    assert log_uri.startswith("ctx://test_runs/") and xml_uri.startswith("ctx://test_runs/")
    assert ctx.vfs.read(log_uri) is not None and ctx.vfs.read(xml_uri) is not None

    now = time.time()
    insert_run_record(ctx, {"run_id": "run_newer_1", "repo": "alpha", "status": "passed", "created_at": now + 10, "finished_at": now + 11})
    insert_run_record(ctx, {"run_id": "run_newer_2", "repo": "alpha", "status": "passed", "created_at": now + 20, "finished_at": now + 21})
    swept = sweep_old_unpinned_runs(ctx, "alpha", keep=2)
    assert swept == 1
    assert get_run_record(ctx, run_id) is None
    assert ctx.vfs.read(log_uri) is None
    assert ctx.vfs.read(xml_uri) is None


def test_pin_refuses_unfinished_run_and_over_cap_artifact(testing_workspace, testing_client):
    """F2 & F3: pinning an unfinished run returns 409; pinning over the 20 MB cap returns 413 without pinning."""
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "run_unfin_pin", "repo": "alpha", "status": "running", "finished_at": 0.0})
    with execution_frame(origin="ui"):
        r_unfin = testing_client.post("/api/default/testing/pin", json={"run_id": "run_unfin_pin", "pinned": True})
    assert r_unfin.status_code == 409
    assert not get_run_record(ctx, "run_unfin_pin")["pinned"]

    insert_run_record(ctx, {"run_id": "run_big_pin", "repo": "alpha", "status": "passed", "finished_at": time.time(), "log_path": "/tmp/big.log"})
    with execution_frame(origin="ui"), patch("insetu.core.testing.engine_testing._read_bounded_via_gate", return_value=(None, True)):
        r_big = testing_client.post("/api/default/testing/pin", json={"run_id": "run_big_pin", "pinned": True})
    assert r_big.status_code == 413
    assert not get_run_record(ctx, "run_big_pin")["pinned"]


def test_junit_node_id_and_selection_reject_absolute_or_escaping_segments(testing_workspace):
    """F1: resolve_junit_node_id and validate_selection refuse absolute-path segments pointing outside the repo."""
    from insetu.core.agent.schemas.diagnostics import resolve_junit_node_id as _resolve_id

    root, repo = testing_workspace
    outside = root.parent / "evil_outside_test.py"
    outside.write_text("def test_a(): pass\n", encoding="utf-8")
    try:
        evil_cls = f"x.{outside.with_suffix('').as_posix()}"
        resolved_id = _resolve_id(evil_cls, "test_a", repo_root=repo)
        assert "::" not in resolved_id, f"Absolute segment must not resolve to selectable node id: {resolved_id}"
        fake_known = f"{outside.as_posix()}::test_a"
        ok, sel, err = validate_selection(testing_bp.get_context("default"), "alpha", [fake_known], known_test_ids=[fake_known])
        assert not ok and sel == []
    finally:
        outside.unlink(missing_ok=True)


def test_stop_refuses_finished_run_and_preserves_status(testing_workspace, testing_client):
    """Issue #8: stopping a finished run returns 409 and preserves its status."""
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "run_fin_1", "repo": "alpha", "status": "passed"})
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/stop", json={"run_id": "run_fin_1"})
    assert resp.status_code == 409
    assert get_run_record(ctx, "run_fin_1")["status"] == "passed"


def test_update_pyproject_ui_writes_and_agent_held(testing_workspace):
    """Decision D1 / Item 1: UI update writes pyproject.toml; non-UI origin raises and does not commit."""
    from insetu.extensions.update import engine_update as _engine_update

    root, repo = testing_workspace
    protected_changes.install()
    (repo / "pyproject.toml").write_text('[project]\nname = "alpha"\nversion = "0.1.0"\n', encoding="utf-8")
    with execution_frame(origin="agent"), patch.object(_engine_update, "execute_git") as mock_git:
        with pytest.raises(RuntimeError, match="awaiting a person's confirmation"):
            _engine_update._background_force_version(_engine_update.update_bp.get_context("default"), repo="alpha", new_version="9.9.9")
        mock_git.assert_not_called()
    with execution_frame(origin="ui"):
        ok_body, ok_status = protected_changes.save_from_ui_tool("default", "vfs://alpha/pyproject.toml", '[project]\nname = "alpha"\nversion = "0.2.0"\n', source="update")
    assert ok_status == 202 and ok_body.get("status") == "accepted"


def test_stop_on_pending_job_sets_finished_at(testing_workspace, testing_client):
    """Item 2: stopping a run whose job is still pending sets finished_at immediately."""
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "run_pend_stop", "repo": "alpha", "job_id": "job_pend_stop", "status": "running"})
    w_conn = get_connection("workers", workspace_id="default")
    w_conn.execute(
        "INSERT OR REPLACE INTO immediate_jobs (id, ext_name, callback_name, status, created_at, updated_at) VALUES (?, 'testing', 'run_task', 'pending', ?, ?)",
        ("job_pend_stop", time.time(), time.time()),
    )
    w_conn.commit()
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/stop", json={"run_id": "run_pend_stop"})
    assert resp.status_code == 200
    detail = testing_client.get("/api/default/testing/run/run_pend_stop").get_json()
    assert detail["status"] == "cancelled"
    assert detail.get("finished_at", 0) > 0


def test_interpolate_payload_values_recursive_and_preserves_non_strings():
    """Round 4: interpolate_payload_values interpolates nested lists/dicts and leaves int, bool, and None unchanged."""
    from insetu.core.agent.orchestrator import interpolate_payload_values as _interp

    scope = {"inputs": {"repo": "alpha", "target": "tests/test_ok.py"}}
    payload = {
        "repo": "{{ inputs.repo }}",
        "selection": ["{{ inputs.target }}", {"nested": ["{{ inputs.repo }}/{{ inputs.target }}"]}],
        "timeout": 60,
        "dry_run": False,
        "optional": None,
    }
    assert _interp(payload, scope) == {
        "repo": "alpha",
        "selection": ["tests/test_ok.py", {"nested": ["alpha/tests/test_ok.py"]}],
        "timeout": 60,
        "dry_run": False,
        "optional": None,
    }


def test_routine_test_with_and_without_target(testing_workspace):
    """Item 3: /test with target sends selection=[target]; bare /test omits selection (never [''])."""
    from insetu.core.agent.engine_agent import agent_bp as _agent_bp
    from insetu.core.agent.orchestrator import execute_declarative_routine as _exec_routine

    agent_ctx = _agent_bp.get_context("default")
    recorded_payloads = []
    orig_call = agent_ctx.call

    def _spy_call(cap, **kwargs):
        if cap == "testing.request":
            recorded_payloads.append(dict(kwargs))
            return {"status": "requested", "run_id": f"run_spy_{len(recorded_payloads)}"}
        return orig_call(cap, **kwargs)

    with patch.object(agent_ctx, "call", side_effect=_spy_call):
        out_sel = _exec_routine(agent_ctx, routine_id="test", user_prompt="/test tests/test_ok.py", inputs={"repo": "alpha", "target": "tests/test_ok.py"})
        out_full = _exec_routine(agent_ctx, routine_id="test", user_prompt="/test", inputs={"repo": "alpha", "target": ""})
    assert out_sel["status"] == "completed" and out_full["status"] == "completed"
    assert len(recorded_payloads) == 2
    assert recorded_payloads[0].get("selection") == ["tests/test_ok.py"]
    assert "selection" not in recorded_payloads[1]


def test_runner_strips_secret_env_vars():
    """Guard (2.14): child_env('repo_code') strips secret-named variables."""
    with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-secret-test"}):
        env = child_env("repo_code", "default", "alpha")
    assert "OPENAI_API_KEY" not in env


# --- Part 3 (D1-D5 & I-39) 1b Failing Tests ---

def test_runs_session_id_and_finished_after_filters(testing_workspace, testing_client):
    """D1: GET testing/runs supports session_id and finished_after filters."""
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "r_s1_old", "repo": "alpha", "session_id": "ses_A", "status": "passed", "finished_at": 100.0})
    insert_run_record(ctx, {"run_id": "r_s1_new", "repo": "alpha", "session_id": "ses_A", "status": "passed", "finished_at": 200.0})
    insert_run_record(ctx, {"run_id": "r_s2", "repo": "alpha", "session_id": "ses_B", "status": "passed", "finished_at": 200.0})
    insert_run_record(ctx, {"run_id": "r_tab", "repo": "alpha", "session_id": "", "status": "passed", "finished_at": 200.0})

    r_ses = testing_client.get("/api/default/testing/runs?session_id=ses_A").get_json()["runs"]
    assert {r["run_id"] for r in r_ses} == {"r_s1_old", "r_s1_new"}
    r_after = testing_client.get("/api/default/testing/runs?session_id=ses_A&finished_after=150").get_json()["runs"]
    assert {r["run_id"] for r in r_after} == {"r_s1_new"}
    r_bad = testing_client.get("/api/default/testing/runs?finished_after=not_a_number")
    assert r_bad.status_code == 400 and (r_bad.get_json() or {}).get("error")


def test_patch_run_derives_repos_from_file_headers_and_respects_explicit(testing_workspace_two_repos):
    """D2 (Condition 5): patch run/request derives repos from FILE headers, refuses ctx://-only or unknown repo, and explicit repo wins."""
    root, alpha, beta = testing_workspace_two_repos
    app = Flask(__name__)
    app.register_blueprint(testing_bp.bp)
    client = app.test_client()
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(alpha, tpl)
    _write_testing_md(beta, tpl)
    with execution_frame(origin="ui"):
        client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        client.post("/api/default/testing/approve", json={"repo": "beta", "command_name": "unit", "template": tpl})

    two_repo_patch = (
        "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE\n"
        "<<<<<<< FILE: vfs://beta/b.py\n<<<<<<< SEARCH\nB = 1\n=======\nB = 2\n>>>>>>> REPLACE"
    )
    ctx_only_patch = "<<<<<<< FILE: ctx://notes/n.md\n<<<<<<< SEARCH\n=======\nhi\n>>>>>>> REPLACE"
    unknown_repo_patch = "<<<<<<< FILE: vfs://ghost/a.py\n<<<<<<< SEARCH\n=======\nx=1\n>>>>>>> REPLACE"

    with execution_frame(origin="ui"):
        r_grp = client.post("/api/default/testing/run", json={"target": "patch", "patch_text": two_repo_patch})
        assert r_grp.status_code == 202
        assert r_grp.get_json().get("group_id") and len(r_grp.get_json().get("run_ids") or []) == 2

        r_ctx = client.post("/api/default/testing/run", json={"target": "patch", "patch_text": ctx_only_patch})
        assert r_ctx.status_code == 400

        r_ghost = client.post("/api/default/testing/run", json={"target": "patch", "patch_text": unknown_repo_patch})
        assert r_ghost.status_code == 400

        r_explicit = client.post("/api/default/testing/run", json={"repo": "alpha", "target": "patch", "patch_text": two_repo_patch})
        assert r_explicit.status_code == 202
        assert r_explicit.get_json().get("run_id") and not r_explicit.get_json().get("group_id")

    with execution_frame(origin="agent"):
        r_req_ctx = client.post("/api/default/testing/request", json={"target": "patch", "patch_text": ctx_only_patch})
        assert r_req_ctx.status_code == 400
        # D7: multi-repo patch request creates one requested run per repo under one group_id
        r_req_grp = client.post("/api/default/testing/request", json={"target": "patch", "patch_text": two_repo_patch})
        assert r_req_grp.status_code == 201
        req_body = r_req_grp.get_json() or {}
        assert req_body.get("group_id") and len(req_body.get("run_ids") or []) == 2


def test_pin_explicit_boolean_is_idempotent(testing_workspace, testing_client):
    """D3: testing/pin takes pinned: true/false on a real finished run and is idempotent."""
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
    run_id = r.get_json()["run_id"]
    _poll_run_final(testing_client, run_id, timeout=10.0)
    with execution_frame(origin="ui"):
        r1 = testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": True})
        r2 = testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": True})
        r3 = testing_client.post("/api/default/testing/pin", json={"run_id": run_id, "pinned": False})
    assert r1.status_code == 200 and r1.get_json()["pinned"] is True
    assert r2.status_code == 200 and r2.get_json()["pinned"] is True
    assert r3.status_code == 200 and r3.get_json()["pinned"] is False


def test_pin_without_log_or_xml_returns_4xx_not_500(testing_workspace, testing_client):
    """D3 pre-existing bug: pinning a finished run with no log or XML returns 4xx with a message, never 500."""
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "r_nolog_pin", "repo": "alpha", "status": "passed", "finished_at": time.time(), "log_path": "", "xml_path": ""})
    with execution_frame(origin="ui"):
        resp = testing_client.post("/api/default/testing/pin", json={"run_id": "r_nolog_pin", "pinned": True})
    assert 400 <= resp.status_code < 500
    assert (resp.get_json() or {}).get("error")


def test_bridge_run_carries_validated_session_id_and_request_ignores_payload(testing_workspace, testing_client):
    """D4 (Condition 2): testing/run validates payload session_id; testing/request ignores payload session_id for agent/routine/mcp."""
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
        r_ok = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "session_id": "ses_bridge_9"})
        assert r_ok.status_code == 202
        assert get_run_record(testing_bp.get_context("default"), r_ok.get_json()["run_id"])["session_id"] == "ses_bridge_9"
        r_bad = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "session_id": "bad session!@#"})
        assert r_bad.status_code == 400

    for origin in ("agent", "routine", "mcp"):
        with execution_frame(origin=origin):
            r_req = testing_client.post("/api/default/testing/request", json={"repo": "alpha", "session_id": "spoofed_ses"})
        assert r_req.status_code == 201
        assert get_run_record(testing_bp.get_context("default"), r_req.get_json()["run_id"])["session_id"] == ""


def test_handoff_includes_finished_session_runs_with_watermark_on_send(testing_workspace):
    """D5 (Condition 1): draft twice, 2 branches in 1 wavefront, run finishing between draft & send, sent once, and rewind restores watermark."""
    import threading as _threading
    from insetu.core.agent.engine_agent import AGENT_SCHEMA as _AGENT_SCHEMA, agent_bp as _agent_bp
    from insetu.core.agent.envelope import RoutineEnvelope as _RoutineEnvelope
    from insetu.core.agent.handoff_contract import build_web_chat_handoff_branch as _build_branch
    from insetu.core.agent.session_housekeeping import settle_create_session as _settle_create
    from insetu.core.agent.turn_settlement import (
        settle_completed_turn as _settle_completed,
        settle_forward_rewind as _settle_rewind,
        settle_paused_turn as _settle_paused,
    )

    apply_declarative_schema("agent", _AGENT_SCHEMA, "default")
    agent_ctx = _agent_bp.get_context("default")
    test_ctx = testing_bp.get_context("default")
    _settle_create(agent_ctx, "ses_h", "Handoff Test")
    with patch.object(agent_ctx.jobs, "submit", return_value="j1"):
        app_ag = as_person(Flask(__name__))
        app_ag.register_blueprint(_agent_bp.bp)
        p_resp = app_ag.test_client().post("/api/default/agent/prompt", json={"session_id": "ses_h", "prompt": "fix it", "mode": "code"})
    assert p_resp.status_code == 202
    u_mid = p_resp.get_json()["message_id"]
    insert_run_record(test_ctx, {
        "run_id": "r_h1", "repo": "alpha", "session_id": "ses_h", "status": "failed",
        "finished_at": 200.0, "result_json": json.dumps({"status": "failed", "failed_count": 1, "failures": [{"test_id": "t.a", "message": "boom"}]}),
    })

    def _draft(node_id: str, extra: dict = None):
        env = _RoutineEnvelope(session_id="ses_h", user_prompt="fix it")
        return _build_branch(
            agent_ctx, {"id": node_id, "tier": "thinking"}, {"id": "code"}, "code", 0, env, _threading.Lock(),
            user_prompt="fix it", routine_includes=[], context_nonce="n1", secret_values=[],
            extra_inputs=extra or {}, is_manual_transport=True, session_id="ses_h",
            session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
        )

    # 1. Drafting twice & two branches in one wavefront: both carry r_h1 and do not advance watermark
    b1 = _draft("n1")
    b2 = _draft("n2")
    assert "r_h1" in (b1.get("prompt_text") or ""), "First handoff branch must include r_h1"
    assert "r_h1" in (b2.get("prompt_text") or ""), "Second branch / re-draft must also include r_h1"

    # 2. A run finishes between drafting and sending (finished_at=250.0)
    insert_run_record(test_ctx, {
        "run_id": "r_mid", "repo": "alpha", "session_id": "ses_h", "status": "passed",
        "finished_at": 250.0, "result_json": json.dumps({"status": "passed", "passed_count": 1, "failures": []}),
    })
    env_send = _RoutineEnvelope(session_id="ses_h", user_prompt="fix it")
    _settle_paused(
        agent_ctx, session_id="ses_h", routine_id="code",
        routine_result={"status": "paused_for_user", "pending_handoff": {**b1, "branches": [b1, b2]}, "envelope": env_send},
        existing_web_chat_state={},
    )

    assert "<test_run_output_n1>" in (b1.get("prompt_text") or "")

    # 3. After a completed turn settlement, watermark survives: r_h1 is NOT repeated, r_mid IS included
    _settle_completed(
        agent_ctx, session_id="ses_h", s_row=None, user_prompt="fix it", mode="code",
        attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
        updated_summary="", updated_compacted_view={}, routine_result={"response": "done", "mode": "code"},
    )
    b3 = _draft("n1")
    assert "r_h1" not in (b3.get("prompt_text") or ""), "Sent run r_h1 must not repeat after completed turn"
    assert "r_mid" in (b3.get("prompt_text") or ""), "Run finished between draft and send must appear in next handoff"

    # 4. Rewind past handoff restores watermark so r_h1 appears again
    _settle_rewind(agent_ctx, message_id=u_mid, restore_composer=False)
    b4 = _draft("n1")
    assert "r_h1" in (b4.get("prompt_text") or ""), "Rewind past handoff must restore watermark so r_h1 appears again"


def test_render_run_text_lists_every_failure():
    """The copy text lists every failure with its message (a 1b red run can have 70+), never 'omitted', and keeps the log path."""
    from insetu.core.testing.runner import render_run_text as _render_run_text

    failures = [{"test_id": f"tests/test_x.py::test_{i}", "message": f"err {i}"} for i in range(71)]
    txt = _render_run_text({"run_id": "r_71", "repo": "alpha", "status": "failed", "log_path": "/tmp/out.log", "result": {"failures": failures, "failed_count": 71}})
    for i in range(71):
        assert f"- tests/test_x.py::test_{i}: err {i}" in txt, f"failure {i} missing from the copy text"
    assert "omitted" not in txt
    assert "Log: /tmp/out.log" in txt


def test_render_run_text_trims_long_messages_not_failures():
    """A long failure message is trimmed (first lines kept, the trim marked); a short multi-line message is kept whole."""
    from insetu.core.testing.runner import render_run_text as _render_run_text

    long_msg = "\n".join(f"line {n}" for n in range(50))
    huge_line = "x" * 10000
    short_msg = "assert 'edit' == 'plan'\n  - plan\n  + edit"
    failures = [
        {"test_id": "t::long", "message": long_msg},
        {"test_id": "t::huge", "message": huge_line},
        {"test_id": "t::short", "message": short_msg},
    ]
    txt = _render_run_text({"run_id": "r_trim", "repo": "alpha", "status": "failed", "result": {"failures": failures, "failed_count": 3}})
    assert "- t::long: line 0" in txt and "line 11" in txt
    assert "line 12" not in txt and "line 49" not in txt
    assert "[message trimmed: 38 more lines in the log]" in txt
    assert "x" * 2000 in txt and "x" * 2001 not in txt
    assert "[message trimmed: full text in the log]" in txt
    assert f"- t::short: {short_msg}" in txt


def test_no_private_akasa_worker_schema_import():
    """I-39: test_testing_runner.py must not import private symbols from akasa.*."""
    import ast as _ast

    tree = _ast.parse(Path(__file__).read_text(encoding="utf-8"))
    private_imports = [
        f"{node.module}.{alias.name}"
        for node in _ast.walk(tree)
        if isinstance(node, _ast.ImportFrom) and node.module and (node.module == "akasa" or node.module.startswith("akasa."))
        for alias in node.names
        if alias.name.startswith("_")
    ]
    assert private_imports == [], f"Private akasa imports found: {private_imports}"


def test_web_chat_state_merge_preserves_unknown_keys_and_corrupt_json(testing_workspace):
    """Condition 1 (#2, #14) & D1: unknown keys survive completed turn, paused turn, checkpoint, and rewind; 'null' reads as {}; corrupt JSON raises ValueError."""
    from insetu.core.agent import session_ledger as _sl
    from insetu.core.agent.engine_agent import AGENT_SCHEMA as _AGENT_SCHEMA, agent_bp as _agent_bp
    from insetu.core.agent.session_housekeeping import settle_create_session as _settle_create
    from insetu.core.agent.turn_settlement import (
        settle_completed_turn as _settle_completed,
        settle_forward_rewind as _settle_rewind,
        settle_paused_turn as _settle_paused,
        settle_prompt_submission as _settle_prompt,
    )

    apply_declarative_schema("agent", _AGENT_SCHEMA, "default")
    ctx = _agent_bp.get_context("default")
    _settle_create(ctx, "ses_wc", "WC Merge")
    u_mid = _settle_prompt(ctx, session_id="ses_wc", is_resume=False, prompt_content="hi", raw_prompt="hi", envelope_snapshot={"working_set": [], "sent_hashes": {}}, auto_title="", job_id="j1", now=10.0)
    with _sl.session_transaction(ctx):
        _sl.update_session_fields(ctx, "ses_wc", {"web_chat_state_json": json.dumps({"window_mode": "same_window", "custom_k": 42})})
    _settle_completed(
        ctx, session_id="ses_wc", s_row=None, user_prompt="hi", mode="ask",
        attached_files=[], read_only_files=[], existing_ws_list=[], existing_web_chat_state={},
        updated_summary="", updated_compacted_view={}, routine_result={"response": "ok", "mode": "ask"},
    )
    assert json.loads(_sl.get_session_row(ctx, "ses_wc")["web_chat_state_json"]).get("custom_k") == 42
    _settle_paused(ctx, session_id="ses_wc", routine_id="code", routine_result={"status": "paused_for_user", "pending_handoff": {}}, existing_web_chat_state={})
    assert json.loads(_sl.get_session_row(ctx, "ses_wc")["web_chat_state_json"]).get("custom_k") == 42
    _settle_paused(ctx, session_id="ses_wc", routine_id="code", routine_result={"status": "paused_for_user", "pending_handoff": {"handoff_test_watermark": 123.0, "handoff_test_run_id": "r1"}}, existing_web_chat_state={})
    wc_after = json.loads(_sl.get_session_row(ctx, "ses_wc")["web_chat_state_json"])
    assert wc_after.get("custom_k") == 42 and wc_after.get("last_handoff_test_ts") == 123.0
    _settle_rewind(ctx, message_id=u_mid, restore_composer=False)
    assert json.loads(_sl.get_session_row(ctx, "ses_wc")["web_chat_state_json"]).get("custom_k") == 42
    assert _sl.merge_web_chat_state("null", a=1) == {"a": 1}
    with pytest.raises(ValueError):
        _sl.merge_web_chat_state("{corrupt", a=1)


def test_handoff_21_runs_with_tied_timestamp_sent_once_each(testing_workspace):
    """#4 (Condition 2): 21 finished runs where 20th and 21st share finished_at are sent exactly once across two handoffs."""
    import threading as _threading
    from insetu.core.agent.engine_agent import AGENT_SCHEMA as _AGENT_SCHEMA, agent_bp as _agent_bp
    from insetu.core.agent.envelope import RoutineEnvelope as _RoutineEnvelope
    from insetu.core.agent.handoff_contract import build_web_chat_handoff_branch as _build_branch
    from insetu.core.agent.session_housekeeping import settle_create_session as _settle_create
    from insetu.core.agent.turn_settlement import settle_paused_turn as _settle_paused

    apply_declarative_schema("agent", _AGENT_SCHEMA, "default")
    agent_ctx = _agent_bp.get_context("default")
    test_ctx = testing_bp.get_context("default")
    _settle_create(agent_ctx, "ses_tie", "Tie Test")
    for i in range(1, 22):
        ts = 500.0 if i >= 20 else float(100 + i)
        insert_run_record(test_ctx, {
            "run_id": f"r_tie_{i:02d}", "repo": "alpha", "session_id": "ses_tie", "status": "passed",
            "finished_at": ts, "result_json": json.dumps({"status": "passed", "passed_count": 1, "failures": []}),
        })

    def _draft():
        env = _RoutineEnvelope(session_id="ses_tie", user_prompt="go")
        return _build_branch(
            agent_ctx, {"id": "n1", "tier": "thinking"}, {"id": "code"}, "code", 0, env, _threading.Lock(),
            user_prompt="go", routine_includes=[], context_nonce="n1", secret_values=[],
            extra_inputs={}, is_manual_transport=True, session_id="ses_tie",
            session_cost_usd=0.0, budget_limit_usd=1.0, budget_step_usd=1.0,
        )

    b1 = _draft()
    assert "r_tie_20" in b1["prompt_text"] and "r_tie_21" not in b1["prompt_text"]
    _settle_paused(agent_ctx, session_id="ses_tie", routine_id="code", routine_result={"status": "paused_for_user", "pending_handoff": b1, "envelope": _RoutineEnvelope(session_id="ses_tie", user_prompt="go")})
    b2 = _draft()
    assert "r_tie_21" in b2["prompt_text"] and "r_tie_20" not in b2["prompt_text"]


def test_requested_run_preserves_session_coalesce_pin_and_validation(testing_workspace, testing_client):
    """#1, #6, #7, #8, #10, #11, #12: session preservation, session-scoped coalescing, strict pin, empty/missing artifact, repos/empty patch, validation."""
    root, repo = testing_workspace
    tpl = f"{sys.executable} -m pytest --junitxml={{junit_xml}}"
    _write_testing_md(repo, tpl)
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": tpl})
    with execution_frame(origin="agent"), telemetry_session_scope("ses_origin_A", "default"):
        req_id = testing_client.post("/api/default/testing/request", json={"repo": "alpha"}).get_json()["run_id"]
    with execution_frame(origin="ui"), telemetry_session_scope("ses_other_B", "default"):
        assert testing_client.post("/api/default/testing/run", json={"run_id": req_id}).status_code == 202
    assert get_run_record(testing_bp.get_context("default"), req_id)["session_id"] == "ses_origin_A"

    # #10: coalescing is scoped to session_id
    ctx = testing_bp.get_context("default")
    insert_run_record(ctx, {"run_id": "r_coal_A", "repo": "alpha", "command_name": "unit", "target_kind": "working_tree", "target_digest": "", "selection_json": "[]", "session_id": "ses_A", "status": "running"})
    with execution_frame(origin="ui"):
        r_b = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit", "session_id": "ses_B"})
    assert r_b.status_code == 202 and r_b.get_json().get("run_id") != "r_coal_A"

    # #6, #7, #11, #12
    empty_dir = (root / ".insetu" / "cache" / "test_runs" / "r_empty_art").as_posix()
    create_scratch_dir(empty_dir, {}, ttl_seconds=3600, owner="testing_run", workspace_id="default")
    empty_log = Path(empty_dir) / "output.log"
    empty_log.write_text("", encoding="utf-8")
    insert_run_record(ctx, {"run_id": "r_empty_art", "repo": "alpha", "status": "passed", "finished_at": time.time(), "log_path": empty_log.as_posix()})
    insert_run_record(ctx, {"run_id": "r_miss_art", "repo": "alpha", "status": "passed", "finished_at": time.time(), "log_path": (root / "missing.log").as_posix()})
    with execution_frame(origin="ui"):
        assert testing_client.post("/api/default/testing/pin", json={"run_id": "r_miss_art"}).status_code == 400
        assert testing_client.post("/api/default/testing/pin", json={"run_id": "r_miss_art", "pinned": "false"}).status_code == 400
        assert testing_client.post("/api/default/testing/pin", json={"run_id": "r_miss_art", "pinned": True}).status_code == 400
        assert testing_client.post("/api/default/testing/pin", json={"run_id": "r_empty_art", "pinned": True}).status_code == 200
        assert testing_client.post("/api/default/testing/run", json={"repo": "alpha", "session_id": "ses_nl\n"}).status_code == 400
        # #12: duplicate repos collapse to single run; whitespace-only repo derives from patch; oversized patch rejected before parse
        r_dup = testing_client.post("/api/default/testing/run", json={"repos": ["alpha", "alpha"], "command_name": "unit"})
        assert r_dup.status_code == 202 and not r_dup.get_json().get("group_id")
        r_ws = testing_client.post("/api/default/testing/run", json={"repo": "   ", "target": "patch", "patch_text": "<<<<<<< FILE: vfs://alpha/a.py\n<<<<<<< SEARCH\n=======\nx=1\n>>>>>>> REPLACE"})
        assert r_ws.status_code == 202
        assert testing_client.post("/api/default/testing/run", json={"target": "patch", "patch_text": "x" * (2 * 1024 * 1024 + 10)}).status_code == 400
    with execution_frame(origin="agent"):
        assert testing_client.post("/api/default/testing/request", json={"repo": "alpha", "target": "patch", "patch_text": ""}).status_code == 400
        assert testing_client.post("/api/default/testing/request", json={"repos": ["alpha"]}).status_code == 201
    assert testing_client.get("/api/default/testing/runs?finished_after=nan").status_code == 400
    assert testing_client.get("/api/default/testing/runs?finished_after=-1").status_code == 400
    assert testing_client.get("/api/default/testing/runs?finished_after=0").status_code == 200


def test_request_atomic_group_rollback_on_second_repo_failure(testing_workspace_two_repos):
    """#9 (Condition 4): if inserting the 2nd repo in a grouped testing.request fails, the 1st row and scratch dir are rolled back."""
    root, alpha, beta = testing_workspace_two_repos
    app = Flask(__name__)
    app.register_blueprint(testing_bp.bp)
    client = app.test_client()
    two_repo_patch = (
        "<<<<<<< FILE: vfs://alpha/tests/test_ok.py\n<<<<<<< SEARCH\nassert True\n=======\nassert 1 == 1\n>>>>>>> REPLACE\n"
        "<<<<<<< FILE: vfs://beta/b.py\n<<<<<<< SEARCH\nB = 1\n=======\nB = 2\n>>>>>>> REPLACE"
    )
    calls = {"n": 0}
    real_insert = insert_run_record

    def _boom_on_second(ctx, rec):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("injected insert failure")
        return real_insert(ctx, rec)

    with execution_frame(origin="agent"), patch("insetu.core.testing.engine_testing.insert_run_record", side_effect=_boom_on_second):
        resp = client.post("/api/default/testing/request", json={"target": "patch", "patch_text": two_repo_patch})
    assert resp.status_code == 500
    assert list_run_records(testing_bp.get_context("default")) == []
