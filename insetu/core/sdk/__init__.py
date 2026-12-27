# inSetu Extension SDK (The Tier 2 SDK Membrane) 
import os
import re
import datetime
import uuid

os.environ.setdefault("AKASA_CONTROL_DIR", ".insetu")
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from akasa.extension import (
    AkasaExtension,
    ExtensionContext as _BaseExtensionContext,
    DatabaseWrapper,
    get_registered_capabilities,
    is_machine_callable,
)
from akasa.context import (HUMAN_ORIGINS, MACHINE_ORIGINS, SYSTEM_ORIGINS, AuthorityRefusal, MissingOriginError, origin_class, origin_may,
                           register_origin_pass_through, require_human_origin, require_origin, require_origin_permission, start_thread, start_timer, get_current_frame, get_control_dir_name)
register_origin_pass_through(__file__)  # a missing origin is reported at the code that called the SDK's wrappers
from akasa.settings import (
    SettingsManager,
    StoreManager,
    MASKED_SECRET_SENTINEL,
    get_registered_settings_schemas,
)
from akasa.db import (
    get_connection,
    register_schema,
    apply_declarative_schema,
    provision_workspace_schemas,
    recover_corrupt_databases,
    migrate_legacy_sqlite_paths,
)
from akasa.events import sse_bus
from akasa.hooks import hooks
from akasa.sync import get_system_deltas, get_active_pipeline_modules
from akasa.types import (
    WorkspaceID,
    FilePath,
    TenantPath,
    FileMutationPayload,
    JobProgressPayload,
    JobSchedulePayload,
    JobChainStep,
    JobChainPayload,
    WorkspacePathsDict,
    VFSStorageEngine,
)
import akasa as _akasa
from akasa.auth.credentials import rotate_token as rotate_session_token
from akasa.auth import (
    ensure_master_key_on_disk,
    encrypt_secret,
    SECRET_VAULT_LOCK,
    decrypt_secret,
    rotate_master_key,
)
from akasa.process import JobCancelledError, execute_binary
from akasa.auth.peer import PeerInfo, classify_peer, register_proxy_header, register_allowed_host
from akasa.uri import AkasaURI
from akasa.utils import (
    BoundedCache,
    get_registered_cache_stats,
    slugify,
    thread_safe_cache,
    register_core_module,
    load_config,
    save_json_config,
    load_json_config,
    get_workspace_physics,
    get_all_workspace_ids,
    get_tenant_control_dir,
    get_daemon_cwd,
    set_daemon_cwd,
    heal_daemon_config_files,
    register_secret_file_name,
    get_system_index_path,
    get_daemon_host_config_path,
    get_core_modules,
    is_core_module,
    is_extension_enabled,
    get_active_modules,
    set_tenant_resolver,
    resolve_active_tenant,
    execution_frame,
    get_current_baggage,
    get_current_origin,
    is_test_mode,
    sniff_tenant_id,
    is_subpath,
    resolve_system_artifact_path,
    build_tree_dict,
    generate_ascii_tree,
    fold_vfs_events,
    reclaim_process_memory,
    get_kernel_memory_telemetry,
    typeddict_to_openapi,
    parse_uri,
    is_port_listening,
    can_bind_port,
    allocate_ephemeral_port,
    register_trusted_host_suffix,
    get_trusted_host_suffixes,
    atomic_write_bytes,
    atomic_write_text,
    CycleError,
    resolve_dag_wavefronts,
    extract_template_variables,
    interpolate_template_variables,
    register_template_vocabulary,
)
# insetu's template words (akasa knows none): prompt macros, routine namespaces, wordcount tags and prompt includes.
# insetu_sdk.js passes the same words to sutram's helper as INSETU_RESERVED_MACROS / INSETU_RESERVED_PREFIXES.
register_template_vocabulary(
    reserved_macros=("UNTIL", "triple", "inputs", "nodes", "item", "loop", "global", "sys", "system_prompt",
                     "user_message", "user_prompt", "context_block", "history_summary", "plan_uri"),
    reserved_prefixes=("wordcount_", "nodes.", "inputs.", "global.", "sys.", "item.", "loop.", "include_prompt:"),
    passthrough_names=("UNTIL", "triple"),
    passthrough_prefixes=("wordcount_", "include_prompt"),
)
from akasa.vfs import (
    MemoryVFSTransaction,
    VFSTransaction,
    DefaultVFSDriver,
    InterWorkspaceVFSDriver,
    register_driver,
    register_protected_folders, register_protected_volumes, register_protected_vfs_targets,
    set_protected_write_handler,
    execute_confirmed_protected_write,
    is_protected_vfs_target, authorize_vfs_read, authorize_vfs_write,
    mount_volume, set_vfs_write_authorizer,  # the session rule (session_writes) binds the write gate
    set_mount_authorizer,
    resolve_physical_path,
    sync_vfs_barrier,
    execute_vfs_save,
    execute_vfs_delete,
    execute_vfs_move,
    execute_vfs_bulk,
    evict_vfs_cache,
    compute_vfs_sha256,
    record_vfs_ancestor,
    lookup_vfs_ancestor,
    three_way_merge_text,
    has_pending_vfs_write,
    VFSWriteError, file_identity, path_identity, FileIdentity, UnresolvablePath, execute_vfs_batch, VFSBatchRefused,
)
from akasa.leases import acquire_lease, carry_lease, current_leases, lease_info, lease_is_live, release_lease, renew_lease, sweep_leases
from akasa.vfs_tickets import VFSWriteRefused
from akasa.state import require_config_write_permission  # session_writes chains its rule after this gate
from akasa.workers import ChainStepSchema, ChainStepArtifact, cancel_immediate_job, resolve_dag_chain, run_parallel
from akasa.workers.job_tracking import job_thread_runs
from akasa.workers.scratch import create_scratch_dir, open_job_output, read_file_range, register_ephemeral_artifact, remove_scratch_dir, write_scratch_files

CORE_MODULES_TUPLE = (
    "bridge", "gather", "cartographer", "config", "editor", "fs", "system", "workers", "auth",
    "security", "topology", "offline", "llm", "agent", "prompts", "mcp", "remote", "testing",
)

# A route that answers every Exception with a 500 raises these again first: akasa's route wrapper answers a refusal, and a missing origin is a bug.
NOT_A_FAULT = (AuthorityRefusal, VFSWriteRefused, MissingOriginError)

configure_kernel, init_kernel_app, boot_kernel = _akasa.configure, _akasa.init_app, _akasa.boot

# Recovery path and control-directory stores (S8): protected against VFS overwrites and import shadowing.
INSETU_CONTROL_STORE_NAMES = ("attestations.json", "pending_changes", "audit", "recovery", ".panic_lock")  # .panic_lock: the fire drill (12-22)
INSETU_PROTECTED_VFS_TARGETS = (
    ("insetu", "cli.py"), ("insetu", "fallback_bridge.py"), ("akasa/auth", "credentials.py"),
    # The four directive documents (P13): repository shared and local, workspace (ctx://settings/agent.md) and user
    # (ctx://settings/.templates/user/agent.md). Writes to them from anything but a person's editor wait for confirmation.
    (".insetu-data/settings", "agent.md"),
    (".insetu-data/settings.local", "agent.md"),
    (".insetu/data/settings", "agent.md"),
    (".insetu/data/settings/.templates/user", "agent.md"),
    ("", "conftest.py"), ("tests", "run_unit_tests.py"), ("", "pyproject.toml"),
    (".insetu-data/settings", "testing.md"), (".insetu-data/settings.local", "testing.md"),
) + tuple((".insetu", name) for name in INSETU_CONTROL_STORE_NAMES)
INSETU_PROTECTED_VOLUMES = ("ctx://prompts", "ctx://routines", "ctx://extensions")  # 12-22: a machine only proposes changes here

_REGISTERED_EXTENSION_INSTANCES: List["InSetuExtension"] = []
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def validate_session_id(raw_sid: Any) -> Tuple[bool, str]:
    """Validates an optional session_id by format only (empty/None or 1-128 chars of [A-Za-z0-9_-])."""
    if raw_sid is None or raw_sid == "":
        return True, ""
    if not isinstance(raw_sid, str) or not _SESSION_ID_RE.fullmatch(raw_sid):
        return False, "Invalid session_id: must be 1-128 characters matching [A-Za-z0-9_-]."
    return True, raw_sid


def reset_kernel_state(*args, **kwargs) -> None:
    """
    Resets akasa's state for a test harness, closes any cached SQLite connections, and forgets which workspaces
    each extension mounted, so the next `bp.get_context(wid)` mounts its declarative volumes under the new daemon cwd.
    Protected targets and the protected-write handler survive akasa's reset; tests that need the handler install it.
    """
    import akasa.db as _akasa_db
    if hasattr(_akasa_db, "reset"):
        _akasa_db.reset()
    _akasa.reset_state(*args, **kwargs)
    for ext in _REGISTERED_EXTENSION_INSTANCES:
        ext._mounted_workspaces.clear()
    for reset in _STATE_RESETS:
        reset()


_STATE_RESETS: List[Callable[[], None]] = []


def register_state_reset(reset: Callable[[], None]) -> None:
    """Has reset_kernel_state also run a core module's own reset (state kept outside akasa), called at its import."""
    _STATE_RESETS.append(reset)


def mount_declared_volume(workspace_id: str, scheme: str, volume: str) -> bool:
    """Mounts `volume` via its owning InSetuExtension if declared, preserving TemplateOverlayVFSDriver."""
    wid = workspace_id or "default"
    for ext in _REGISTERED_EXTENSION_INSTANCES:
        vols = getattr(ext, "volumes", None) or {}
        if volume in vols and vols[volume].get("scheme", "ctx") == scheme:
            ext.mount_volumes(wid, force=True)
            return True
    return False


hooks.register_trusted_namespace("insetu.core.")
hooks.register_extension_namespace("insetu.extensions.")
register_protected_vfs_targets(*INSETU_PROTECTED_VFS_TARGETS)
register_protected_volumes(*INSETU_PROTECTED_VOLUMES)
for _core_mod in CORE_MODULES_TUPLE:
    register_core_module(_core_mod)

# Import the module object, not names from it. utils_core imports this SDK at its top, so when
# utils_core is imported first it is still partially initialized here; a `from ... import name`
# would fail, while a module reference resolves its attributes when they are used.
import insetu.core.utils_core as _utils_core

_UTILS_CORE_REEXPORTS = frozenset({
    "InSetuURI",
    "BucketAddress",
    "update_frontmatter",
    "dump_yaml_string",
    "load_yaml_string",
    "parse_frontmatter",
    "resolve_macro_includes",
    "clean_date_str",
    "get_earlier_date",
    "parse_list_field",
    "parse_string_enum",
    "truncate_filename",
    "get_flattened_buckets",
    "get_available_contexts",
    "get_repo_path",
    "get_safe_repo_id",
    "get_sister_repos",
    "get_domain_cache_path",
    "get_domain_data_path",
    "heal_sqlite_uri_column",
    "get_repeater_secret",
    "set_repeater_secret",
})

_SECURITY_IO_REEXPORTS = frozenset({
    "child_env",
    "fetch_url",
    "FetchRefused",
    "FetchHTTPError",
    "FetchResult",
    "approve_command",
    "scan_workspace_extensions",
    "snapshot_workspace_extension",
    "approve_workspace_extension",
    "revoke_workspace_extension",
    "get_workspace_extension_approvals",
    "is_command_approved",
    "get_approved_commands",
    "is_secret_env_name",
    "get_child_env_passthrough",
    "collect_workspace_secrets",
    "scrub_outbound_secrets",
})


def __getattr__(name: str):
    """PEP 562 lazy re-export: keeps `from insetu.core.sdk import ...` working for Tier 3 extensions without circular imports."""
    if name in _UTILS_CORE_REEXPORTS:
        return getattr(_utils_core, name)
    if name in _SECURITY_IO_REEXPORTS:
        import insetu.core.system.security_io as _security_io
        if hasattr(_security_io, name):
            return getattr(_security_io, name)
        import insetu.core.system.ext_manager as _ext_mgr
        return getattr(_ext_mgr, name)
    raise AttributeError(f"module 'insetu.core.sdk' has no attribute '{name}'")


set_workspace_router = hooks.set_workspace_router


class TemplateOverlayVFSDriver(DefaultVFSDriver):
        """
        Unified Tier 2 Template Overlay VFS Driver for ctx://prompts and ctx://routines:
        - Routes ctx://<vol>/.templates/user/... via ws://default/<vol>/.templates/user/...
        - Routes ctx://<vol>/.templates/<mod>/... across active Core and Domain modules (<mod_dir>/<module_subdir>/),
            evaluating the 3-Tier Same-Name Override Cascade:
            1. Workspace Override (<workspace_control_dir>/data/<vol>/<rel>)
            2. Global User Template (ws://default/<vol>/.templates/user/<rel>)
            3. Built-in Module Template (<mod_dir>/<module_subdir>/<rel>)
        """

        def __init__(self, module_subdir: str = "prompts"):
                super().__init__()
                self.module_subdir = str(module_subdir or "prompts").strip("/")

        def ensure_global_user_templates_dir(self, workspace_id: str = "default") -> Path:
                ws_uri = f"ws://default/{self.module_subdir}/.templates/user"
                resolved = resolve_physical_path(ws_uri, workspace_id)
                user_dir = (
                        Path(resolved)
                        if resolved
                        else Path(get_tenant_control_dir("default")).joinpath("data", self.module_subdir, ".templates", "user").resolve()
                )
                os.makedirs(user_dir.as_posix(), exist_ok=True)
                return user_dir

        def resolve_module_dir(self, mod_name: str, workspace_id: Optional[str] = None) -> Optional[Path]:
                if mod_name == "user":
                        return self.ensure_global_user_templates_dir(workspace_id or "default")
                if not mod_name or not is_extension_enabled(mod_name, workspace_id):
                        return None
                insetu_root = Path(__file__).resolve().parent.parent.parent
                if is_core_module(mod_name):
                        cand = insetu_root.joinpath("core", mod_name, self.module_subdir)
                        if cand.exists() and cand.is_dir():
                                return cand.resolve()
                cand_ext = insetu_root.joinpath("extensions", mod_name, self.module_subdir)
                if cand_ext.exists() and cand_ext.is_dir():
                        return cand_ext.resolve()
                try:
                        _, ws_root = get_workspace_physics(workspace_id)
                        local_cand = Path(ws_root).joinpath(".insetu", "extensions", mod_name, self.module_subdir)
                        if local_cand.exists() and local_cand.is_dir():
                                return local_cand.resolve()
                except Exception:
                        pass
                return None

        def resolve(self, uri_obj, workspace_id, physical_target):
                rel_path = (uri_obj.path or "").lstrip("/")
                if rel_path == ".templates" or rel_path.startswith(".templates/"):
                        sub = rel_path[len(".templates"):].lstrip("/")
                        if not sub:
                                return None
                        parts = sub.split("/", 1)
                        mod_name = parts[0]
                        mod_rel = parts[1] if len(parts) > 1 else ""
                        if mod_name == "user":
                                user_dir = self.ensure_global_user_templates_dir(workspace_id or "default")
                                ws_uri = f"ws://default/{self.module_subdir}/.templates/user/{mod_rel}".rstrip("/")
                                resolved_ws = resolve_physical_path(ws_uri, workspace_id)
                                if resolved_ws:
                                        return resolved_ws
                                if not mod_rel:
                                        return user_dir.as_posix()
                                target = user_dir.joinpath(mod_rel).resolve()
                                return target.as_posix() if is_subpath(target, user_dir) else None

                        mod_dir = self.resolve_module_dir(mod_name, workspace_id)
                        if not mod_dir:
                                return None
                        if not mod_rel:
                                return mod_dir.as_posix()

                        # 3-Tier Same-Name Override Cascade when resolving a specific template file
                        if physical_target:
                                ws_override = Path(physical_target).resolve().joinpath(mod_rel).resolve()
                                if is_subpath(ws_override, Path(physical_target).resolve()) and ws_override.is_file():
                                        return ws_override.as_posix()

                        user_dir = self.ensure_global_user_templates_dir(workspace_id or "default")
                        user_override = user_dir.joinpath(mod_rel).resolve()
                        if is_subpath(user_override, user_dir) and user_override.is_file():
                                return user_override.as_posix()

                        resolved = mod_dir.joinpath(mod_rel).resolve()
                        if not is_subpath(resolved, mod_dir):
                                return None
                        return resolved.as_posix()
                return super().resolve(uri_obj, workspace_id, physical_target)


class InSetuContext(_BaseExtensionContext):
    """Tier 2 workbench Extension Context with dual-root Manifest, RAG compilation, and Frontmatter helpers."""

    def call(self, capability_id: str, wait: bool = True, **kwargs) -> Any:
        res = super().call(capability_id, wait=wait, **kwargs)
        if isinstance(res, tuple) and len(res) >= 2 and isinstance(res[1], int):
            body, status_code = res[0], res[1]
            if status_code >= 400:
                err_msg = body.get("error") if isinstance(body, dict) else str(body)
                raise RuntimeError(err_msg or f"Capability '{capability_id}' failed with status {status_code}")
            res = body
        if (
            wait
            and isinstance(res, dict)
            and isinstance(res.get("artifact"), dict)
            and set(res.keys()) <= {"message", "artifact", "status", "job_id", "next_kwargs"}
        ):
            return res["artifact"]
        return res

    @property
    def db(self):
        db_wrapper = super().db
        if db_wrapper is not None and not hasattr(db_wrapper, "heal_uri_column"):
            db_wrapper.heal_uri_column = lambda table, column="filepath", default_prefix="vfs://": _utils_core.heal_sqlite_uri_column(
                db_wrapper, table, column=column, default_prefix=default_prefix
            )
        return db_wrapper

    @property
    def manifest(self) -> Dict[str, Any]:
        """Reads the centralized dual-root (vfs / ctx) manifest statelessly."""
        ctx_manifest = self.emit_first('request_manifest', default={})
        vfs_manifest = self.emit_first('request_vfs_manifest', default={})
        return {"vfs": vfs_manifest, "ctx": ctx_manifest}

    def get_manifest_files(self, target_key: Optional[str] = None) -> List[str]:
        """SSOT Helper to extract polymorphic lists of files or chunks from the manifest."""
        return self.emit_first('request_manifest_chunks', target_key=target_key, default=[])

    def save_manifest(self, manifest_data: Dict[str, Any], is_full_compile: bool = False) -> None:
        """Writes updates to the centralized context manifest."""
        self.emit('save_manifest', manifest_data=manifest_data, is_full_compile=is_full_compile)
    def resolve_path(self, filepath: str, *, real_path: bool = False, must_exist: bool = False, allow_heal: bool = False) -> Optional[str]:
        """akasa's rule (ExtensionContext.resolve_path): a canonical URI, or with real_path=True a real absolute path;
        None for anything else (a bare or relative path, an empty scheme): nothing is guessed. must_exist: None unless
        the file is on disk; allow_heal: a ctx://contexts or ctx://diffs URI may name its first chunk."""
        resolved = super().resolve_path(filepath, real_path=real_path) if filepath else None
        if not must_exist or (resolved and os.path.exists(resolved)):
            return resolved
        return _utils_core.InSetuURI(filepath).resolve_if_exists(self.workspace_id, allow_heal=True) if allow_heal and "://" in str(filepath) else None

    def is_context_on_disk(self, base_uri: str, entry: Optional[Dict[str, Any]] = None) -> bool:
        """Verifies that all constituent chunk files for a context entry physically exist on disk in the same volume as base_uri."""
        if entry is None:
            entry = self.manifest.get("ctx", {}).get(base_uri)
        if not entry or not isinstance(entry, dict):
            return False
        base_vol = _utils_core.InSetuURI(base_uri).volume
        chunks = entry.get("chunks") or [base_uri]
        if not chunks:
            return False
        for c in chunks:
            if _utils_core.InSetuURI(c).volume != base_vol:
                return False
            if not self.resolve_path(c, must_exist=True, allow_heal=False):
                return False
        return True

    def read_compiled_context(self, uri: str, manifest: Optional[Dict[str, Any]] = None) -> str:
        """Reads and concatenates all chunks of a compiled ctx:// artifact (or single VFS file) seamlessly."""
        if not uri:
            return ""
        chunks = self.emit_first('resolve_payload_chunks', uri=uri, manifest=manifest, default=[uri])
        parts = []
        for c in (chunks or [uri]):
            is_sys = _utils_core.InSetuURI(c).scheme == 'ctx'
            c_text = self.vfs.read(c, is_absolute_artifact=is_sys)
            if c_text:
                parts.append(c_text)
        if not parts:
            direct = self.vfs.read(uri)
            if direct:
                return direct
        return "\n\n".join(parts) if len(parts) > 1 else (parts[0] if parts else "")

    def has_missing_domain_artifacts(self, domain_type: str) -> bool:
        """Returns True if any manifest entry matching domain_type is missing its physical chunk files on disk."""
        for k, v in (self.manifest.get("ctx", {}) or {}).items():
            if isinstance(v, dict) and v.get("meta", {}).get("type") == domain_type:
                if not self.is_context_on_disk(k, v):
                    return True
        return False

    def compile_context(
        self,
        base_uri: str,
        header_block: str,
        text_blocks: List[str],
        files: List[str],
        meta: Dict[str, Any],
        max_kb: Optional[int] = None,
        is_ephemeral: bool = False
    ) -> Dict[str, Any]:
        """SDK Gateway: Compiles and chunks a RAG context payload via the core Gather engine."""
        from insetu.core.gather.engine_gather import compile_context_payload as _compile_context_payload
        return _compile_context_payload(
            self.workspace_id,
            None,
            base_uri,
            header_block,
            text_blocks,
            files,
            meta,
            max_kb=max_kb,
            is_ephemeral=is_ephemeral
        )

    def reconcile_domain(
        self,
        domain_uri_prefix: str,
        manifest_deltas: Dict[str, Any],
        domain_dir: str,
        filename_suffix: str = "_context.txt",
        target_repos: Optional[List[str]] = None
    ) -> None:
        """SDK Gateway: Flushes VFS barrier and reconciles domain manifest entries."""
        from insetu.core.utils_core import reconcile_and_vacuum_domain as _reconcile_and_vacuum_domain
        _reconcile_and_vacuum_domain(
            self,
            domain_uri_prefix=domain_uri_prefix,
            manifest_deltas=manifest_deltas,
            domain_dir=domain_dir,
            filename_suffix=filename_suffix,
            target_repos=target_repos
        )

    def create_entity_file(
        self,
        folder: str,
        title: str,
        yaml_data: Dict[str, Any],
        body_content: str = "",
        prefix: Optional[str] = None,
        filename: Optional[str] = None
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Standardized entity generator. Creates a Markdown file with structured
        YAML frontmatter and commits it to the active tenant's VFS.
        """
        ext_id = prefix or self.ext_name[:3].lower()
        entity_id = yaml_data.get('id') or f"{ext_id}-{uuid.uuid4().hex[:8]}"
        slug = slugify(title or "untitled")
        final_filename = filename or f"{slug}-{entity_id}.md"
        clean_folder = folder.rstrip('/')
        raw_target = f"{clean_folder}/{final_filename}" if clean_folder else final_filename
        logical_path = str(_utils_core.InSetuURI(raw_target))

        now_iso = datetime.datetime.now().isoformat(timespec='seconds')
        full_yaml = {
            "id": entity_id,
            "title": title,
            "created_at": now_iso,
            "updated_at": now_iso,
            **yaml_data
        }
        if body_content and (body_content.strip().startswith("#") or not title):
            body = body_content.strip()
        else:
            body = f"## {title}\n\n{body_content}".strip()
        file_content = _utils_core.update_frontmatter(body, full_yaml)

        self.vfs.save(logical_path, file_content)
        return logical_path, full_yaml

    def update_frontmatter(self, content: str, new_data: Dict[str, Any]) -> str:
        return _utils_core.update_frontmatter(content, new_data)

    def scrub_secrets(self, text: Optional[str]) -> str:
        """Scrubs Fernet tokens, boot tokens and workspace secrets from `text` (S9)."""
        if not text:
            return ""
        import insetu.core.system.security_io as _sec_io
        return _sec_io.scrub_outbound_secrets(str(text), _sec_io.collect_workspace_secrets(self))
# Export ExtensionContext alias pointing to InSetuContext for backward compatibility
ExtensionContext = InSetuContext

_MOUNTABLE_DATA_DOMAINS: Dict[str, str] = {}


def get_mountable_data_domains() -> List[Dict[str, str]]:
    """Returns options for all registered extensions that own a 'data'-tier VFS volume, plus the '*' wildcard."""
    options = [
        {"value": ext_name, "label": label}
        for ext_name, label in sorted(_MOUNTABLE_DATA_DOMAINS.items())
    ]
    options.append({"value": "*", "label": "* (All Domains)"})
    return options


# Canonical bidirectional map between Python import specifiers and PyPI package names
EXTERNAL_DEP_SPEC_MAP: Dict[str, Tuple[str, str]] = {
    "bs4": ("bs4", "beautifulsoup4"),
    "beautifulsoup4": ("bs4", "beautifulsoup4"),
    "flask_sock": ("flask_sock", "flask-sock"),
    "flask-sock": ("flask_sock", "flask-sock"),
    "semantic_release": ("semantic_release", "python-semantic-release"),
    "python-semantic-release": ("semantic_release", "python-semantic-release"),
}


def resolve_external_dependency_spec(dep_str: str) -> Tuple[str, str]:
    """
    Normalizes an external dependency declaration into (import_specifier, pypi_package_name).
    Prevents importlib.util.find_spec() false negatives on hyphenated or aliased packages.
    """
    clean = str(dep_str or "").strip()
    if not clean:
        return "", ""
    if clean in EXTERNAL_DEP_SPEC_MAP:
        return EXTERNAL_DEP_SPEC_MAP[clean]
    return clean.replace("-", "_"), clean


class InSetuExtension(AkasaExtension):
    """Tier 2 workbench Blueprint wrapper supporting declarative VFS volume mounts, dependency contracts, and InSetuContext injection."""
    context_class = InSetuContext

    def __init__(
        self,
        name,
        module_name,
        title=None,
        description="",
        schema=None,
        core=False,
        settings_schema=None,
        extra_schemas=None,
        volumes: Optional[Dict[str, Dict[str, Any]]] = None,
        external_dependencies: Optional[List[str]] = None,
        external_binaries: Optional[List[str]] = None,
        post_install_commands: Optional[List[List[str]]] = None,
        requires_reboot_on_install: bool = False,
        enable_requires_restart: bool = False,
    ):
        super().__init__(
            name,
            module_name,
            title=title,
            description=description,
            schema=schema,
            core=core,
            settings_schema=settings_schema,
            extra_schemas=extra_schemas,
        )
        self.volumes = volumes or {}
        self.external_dependencies = list(external_dependencies or [])
        self.external_binaries = list(external_binaries or [])
        self.post_install_commands = list(post_install_commands or [])
        self.requires_reboot_on_install = bool(requires_reboot_on_install)
        self.enable_requires_restart = bool(enable_requires_restart)
        self._mounted_workspaces = set()
        _REGISTERED_EXTENSION_INSTANCES.append(self)
        if self.volumes:
            self._validate_volume_layout()
            self._register_declarative_volumes()
            for vol_name, vol_spec in self.volumes.items():
                if vol_spec.get("tier", "data") == "data" and vol_name != "settings":
                    label_prefix = vol_name if vol_name != name else name
                    _MOUNTABLE_DATA_DOMAINS[name] = f"{label_prefix} (.insetu/data/{name})"

    def _validate_volume_layout(self) -> None:
        """Ensures no two declared volumes resolve to the same <tier>/<domain>[/<subdir>] directory."""
        seen: Dict[Tuple[str, str, str], str] = {}
        for vol_name, vol_spec in self.volumes.items():
            key = (vol_spec.get("tier", "data"), str(vol_spec.get("domain") or self.name), str(vol_spec.get("subdir") or "").strip("/"))
            if key in seen:
                raise ValueError(
                    f"Extension '{self.name}': volumes '{seen[key]}' and '{vol_name}' resolve to the same "
                    f"{key[0]}/{key[1]}/ directory. Declare a distinct 'subdir' for one of them."
                )
            seen[key] = vol_name
    def _resolve_volume_dir(self, workspace_id: str, vol_name: str, vol_spec: Dict[str, Any]) -> str:
        """SSOT for volume placement: <control>/<tier>/<domain>[/<subdir>], where domain is the spec's 'domain' or the extension's name.
        A spec's 'folder' (a function, with the tier 'control') names a folder that lies elsewhere instead; it isn't made here."""
        if vol_spec.get("folder"):
            return vol_spec["folder"]()
        tier = vol_spec.get("tier", "data")
        domain_folder = str(vol_spec.get("domain") or self.name)
        domain_path = _utils_core.get_domain_cache_path if tier == "cache" else _utils_core.get_domain_data_path
        base = domain_path(workspace_id, domain_folder)
        subdir = str(vol_spec.get("subdir") or "").strip("/")
        if not subdir:
            return base
        target = Path(base).joinpath(*Path(subdir).parts)
        os.makedirs(target.as_posix(), exist_ok=True)
        return target.as_posix()
    def get_context(self, workspace_id: Optional[str] = None, job_id: Optional[str] = None, payload: Optional[Dict[str, Any]] = None, **kwargs) -> InSetuContext:
        wid = workspace_id or sniff_tenant_id() or "default"
        if self.volumes:
            self.mount_volumes(wid)
        return super().get_context(wid, job_id=job_id, payload=payload, **kwargs)

    def mount_volumes(self, workspace_id: Optional[str] = None, force: bool = False) -> None:
        """Mounts all declarative VFS volumes and migrates legacy directories once per workspace."""
        if not self.volumes:
            return
        wid = workspace_id or "default"
        already_migrated = (not force) and (wid in self._mounted_workspaces)
        from insetu.core.system.legacy import move_tree_contents as _move_tree_contents
        control_dir = Path(get_tenant_control_dir(wid))
        for vol_name, vol_spec in self.volumes.items():
            scheme = vol_spec.get("scheme", "ctx")
            driver = vol_spec.get("driver")
            module_subdir = vol_spec.get("module_subdir")
            legacy_dirs = vol_spec.get("legacy_dirs") or []

            if driver is not None:
                drv_instance = driver() if isinstance(driver, type) else driver
                register_driver(scheme, drv_instance, volume=vol_name)
            elif module_subdir:
                register_driver(scheme, TemplateOverlayVFSDriver(module_subdir=module_subdir), volume=vol_name)
            else:
                register_driver(scheme, DefaultVFSDriver())
            target_dir = Path(self._resolve_volume_dir(wid, vol_name, vol_spec)).resolve()
            if not already_migrated:
                for rel_legacy in legacy_dirs:
                    src_dir = control_dir.joinpath(*Path(rel_legacy).parts).resolve()
                    if src_dir != target_dir:
                        _move_tree_contents(src_dir, target_dir)

            mount_volume(wid, scheme, vol_name, target_dir.as_posix())
        self._mounted_workspaces.add(wid)

    def _register_declarative_volumes(self) -> None:
        def _declarative_request_paths(workspace_id=None, **kwargs):
            wid = workspace_id or "default"
            paths_map = {}
            for vol_name, vol_spec in self.volumes.items():
                path_key = vol_spec.get("path_key", f"{vol_name}_dir")
                paths_map[path_key] = self._resolve_volume_dir(wid, vol_name, vol_spec)
            return paths_map

        _declarative_request_paths.__name__ = f"_declarative_request_paths_{self.name}"
        self.on('request_paths')(_declarative_request_paths)

        def _declarative_workspace_boot(workspace_id=None, **kwargs):
            self.mount_volumes(workspace_id=workspace_id, force=True)

        _declarative_workspace_boot.__name__ = f"_declarative_workspace_boot_{self.name}"
        self.on('workspace_boot', priority=10)(_declarative_workspace_boot)

        def _declarative_workspace_shutdown(workspace_id=None, **kwargs):
            if workspace_id:
                self._mounted_workspaces.discard(workspace_id)

        _declarative_workspace_shutdown.__name__ = f"_declarative_workspace_shutdown_{self.name}"
        self.on('workspace_shutdown')(_declarative_workspace_shutdown)

    def route(self, rule: str, **options):
        risk = str(options.pop("risk", "") or "").strip().lower()
        methods = [str(m).upper() for m in (options.get("methods") or ["GET"])]
        clean_parts = [seg for seg in rule.strip("/").split("/") if seg and not (seg.startswith("<") and seg.endswith(">"))]
        cap_sub = ".".join(clean_parts)
        raw_sub = rule.strip("/").replace("/", ".")
        cap_ids = {f"{self.name}.{s}" if s else self.name for s in (cap_sub, raw_sub)}
        if risk not in ROUTE_RISK_LABELS:
            raise ValueError(
                f"SDK Exception in '{self.name}': unknown route risk {risk!r} on '{rule}'; "
                f"use one of {sorted(r for r in ROUTE_RISK_LABELS if r)}."
            )
        if options.get("audience") == "human" or risk in ("ui_only", "exec") or options.get("mcp_expose") is False or (
                "DELETE" in methods and not {"mcp_expose", "audience"} & set(options)):  # human-only: never read-safe
            options["audience"] = "human"  # one declaration: akasa's is_machine_callable answers MCP and the routine ban
            options.pop("mcp_expose", None)
        elif risk == "read" and not (isinstance(options.get("audience"), dict) and "human" in options["audience"].values()):
            _DYNAMIC_READ_ONLY_SAFE_CAPABILITIES.update(cap_ids)
        return super().route(rule, **options)


# "" = no label. "ui_only", "exec", or mcp_expose=False (or audience="human") hide a route from MCP and ban it in
# routines; "read" marks it safe for /ask. Each route declares itself: there is no list of names beside them.
ROUTE_RISK_LABELS = frozenset({"", "ui_only", "exec", "read"})
_DYNAMIC_READ_ONLY_SAFE_CAPABILITIES: set = {
    "topology.overview", "topology.landmarks", "topology.verify_plan_targets", "topology.audit_upkeep",
    "context.assemble", "gather.context.assemble", "gather.context.query", "gather.pack_selection",
    "cartographer.extract",
    "fs.fetch", "fs.exists", "fs.git_diff", "fs.search",
    "git.compile_diffs", "git.list_dirty_diff_buckets", "prompts.resolve", "bridge.turn_diff",
    "bridge.commit_message", "bridge.compile_telemetry",
}


# Names the orchestrator handles itself for a registered route: they answer as that route does.
ROUTINE_ACTION_ALIASES = {"context.assemble": "gather.context.assemble"}


def is_routine_banned_capability(action: str) -> bool:
    """Whether a declarative routine's `exec` step may not call `action`: the same answer MCP gets, since a routine
    may call what a machine may call (akasa's is_machine_callable). An unregistered name is banned too."""
    clean = ROUTINE_ACTION_ALIASES.get(str(action or "").strip(), str(action or "").strip())
    return bool(clean) and not is_machine_callable(clean)


def is_read_only_safe_capability(action: str) -> bool:
    """Whether read-only ('ask') mode may call `action`: declared risk="read" (or listed below), and machine-callable."""
    clean = ROUTINE_ACTION_ALIASES.get(str(action or "").strip(), str(action or "").strip())
    return bool(clean and clean in _DYNAMIC_READ_ONLY_SAFE_CAPABILITIES and is_machine_callable(clean))