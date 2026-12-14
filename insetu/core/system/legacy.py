import logging
import os
import shutil
from pathlib import Path
from insetu.core.sdk import (
    hooks,
    StoreManager,
    recover_corrupt_databases,
    migrate_legacy_sqlite_paths,
)
from insetu.core.utils_core import (
    get_all_workspace_ids,
    get_tenant_control_dir,
    get_workspace_physics,
    heal_daemon_config_files,
    load_json_config,
    save_json_config,
)

LEGACY_MIGRATION_VERSION = 4


_LOG = logging.getLogger(__name__)


def report_migration_failure(source: str, workspace_id: str, what: str, exc: BaseException) -> None:
    """A migration write that didn't land: to the logger (stderr, never the MCP stdio channel) and to system_error,
    with what failed and the message, never the data (shared with config_cascade)."""
    _LOG.warning("%s: %s", what, exc)
    hooks.emit_system_error(source=source, error_type=type(exc).__name__, message=f"{what}: {exc}", workspace_id=workspace_id)


def move_tree_contents(src_dir: Path, dst_dir: Path):
    """Recursively merges files from src_dir into dst_dir and removes empty source directories."""
    if not src_dir.exists() or not src_dir.is_dir():
        return
    try:
        if src_dir.resolve() == dst_dir.resolve():
            return
    except Exception:
        if src_dir.as_posix() == dst_dir.as_posix():
            return
    os.makedirs(dst_dir.as_posix(), exist_ok=True)
    for item in os.listdir(src_dir.as_posix()):
        s_item = src_dir.joinpath(item)
        d_item = dst_dir.joinpath(item)
        if s_item.is_dir():
            move_tree_contents(s_item, d_item)
        else:
            if not d_item.exists() or (s_item.stat().st_size > d_item.stat().st_size):
                shutil.copy2(s_item.as_posix(), d_item.as_posix())
            try:
                os.remove(s_item.as_posix())
            except Exception:
                pass
    try:
        if not os.listdir(src_dir.as_posix()):
            os.rmdir(src_dir.as_posix())
    except Exception:
        pass
@hooks.on('system_boot', priority=4)
def split_system_json(**kwargs):
    """Delegates legacy system.json splitting (into host.json and workspaces.json) to the Akasa kernel."""
    heal_daemon_config_files(remove_legacy_system_json=True)


@hooks.on('system_boot', priority=5)
def migrate_physical_sandboxes(**kwargs):
    """Domain-agnostic kernel migration: consolidates SQLite databases into .insetu/cache/db/."""
    for ws_id in get_all_workspace_ids():
        base_dir = Path(get_tenant_control_dir(ws_id))
        cache_db_dir = base_dir.joinpath("cache", "db")
        data_root_dir = base_dir.joinpath("data")
        os.makedirs(cache_db_dir.as_posix(), exist_ok=True)
        os.makedirs(data_root_dir.as_posix(), exist_ok=True)

        watermark_path = base_dir.joinpath("cache", "migration_state.json").as_posix()
        wm_data = load_json_config(watermark_path, {})
        if wm_data.get("version", 0) >= LEGACY_MIGRATION_VERSION and not base_dir.joinpath("ext").exists():
            continue

        # 1. (Retired) The .insetu/.gitignore heal that kept data/ committable. Repository data now lives in
        #    <repo>/.insetu-data/, and .insetu/ is ignored as a whole (scaffold_profiles keeps the '*' line).

        # 2. Sweep legacy .insetu/ext/*/db/ and .insetu/data/*.db into .insetu/cache/db/
        ext_base = base_dir.joinpath("ext")
        if ext_base.exists() and ext_base.is_dir():
            for ext_name in os.listdir(ext_base.as_posix()):
                ext_dir = ext_base.joinpath(ext_name)
                if not ext_dir.is_dir():
                    continue
                for db_cand_dir in [ext_dir.joinpath("db"), ext_dir, ext_dir.joinpath("data")]:
                    if db_cand_dir.exists() and db_cand_dir.is_dir():
                        for item in os.listdir(db_cand_dir.as_posix()):
                            if ".db" in item:
                                src_db = db_cand_dir.joinpath(item)
                                dst_db = cache_db_dir.joinpath(item)
                                if src_db.is_file():
                                    if item.endswith(".db"):
                                        for sidecar in [f"{item}-wal", f"{item}-shm"]:
                                            sp = cache_db_dir.joinpath(sidecar)
                                            if sp.exists():
                                                try: os.remove(sp.as_posix())
                                                except Exception: pass
                                    if not dst_db.exists() or (src_db.stat().st_size > dst_db.stat().st_size):
                                        shutil.copy2(src_db.as_posix(), dst_db.as_posix())
                                    try: os.remove(src_db.as_posix())
                                    except Exception: pass
                for sub in ["db", "data"]:
                    sp = ext_dir.joinpath(sub)
                    if sp.exists() and sp.is_dir() and not os.listdir(sp.as_posix()):
                        try: os.rmdir(sp.as_posix())
                        except Exception: pass
                if ext_dir.exists() and not os.listdir(ext_dir.as_posix()):
                    try: os.rmdir(ext_dir.as_posix())
                    except Exception: pass

        for item in os.listdir(data_root_dir.as_posix()):
            p = data_root_dir.joinpath(item)
            if p.is_file() and ".db" in item:
                dst = cache_db_dir.joinpath(item)
                if not dst.exists() or (p.stat().st_size > dst.stat().st_size):
                    shutil.copy2(p.as_posix(), dst.as_posix())
                try: os.remove(p.as_posix())
                except Exception: pass
        # 3. Self-Healing DB Recovery inside .insetu/cache/db/
        recover_corrupt_databases(ws_id)
        # 4. Migrate legacy extension store definitions into .insetu/data/<ext>/ via StoreManager SSOT
        for ext_name, filenames in [("editor", ["preferences.json"])]:
            store_mgr = StoreManager(ws_id, ext_name=ext_name)
            for fname in filenames:
                store_mgr._resolve_store_path(fname)
        # 4b. Delete retired ctx://workflows cache directories (.insetu/workflows, .insetu/cache/workflows, .insetu/cache/agent)
        for retired_wf_dir in (
            base_dir.joinpath("workflows"),
            base_dir.joinpath("cache", "workflows"),
            base_dir.joinpath("cache", "agent"),
        ):
            if retired_wf_dir.exists() and retired_wf_dir.is_dir():
                shutil.rmtree(retired_wf_dir.as_posix(), ignore_errors=True)

        # 5. Sanitize legacy tracker paths and dead out_file references in config.json
        try:
            cfg_path, _ = get_workspace_physics(ws_id)
            if os.path.exists(cfg_path):
                cfg_data = load_json_config(cfg_path, {})
                changed_cfg = False

                if cfg_data.get("managed_dirs") == [".tracker"]:
                    cfg_data["managed_dirs"] = [".insetu-data"]
                    changed_cfg = True

                for r_cfg in (cfg_data.get("target_repos") or []):
                    if not isinstance(r_cfg, dict): continue
                    if "out_file" in r_cfg:
                        del r_cfg["out_file"]
                        changed_cfg = True
                    if r_cfg.get("archive_type") == "prompt-library":
                        r_cfg["archive_type"] = "repo"
                        changed_cfg = True
                    if ".tracker/" in (r_cfg.get("ignore_exceptions") or []):
                        r_cfg["ignore_exceptions"] = [x for x in r_cfg["ignore_exceptions"] if x != ".tracker/"]
                        if ".insetu-data/" not in r_cfg["ignore_exceptions"]:
                            r_cfg["ignore_exceptions"].append(".insetu-data/")
                        changed_cfg = True
                    for sb in (r_cfg.get("sub_buckets") or []):
                        if isinstance(sb, dict) and "out_file" in sb:
                            del sb["out_file"]
                            changed_cfg = True

                if changed_cfg:
                    save_json_config(cfg_path, cfg_data, workspace_id=ws_id)
        except Exception as exc:  # boot carries on; a write that didn't land (now raised) leaves a trace
            report_migration_failure("Legacy migration", ws_id, f"Could not tidy config.json for workspace '{ws_id}'", exc)

        # 6. Migrate legacy <repo>/.tracker directories into <repo>/.insetu-data/tracker
        try:
            cfg_path, ws_root = get_workspace_physics(ws_id)
            raw_cfg = load_json_config(cfg_path, {})
            raw_target_repos = raw_cfg.get("target_repos") or []
            migrated_tracker = False
            for repo_cfg in raw_target_repos:
                if not isinstance(repo_cfg, dict):
                    continue
                r_dir = repo_cfg.get("repo_dir")
                if not r_dir:
                    continue
                p_path = repo_cfg.get("physical_path")
                r_path = Path(os.path.abspath(os.path.expanduser(p_path))) if p_path else Path(ws_root).joinpath(r_dir).resolve()
                legacy_tr = r_path.joinpath(".tracker")
                new_tr = r_path.joinpath(".insetu-data", "tracker")
                if legacy_tr.exists() and legacy_tr.is_dir():
                    move_tree_contents(legacy_tr, new_tr)
                    migrated_tracker = True
            if migrated_tracker:
                migrate_legacy_sqlite_paths(
                    ws_id, "tracker", "tracker_tickets", "filepath", "/.tracker/", "/.insetu-data/tracker/"
                )

            # 7. Migrate legacy workspace .insetu/data/prompts/<repo_dir> folders into <repo>/.insetu-data/prompts
            for repo_cfg in raw_target_repos:
                if not isinstance(repo_cfg, dict):
                    continue
                r_dir = repo_cfg.get("repo_dir")
                if not r_dir:
                    continue
                p_path = repo_cfg.get("physical_path")
                r_path = Path(os.path.abspath(os.path.expanduser(p_path))) if p_path else Path(ws_root).joinpath(r_dir).resolve()
                if not r_path.exists() or not r_path.is_dir():
                    continue
                dest_repo_prompts = r_path.joinpath(".insetu-data", "prompts")
                for legacy_prompts_root in (data_root_dir.joinpath("prompts"), base_dir.joinpath("prompts")):
                    src_repo_prompts = legacy_prompts_root.joinpath(r_dir)
                    if src_repo_prompts.exists() and src_repo_prompts.is_dir():
                        move_tree_contents(src_repo_prompts, dest_repo_prompts)
        except Exception:
            pass

        try:
            save_json_config(watermark_path, {"version": LEGACY_MIGRATION_VERSION}, workspace_id=ws_id)
        except Exception as exc:  # the migration runs again next boot
            report_migration_failure("Legacy migration", ws_id, f"Could not record the migration in {watermark_path}", exc)