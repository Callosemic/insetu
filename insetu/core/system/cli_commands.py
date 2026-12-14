import os
import re
import sys
import json
import shutil
import getpass
import contextvars
import threading
import subprocess
import urllib.request
from pathlib import Path


from insetu.cli import scaffold_profiles
def _discover_candidate_repos(cwd):
    """Scans the current directory for candidate repositories to track."""
    from insetu.core.utils_core import get_default_repo_template as _get_default_repo_template
    cwd_path = Path(cwd).resolve()
    ignore_names = {
        'venv', '.venv', 'env', 'node_modules', '__pycache__',
        'dist', 'build', 'docs', 'tests', 'test', 'static', 'templates'
    }
    candidates = []

    # 1. Scan immediate subdirectories for explicit Git repositories first
    for item in sorted(cwd_path.iterdir()):
        if not item.is_dir() or item.name.startswith('.') or item.name in ignore_names:
            continue
        if (item / ".git").exists():
            candidates.append(_get_default_repo_template(item.name))

    # 2. If the root directory itself is a Git repo and has no sub-repos, track the root repo
    if not candidates and (cwd_path / ".git").exists():
        tpl = _get_default_repo_template(cwd_path.name)
        tpl["physical_path"] = cwd_path.as_posix()
        candidates.append(tpl)
        return candidates

    # 3. If neither root nor subdirectories have .git, look for code folders in a multi-folder hub
    if not candidates:
        for item in sorted(cwd_path.iterdir()):
            if not item.is_dir() or item.name.startswith('.') or item.name in ignore_names:
                continue
            if any(item.glob("*.py")) or any(item.glob("*.js")) or any(item.glob("*.md")):
                candidates.append(_get_default_repo_template(item.name))

    return candidates


def _discover_available_extensions():
    """Returns a sorted list of bundled extension IDs."""
    ext_dir = Path(__file__).resolve().parent.parent.parent / "extensions"
    if not ext_dir.exists():
        return []
    return sorted([
        item.name for item in ext_dir.iterdir()
        if item.is_dir() and not item.name.startswith("__") and (item / f"engine_{item.name}.py").exists()
    ])
def _ensure_root_gitignore(target_cwd):
    """Ensures .insetu/ is ignored if the workspace root itself is a Git repository."""
    git_dir = Path(target_cwd) / ".git"
    if not git_dir.exists():
        return
    gitignore_path = Path(target_cwd) / ".gitignore"
    try:
        if gitignore_path.exists():
            content = gitignore_path.read_text(encoding="utf-8")
            lines = [line.strip() for line in content.splitlines()]
            if ".insetu" not in lines and ".insetu/" not in lines:
                sep = "\n" if content and not content.endswith("\n") else ""
                gitignore_path.write_text(f"{content}{sep}\n# inSetu Control Plane\n.insetu/\n", encoding="utf-8")
        else:
            gitignore_path.write_text("# inSetu Control Plane\n.insetu/\n", encoding="utf-8")
    except Exception:
        pass
def _ensure_master_key_on_disk():
    """Delegates synchronous Fernet master_key.txt generation/elevation to the Akasa auth SSOT."""
    from insetu.core.utils_core import ensure_master_key_on_disk as _akasa_ensure_master_key
    return _akasa_ensure_master_key()


def handle_init(cwd, args):
    """Interactive and headless onboarding wizard for initializing an inSetu workspace."""
    auto_yes = "-y" in args or "--yes" in args
    force = "-f" in args or "--force" in args
    positional = [a for a in args if not a.startswith("-")]
    if positional:
        target_cwd = Path(positional[0]).expanduser().resolve()
        target_cwd.mkdir(parents=True, exist_ok=True)
        cwd = target_cwd.as_posix()
        os.chdir(cwd)
        from insetu.core.utils_core import set_daemon_cwd as _set_daemon_cwd
        _set_daemon_cwd(cwd)

    base_dir = Path(cwd).joinpath(".insetu")
    config_path = base_dir.joinpath("config.json")
    cwd_name = Path(cwd).resolve().name

    print("\n============================================================")
    print("inSetu Workbench — Workspace Initialization Wizard")
    print("============================================================\n")

    if config_path.exists() and not force:
        if auto_yes:
            print(f"[*] Workspace already initialized at {config_path.as_posix()} (use --force to overwrite).")
            return
        try:
            ans = input("Existing configuration detected at .insetu/config.json. Re-initialize? [y/N]: ").strip().lower()
            if ans not in ('y', 'yes'):
                print("Aborted initialization.")
                return
        except (EOFError, KeyboardInterrupt):
            print("\nAborted initialization.")
            return

    default_title = f"inSetu: {cwd_name}"
    default_port = 5005
    discovered_repos = _discover_candidate_repos(cwd)
    available_exts = _discover_available_extensions()
    default_exts = [e for e in ["git", "notes", "update"] if e in available_exts]
    llm_provider = None
    llm_model = None
    llm_api_key = ""

    if auto_yes:
        title = default_title
        port = default_port
        selected_repos = discovered_repos
        selected_exts = default_exts
    else:
        try:
            inp_title = input(f"1. Workspace Title [{default_title}]: ").strip()
            title = inp_title if inp_title else default_title

            inp_port = input(f"2. Daemon Port [{default_port}]: ").strip()
            port = int(inp_port) if inp_port.isdigit() else default_port

            if discovered_repos:
                repo_names = ", ".join(r["repo_dir"] for r in discovered_repos)
                inp_repos = input(f"3. Track discovered repositories ({repo_names})? [Y/n]: ").strip().lower()
                selected_repos = [] if inp_repos in ('n', 'no') else discovered_repos
            else:
                selected_repos = []
                print("3. No subdirectories detected yet (you can add repositories anytime in the UI).")

            ext_display = ", ".join(default_exts)
            print(f"   Available extensions: {', '.join(available_exts)}")
            inp_exts = input(f"4. Enabled Extensions (comma-separated) [{ext_display}]: ").strip()
            if inp_exts:
                selected_exts = [e.strip().lower() for e in inp_exts.split(",") if e.strip().lower() in available_exts]
            else:
                selected_exts = default_exts

            inp_llm = input("5. LLM Provider (anthropic / gemini / claude_cli / skip) [skip]: ").strip().lower()
            if inp_llm in ("anthropic", "gemini", "claude_cli"):
                llm_provider = inp_llm
                default_m = "gemini-2.5-pro" if inp_llm == "gemini" else "claude-3-5-sonnet-latest"
                inp_model = input(f"   Model Name [{default_m}]: ").strip()
                llm_model = inp_model if inp_model else default_m
                if inp_llm in ("anthropic", "gemini"):
                    llm_api_key = getpass.getpass(f"   Enter {inp_llm.title()} API Key (hidden, press Enter to skip): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted initialization.")
            return

    scaffold_profiles(cwd)
    final_exts = ["config"] + [e for e in selected_exts if e != "config"]
    config_payload = {
        "ignore_dirs": ["node_modules", "__pycache__", "venv", ".venv", ".git", ".insetu", "dist", "build"],
        "ignore_files": [".DS_Store"],
        "ignore_patterns": ["*.pyc", "*.log"],
        "include_extensions": [".py", ".js", ".ts", ".json", ".md", ".txt", ".html", ".css", ".sh", ".yaml", ".yml", ".toml"],
        "managed_dirs": [".insetu-data"],
        "target_repos": selected_repos
    }

    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config_payload, f, indent=2)

    host_path = base_dir.joinpath("host.json")
    try:
        host_data = json.loads(host_path.read_text(encoding="utf-8")) if host_path.exists() else {}
    except Exception:
        host_data = {}
    host_data["port"] = port
    host_path.write_text(json.dumps(host_data, indent=2), encoding="utf-8")

    ws_index_path = base_dir.joinpath("workspaces.json")
    try:
        ws_index_data = json.loads(ws_index_path.read_text(encoding="utf-8")) if ws_index_path.exists() else {}
    except Exception:
        ws_index_data = {}
    if "workspaces" not in ws_index_data:
        ws_index_data["workspaces"] = {"default": {"config_path": "config.json"}}
    ws_index_data.setdefault("active_workspace", "default")
    ws_index_path.write_text(json.dumps(ws_index_data, indent=2), encoding="utf-8")
    ws_settings_path = base_dir.joinpath("workspace.settings.json")
    try:
        ws_settings = json.loads(ws_settings_path.read_text(encoding="utf-8")) if ws_settings_path.exists() else {}
    except Exception:
        ws_settings = {}
    sys_ws_block = ws_settings.setdefault("system", {})
    sys_ws_block["instance_title"] = title
    sys_ws_block["instance_emoji"] = "⚙️"
    sys_ws_block["extensions"] = final_exts
    if llm_provider:
        ws_settings.setdefault("llm", {})["provider"] = llm_provider
        ws_settings["llm"]["model"] = llm_model
    ws_settings_path.write_text(json.dumps(ws_settings, indent=2), encoding="utf-8")

    _ensure_root_gitignore(cwd)

    try:
        _ensure_master_key_on_disk()
        if llm_api_key:
            from insetu.core.utils_core import encrypt_secret as _encrypt_secret
            secrets_path = base_dir.joinpath("secrets.json")
            try:
                secrets_data = json.loads(secrets_path.read_text(encoding="utf-8")) if secrets_path.exists() else {}
            except Exception:
                secrets_data = {}
            secrets_data.setdefault("llm", {})["api_key"] = _encrypt_secret(llm_api_key)
            secrets_path.write_text(json.dumps(secrets_data, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"Warning: Failed to initialize encryption key or secrets: {e}")

    print(f"\n[*] Workspace initialized at {base_dir.resolve().as_posix()}")
    print(f"    ├─ Title:      {title}")
    print(f"    ├─ Port:       {port}")
    print(f"    ├─ Repos:      {len(selected_repos)} tracked ({', '.join(r['repo_dir'] for r in selected_repos) or 'none'})")
    print(f"    └─ Extensions: {', '.join(final_exts)}")
    print("\nNext Steps:")
    print("    • Start server:          insetu serve")
    print("    • Launch desktop shell:  insetu gui")
    print("    • Install systemd unit:  insetu service install\n")


def handle_service(action, cwd):
    """Manages the background systemd daemon for inSetu."""
    if "XDG_RUNTIME_DIR" not in os.environ and hasattr(os, 'getuid'):
        os.environ["XDG_RUNTIME_DIR"] = f"/run/user/{os.getuid()}"

    service_name = "insetu.service"
    systemd_user_dir = Path.home() / ".config" / "systemd" / "user"
    service_file = systemd_user_dir / service_name

    if action == "install":
        scaffold_profiles(cwd)
        insetu_bin = shutil.which("insetu")
        if not insetu_bin:
            print("Error: Could not resolve the absolute path to the 'insetu' executable.")
            return

        systemd_user_dir.mkdir(parents=True, exist_ok=True)
        unit_content = f"""[Unit]
Description=inSetu Workbench
After=network.target

[Service]
Type=simple
WorkingDirectory={cwd}
ExecStart={insetu_bin} serve
Restart=always
RestartSec=3
LimitNOFILE=65536
Environment="PATH={os.environ.get('PATH', '')}"
Environment="PYTHONUNBUFFERED=1"
Environment="MALLOC_ARENA_MAX=2"

[Install]
WantedBy=default.target
"""
        service_file.write_text(unit_content)

        print(f"Installing systemd service at {service_file}...")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", service_name], check=True)
        subprocess.run(["systemctl", "--user", "start", service_name], check=True)

        from insetu.core.utils_core import load_config as _load_config
        cfg = _load_config()
        port = int(os.environ.get("INSETU_PORT", cfg.get("port", 5005)))

        print(f"inSetu daemon installed and anchored to: {cwd} (Port {port})")
        print(f"Local Access URL: http://127.0.0.1:{port}")
        print("You can now close this terminal. Check status anytime with: insetu service status")

    elif action == "uninstall":
        if service_file.exists():
            print("Stopping and disabling inSetu daemon...")
            subprocess.run(["systemctl", "--user", "stop", service_name])
            subprocess.run(["systemctl", "--user", "disable", service_name])
            service_file.unlink()
            subprocess.run(["systemctl", "--user", "daemon-reload"])
            print("inSetu service uninstalled successfully.")
        else:
            print("No inSetu service found to uninstall.")

    elif action == "status":
        from insetu.core.utils_core import load_config as _load_config
        cfg = _load_config()
        port = int(os.environ.get("INSETU_PORT", cfg.get("port", 5005)))
        print("inSetu Service Telemetry:")
        print(f"   ├─ Anchored Directory: {cwd}")
        print(f"   ├─ Configured Port: {port}")
        print(f"   └─ Access URL: http://127.0.0.1:{port}\n")
        subprocess.run(["systemctl", "--user", "status", service_name])

    elif action in ["start", "stop", "restart"]:
        subprocess.run(["systemctl", "--user", action, service_name])
    else:
        print(f"Unknown service action: {action}. Use install|uninstall|start|stop|restart|status.")


def scaffold_extension(ext_name, bundled=False):
    """Scaffolds a new extension from the default templates.

    By default it goes to the workspace's .insetu/extensions/<name>/, outside the installed package, where insetu runs
    it once a person approves its files. bundled=True (`insetu create-extension <name> --bundled`) writes into the
    package's own extensions/ folder instead, for working on insetu itself from a source checkout.
    """
    if not re.match(r'^[a-z0-9_]+$', ext_name):
        print("Error: Extension name must be lowercase, alphanumeric, and underscores only.")
        return

    root_dir = Path(__file__).resolve().parent.parent.parent
    if bundled:
        ext_dir = root_dir / "extensions" / ext_name
    else:
        from insetu.core.system.ext_manager import (
            get_workspace_extension_reserved_names as _get_workspace_extension_reserved_names,
            get_workspace_extensions_root as _get_workspace_extensions_root,
        )
        if ext_name in _get_workspace_extension_reserved_names():
            print(f"Error: '{ext_name}' is the name of a built-in module or extension. Choose another name.")
            return
        ext_dir = _get_workspace_extensions_root() / ext_name

    if ext_dir.exists():
        print(f"Error: Extension '{ext_name}' already exists.")
        return

    ext_dir.mkdir(parents=True, exist_ok=True)
    if bundled:
        (ext_dir / "__init__.py").write_text("")
    (ext_dir / "vendor.json").write_text('{\n    "imports": {},\n    "python": {}\n}\n')

    cap_name = "".join(word.capitalize() for word in ext_name.split('_'))
    defaults_dir = root_dir / "defaults"

    engine_tpl = defaults_dir / "engine_template_py.txt"
    if engine_tpl.exists():
        engine_code = engine_tpl.read_text(encoding="utf-8")
        engine_code = engine_code.replace("{{ext_name}}", ext_name).replace("{{cap_name}}", cap_name)
        (ext_dir / f"engine_{ext_name}.py").write_text(engine_code, encoding="utf-8")
    else:
        print("Warning: engine_template_py.txt not found in defaults.")

    js_tpl = defaults_dir / "ext_template_js.txt"
    if js_tpl.exists():
        js_code = js_tpl.read_text(encoding="utf-8")
        js_code = js_code.replace("{{ext_name}}", ext_name).replace("{{cap_name}}", cap_name)
        (ext_dir / f"ext_{ext_name}.js").write_text(js_code, encoding="utf-8")
    else:
        print("Warning: ext_template_js.txt not found in defaults.")

    print(f"Successfully scaffolded '{ext_name}' at {ext_dir.as_posix()}")
    print("Next Steps:")
    if bundled:
        print(f"1. Enable '{ext_name}' in your workspace config.json")
        print("2. Restart the daemon to mount the new routes.")
    else:
        print("1. Edit the files (in insetu itself if you like).")
        print("2. Restart insetu, open the banner's Review Files, then Approve & Restart. Every later edit needs a new approval.")
        print(f"3. Enable '{ext_name}' for a workspace in Settings (or its config.json 'extensions').")


def check_daemon_alive(port):
    """Pings localhost to check if an inSetu daemon is already running."""
    url = f"http://127.0.0.1:{port}/auth/bootstrap"
    req = urllib.request.Request(
        url,
        headers={"Content-Type": "application/json"},
        data=b"{}"
    )
    try:
        with urllib.request.urlopen(req, timeout=0.8) as res:
            return res.status in (200, 401)
    except Exception:
        return False


def launch_gui(cwd):
    """Launches pywebview desktop shell, attaching to an active daemon or starting an embedded server."""
    try:
        import webview as _webview
    except ImportError:
        print("Desktop GUI requires pywebview. Install with: pip install pywebview (or pip install insetu[gui])")
        sys.exit(1)

    from insetu.core.utils_core import load_config as _load_config
    from insetu.app import run_app as _run_app

    scaffold_profiles(cwd)
    cfg = _load_config()
    port = int(os.environ.get("INSETU_PORT", cfg.get("port", 5005)))

    if check_daemon_alive(port):
        print(f"Attaching GUI to active inSetu daemon on http://127.0.0.1:{port}...")
    else:
        print(f"No active daemon detected. Booting embedded server on port {port}...")
        # The embedded server is the daemon, not the person at the command line: it starts clean, boots as
        # 'system', and its requests take their origin from the token gate.
        server_thread = threading.Thread(target=contextvars.Context().run, args=(_run_app,), daemon=True)
        server_thread.start()

    title = cfg.get("instance_title", "inSetu Workbench")
    _webview.create_window(
        title=title,
        url=f"http://127.0.0.1:{port}",
        width=1280,
        height=800,
        resizable=True
    )
    _webview.start()


def create_desktop_shortcut(cwd):
    """Generates a native OS application shortcut for inSetu GUI."""
    scaffold_profiles(cwd)
    insetu_bin = shutil.which("insetu") or os.path.abspath(sys.argv[0])
    icon_path = Path(__file__).resolve().parent.parent.parent / "static" / "icon-192.png"

    if sys.platform == "linux" or sys.platform.startswith("freebsd"):
        apps_dir = Path.home() / ".local" / "share" / "applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        desktop_file = apps_dir / "insetu.desktop"

        content = f"""[Desktop Entry]
Type=Application
Name=inSetu Workbench
Comment=inSetu Workbench Desktop Shell
Exec={insetu_bin} gui
Icon={icon_path}
Terminal=false
Categories=Development;IDE;
Path={cwd}
"""
        desktop_file.write_text(content)
        desktop_file.chmod(0o755)
        print(f"Linux desktop shortcut generated: {desktop_file}")

    elif sys.platform == "darwin":
        apps_dir = Path.home() / "Applications"
        app_bundle = apps_dir / "inSetu Workbench.app"
        contents_dir = app_bundle / "Contents"
        macos_dir = contents_dir / "MacOS"
        macos_dir.mkdir(parents=True, exist_ok=True)

        launcher_script = macos_dir / "inSetu"
        launcher_script.write_text(f"""#!/bin/bash
cd "{cwd}"
exec "{insetu_bin}" gui
""")
        launcher_script.chmod(0o755)

        plist_file = contents_dir / "Info.plist"
        plist_file.write_text("""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>
    <string>inSetu</string>
    <key>CFBundleIdentifier</key>
    <string>dev.insetu.workbench</string>
    <key>CFBundleName</key>
    <string>inSetu Workbench</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>2.0.0</string>
</dict>
</plist>
""")
        print(f"macOS App bundle generated: {app_bundle}")

    elif sys.platform == "win32":
        start_menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        start_menu.mkdir(parents=True, exist_ok=True)
        shortcut_path = start_menu / "inSetu Workbench.lnk"

        ps_script = f"""
$WshShell = New-Object -comObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut("{shortcut_path}")
$Shortcut.TargetPath = "{insetu_bin}"
$Shortcut.Arguments = "gui"
$Shortcut.WorkingDirectory = "{cwd}"
$Shortcut.Save()
"""
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], check=True)
        print(f"Windows Start Menu shortcut generated: {shortcut_path}")


def _acquire_local_boot_token(port: int) -> str:
    """Exchanges a localhost bootstrap handshake with the active daemon to obtain X-InSetu-Token."""
    url = f"http://127.0.0.1:{port}/auth/bootstrap"
    req = urllib.request.Request(
        url,
        headers={"Content-Type": "application/json"},
        data=b"{}",
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("token") or "")
    except Exception:
        return ""


def rotate_session_token_cli(cwd: str) -> str:
    """
    `insetu auth rotate`: replaces the durable session token in <cwd>/.insetu/auth/ and prints the new one once.
    Every browser and device signed in with the old token has to sign in again.
    """
    from insetu.core.sdk import rotate_session_token as _rotate_session_token

    control_dir = Path(cwd).joinpath(".insetu")
    token = _rotate_session_token(control_dir.as_posix())
    print("🔑 New inSetu session token (shown once; it is also saved in .insetu/auth/session_token):")
    print(f"   {token}")
    print("⚠️  Every browser and device signed in with the old token must sign in again with this one.")
    print("⚠️  If inSetu is running, restart it (`insetu service restart`, or stop and start `insetu serve`).")
    print("    Until it restarts, the running server keeps accepting the old token.")
    if os.environ.get("AKASA_BOOT_TOKEN"):
        print("⚠️  AKASA_BOOT_TOKEN is set in this environment and overrides the saved token wherever it is set.")
    return token


def handle_mcp_stdio(cwd: str, args: list):
    """
    MCP 2025-03-26 Stdio Bridge:
    Proxies JSON-RPC messages over stdin/stdout to the running HTTP daemon on 127.0.0.1:<port>,
    or executes headlessly in-process when the daemon is offline.
    """
    workspace_id = "default"
    for i, arg in enumerate(args):
        if arg in ("-w", "--workspace") and i + 1 < len(args):
            workspace_id = args[i + 1].strip()
        elif arg.startswith("--workspace="):
            workspace_id = arg.split("=", 1)[1].strip()

    from insetu.core.utils_core import load_config as _load_config
    cfg = _load_config(workspace_id)
    port = int(os.environ.get("INSETU_PORT", cfg.get("port", 5005)))

    daemon_online = check_daemon_alive(port)
    boot_token = _acquire_local_boot_token(port) if daemon_online else ""
    headless_ctx = None

    if not daemon_online or not boot_token:
        import contextlib as _contextlib
        with _contextlib.redirect_stdout(sys.stderr):
            import insetu.app as _insetu_app
            from insetu.core.mcp.engine_mcp import mcp_bp as _mcp_bp
            _ = _insetu_app
            headless_ctx = _mcp_bp.get_context(workspace_id)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            rpc_req = json.loads(line)
        except json.JSONDecodeError:
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        if daemon_online and boot_token:
            target_url = f"http://127.0.0.1:{port}/api/{workspace_id}/mcp"
            http_req = urllib.request.Request(
                target_url,
                headers={
                    "Content-Type": "application/json",
                    "X-InSetu-Token": boot_token,
                    "X-Workspace-ID": workspace_id,
                },
                data=json.dumps(rpc_req).encode("utf-8"),
                method="POST",
            )
            try:
                with urllib.request.urlopen(http_req, timeout=60.0) as resp:
                    if resp.status == 202:
                        continue
                    body_bytes = resp.read()
                    if body_bytes:
                        sys.stdout.write(body_bytes.decode("utf-8").strip() + "\n")
                        sys.stdout.flush()
                continue
            except Exception as e:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": rpc_req.get("id"),
                    "error": {"code": -32603, "message": f"Daemon proxy error: {e}"},
                }
                sys.stdout.write(json.dumps(err_resp) + "\n")
                sys.stdout.flush()
                continue

        if headless_ctx is not None:
            from insetu.core.mcp.engine_mcp import handle_mcp_jsonrpc as _handle_mcp_jsonrpc
            resp_obj = _handle_mcp_jsonrpc(headless_ctx, rpc_req)
            if resp_obj is not None:
                sys.stdout.write(json.dumps(resp_obj) + "\n")
                sys.stdout.flush()

def verify_audit_log_cli(cwd: str) -> int:
    """
    `insetu audit verify`: checks the protected-change audit log in <cwd>/.insetu/audit/ and prints what it found.
    Returns 0 when the log checks out, 1 when it found a problem (the exit status).
    """
    from insetu.core.utils_core import set_daemon_cwd as _set_daemon_cwd
    import insetu.core.protected_audit as _protected_audit

    _set_daemon_cwd(Path(cwd).resolve().as_posix())
    try:
        report = _protected_audit.verify_audit_log()
    except (OSError, RuntimeError) as exc:  # RuntimeError: the write queue is shutting down
        print(f"❌ The audit log couldn't be read ({exc}).")
        return 1
    older = f", {report['unverified']} signed by an earlier install key" if report["unverified"] else ""
    print(f"Audit log: {report['lines']} lines, {report['verified']} verified{older}.")
    if "no_verified_lines" in report.get("warnings", []):  # the person's call: a warning, not a failure (a real key change looks the same)
        print("   ⚠️ No line verifies under this install's key. Every line was signed by an earlier install key: expected right"
              " after a key change, until the next event; otherwise the log may have been relabelled.")
    if report.get("head_unverified"):
        print("   The head was sealed by an earlier install key, so its seal can't be checked.")
    if report["head_behind"]:
        print("   Lines were written whose head update didn't follow (an interrupted or slow write); the next event fixes it.")
    if report["ok"]:
        print("✅ No problems found.")
        return 0
    print(f"❌ {len(report['problems'])} problem(s):")
    for item in report["problems"]:
        where = f" at line {item['seq']}" if item.get("seq") is not None else (f" in {item['file']}" if item.get("file") else "")
        why = f" ({item['why']})" if item.get("why") else ""
        print(f"   - {item['problem']}{where}{why}")
    return 1
