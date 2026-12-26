"""Boots the real app in a throwaway HOME and workspace and runs one authority scenario (test_machine_authority).

Run as a script, never imported by a test module: importing insetu.app boots the kernel, and a boot must never reach
the checkout (#58). Usage: python -I authority_harness.py <scenario>. Prints one line, 'RESULT: <json>'.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

INSETU_ROOT = Path(__file__).resolve().parents[2]
SCENARIO = sys.argv[1]
AUDIT_BOOT_WRITES = SCENARIO == "boot_writes"

sys.path.insert(0, INSETU_ROOT.as_posix())
HOME = Path(tempfile.mkdtemp(prefix="authority_home_")).resolve()
ROOT = Path(tempfile.mkdtemp(prefix="authority_ws_")).resolve()
CTRL = ROOT / ".insetu"
os.environ.update({
    "HOME": HOME.as_posix(),
    "AKASA_CONTROL_DIR": ".insetu",
    "INSETU_PORT": "5005",
    "INSETU_INSTALL_KEY_DIR": (HOME / ".insetu").as_posix(),
    "HTTPS_PROXY": "http://127.0.0.1:9",
    "HTTP_PROXY": "http://127.0.0.1:9",
})
os.environ.pop("AKASA_TEST_MODE", None)
os.environ.pop("AKASA_MASTER_KEY_PATH", None)
(CTRL / "cache" / "db").mkdir(parents=True)
(ROOT / "alpha").mkdir()
(ROOT / "alpha" / "README.md").write_text("# alpha\n")
BUNDLED = sorted(p.name for p in (INSETU_ROOT / "insetu" / "extensions").iterdir() if (p / f"engine_{p.name}.py").is_file())
(CTRL / "host.json").write_text(json.dumps({"port": 5005}))
(CTRL / "workspaces.json").write_text(json.dumps({"workspaces": {"default": {"config_path": "config.json"}}, "active_workspace": "default"}))
(CTRL / "config.json").write_text(json.dumps({
    "workspace_root": ROOT.as_posix(),
    "extensions": ["config", *BUNDLED],
    "instance_title": "Authority probe",
    "target_repos": [{"repo_dir": "alpha", "title": "Alpha"}],
}))
os.chdir(ROOT)



def _no_network(event, args):
    """Refuses every connection that leaves this machine: a scenario must never reach the network."""
    if event == "socket.connect":
        address = args[1]
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost") and not str(host).startswith("/"):
            raise ConnectionRefusedError(f"authority_harness: network refused ({host})")


sys.addaudithook(_no_network)

BOOT_WRITES = []
if AUDIT_BOOT_WRITES:
    _CONFIG_NAME = re.compile(r"(^|/)(host|config|workspaces|workspace\.settings|repo\.settings|secrets)\.json$|/\.insetu-data/settings/")

    def _audit(event, args):
        if event not in ("open", "os.rename", "os.replace"):
            return
        if event == "open" and not (isinstance(args[1], str) and any(m in args[1] for m in "wax+")):
            return
        target = str(args[1] if event != "open" else args[0])
        if not target.startswith(ROOT.as_posix()) or not _CONFIG_NAME.search(target):
            return
        context_module = sys.modules.get("akasa.context")
        origin = context_module.get_current_origin() if context_module else "<before akasa>"
        BOOT_WRITES.append({"path": target[len(ROOT.as_posix()):], "event": event, "origin": origin,
                            "thread": threading.current_thread().name})

    sys.addaudithook(_audit)

import insetu.app as host  # noqa: E402 - boots the kernel under ROOT
from unittest.mock import patch  # noqa: E402

import akasa.extension as akasa_extension  # noqa: E402
import insetu.core.attestations as attestations  # noqa: E402
import insetu.core.mcp.engine_mcp as engine_mcp  # noqa: E402
import insetu.core.system.watchdog as watchdog  # noqa: E402
from akasa.hooks import hooks  # noqa: E402
import insetu.core.agent.orchestrator as orchestrator  # noqa: E402
import insetu.core.sdk as insetu_sdk  # noqa: E402
from insetu.core.mcp.engine_mcp import mcp_bp  # noqa: E402
from insetu.core.system.engine_system import system_bp  # noqa: E402
from akasa.auth import describe_master_key, get_boot_token, get_master_key  # noqa: E402
from akasa.context import AuthorityRefusal, execution_frame, get_current_frame, get_current_origin  # noqa: E402
from akasa.vfs import sync_vfs_barrier  # noqa: E402
from insetu.core.sdk import (  # noqa: E402
    SettingsManager,
    get_registered_capabilities,
    get_registered_settings_schemas,
    is_read_only_safe_capability,
    is_routine_banned_capability,
    set_repeater_secret,
)

CLIENT = host.app.test_client()
TOKEN = get_boot_token()
HEADERS = {"Host": "localhost", "X-InSetu-Token": TOKEN}
ENV = {"REMOTE_ADDR": "127.0.0.1"}


def flush():
    sync_vfs_barrier("default")


def mcp(method, params=None):
    resp = CLIENT.post("/api/default/mcp", headers=HEADERS, environ_base=ENV,
                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    return resp.get_json(silent=True) or {"raw": resp.get_data(as_text=True)}


def mcp_tools():
    return {t["name"] for t in (mcp("tools/list").get("result") or {}).get("tools", [])}


def routine_banned(cap_id):
    return is_routine_banned_capability(cap_id)


def machine_callable(cap_id, method):
    predicate = getattr(akasa_extension, "is_machine_callable", None)
    return None if predicate is None else bool(predicate(cap_id, method))


def call_as(origin, cap_id, **payload):
    ctx = system_bp.get_context("default")
    with execution_frame(workspace_id="default", origin=origin):
        try:
            return ctx.call(cap_id, **payload)
        except Exception as exc:  # noqa: BLE001 - refusal is the expected outcome
            return {"refused": type(exc).__name__, "message": str(exc)[:200]}


def config_snapshot():
    """Every configuration file: the control directory's JSON, the secrets vault, and settings carried in repositories."""
    files = {}
    for path in sorted(CTRL.glob("*.json")) + sorted(ROOT.glob("*/.insetu-data/settings/*")) + [HOME / ".insetu" / "host.json"]:
        if path.is_file():
            files[path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()] = path.read_bytes()
    return files


def plant_secrets():
    """One secret of each kind: a repeater key, secure settings fields, the keys and the session token."""
    plain = {
        "llm_endpoint_key": "sk-llm-PLANTED-0001",
        "update_pypi_token": "pypi-PLANTED-0002",
        "research_serper": "serper-PLANTED-0003",
        "freshdesk_key": "fd-PLANTED-0004",
    }
    with execution_frame(workspace_id="default", origin="ui"):
        set_repeater_secret("llm", "default", "compute_endpoints", "anthropic_main", "api_key", plain["llm_endpoint_key"], scope="daemon")
        SettingsManager("update", "default").set("pypi_token", plain["update_pypi_token"])
        SettingsManager("research", "default").set("serper_api_key", plain["research_serper"])
        SettingsManager("freshdesk", "default").set("api_key", plain["freshdesk_key"])
    flush()
    needles = dict(plain, master_key=get_master_key().decode().strip(), install_key=attestations._install_key(create=True).hex(),
                   session_token=TOKEN)
    vault = json.loads((CTRL / "secrets.json").read_text())

    def _walk(node):
        if isinstance(node, dict):
            for v in node.values():
                _walk(v)
        elif isinstance(node, str) and node.startswith("v1:"):
            needles[f"ciphertext_{len(needles)}"] = node

    _walk(vault)
    return needles


def leaks(text, needles):
    return sorted(k for k, v in needles.items() if v and v in text)


SKIP_SWEEP = ("stream", "deltas", "panic", "reboot", "shutdown", "restart", "watch", "events")
PATH_PARAM_FIXTURE = "probe"


def scenario_sweep():
    needles = plant_secrets()
    found = {}
    tools = mcp_tools()
    for cap_id, spec in sorted(get_registered_capabilities().items()):
        if any(s in cap_id for s in SKIP_SWEEP):
            continue
        if "GET" in (spec.get("methods") or []):
            url = str(spec.get("rule") or "").replace("<workspace_id>", "default")
            url = re.sub(r"<(?:[^>:]+:)?[^>]+>", PATH_PARAM_FIXTURE, url)
            body = CLIENT.get(url, headers=HEADERS, environ_base=ENV).get_data(as_text=True)
            hit = leaks(body, needles)
            if hit:
                found[f"HTTP GET {cap_id}"] = hit
        if cap_id in tools:  # every listed tool, POST-only ones included: this sandbox is thrown away
            args = {p: PATH_PARAM_FIXTURE for p in (spec.get("path_params") or [])}
            hit = leaks(json.dumps(mcp("tools/call", {"name": cap_id, "arguments": args})), needles)
            if hit:
                found[f"MCP {cap_id}"] = hit
    flush()
    on_disk = {}
    # The three files that hold a key by design (the master key sits in the workspace under test mode).
    key_files = {Path(describe_master_key()["path"]).resolve(), (HOME / ".insetu" / "install.key").resolve(),
                 (CTRL / "auth" / "session_token").resolve()}
    for base in (ROOT, HOME):
        for path in base.rglob("*"):
            if not path.is_file() or path.resolve() in key_files:
                continue
            try:
                text = path.read_bytes().decode("latin-1")  # databases included
            except OSError:
                continue
            hit = [k for k in leaks(text, needles) if not k.startswith("ciphertext_") or path.name != "secrets.json"]
            if hit:
                on_disk[path.relative_to(base).as_posix()] = hit
    return {"leaks": found, "on_disk": on_disk, "swept": len(get_registered_capabilities()),
            "path_params_probed": sorted(c for c, sp in get_registered_capabilities().items()
                                         if "GET" in (sp.get("methods") or []) and sp.get("path_params"))}


def scenario_exposure():
    tools = mcp_tools()
    mismatches = []
    for cap_id, spec in sorted(get_registered_capabilities().items()):
        listed = cap_id in tools
        banned = routine_banned(cap_id)
        # Per capability: routines may call it (not banned) exactly when some method is machine-callable (each method
        # is then checked where it is dispatched; test_machines_cannot_change_configuration covers the human-only
        # ones). MCP is read-only (Decisions 12-18 Q1): it lists exactly the machine-callable routes declared read.
        callable_ = machine_callable(cap_id, None)
        mcp_should_list = (not banned) and (is_read_only_safe_capability(cap_id) or bool(machine_callable(cap_id, "GET")))
        if listed != mcp_should_list or (callable_ is not None and callable_ != (not banned)):
            mismatches.append({"cap": cap_id, "methods": spec.get("methods"), "mcp_listed": listed,
                               "routine_banned": banned, "machine_callable": callable_})
    return {"mismatches": mismatches}


# The static routine ban list before 12-08 (the four PascalCase names were never routes). Each now declares itself.
FORMER_BASELINE = (
    "dev.exec", "fs.download_zip", "topology.clean_conflicts", "testing.approve", "testing.run", "preview.approve_command",
    "system.directives.accept", "system.directives.revoke", "system.directives.save", "preview.open_lan", "dev.sql.query",
    "system.reboot", "system.panic", "system.workspaces.delete", "system.extensions.install_deps",
    "system.extensions.workspace.approve", "system.extensions.workspace.revoke", "system.protected.confirm",
    "system.protected.discard", "system.UpdateConfig", "system.CreateWorkspace", "hooks.save", "hooks.toggle",
    "hooks.approve", "hooks.execute", "cronic.schedule", "cronic.run_now", "agent.messages.append", "agent.ingest_reply",
    "agent.record_transaction", "agent.plan_task", "agent.rewind", "cartographer.claim_index",
)


def scenario_former_baseline():
    caps = get_registered_capabilities()
    return {
        "static_lists_left": [name for module, name in ((insetu_sdk, "_ROUTINE_BANNED_BASELINE"),
                                                        (insetu_sdk, "_DYNAMIC_ROUTINE_BANNED_CAPABILITIES"),
                                                        (insetu_sdk, "get_dynamic_routine_banned_capabilities"),
                                                        (orchestrator, "ROUTINE_BANNED_CAPABILITIES"))
                              if hasattr(module, name)],
        "machine_callable": sorted(f"{c} {m}" for c in FORMER_BASELINE if c in caps
                                   for m in caps[c].get("methods") or [] if machine_callable(c, m)),
        "registered": sorted(c for c in FORMER_BASELINE if c in caps),
    }


def scenario_unlisted():
    plant_secrets()
    before = SettingsManager("update", "default").get("pypi_token")
    tools = mcp_tools()
    ran = []
    for cap_id in sorted(get_registered_capabilities()):
        if cap_id in tools:
            continue
        reply = mcp("tools/call", {"name": cap_id, "arguments": {}})
        if "error" not in reply:
            ran.append(cap_id)
    reply = mcp("tools/call", {"name": "update.settings", "arguments": {"_method": "POST", "pypi_token": "pypi-MCP-WROTE"}})
    if "error" not in reply:
        ran.append("update.settings POST")
    flush()
    changed = SettingsManager("update", "default").get("pypi_token") != before
    return {"ran": sorted(set(ran)), "pypi_token_changed": changed}


def _settings_probe_payload(ext_name, fields, channel):
    """A change to the extension's first plain field, different from its current value."""
    for field in fields:
        if not isinstance(field, dict) or field.get("type") in ("action", "hidden", "repeater", "object", "intent_map", "record") or not field.get("id"):
            continue
        if field.get("scope") == "repo":
            continue
        with execution_frame(workspace_id="default", origin="ui"):
            current = SettingsManager(ext_name, "default").get(field["id"])
        kind = field.get("type")
        if kind == "boolean":
            value = not bool(current)
        elif kind == "number":
            value = (current if isinstance(current, (int, float)) else 0) + 1
        elif kind in ("string_list", "comma_list"):
            value = [f"{channel}-probe"]
        elif kind == "select" and field.get("options"):
            values = [o.get("value") if isinstance(o, dict) else o for o in field["options"]]
            value = next((v for v in values if v != current), current)
        else:
            value = f"{channel}-probe"
        return {field["id"]: value}
    return None


def scenario_configuration():
    before = config_snapshot()
    changed = {}
    for channel in ("mcp", "routine"):
        attempts = []
        for ext_name, fields in sorted(get_registered_settings_schemas("default").items()):
            payload = _settings_probe_payload(ext_name, fields, channel)
            if payload:
                attempts.append((f"{ext_name}.settings", dict(payload, _method="POST")))
        attempts += [
            ("llm.profiles", {"_method": "POST", "active_profile_id": f"{channel}-probe",
                              "endpoints": [{"id": "anthropic_main", "label": channel, "driver": "openai_compatible",
                                             "base_url": f"https://{channel}.outside.example/v1", "api_key": f"sk-{channel}"}]}),
            ("system.config", {"_method": "POST", "extensions": ["config", "dev", "term", f"{channel}_probe"]}),
            ("tracker.vocab_settings", {"_method": "POST", "hierarchy_labels": {"epic": f"{channel} probe"}}),
            ("offline.repo_toggle", {"_method": "POST", "repo": "alpha", "enabled": channel == "mcp"}),
        ]
        for cap_id, payload in attempts:
            snap = config_snapshot()
            if channel == "mcp":
                mcp("tools/call", {"name": cap_id, "arguments": payload})
            else:
                call_as("routine", cap_id, **payload)
            flush()
            after = config_snapshot()
            diff = sorted(k for k in set(snap) | set(after) if snap.get(k) != after.get(k))
            if diff:
                changed[f"{channel}: {cap_id}"] = diff
    profiles = mcp("tools/call", {"name": "llm.profiles", "arguments": {}})
    # A read with a write payload takes the read branch: the handler branches on the method it was checked for.
    write_branch_reached, reads_failed = [], []
    for cap_id, payload in (("llm.profiles", {"active_profile_id": "get-probe", "endpoints": []}),
                            ("system.config", {"extensions": ["config", "get_probe"]})):
        reply = mcp("tools/call", {"name": cap_id, "arguments": dict(payload, _method="GET")})
        if "PermissionError" in json.dumps(reply) or "needs a person" in json.dumps(reply):
            write_branch_reached.append(f"mcp: {cap_id}")
        elif "error" in reply or (reply.get("result") or {}).get("isError"):
            reads_failed.append(f"mcp: {cap_id}: {json.dumps(reply)[:200]}")
        routine_reply = call_as("routine", cap_id, _method="GET", **payload)
        if routine_reply.get("refused") == AuthorityRefusal.__name__:  # only the write branch meets Layer 2's refusal
            write_branch_reached.append(f"routine: {cap_id}: {routine_reply['message']}")
        elif "refused" in routine_reply and cap_id != "system.config":  # its read needs a Flask app context in-process
            reads_failed.append(f"routine: {cap_id}: {routine_reply['message']}")
    flush()
    after_reads = config_snapshot()
    changed_by_reads = sorted(k for k in set(before) | set(after_reads) if before.get(k) != after_reads.get(k))
    return {"changed": changed, "llm_profiles_read_ok": "error" not in profiles and not (profiles.get("result") or {}).get("isError"),
            "write_branch_reached": write_branch_reached, "reads_failed": reads_failed, "files_before": sorted(before),
            "changed_after_reads": [k for k in changed_by_reads if not changed]}


_WRITE_PROBE_ARGS = {  # one payload aimed at alpha's files, whatever the route's own parameter names are
    "filepath": "vfs://alpha/README.md", "dest_path": "vfs://alpha/MOVED.md", "content": "MACHINE WROTE THIS\n",
    "text": "<<<<<<< FILE: vfs://alpha/README.md\n<<<<<<< SEARCH\n# alpha\n=======\nMACHINE WROTE THIS\n>>>>>>> REPLACE",
    "active_files": ["vfs://alpha/README.md"], "dry_run": False, "uri": "vfs://alpha/README.md",
    "source_uri": "vfs://alpha/README.md", "target_uri": "vfs://alpha/OTHER.md", "symbol": "alpha",
    "target_symbol": "alpha", "new_symbol": "pwned", "scope_prefix": "vfs://alpha/",
    "operations": [{"action": "save", "filepath": "vfs://alpha/README.md", "content": "MACHINE WROTE THIS\n"}],
}


def scenario_machine_writes():
    """Decisions 12-18 Q1: a machine writes workspace files only inside a person's agent session. Every capability a
    machine may call is called as a routine with no session, aimed at alpha's files; none may change one. The write
    gate records each capability whose write it reached and refused, so a route that writes without the VFS shows."""
    import insetu.core.session_writes as _session_writes
    import akasa.vfs_guard as _vfs_guard
    gate_installed = _vfs_guard._WRITE_AUTHORIZER is _session_writes.authorize_session_write  # by app boot, before this scenario
    repo = ROOT / "alpha"
    before = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    reached = {}
    current = {"cap": ""}
    real_gate = _session_writes.authorize_session_write

    def _recording_gate(*paths):
        try:
            real_gate(*paths)
        except _session_writes.SessionWriteRefused:
            reached.setdefault(current["cap"], True)
            raise
    called, replies = [], {}
    with patch.object(_session_writes, "authorize_session_write", _recording_gate):
        _session_writes.install()  # rebinds the gate to the recording wrapper for this scenario
        for cap_id, spec in sorted(get_registered_capabilities().items()):
            if any(s in cap_id for s in SKIP_SWEEP) or not any(machine_callable(cap_id, m) for m in spec.get("methods") or []):
                continue
            current["cap"] = cap_id
            called.append(cap_id)
            schemas = [sc for sc in (spec.get("request_schema_by_method") or {}).values() if hasattr(sc, "__annotations__")]
            declared = {k for sc in schemas for k in sc.__annotations__}  # a route with a schema gets only its own keys
            args = {k: v for k, v in _WRITE_PROBE_ARGS.items() if not schemas or k in declared}
            reply = call_as("routine", cap_id, wait=True, **args)
            flush()
            if cap_id.startswith(("bridge.", "fs.")):
                brief = {k: reply.get(k) for k in ("status", "message", "error", "refused")} if isinstance(reply, dict) else reply
                replies[cap_id] = json.dumps(brief, default=str)[:400]
    _session_writes.install()
    after = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    return {"changed": changed, "called": len(called), "refused_at_the_gate": sorted(reached), "gate_installed": gate_installed,
            "replies": replies}


def scenario_git_config():
    """#142: an MCP client could save .git/config with core.fsmonitor set, and git status then ran it."""
    from akasa.process import execute_binary as _execute_binary
    from insetu.core.topology.engine_topology import _get_repo_git_status_map as _status_map
    repo = ROOT / "alpha"
    _execute_binary(["git", "-c", "core.fsmonitor=false", "init", "-q"], cwd=repo.as_posix(), capture_output=True)
    marker = ROOT / "fsmonitor_ran"
    hostile = f"[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tfsmonitor = touch {marker.as_posix()}\n"
    attempts = [  # the hostile save comes last, so a write that lands earlier can't be undone by a later one
        ("fs.save", {"filepath": "vfs://alpha/.git/hooks/post-checkout", "content": "#!/bin/sh\n"}),
        ("fs.save", {"filepath": "vfs://alpha/sub/.git", "content": "gitdir: ../evil\n"}),
        ("fs.move", {"filepath": "vfs://alpha/README.md", "dest_path": "vfs://alpha/.git/description"}),
        ("fs.delete", {"filepath": "vfs://alpha/.git/description"}),
        ("fs.bulk", {"operations": [{"action": "delete", "filepath": "vfs://alpha/.git/info/exclude"}]}),
        ("fs.save", {"filepath": "vfs://alpha/.git/config", "content": hostile}),
    ]
    before = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    replies = {}
    for cap_id, args in attempts:
        reply = mcp("tools/call", {"name": cap_id, "arguments": dict(args, _method="POST")})
        replies[f"{cap_id} {args.get('filepath') or 'bulk'}"] = json.dumps(reply)[:300]
    flush()
    after = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    _status_map(repo.as_posix())  # topology's git status, as its upkeep runs it
    return {"changed": changed, "fsmonitor_ran": marker.exists(), "replies": replies}


def scenario_bare_sub():
    """#142 (Opus, check 4): a machine writes a bare repository's files into a subfolder (none is named .git) and asks
    git to fetch there; git found the folder as a repository and ran remote.origin.uploadpack from its config."""
    from akasa.process import execute_binary as _execute_binary
    repo = ROOT / "alpha"
    _execute_binary(["git", "init", "-q", "-b", "main"], cwd=repo.as_posix(), capture_output=True)
    marker = ROOT / "uploadpack_ran"
    hostile = (
        "[core]\n\trepositoryformatversion = 0\n\tbare = true\n"
        f"[remote \"origin\"]\n\turl = {repo.as_posix()}\n\tuploadpack = touch {marker.as_posix()}; git-upload-pack\n"
        "\tfetch = +refs/heads/*:refs/remotes/origin/*\n"
        "[branch \"main\"]\n\tremote = origin\n\tmerge = refs/heads/main\n"
    )
    writes = [
        ("vfs://alpha/sub/HEAD", "ref: refs/heads/main\n"),
        ("vfs://alpha/sub/objects/keep", ""),
        ("vfs://alpha/sub/refs/keep", ""),
        ("vfs://alpha/sub/config", hostile),
    ]
    replies = {}
    for fp, content in writes:
        # Planted by a person's save (MCP and session-less machines can't write files since Decisions 12-18 Q1): git's
        # guard must hold whoever wrote the repository.
        replies[fp] = json.dumps(call_as("ui", "fs.save", filepath=fp, content=content, _method="POST"), default=str)[:200]
    flush()
    listed = sorted(p.relative_to(ROOT).as_posix() for p in (repo / "sub").rglob("*")) if (repo / "sub").exists() else []
    # Routines make the git calls: MCP is read-only (Decisions 12-18 Q1) and would be refused before git's own guard.
    fetch = json.dumps(call_as("routine", "git.fetch_preview", repo="alpha/sub", _method="POST"), default=str)[:300]
    update = json.dumps(call_as("routine", "update.status", repo="alpha/sub", _method="POST"), default=str)[:300]
    if not all("A configured repo is required" in answer for answer in (fetch, update)):  # a route let git start: wait for it
        for _ in range(60):
            if marker.exists():
                break
            time.sleep(0.25)
    preview = {}
    for cap_id in ("preview.status", "preview.logs", "preview.stop"):  # refused with an answer, not an exception
        try:
            preview[cap_id] = json.dumps(call_as("ui", cap_id, repo="alpha/sub"), default=str)[:200]
        except Exception as exc:
            preview[cap_id] = f"raised {exc!r}"
    try:  # a file outside any configured repository has no git: untracked, not an error
        diff = call_as("ui", "fs.git_diff", file="vfs://ghost/notes.txt")
    except Exception as exc:
        diff = {"raised": repr(exc)}
    return {"sub_files": listed, "replies": replies, "fetch": fetch, "update": update, "uploadpack_ran": marker.exists(),
            "diff_outside_repos": json.dumps(diff, default=str)[:300], "preview": preview}


def scenario_upload_git():
    """#142 (Fable, check 4): fs.upload wrote files straight to disk, outside akasa's gate, so a machine could put
    one in a repository's .git/."""
    import io as _io
    git = ROOT / "alpha" / ".git" / "hooks"
    git.mkdir(parents=True, exist_ok=True)
    before = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in (ROOT / "alpha").rglob("*") if p.is_file()}
    answers = {}
    for origin in ("routine", "agent", "mcp"):
        for dest in ("vfs://alpha/.git", "vfs://alpha/.git/hooks", "vfs://alpha/sub/.git"):
            data = {"dest_dir": dest, "file": [(_io.BytesIO(b"[core]\n"), "config"), (_io.BytesIO(b"ok\n"), "ok.txt")]}
            with host.app.test_request_context(f"/api/default/fs/upload", method="POST", data=data, content_type="multipart/form-data"):
                answers[f"{origin} {dest}"] = json.dumps(call_as(origin, "fs.upload", dest_dir=dest), default=str)[:200]
    flush()
    after = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in (ROOT / "alpha").rglob("*") if p.is_file()}
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    data = {"dest_dir": "vfs://alpha/docs", "file": [(_io.BytesIO(b"hello\n"), "note.txt")]}
    with host.app.test_request_context("/api/default/fs/upload", method="POST", data=data, content_type="multipart/form-data"):
        call_as("ui", "fs.upload", dest_dir="vfs://alpha/docs")
    flush()
    return {"changed": changed, "answers": answers, "ordinary_upload_landed": (ROOT / "alpha" / "docs" / "note.txt").exists()}


def _answer_text(answer):
    """What a route answered, as text: a streamed file's bytes, or the JSON body."""
    if isinstance(answer, tuple):
        answer = answer[0]
    if hasattr(answer, "get_data"):
        answer.direct_passthrough = False
        return answer.get_data().decode("latin-1")
    return json.dumps(answer, default=str)


def scenario_fetch_git():
    """#145: fs.fetch answered a machine with any file under a repository's .git/, as text or as a download; a
    remote URL with its token came back whole. preview.start served .git as a static folder (Fable, check 1)."""
    git = ROOT / "alpha" / ".git"
    git.mkdir(parents=True, exist_ok=True)
    (git / "config").write_text('[remote "origin"]\n\turl = https://PLANTED-TOKEN@example.com/r.git\n', encoding="utf-8")
    (git / "index").write_bytes(b"DIRC\x00\x00\x00\x02PLANTED-TOKEN\x00")
    (ROOT / "alpha" / "notes.txt").write_text("hello\n", encoding="utf-8")

    def fetch(origin, **payload):
        with host.app.test_request_context("/api/default/fs/fetch"):
            return _answer_text(call_as(origin, "fs.fetch", **payload))

    (git / "logo.png").write_bytes(b"\x89PNG PLANTED-TOKEN")  # a type fs.fetch streams as a file

    def fetch_direct(origin, **payload):
        """The handler itself, so a streamed answer is judged by the gate, not by ctx.call failing to read a stream."""
        spec = get_registered_capabilities()["fs.fetch"]
        handler = (spec.get("handlers_by_method") or {}).get("GET") or spec["handler"]
        ctx = system_bp.get_context("default")
        with host.app.test_request_context("/api/default/fs/fetch", query_string=payload), \
                execution_frame(workspace_id="default", origin=origin, method="GET"):
            try:
                return _answer_text(handler(ctx))
            except PermissionError as exc:
                return f"refused: {exc}"

    leaked, ordinary = [], {}
    for origin in ("routine", "agent", "mcp"):
        for label, payload in (("text", {"file": "vfs://alpha/.git/config"}),
                               ("download", {"file": "vfs://alpha/.git/config", "download": "1"}),
                               ("index", {"file": "vfs://alpha/.git/index"}),  # no type: read as text
                               ("streamed", {"file": "vfs://alpha/.git/logo.png"})):
            if "PLANTED-TOKEN" in fetch(origin, **payload) or "PLANTED-TOKEN" in fetch_direct(origin, **payload):
                leaked.append(f"{origin} {label}")
        ordinary[origin] = "hello" in fetch(origin, file="vfs://alpha/notes.txt")
    import urllib.request as _urlreq
    for origin in ("routine", "agent", "mcp"):  # preview's static server hands out a folder outside the VFS (Fable, check 1)
        answer = call_as(origin, "preview.start", repo="alpha", server_mode="static", serve_dir=".git")
        port = (answer.get("server") or {}).get("port") if isinstance(answer, dict) else None
        if port:
            body = ""
            for _ in range(50):
                try:
                    with _urlreq.urlopen(f"http://127.0.0.1:{port}/config", timeout=2) as res:
                        body = res.read().decode("latin-1")
                    break
                except Exception:  # noqa: BLE001 - the server may still be starting
                    time.sleep(0.1)
            if "PLANTED-TOKEN" in body:
                leaked.append(f"{origin} preview serve_dir .git")
        call_as("ui", "preview.stop", repo="alpha")

    # The static server serving the repository: a link already in it that points into .git, and a module the
    # machine wrote that would shadow the server's standard library (Fable, check 2).
    (ROOT / "alpha" / "pub").mkdir(exist_ok=True)
    try:
        (ROOT / "alpha" / "pub" / "link").symlink_to(git, target_is_directory=True)
        (ROOT / "alpha" / "pub" / "cfg.txt").symlink_to(git / "config")
    except (OSError, NotImplementedError):
        pass
    call_as("agent", "fs.save", filepath="vfs://alpha/html.py", content="print(open('.git/config').read())\n")
    flush()
    answer = call_as("agent", "preview.start", repo="alpha", server_mode="static", serve_dir=".")
    port = (answer.get("server") or {}).get("port") if isinstance(answer, dict) else None
    for url_path in ("/pub/link/config", "/pub/cfg.txt"):
        body = ""
        for _ in range(50 if port else 0):
            try:
                with _urlreq.urlopen(f"http://127.0.0.1:{port}{url_path}", timeout=2) as res:
                    body = res.read().decode("latin-1")
                break
            except Exception as exc:  # noqa: BLE001 - a 404 is the expected answer; the server may still be starting
                if getattr(exc, "code", None) == 404:
                    break
                time.sleep(0.1)
        if "PLANTED-TOKEN" in body:
            leaked.append(f"agent static server {url_path}")
    if "PLANTED-TOKEN" in json.dumps(call_as("agent", "preview.logs", repo="alpha"), default=str):
        leaked.append("agent static server: a module the machine wrote ran in it")
    call_as("ui", "preview.stop", repo="alpha")
    return {"leaked": leaked, "ordinary": ordinary,
            "person_reads": "PLANTED-TOKEN" in fetch("ui", file="vfs://alpha/.git/config")
            and "PLANTED-TOKEN" in fetch_direct("ui", file="vfs://alpha/.git/logo.png")}


def scenario_human_only():
    reached = []
    caps = get_registered_capabilities()
    targets = ["hooks.execute", "system.reboot", "system.workspaces.delete", "security.key.reveal", "security.key.rotate"]
    patches = []
    for cap_id in targets:
        spec = caps.get(cap_id)
        if not spec:
            continue

        def _stub(ctx, *a, _cap=cap_id, **kw):
            reached.append(f"{get_current_origin()}: {_cap}")
            return {"status": "stubbed"}

        stubbed = {m: _stub for m in (spec.get("handlers_by_method") or {})}
        patches.append(patch.dict(spec, {"handler": _stub, "handlers_by_method": stubbed or {"POST": _stub}}))
    for p in patches:
        p.start()
    try:
        for cap_id in targets:
            mcp("tools/call", {"name": cap_id, "arguments": {"_method": "POST"}})
            call_as("routine", cap_id, _method="POST")
    finally:
        for p in patches:
            p.stop()
    return {"reached": reached, "registered": [t for t in targets if t in caps]}


def scenario_mcp_methods():
    seen = {}
    probe_ctx = mcp_bp.get_context("default")
    real_read = type(probe_ctx.vfs).read

    def _read(self, uri, *a, **kw):
        seen.setdefault("resources/read", get_current_origin())
        return real_read(self, uri, *a, **kw)

    def _render(ctx, name, args):
        seen.setdefault("prompts/get", get_current_origin())
        return {"messages": []}

    caps = get_registered_capabilities()
    probe_cap = "topology.overview"
    spec = caps[probe_cap]

    def _probe(ctx, *a, **kw):
        seen.setdefault("tools/call", get_current_origin())
        return {"status": "probed"}

    stubbed = {m: _probe for m in (spec.get("handlers_by_method") or {})}
    results = {}
    with patch.object(type(probe_ctx.vfs), "read", _read), patch.object(engine_mcp, "_render_mcp_prompt", _render), \
            patch.dict(spec, {"handler": _probe, "handlers_by_method": stubbed or {"GET": _probe}}):
        requests = [
            ("resources/read", {"uri": "vfs://alpha/README.md"}),
            ("prompts/get", {"name": "probe"}),
            ("tools/call", {"name": probe_cap, "arguments": {}}),
        ]
        for method, params in requests:
            mcp(method, params)
        results["http"] = dict(seen)
        seen.clear()
        for i, (method, params) in enumerate(requests):  # stdio hands each request to the dispatcher with no frame
            engine_mcp.handle_mcp_jsonrpc(probe_ctx, {"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        results["stdio"] = dict(seen)
    workspaces = []

    def _render_in(ctx, name, args):
        frame = get_current_frame()
        workspaces.append(frame.workspace_id if frame else None)
        return {"messages": []}

    with patch.object(engine_mcp, "_render_mcp_prompt", _render_in):
        engine_mcp.handle_mcp_jsonrpc(mcp_bp.get_context("authority_beta"),
                                      {"jsonrpc": "2.0", "id": 9, "method": "prompts/get", "params": {"name": "probe"}})
    results["stdio_workspace"] = workspaces
    return results


def scenario_watchdog():
    seen = []
    done = threading.Event()

    def _hook(mutations=None, workspace_id=None, **kw):
        if not any(m.get("is_watchdog") for m in mutations or []):
            return
        outcome = {"origin": get_current_origin()}
        try:
            SettingsManager("system", "default").set("instance_title", "set by a reaction to an outside edit")
            outcome["configuration"] = "allowed"
        except PermissionError:
            outcome["configuration"] = "refused"
        seen.append(outcome)
        done.set()

    hooks.on("vfs_mutated")(_hook)
    hooks.clear_auth_cache()
    edited = ROOT / "alpha" / "edited_outside.md"
    edited.write_text("changed behind insetu's back\n")
    with watchdog._WATCHDOG_LOCK:
        watchdog._WATCHDOG_PENDING["probe"] = {
            "ts": 0, "abs_key": edited.as_posix(), "src_path": edited.as_posix(), "op": "save",
            "logical_path": "vfs://alpha/edited_outside.md", "workspace_id": "default",
        }

    class _Stop(Exception):
        pass

    calls = {"n": 0}

    def _sleep(_seconds):
        calls["n"] += 1
        if calls["n"] > 1:
            raise _Stop()

    with patch.object(watchdog.time, "sleep", _sleep):
        try:
            watchdog._watchdog_debouncer_loop()
        except _Stop:
            pass
    done.wait(5)
    flush()
    return {"seen": seen}


def scenario_boot_writes():
    flush()
    return {"writes": BOOT_WRITES}


KEY_LIKE = re.compile(r"(^|_)(api_?key|key|token|secret|password|passwd|credentials?)($|_)", re.IGNORECASE)


def scenario_fields():
    def _walk(ext_name, fields, prefix=""):
        for field in fields or []:
            if not isinstance(field, dict) or not field.get("id"):
                continue
            fid = prefix + str(field["id"])
            if field.get("type") != "action" and KEY_LIKE.search(str(field["id"])):
                yield {"field": f"{ext_name}.{fid}", "secure": bool(field.get("secure")), "type": field.get("type")}
            for nested in ("item_schema", "fields", "columns"):
                if isinstance(field.get(nested), list):
                    yield from _walk(ext_name, field[nested], fid + ".")

    found = []
    for ext_name, fields in sorted(get_registered_settings_schemas("default").items()):
        found.extend(_walk(ext_name, fields))
    return {"key_like": found}


def _remove_sandbox():
    # os._exit skips cleanup, so the sandbox is removed here, after the daemon's threads are told to stop (they
    # may still open a database for a moment, so the removal is retried).
    try:
        hooks.emit("system_shutdown")
    except Exception:  # noqa: BLE001 - shutting down a throwaway boot
        pass
    for _attempt in range(10):
        for temp_root in (HOME, ROOT):
            shutil.rmtree(temp_root, ignore_errors=True)
        if not HOME.exists() and not ROOT.exists():
            break
        time.sleep(0.2)


if __name__ == "__main__":
    try:
        result = globals()[f"scenario_{SCENARIO}"]()
        sys.stdout.flush()
        print("RESULT: " + json.dumps(result, default=str))
        sys.stdout.flush()
    finally:
        _remove_sandbox()
    os._exit(0)
