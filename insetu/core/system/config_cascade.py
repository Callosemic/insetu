"""The config-load cascade bridge: on every load_config, moves legacy settings out of config.json (split out of
engine_system.py to keep it under its size ceiling, with the log-and-carry-on rule for a move that doesn't land)."""
from typing import Any, Dict, Optional

from insetu.core.sdk import SettingsManager, execution_frame, get_current_origin
from insetu.core.system.blueprint import system_bp
from insetu.core.system.legacy import report_migration_failure
from insetu.core.utils_core import load_json_config, normalize_repo_domains, save_json_config


@system_bp.on('mutate_workspace_config', priority=1)
def hydrate_and_migrate_cascade_settings(cfg: Dict[str, Any], workspace_id: Optional[str] = None, **kwargs) -> None:
    """
    Transparent 3-Tier Cascade Bridge:
    1. Lazily migrates legacy `extensions`, `instance_title`, `instance_emoji`, and `port`
        from `config.json` into `workspace.settings.json` / `host.json` if not yet present.
    2. Hydrates the in-memory `cfg` dictionary so all runtime consumers (`is_extension_enabled`,
        hooks, and UI config endpoints) see the authoritative settings without polluting `config.json`.
    """
    wid = workspace_id or "default"
    settings = SettingsManager('system', wid)
    ws_filepath = settings._resolve_filepath('workspace')
    ws_data = load_json_config(ws_filepath, {})
    sys_ws_block = ws_data.get('system', {}) if isinstance(ws_data.get('system'), dict) else {}

    daemon_filepath = settings._resolve_filepath('daemon')
    daemon_data = load_json_config(daemon_filepath, {})
    sys_daemon_block = daemon_data.get('system', {}) if isinstance(daemon_data.get('system'), dict) else {}
    ws_dirty = False
    if "extensions" not in sys_ws_block and "extensions" in cfg and isinstance(cfg["extensions"], list):
        ext_list = list(cfg["extensions"])
        if "config" not in ext_list:
            ext_list.insert(0, "config")
        sys_ws_block["extensions"] = ext_list
        ws_dirty = True

    if "instance_title" not in sys_ws_block and "instance_title" in cfg and cfg["instance_title"]:
        sys_ws_block["instance_title"] = cfg["instance_title"]
        ws_dirty = True

    if "instance_emoji" not in sys_ws_block and "instance_emoji" in cfg and cfg["instance_emoji"]:
        sys_ws_block["instance_emoji"] = cfg["instance_emoji"]
        ws_dirty = True
    # Moving legacy values is insetu's upkeep; a public request (sticky 'public') leaves it for the next load.
    migrate_now = get_current_origin() != "public"
    # A move that doesn't land is logged and retried on the next load; hydrating below must still run.
    with execution_frame(workspace_id=wid, origin="system"):
        if migrate_now and ws_dirty and ws_filepath:
            ws_data["system"] = sys_ws_block
            try:
                save_json_config(ws_filepath, ws_data, workspace_id=wid)
            except Exception as exc:
                report_migration_failure("System:config cascade", wid, f"Could not move legacy settings into {ws_filepath}", exc)

        if migrate_now and "port" not in daemon_data and "port" not in sys_daemon_block and "port" in cfg and cfg["port"] is not None:
            daemon_data["port"] = cfg["port"]
            if daemon_filepath:
                try:
                    save_json_config(daemon_filepath, daemon_data, workspace_id="default")
                except Exception as exc:
                    report_migration_failure("System:config cascade", wid, f"Could not move the legacy port into {daemon_filepath}", exc)
    raw_exts = sys_ws_block.get("extensions") or settings.get("extensions", ["config"]) or ["config"]
    resolved_exts = list(raw_exts)
    if "config" not in resolved_exts:
        resolved_exts.insert(0, "config")
    cfg["extensions"] = resolved_exts
    cfg["instance_title"] = sys_ws_block.get("instance_title") or settings.get("instance_title", "inSetu Workbench")
    cfg["instance_emoji"] = sys_ws_block.get("instance_emoji") or settings.get("instance_emoji", "⚙️")
    # config.json's own port before the default: under the public origin the move above is skipped
    cfg["port"] = daemon_data.get("port") or sys_daemon_block.get("port") or cfg.get("port") or settings.get("port", 5005)
    # Auto-heal blank domain strings ("") on target_repos and sub_buckets so they inherit parent repo domain
    normalize_repo_domains(cfg.get("target_repos"))
