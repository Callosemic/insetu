"""Tier 2 Core Testing Engine: background test runs on a JUnit XML contract."""
import hashlib
import json
import math
import os
import shlex
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, TypedDict

import insetu.core.attestations as _attestations
from insetu.core.bridge.parser import parse_blocks
from insetu.core.llm.llm_telemetry import get_active_telemetry_session_id
from insetu.core.sdk import (
    InSetuExtension,
    InSetuURI,
    JobCancelledError,
    approve_command,
    child_env,
    create_scratch_dir,
    get_current_origin,
    get_tenant_control_dir,
    is_command_approved,
    register_protected_vfs_targets,
    remove_scratch_dir,
    validate_session_id,
    write_scratch_files,
)
from insetu.core.system.security_io import collect_workspace_secrets
from insetu.core.utils_core import get_repo_path, get_sister_repos
from .run_ledger import (
    TESTING_SCHEMA,
    delete_run_records,
    get_run_record,
    insert_run_record,
    list_run_records,
    sweep_old_unpinned_runs,
    update_run_record,
)
from .runner import (
    MAX_XML_READ_BYTES,
    apply_patch_to_scratch,
    classify_run_result,
    compare_runs,
    describe_repo_test_commands,
    extract_entry_script_from_template,
    load_repo_test_commands,
    mark_expected_failures,
    read_bounded_via_gate as _read_bounded_via_gate,
    read_scrubbed_range,
    read_tail_via_gate as _read_tail_via_gate,
    register_attested_test_scripts as _register_attested_test_scripts,
    render_run_text,
    resolve_requested_repos,
    suggest_test_command,
    validate_command_timeout,
    validate_selection,
)

testing_bp = InSetuExtension(
    "testing",
    __name__,
    title="Test Runner",
    description="Background test runner on a declared JUnit XML contract.",
    core=True,
    schema=TESTING_SCHEMA,
    volumes={"test_runs": {"scheme": "ctx", "tier": "data", "path_key": "test_runs_dir"}},
)
__depends__ = ["topology", "bridge", "llm", "agent"]

HUMAN_ORIGINS = _attestations.HUMAN_ORIGINS
ALLOWED_TARGETS = frozenset({"working_tree", "patch", "ref"})
MAX_PATCH_TEXT_BYTES = 2 * 1024 * 1024
REQUEST_TTL_SECONDS = 86400
RUN_RETENTION_TTL_SECONDS = 30 * 86400


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


@testing_bp.on("workspace_boot", priority=20)
def _on_testing_workspace_boot(workspace_id=None, **kwargs):
    _register_attested_test_scripts(workspace_id=workspace_id)


class RunPayload(TypedDict, total=False):
    run_id: str
    repo: str
    repos: List[str]
    command_name: str
    target: str
    patch_text: str
    selection: List[str]
    expected_failures: List[str]
    baseline_run_id: str
    session_id: str


class ApprovePayload(TypedDict):
    repo: str
    command_name: str
    template: str


class RunIdPayload(TypedDict):
    run_id: str


class PinPayload(RunIdPayload, total=False):
    pinned: bool


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _reconcile_interrupted(ctx, rec: Dict[str, Any]) -> Dict[str, Any]:
    if not rec or rec.get("status") != "running" or not rec.get("job_id"):
        return rec
    job = ctx.jobs.get_status(rec["job_id"])
    if job and job.get("status") in ("failed", "cancelled"):
        res_obj = _safe_json_loads(rec.get("result_json"), {})
        if not isinstance(res_obj, dict):
            res_obj = {}
        msg = str(job.get("message") or "")
        if job.get("status") == "cancelled":
            new_status = "cancelled"
        elif "Interrupted" in msg:
            new_status = "interrupted"
            child_pid = int(res_obj.get("child_pid") or 0)
            res_obj["child_survived"] = _pid_alive(child_pid) if child_pid else False
        else:
            new_status = "errored"
            res_obj.setdefault("error", msg)
        now_ts = time.time()
        update_run_record(ctx, rec["run_id"], {"status": new_status, "result_json": json.dumps(res_obj), "finished_at": now_ts})
        rec = dict(rec)
        rec["status"] = new_status
        rec["finished_at"] = now_ts
        if "child_survived" in res_obj:
            rec["child_survived"] = res_obj["child_survived"]
    return rec


def _hydrate_run_dict(ctx, rec: Dict[str, Any]) -> Dict[str, Any]:
    rec = _reconcile_interrupted(ctx, rec)
    out = dict(rec)
    for jkey, outkey in (("counts_json", "counts"), ("result_json", "result"), ("selection_json", "selection"), ("expected_failures_json", "expected_failures")):
        default = [] if outkey in ("selection", "expected_failures") else {}
        out[outkey] = _safe_json_loads(rec.get(jkey), default)
    if isinstance(out.get("result"), dict):
        if "child_survived" in out["result"]:
            out["child_survived"] = out["result"]["child_survived"]
        if "comparison" in out["result"]:
            out["comparison"] = out["result"]["comparison"]
        if "expectations" in out["result"]:
            out["expectations"] = out["result"]["expectations"]
    return out


def _same_command_runs(ctx, repo: str, command_name: str, limit: int) -> List[Dict[str, Any]]:
    """A repository's recent runs of one command: a release run's results say nothing about a unit run's tests."""
    return list_run_records(ctx, repo=repo, limit=limit, command_name=command_name or "unit")


def _resolve_baseline_record(ctx, repo: str, exclude_run_id: str, explicit_baseline_id: str = "", command_name: str = "unit") -> Optional[Dict[str, Any]]:
    if explicit_baseline_id:
        return get_run_record(ctx, explicit_baseline_id)
    rows = _same_command_runs(ctx, repo, command_name, 30)
    for r in rows:
        if r.get("run_id") != exclude_run_id and r.get("pinned") and r.get("status") not in ("requested", "running"):
            return r
    for r in rows:
        if (
            r.get("run_id") != exclude_run_id
            and r.get("target_kind") == "working_tree"
            and not r.get("partial")
            and r.get("status") in ("passed", "failed")
        ):
            return r
    return None


def _prior_selection_context(ctx, repo: str, patch_text: str, command_name: str = "unit") -> Tuple[List[str], List[str], List[str]]:
    known_ids: List[str] = []
    last_failed: List[str] = []
    for r in _same_command_runs(ctx, repo, command_name, 10):
        if r.get("status") in ("passed", "failed", "errored"):
            res = _safe_json_loads(r.get("result_json"), {})
            if isinstance(res, dict):
                known_ids = list(res.get("passed_ids") or []) + list(res.get("failed_ids") or [])
                last_failed = list(res.get("failed_ids") or [])
                break
    touched: List[str] = []
    if patch_text:
        for raw_fp in parse_blocks(patch_text).keys():
            try:
                u = InSetuURI(raw_fp)
                if u.scheme == "vfs" and u.repo == repo and u.path:
                    touched.append(u.path.lstrip("/"))
            except Exception:
                continue
    return known_ids, last_failed, touched


def _validate_single_run(
    ctx,
    repo: str,
    command_name: str,
    target: str,
    patch_text: str,
    selection: List[str],
):
    if repo not in get_sister_repos(ctx.workspace_id):
        return None, ({"error": f"Unknown repository '{repo}'."}, 400)
    if target not in ALLOWED_TARGETS:
        return None, ({"error": f"Unknown target '{target}'. Use working_tree, patch, or ref."}, 400)
    if target == "ref":
        return None, ({"error": "ref target is not yet available", "error_code": "ref_not_available"}, 400)
    if len((patch_text or "").encode("utf-8")) > MAX_PATCH_TEXT_BYTES:
        return None, ({"error": "patch_text exceeds 2 MB limit."}, 400)
    cmds = load_repo_test_commands(ctx, repo)
    cmd_spec = cmds.get(command_name)
    if not cmd_spec:
        return None, ({"status": "needs_approval", "repo": repo, "command_name": command_name, "suggestion": suggest_test_command(ctx, repo)}, 403)
    template = cmd_spec["template"]
    ok_to, timeout_sec, to_err = validate_command_timeout(cmd_spec.get("timeout", 300))
    if not ok_to:
        return None, ({"error": to_err}, 400)
    if not is_command_approved(ctx.workspace_id, "test", repo, template):
        return None, ({"status": "needs_approval", "repo": repo, "command_name": command_name, "suggestion": {"command_name": command_name, "template": template}}, 403)
    if selection and "{tests}" not in template:
        return None, ({"error": f"Command '{command_name}' does not support test selections (no {{tests}} placeholder)."}, 400)

    known_ids, last_failed, patch_touched = _prior_selection_context(ctx, repo, patch_text, command_name)
    is_py_runner = any(tok in template for tok in ("pytest", "python", "run_unit_tests"))
    ok_sel, resolved_sel, sel_err = validate_selection(
        ctx,
        repo,
        selection or [],
        known_test_ids=known_ids,
        last_failed_ids=last_failed,
        patch_touched_files=patch_touched,
        is_python_runner=is_py_runner,
    )
    if not ok_sel:
        return None, ({"error": sel_err}, 400)
    return {"template": template, "timeout": timeout_sec, "resolved_sel": resolved_sel}, None


def _submit_validated_run(
    ctx,
    repo: str,
    command_name: str,
    target: str,
    patch_text: str,
    validated: Dict[str, Any],
    expected_failures: List[str],
    baseline_run_id: str,
    group_id: str,
    existing_run_id: Optional[str] = None,
    requested_by: str = "",
    explicit_session_id: str = "",
):
    template = validated["template"]
    timeout_sec = validated["timeout"]
    resolved_sel = validated["resolved_sel"]
    run_id = existing_run_id or f"run_{uuid.uuid4().hex[:10]}"
    ctrl = Path(get_tenant_control_dir(ctx.workspace_id)).resolve()
    run_dir = ctrl / "cache" / "test_runs" / run_id
    log_path = (run_dir / "output.log").as_posix()
    xml_path = (run_dir / "junit.xml").as_posix()
    planned_scratch = (run_dir / "scratch").as_posix() if target == "patch" else ""
    sig = hashlib.sha256(template.encode("utf-8")).hexdigest()[:16]
    target_digest = hashlib.sha256((patch_text or "").encode("utf-8")).hexdigest() if target == "patch" else ""
    existing_rec = get_run_record(ctx, existing_run_id) if existing_run_id else None
    sid = (existing_rec.get("session_id") or "") if existing_rec is not None else (explicit_session_id or get_active_telemetry_session_id(ctx.workspace_id) or "")

    if not existing_run_id:
        for r in list_run_records(ctx, repo=repo, limit=10):
            r = _reconcile_interrupted(ctx, r)
            if (
                r.get("status") == "running"
                and r.get("command_name") == command_name
                and r.get("target_kind") == target
                and r.get("target_digest") == target_digest
                and r.get("selection_json") == json.dumps(resolved_sel)
                and (r.get("session_id") or "") == sid
            ):
                return {"status": "accepted", "run_id": r["run_id"], "coalesced": True}, 202

    rec_fields = {
        "run_id": run_id,
        "group_id": group_id,
        "repo": repo,
        "command_name": command_name,
        "target_kind": target,
        "target_digest": target_digest,
        "template_signature": sig,
        "selection_json": json.dumps(resolved_sel),
        "started_by": get_current_origin() or "ui",
        "requested_by": requested_by,
        "session_id": sid,
        "status": "running",
        "partial": 1 if resolved_sel else 0,
        "expected_failures_json": json.dumps(expected_failures or []),
        "baseline_run_id": baseline_run_id or "",
        "log_path": log_path,
        "xml_path": xml_path,
        "scratch_path": "",
    }
    if existing_run_id:
        update_run_record(ctx, run_id, rec_fields)
    else:
        insert_run_record(ctx, rec_fields)

    try:
        job_id = ctx.jobs.submit(
            "run_task",
            job_category="system_background",
            run_id=run_id,
            repo=repo,
            template=template,
            timeout=timeout_sec,
            target=target,
            patch_text=patch_text or "",
            selection=resolved_sel,
            log_path=log_path,
            xml_path=xml_path,
            scratch_path=planned_scratch,
        )
    except Exception as exc:
        update_run_record(ctx, run_id, {"status": "errored", "result_json": json.dumps({"status": "errored", "error": str(exc)})})
        return {"error": f"Failed to submit test job: {exc}"}, 500
    update_run_record(ctx, run_id, {"job_id": job_id})
    return {"status": "accepted", "run_id": run_id, "job_id": job_id, "group_id": group_id}, 202


def _validate_list_field(data: Dict[str, Any], key: str) -> Tuple[bool, List[str], str]:
    raw = data.get(key)
    if raw is None:
        return True, [], ""
    if not isinstance(raw, list):
        return False, [], f"'{key}' must be a list."
    return True, [str(x) for x in raw], ""


@testing_bp.route("run", methods=["POST"], risk="exec", request_schema=RunPayload, docstring="Starts a new test run or a requested run by id (human origins only).")
def api_testing_run(ctx):
    if get_current_origin() not in HUMAN_ORIGINS:
        return {"error": "Only a person may start a test run; use testing.request instead."}, 403
    data = ctx.payload or {}
    if data.get("run_id"):
        existing = get_run_record(ctx, str(data["run_id"]))
        if not existing:
            return {"error": "Run not found."}, 404
        if existing.get("status") != "requested":
            return {"error": f"Run '{existing['run_id']}' is '{existing.get('status')}', not 'requested'."}, 409
        target_kind = existing.get("target_kind") or "working_tree"
        stored_patch = ""
        if target_kind == "patch":
            ctrl = Path(get_tenant_control_dir(ctx.workspace_id)).resolve()
            patch_path = (ctrl / "cache" / "test_runs" / f"{existing['run_id']}_req" / "patch.txt").as_posix()
            stored_patch, _ = _read_bounded_via_gate(patch_path, ctx.workspace_id, max_total_bytes=MAX_PATCH_TEXT_BYTES)
            if stored_patch is None:
                update_run_record(ctx, existing["run_id"], {"status": "expired"})
                return {"error": "Requested patch text has expired or is missing."}, 410
            expected_digest = existing.get("target_digest") or ""
            actual_digest = hashlib.sha256(stored_patch.encode("utf-8")).hexdigest()
            if not expected_digest or actual_digest != expected_digest:
                return {"error": "Stored patch digest mismatch; refusing to run tampered patch."}, 400
        sel_list = _safe_json_loads(existing.get("selection_json"), [])
        exp_list = _safe_json_loads(existing.get("expected_failures_json"), [])
        validated, err_resp = _validate_single_run(ctx, existing["repo"], existing.get("command_name") or "unit", target_kind, stored_patch, sel_list)
        if err_resp:
            return err_resp
        return _submit_validated_run(
            ctx, existing["repo"], existing.get("command_name") or "unit", target_kind, stored_patch, validated,
            exp_list, existing.get("baseline_run_id") or "", existing.get("group_id") or "",
            existing_run_id=existing["run_id"], requested_by=existing.get("requested_by") or "",
        )

    for list_key in ("repos", "selection", "expected_failures"):
        ok_l, _, err_l = _validate_list_field(data, list_key)
        if not ok_l:
            return {"error": err_l}, 400

    ok_sid, explicit_sid = validate_session_id(data.get("session_id"))
    if not ok_sid:
        return {"error": explicit_sid}, 400
    target = str(data.get("target") or "working_tree").strip()
    patch_text = str(data.get("patch_text") or "")
    if len(patch_text.encode("utf-8")) > MAX_PATCH_TEXT_BYTES:
        return {"error": "patch_text exceeds 2 MB limit."}, 400
    repos, r_err = resolve_requested_repos(data, target, patch_text, get_sister_repos(ctx.workspace_id))
    if r_err:
        return {"error": r_err}, 400
    if not repos:
        return {"error": "repo is required."}, 400

    group_id = f"grp_{uuid.uuid4().hex[:8]}" if len(repos) > 1 else ""
    command_name = str(data.get("command_name") or "unit").strip()
    selection = list(data.get("selection") or [])
    expected_failures = list(data.get("expected_failures") or [])
    baseline_run_id = str(data.get("baseline_run_id") or "").strip()

    validated_map: Dict[str, Dict[str, Any]] = {}
    for r_name in repos:
        val_info, err_resp = _validate_single_run(ctx, r_name, command_name, target, patch_text, selection)
        if err_resp:
            return err_resp
        validated_map[r_name] = val_info

    if len(repos) == 1:
        return _submit_validated_run(ctx, repos[0], command_name, target, patch_text, validated_map[repos[0]], expected_failures, baseline_run_id, group_id, explicit_session_id=explicit_sid)

    run_ids = []
    for r_name in repos:
        body, status = _submit_validated_run(ctx, r_name, command_name, target, patch_text, validated_map[r_name], expected_failures, baseline_run_id, group_id, explicit_session_id=explicit_sid)
        if status >= 400:
            return body, status
        run_ids.append(body["run_id"])
    return {"status": "accepted", "group_id": group_id, "run_ids": run_ids}, 202


@testing_bp.route("request", methods=["POST"], request_schema=RunPayload, docstring="Creates a requested test run without spawning any process (open to agents, routines, and MCP).")
def api_testing_request(ctx):
    data = ctx.payload or {}
    for list_key in ("repos", "selection", "expected_failures"):
        ok_l, _, err_l = _validate_list_field(data, list_key)
        if not ok_l:
            return {"error": err_l}, 400
    sister = get_sister_repos(ctx.workspace_id)
    target_kind = str(data.get("target") or "working_tree").strip()
    if target_kind not in ("working_tree", "patch"):
        return {"error": f"Unsupported target '{target_kind}' for testing.request."}, 400
    patch_text = str(data.get("patch_text") or "")
    if len(patch_text.encode("utf-8")) > MAX_PATCH_TEXT_BYTES:
        return {"error": "patch_text exceeds 2 MB limit."}, 400
    if target_kind == "patch" and not patch_text.strip():
        return {"error": "patch_text is required for patch requests."}, 400
    req_repos, r_err = resolve_requested_repos(data, target_kind, patch_text, sister)
    if r_err:
        return {"error": r_err}, 400
    if not req_repos or any(r not in sister for r in req_repos):
        return {"error": f"Unknown or missing repository in {req_repos}."}, 400

    group_id = f"grp_{uuid.uuid4().hex[:8]}" if len(req_repos) > 1 else ""
    ctrl = Path(get_tenant_control_dir(ctx.workspace_id)).resolve()
    target_digest = hashlib.sha256(patch_text.encode("utf-8")).hexdigest() if (target_kind == "patch" and patch_text) else ""
    run_ids: List[str] = []
    created_dirs: List[str] = []
    try:
        for r_name in req_repos:
            run_id = f"run_{uuid.uuid4().hex[:10]}"
            if target_kind == "patch" and patch_text:
                req_dir = (ctrl / "cache" / "test_runs" / f"{run_id}_req").as_posix()
                create_scratch_dir(req_dir, {}, ttl_seconds=REQUEST_TTL_SECONDS, owner="testing_request", workspace_id=ctx.workspace_id)
                created_dirs.append(req_dir)
                write_scratch_files(req_dir, {"patch.txt": patch_text}, workspace_id=ctx.workspace_id)
            insert_run_record(ctx, {
                "run_id": run_id,
                "group_id": group_id,
                "repo": r_name,
                "command_name": str(data.get("command_name") or "unit").strip(),
                "target_kind": target_kind,
                "target_digest": target_digest,
                "selection_json": json.dumps(list(data.get("selection") or [])),
                "expected_failures_json": json.dumps(list(data.get("expected_failures") or [])),
                "baseline_run_id": str(data.get("baseline_run_id") or "").strip(),
                "requested_by": get_current_origin() or "unknown",
                "session_id": get_active_telemetry_session_id(ctx.workspace_id) or "",
                "status": "requested",
            })
            run_ids.append(run_id)
    except Exception as exc:
        delete_run_records(ctx, run_ids)
        for d in created_dirs:
            remove_scratch_dir(d, workspace_id=ctx.workspace_id)
        return {"error": f"Failed to create requested test run group: {exc}"}, 500
    if len(run_ids) == 1:
        return {"status": "requested", "run_id": run_ids[0]}, 201
    return {"status": "requested", "group_id": group_id, "run_ids": run_ids}, 201


@testing_bp.route("approve", methods=["POST"], risk="ui_only", mcp_expose=False, request_schema=ApprovePayload, docstring="Records a person's approval of a repository test command template.")
def api_testing_approve(ctx):
    if get_current_origin() not in HUMAN_ORIGINS:
        return {"error": "Only a person may approve a test command template."}, 403
    data = ctx.payload or {}
    repo = str(data.get("repo") or "").strip()
    template = str(data.get("template") or "").strip()
    if not repo or not template:
        return {"error": "repo and template are required."}, 400
    if repo not in get_sister_repos(ctx.workspace_id):
        return {"error": f"Unknown repository '{repo}'."}, 400
    try:
        sig = approve_command(ctx.workspace_id, "test", repo, template)
    except _attestations.AttestationRefused as exc:
        return {"error": str(exc)}, 403
    entry_script = extract_entry_script_from_template(template, repo_root=Path(get_repo_path(repo, ctx.workspace_id)).resolve())
    if entry_script:
        register_protected_vfs_targets(entry_script)
    return {"status": "approved", "repo": repo, "signature": sig}


@testing_bp.route("commands", methods=["GET"], risk="read", docstring="Lists a repository's declared test commands (its testing profiles) and whether each is approved.")
def api_testing_commands(ctx):
    repo = str((ctx.payload or {}).get("repo") or "").strip()
    if repo not in get_sister_repos(ctx.workspace_id):
        return {"error": f"Unknown repository '{repo}'."}, 400
    return {"repo": repo, "commands": describe_repo_test_commands(ctx, repo)}


@testing_bp.route("stop", methods=["POST"], risk="ui_only", request_schema=RunIdPayload, docstring="Stops a running test job and kills its process tree.")
def api_testing_stop(ctx):
    if get_current_origin() not in HUMAN_ORIGINS:
        return {"error": "Only a person may stop a test run."}, 403
    run_id = str((ctx.payload or {}).get("run_id") or "").strip()
    rec = get_run_record(ctx, run_id)
    if not rec:
        return {"error": "Run not found."}, 404
    if rec.get("status") != "running":
        return {"error": f"Run '{run_id}' is '{rec.get('status')}', not 'running'."}, 409
    job_id = rec.get("job_id") or ""
    pre_job = ctx.jobs.get_status(job_id) if job_id else None
    updates: Dict[str, Any] = {"status": "cancelled"}
    if not job_id or (pre_job and pre_job.get("status") == "pending"):
        updates["finished_at"] = time.time()
    update_run_record(ctx, run_id, updates)
    if job_id:
        ctx.jobs.cancel_immediate(job_id)
    return {"status": "cancelled", "run_id": run_id}


@testing_bp.route("runs", methods=["GET"], risk="read", docstring="Lists recorded test runs.")
def api_testing_runs(ctx):
    data = ctx.payload or {}
    try:
        limit = int(data.get("limit") if data.get("limit") is not None else 50)
    except (TypeError, ValueError):
        return {"error": "'limit' must be an integer."}, 400
    if limit < 1 or limit > 200:
        return {"error": "'limit' must be between 1 and 200."}, 400
    finished_after = None
    if data.get("finished_after") not in (None, ""):
        try:
            finished_after = float(data["finished_after"])
        except (TypeError, ValueError):
            return {"error": "'finished_after' must be a number."}, 400
        if not math.isfinite(finished_after) or finished_after < 0:
            return {"error": "'finished_after' must be a finite non-negative number."}, 400
    rows = list_run_records(
        ctx, repo=data.get("repo"), limit=limit, session_id=data.get("session_id"),
        finished_after=finished_after, finished_after_run_id=str(data.get("finished_after_run_id") or ""),
    )
    return {"runs": [_hydrate_run_dict(ctx, r) for r in rows]}


@testing_bp.route("run/<run_id>", methods=["GET"], risk="read", audience="human", docstring="Returns detail for one test run. Human-only: it shares the capability id testing.run with starting a run.")
def api_testing_run_detail(ctx, run_id):
    rec = get_run_record(ctx, run_id)
    if not rec:
        return {"error": "not_found"}, 404
    return _hydrate_run_dict(ctx, rec)


@testing_bp.route("run/<run_id>/log", methods=["GET"], risk="read", docstring="Reads a test run's output log from a byte offset.")
def api_testing_run_log(ctx, run_id):
    data = ctx.payload or {}
    try:
        offset = int(data.get("offset") if data.get("offset") is not None else 0)
        max_bytes = int(data.get("max_bytes") if data.get("max_bytes") is not None else 65536)
    except (TypeError, ValueError):
        return {"error": "'offset' and 'max_bytes' must be integers."}, 400
    if offset < 0 or max_bytes < 1 or max_bytes > 262144:
        return {"error": "Invalid 'offset' or 'max_bytes' range."}, 400
    rec = get_run_record(ctx, run_id)
    if not rec or not rec.get("log_path"):
        return {"text": "", "next_offset": 0, "total_size": 0}
    try:
        text, next_off, total = read_scrubbed_range(rec["log_path"], ctx.workspace_id, offset, max_bytes, collect_workspace_secrets(ctx))
    except (PermissionError, FileNotFoundError):
        return {"text": "", "next_offset": offset, "total_size": 0}
    return {"text": text, "next_offset": next_off, "total_size": total}


@testing_bp.route("pin", methods=["POST"], risk="ui_only", request_schema=PinPayload, docstring="Pins or unpins a test run as a repository baseline.")
def api_testing_pin(ctx):
    if get_current_origin() not in HUMAN_ORIGINS:
        return {"error": "Only a person may pin or unpin a test run."}, 403
    data = ctx.payload or {}
    run_id = str(data.get("run_id") or "").strip()
    rec = get_run_record(ctx, run_id)
    if not rec:
        return {"error": "Run not found."}, 404
    if "pinned" not in data or not isinstance(data["pinned"], bool):
        return {"error": "'pinned' must be a boolean (true or false)."}, 400
    new_pinned = 1 if data["pinned"] else 0
    if bool(rec.get("pinned")) == bool(new_pinned):
        return {"status": "ok", "run_id": run_id, "pinned": bool(new_pinned)}
    updates: Dict[str, Any] = {"pinned": new_pinned}
    if new_pinned:
        if not rec.get("finished_at"):
            return {"error": f"Run '{run_id}' has not finished yet and cannot be pinned."}, 409
        if not rec.get("log_path") and not rec.get("xml_path"):
            return {"error": f"Run '{run_id}' has no log or XML artifact to pin."}, 400
        log_txt, log_trunc = _read_bounded_via_gate(rec["log_path"], ctx.workspace_id, max_total_bytes=MAX_XML_READ_BYTES) if rec.get("log_path") else (None, False)
        xml_txt, xml_trunc = _read_bounded_via_gate(rec["xml_path"], ctx.workspace_id, max_total_bytes=MAX_XML_READ_BYTES) if rec.get("xml_path") else (None, False)
        if log_trunc or xml_trunc:
            return {"error": f"Run '{run_id}' log or XML exceeds the {MAX_XML_READ_BYTES // (1024 * 1024)} MB pin cap."}, 413
        if rec.get("log_path") and log_txt is None and not str(rec["log_path"]).startswith("ctx://"):
            return {"error": f"Run '{run_id}' log artifact is missing and cannot be pinned."}, 400
        if rec.get("xml_path") and xml_txt is None and not str(rec["xml_path"]).startswith("ctx://"):
            return {"error": f"Run '{run_id}' XML artifact is missing and cannot be pinned."}, 400
        if log_txt is not None and not str(rec.get("log_path") or "").startswith("ctx://"):
            log_uri = f"ctx://test_runs/{run_id}/output.log"
            ctx.vfs.save(log_uri, log_txt, data={"ignore_ledger": True})
            updates["log_path"] = log_uri
        if xml_txt is not None and not str(rec.get("xml_path") or "").startswith("ctx://"):
            xml_uri = f"ctx://test_runs/{run_id}/junit.xml"
            ctx.vfs.save(xml_uri, xml_txt, data={"ignore_ledger": True})
            updates["xml_path"] = xml_uri
        ctx.sync_vfs_barrier()
    update_run_record(ctx, run_id, updates)
    return {"status": "ok", "run_id": run_id, "pinned": bool(new_pinned)}


@testing_bp.route("compare", methods=["GET", "POST"], risk="read", docstring="Compares a test run against its baseline.")
def api_testing_compare(ctx):
    data = ctx.payload or {}
    run_id = str(data.get("run_id") or "").strip()
    base_id = str(data.get("baseline_run_id") or "").strip()
    curr = get_run_record(ctx, run_id)
    if not curr:
        return {"error": "Run not found."}, 404
    base = _resolve_baseline_record(ctx, curr["repo"], run_id, explicit_baseline_id=base_id, command_name=curr.get("command_name") or "unit")
    if not base:
        return {"error": "No baseline run found."}, 404
    return compare_runs(
        _safe_json_loads(base.get("result_json"), {}),
        _safe_json_loads(curr.get("result_json"), {}),
        partial=bool(curr.get("partial")),
    )


@testing_bp.route("run/<run_id>/text", methods=["GET"], risk="read", docstring="Returns the copy-ready text summary for a test run.")
def api_testing_run_text(ctx, run_id):
    rec = get_run_record(ctx, run_id)
    if not rec:
        return {"error": "not_found"}, 404
    hydrated = _hydrate_run_dict(ctx, rec)
    return {"text": render_run_text(hydrated, comparison=hydrated.get("comparison"), secret_values=collect_workspace_secrets(ctx))}


@testing_bp.worker("run_task")
def _background_test_run(
    ctx,
    run_id: str = "",
    repo: str = "",
    template: str = "",
    timeout: int = 300,
    target: str = "working_tree",
    patch_text: str = "",
    selection: Optional[List[str]] = None,
    log_path: str = "",
    xml_path: str = "",
    scratch_path: str = "",
):
    try:
        pre_rec = get_run_record(ctx, run_id)
        if pre_rec and pre_rec.get("status") == "cancelled":
            return {"message": "Test run cancelled before start.", "artifact": {"status": "cancelled"}}

        run_dir = Path(log_path).parent.as_posix()
        create_scratch_dir(run_dir, {}, ttl_seconds=RUN_RETENTION_TTL_SECONDS, owner="testing_run", workspace_id=ctx.workspace_id)
        run_cwd = get_repo_path(repo, ctx.workspace_id)
        if target == "patch":
            touched_repos = [repo]
            sister_set = set(get_sister_repos(ctx.workspace_id))
            for raw_fp in parse_blocks(patch_text or "").keys():
                try:
                    u = InSetuURI(raw_fp)
                    if u.scheme == "vfs" and u.repo in sister_set and u.repo not in touched_repos:
                        touched_repos.append(u.repo)
                except Exception:
                    continue
            ok_p, err_p, repo_map = apply_patch_to_scratch(ctx, patch_text, touched_repos, scratch_path)
            if not ok_p:
                res = {"status": "errored", "error": err_p, "partial": bool(selection), "degraded": False, "failures": []}
                update_run_record(ctx, run_id, {"status": "errored", "result_json": json.dumps(res)})
                return {"message": err_p, "artifact": res}
            update_run_record(ctx, run_id, {"scratch_path": scratch_path})
            run_cwd = repo_map[repo]

        before_spawn = get_run_record(ctx, run_id)
        if before_spawn and before_spawn.get("status") == "cancelled":
            return {"message": "Test run cancelled before spawn.", "artifact": {"status": "cancelled"}}

        tokens = shlex.split(template)
        expanded: List[str] = []
        for tok in tokens:
            if tok == "{tests}":
                expanded.extend(selection or [])
            elif "{junit_xml}" in tok:
                expanded.append(tok.replace("{junit_xml}", xml_path))
            else:
                expanded.append(tok)

        def _record_child_pid(pid: int) -> None:
            update_run_record(ctx, run_id, {"result_json": json.dumps({"child_pid": int(pid)})})

        timed_out = False
        cancelled = False
        exit_code = 0
        try:
            proc = ctx.exec.run(
                expanded,
                cwd=run_cwd,
                timeout=timeout,
                check=False,
                env=child_env("repo_code", ctx.workspace_id, repo),
                output_path=log_path,
                on_spawn=_record_child_pid,
            )
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = -9
        except JobCancelledError:
            cancelled = True
            exit_code = -9

        xml_text, xml_truncated = _read_bounded_via_gate(xml_path, ctx.workspace_id, max_total_bytes=MAX_XML_READ_BYTES)
        out_tail = _read_tail_via_gate(log_path, ctx.workspace_id, ctx.scrub_secrets, tail_bytes=8000)
        res = classify_run_result(
            exit_code=exit_code,
            xml_text=xml_text,
            output_tail=out_tail,
            timed_out=timed_out,
            cancelled=cancelled,
            partial=bool(selection),
            repo_root=Path(run_cwd).resolve(),
            log_path=log_path,
            xml_path=xml_path,
        )
        if xml_truncated:
            res["degraded"] = True
            res["label"] = f"JUnit XML exceeded {MAX_XML_READ_BYTES // (1024 * 1024)} MB cap"

        cur = get_run_record(ctx, run_id)
        if cur and cur.get("status") == "cancelled":
            res["status"] = "cancelled"

        base_rec = _resolve_baseline_record(ctx, repo, run_id, explicit_baseline_id=(cur.get("baseline_run_id") if cur else ""), command_name=(cur or {}).get("command_name") or "unit")
        if base_rec:
            res["comparison"] = compare_runs(_safe_json_loads(base_rec.get("result_json"), {}), res, partial=bool(selection))
        exp_list = _safe_json_loads(cur.get("expected_failures_json") if cur else "[]", [])
        if exp_list:
            res["expectations"] = mark_expected_failures(res, exp_list)

        update_run_record(ctx, run_id, {
            "status": res["status"],
            "counts_json": json.dumps({
                "passed": res.get("passed_count", 0),
                "failed": res.get("failed_count", 0),
                "errors": res.get("error_count", 0),
                "total": res.get("total_count", 0),
            }),
            "result_json": json.dumps(res),
        })
        sweep_old_unpinned_runs(ctx, repo, keep=20)
        return {"message": f"Test run {res['status']}.", "artifact": res}
    except Exception as exc:
        err_res = {"status": "errored", "error": f"{type(exc).__name__}: {exc}", "partial": bool(selection), "degraded": True, "failures": []}
        update_run_record(ctx, run_id, {"status": "errored", "result_json": json.dumps(err_res)})
        return {"message": err_res["error"], "artifact": err_res}
    finally:
        if scratch_path and Path(scratch_path).exists():
            remove_scratch_dir(scratch_path, workspace_id=ctx.workspace_id)
        update_run_record(ctx, run_id, {"finished_at": time.time()})
