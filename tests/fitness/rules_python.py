import builtins
import os
import re
import ast
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from .core import (
    PROJECT_ROOT, BACKEND_DIR, AKASA_DIR, AKASA_MEMBRANE_WHITELIST, DECLARED_DIRECT_WRITERS,
    SQLITE_WHITELIST, SUBPROCESS_WHITELIST, EXECUTE_BINARY_WHITELIST, report_violation, collect_unique_files
)
from .rules_exec_routes import check_exec_routes
from .rules_threads import check_thread_context


def _load_sdk_lazy_reexports_from_ast() -> frozenset:
    """Reads `_UTILS_CORE_REEXPORTS` and `_SECURITY_IO_REEXPORTS` directly from `insetu/core/sdk/__init__.py` via AST."""
    sdk_init = BACKEND_DIR / "core" / "sdk" / "__init__.py"
    if not sdk_init.is_file():
        return frozenset()
    names = set()
    try:
        tree = ast.parse(sdk_init.read_text(encoding="utf-8"), filename=str(sdk_init))
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign):
                if any(isinstance(t, ast.Name) and t.id in ("_UTILS_CORE_REEXPORTS", "_SECURITY_IO_REEXPORTS") for t in stmt.targets):
                    if isinstance(stmt.value, ast.Call) and stmt.value.args and isinstance(stmt.value.args[0], (ast.Set, ast.List, ast.Tuple)):
                        for elt in stmt.value.args[0].elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                names.add(elt.value)
    except Exception:
        pass
    return frozenset(names)

# ==============================================================================
# SETTINGS_ACCESS_RATCHET (P13 blueprint, section 3, rule 1)
# ==============================================================================
# Every Python file in `insetu/insetu/` that reads or writes configuration directly (load_config(),
# config.json, host.json, workspace.settings.json, repo.settings.json, target_repos) instead of going
# through ctx.settings or the topology API, with how many such accesses it has and why. The counts are
# a ratchet: a new file, or a higher count, fails; a lower count also fails until the baseline here is
# lowered to match, so a removed access can never quietly come back. Boot-floor entries are permanent.

SETTINGS_ACCESS_RATCHET: Dict[str, Tuple[int, str]] = {
    # Permanent boot floor (stdlib-only or pre-kernel boot and recovery)
    "insetu/app.py": (8, "Boot floor: daemon port pre-seed and extension mounting before and during kernel boot."),
    "insetu/cli.py": (3, "Boot floor: profile scaffolding before the app is imported."),
    "insetu/fallback_bridge.py": (3, "Boot floor: the stdlib-only lifeboat reads workspaces.json, config.json and host.json."),
    # Legacy seams, removed by later P13 phases
    "insetu/core/utils_core.py": (17, "Phase 3/4: helper seam (get_repo_path, get_sister_repos, sanitize_workspace_config)."),
    "insetu/core/attestations.py": (1, "S8: one-time move of approvals out of host.json into the attestation store; remove with that migration."),
    "insetu/core/system/engine_system.py": (18, "Phase 3/4: the config route and the 3-tier cascade migration bridge."),
    "insetu/core/system/watchdog.py": (2, "Phase 3: Watchdog observer reading load_config and target_repos."),
    "insetu/core/system/cli_commands.py": (5, "Phase 3/4: CLI init, service and mcp commands that read load_config and write config.json, host.json and workspace.settings.json."),
    "insetu/core/system/legacy.py": (2, "Phase 6: one-shot boot migration of legacy config.json keys."),
    "insetu/core/topology/engine_topology.py": (3, "Phase 3: the topology engine's target_repos accessor and two load_config reads."),
    "insetu/core/gather/engine_gather.py": (4, "Phase 3: gather declarations and the compiler reading target_repos."),
    "insetu/core/cartographer/cartographer.py": (2, "Phase 3: map_repositories and _background_enrich reading target_repos."),
    "insetu/core/prompts/engine_prompts.py": (1, "Phase 3: prompt config mutation hook."),

    "insetu/core/bridge/bridge_check.py": (1, "Phase 4: the control-plane filename write guard, until protected targets replace it."),
    "insetu/core/mcp/engine_mcp.py": (1, "Phase 3: the MCP resource list iterating target_repos."),
    "insetu/core/remote/engine_remote.py": (1, "Phase 4: the legacy Tailscale settings migration in host.json."),
    # Extensions, removed in Phase 3
    "insetu/extensions/git/engine_git.py": (5, "Phase 3: target_repos and load_config."),
    "insetu/extensions/notes/engine_notes.py": (6, "Phase 3: target_repos."),
    "insetu/extensions/tracker/engine_tracker.py": (8, "Phase 3: target_repos and load_config."),
    "insetu/extensions/preview/engine_preview.py": (1, "Phase 3: target_repos."),
    "insetu/extensions/update/engine_update.py": (1, "Phase 3: target_repos."),
}

_DIRECT_SETTINGS_PATTERNS = (
    re.compile(r'\bload_config\s*\('),
    re.compile(r'\bget_daemon_host_config_path\s*\('),
    re.compile(r'["\'](?:config|host|workspace\.settings|repo\.settings)\.json["\']'),
    re.compile(r'["\']target_repos["\']'),
)
_DIRECT_SETTINGS_CALL_NAMES = frozenset({"load_config", "get_daemon_host_config_path"})
_DIRECT_SETTINGS_STRINGS = frozenset({
    "config.json",
    "host.json",
    "workspace.settings.json",
    "repo.settings.json",
    "target_repos",
})


def _collect_docstring_constant_ids(tree: ast.AST) -> set:
    """Returns object ids of AST Constant nodes that serve as module, class, or function docstrings."""
    doc_ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first_stmt = node.body[0]
            if (
                isinstance(first_stmt, ast.Expr)
                and isinstance(first_stmt.value, ast.Constant)
                and isinstance(first_stmt.value.value, str)
            ):
                doc_ids.add(id(first_stmt.value))
    return doc_ids


def _scan_direct_settings_ast(source: str) -> Tuple[int, int]:
    """
    AST-based counter for direct configuration accesses (ignoring comments and docstrings).
    Returns (count, first_line_number). Falls back to regex if source has a SyntaxError.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        count = sum(len(pat.findall(source)) for pat in _DIRECT_SETTINGS_PATTERNS)
        first = min((m.start() for pat in _DIRECT_SETTINGS_PATTERNS for m in [pat.search(source)] if m), default=0)
        return count, (source.count("\n", 0, first) + 1 if count else 1)

    doc_ids = _collect_docstring_constant_ids(tree)
    hit_lines: List[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn_name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            )
            if fn_name in _DIRECT_SETTINGS_CALL_NAMES:
                hit_lines.append(getattr(node, "lineno", 1))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
            if node.value in _DIRECT_SETTINGS_STRINGS:
                hit_lines.append(getattr(node, "lineno", 1))
            else:
                for cfg_tok in ("config.json", "host.json", "workspace.settings.json", "repo.settings.json"):
                    if node.value.endswith(f"/{cfg_tok}") or node.value.endswith(f"\\{cfg_tok}"):
                        hit_lines.append(getattr(node, "lineno", 1))
                        break
    return len(hit_lines), (min(hit_lines) if hit_lines else 1)


def count_direct_settings_access(source: str) -> int:
    """Number of direct configuration accesses in one file's source (ignoring comments and docstrings)."""
    return _scan_direct_settings_ast(source)[0]


def _resolve_ratchet_bucket_key(rel_path: str, baseline: Dict[str, Tuple[int, str]]) -> Optional[str]:
    """
    Maps `rel_path` to its governing key in `baseline`:
    1. Exact file match (`rel_path in baseline`).
    2. Explicit package directory key (`"insetu/core/system"` in `baseline`).
    3. Sibling submodule rollup: if `rel_path` is a new submodule inside `insetu/core/<pkg>/` or
        `insetu/extensions/<ext>/` that isn't listed individually in `baseline`, rolls its count into
        that package's primary `engine_<pkg>.py` (or `<pkg>.py`) baseline entry so decomposing a God
        file into sibling submodules within the same package preserves the package's ratchet total.
    """
    if rel_path in baseline:
        return rel_path
    parts = Path(rel_path).parts
    if len(parts) >= 4 and parts[0] == "insetu" and parts[1] in ("core", "extensions"):
        pkg_dir = f"{parts[0]}/{parts[1]}/{parts[2]}"
        if pkg_dir in baseline:
            return pkg_dir
        pkg_name = parts[2]
        for cand in (f"{pkg_dir}/engine_{pkg_name}.py", f"{pkg_dir}/{pkg_name}.py"):
            if cand in baseline:
                return cand
    return None


def check_settings_access_ratchet(repo_root: Path = PROJECT_ROOT, report: bool = False, ratchet: Optional[Dict[str, Tuple[int, str]]] = None) -> List[str]:
    """
    Compares each file's (or package's) direct configuration access count with SETTINGS_ACCESS_RATCHET.
    Fails on a new unmapped file, a count above its baseline, a count below it (lower the baseline),
    and an entry whose file/package no longer has any.
    """
    baseline = SETTINGS_ACCESS_RATCHET if ratchet is None else ratchet
    violations: List[str] = []
    insetu_pkg = Path(repo_root) / "insetu"
    if not insetu_pkg.exists():
        return violations

    def _flag(rel_path: str, line: int, msg: str, path: Path) -> None:
        violations.append(f"❌ [VIOLATION: SETTINGS_ACCESS_RATCHET] {rel_path}:{line} — {msg}")
        if report:
            report_violation("SETTINGS_ACCESS_RATCHET", path, line, msg)

    counts_by_key: Dict[str, int] = {}
    first_loc_by_key: Dict[str, Tuple[int, Path]] = {}

    for py_file in sorted(insetu_pkg.rglob("*.py")):
        if "__pycache__" in py_file.parts or "venv" in py_file.parts:
            continue
        rel_path = py_file.relative_to(repo_root).as_posix()
        try:
            source = py_file.read_text(encoding="utf-8")
        except OSError:
            continue
        count, line = _scan_direct_settings_ast(source)
        if not count:
            continue
        bucket_key = _resolve_ratchet_bucket_key(rel_path, baseline)
        if bucket_key is None:
            _flag(rel_path, line, f"New direct configuration access ({count}). Use ctx.settings or the topology API instead.", py_file)
            continue
        counts_by_key[bucket_key] = counts_by_key.get(bucket_key, 0) + count
        if bucket_key not in first_loc_by_key or rel_path == bucket_key:
            first_loc_by_key[bucket_key] = (line, py_file)

    for bucket_key, total_count in sorted(counts_by_key.items()):
        expected_count = baseline[bucket_key][0]
        line, py_file = first_loc_by_key[bucket_key]
        if total_count > expected_count:
            _flag(bucket_key, line, f"Direct configuration access grew from {expected_count} to {total_count}. Use ctx.settings or the topology API instead.", py_file)
        elif total_count < expected_count:
            _flag(bucket_key, line, f"Direct configuration access fell from {expected_count} to {total_count}: lower its SETTINGS_ACCESS_RATCHET baseline to {total_count}.", py_file)

    for rel_path in sorted(set(baseline) - set(counts_by_key)):
        _flag(rel_path, 1, "No direct configuration access remains: remove this SETTINGS_ACCESS_RATCHET entry.", Path(repo_root) / rel_path)
    return violations


# Client-identity forwarding headers (HTTP and WSGI spellings). inSetu never reads them: akasa's
# classify_peer() is the single source of truth, exposed through the SDK membrane.
FORWARDED_CLIENT_HEADERS = frozenset({
    "x-forwarded-for", "x-real-ip", "forwarded",
    "http_x_forwarded_for", "http_x_real_ip", "http_forwarded",
})


SETTING_SUBSCHEMA_KEYS = ("item_schema", "fields")

# S3: every child process environment comes from security_io.child_env(purpose).
CHILD_ENV_BUILDER_FILES = frozenset({"insetu/core/system/security_io.py"})
# S4: every outbound HTTP request goes through utils_core.fetch_url(). Reviewed exceptions, with the reason.
RAW_URLOPEN_REVIEWED = {
    "insetu/core/llm/llm_drivers.py": "Provider calls (streaming SSE) to endpoints a person configured; moves to fetch_url with P4's provider layer.",
    "insetu/core/system/cli_commands.py": "The CLI talking to its own local daemon on loopback.",
}
# S8: only these modules may write past the protected-target check or set the policy for protected writes.
PROTECTED_WRITE_HOMES = {
    # protected_audit.py writes the audit log, one of insetu's own records (split out of protected_changes.py, 12-12).
    "execute_confirmed_protected_write": {"insetu/core/attestations.py", "insetu/core/protected_changes.py", "insetu/core/protected_audit.py"},
    "set_protected_write_handler": {"insetu/core/protected_changes.py"},
}
# S4: insetu never loads code from a CDN at runtime.
REMOTE_CODE_HOSTS = ("esm.sh/", "cdn.jsdelivr.net/", "unpkg.com/", "cdnjs.cloudflare.com/", "cdn.skypack.dev/")

# Wave 1 A4.1: Symbols moved out of utils_core.py and engine_system.py in A1/A2 (no legacy import shims).
BANNED_UTILS_CORE_MOVED_IMPORTS = frozenset({
    # Moved to insetu.core.system.watchdog
    "_is_watchdog_vfs_echo", "_watchdog_debouncer_loop", "_track_intent_vfs_writes",
    "start_filesystem_observer", "stop_filesystem_observer",
    # Moved to insetu.core.system.security_io
    "is_secret_env_name", "get_child_env_passthrough", "child_env",
    "FetchRefused", "FetchHTTPError", "FetchResult",
    "_is_public_address", "_host_is_allowed_private", "_goes_through_proxy",
    "_check_fetch_target", "_PeerCheckingMixin", "_build_fetch_opener", "_read_capped", "fetch_url",
    "_command_signature", "_command_subject", "get_approved_commands",
    "approve_command", "is_command_approved", "is_test_command_approved",
    # Moved to insetu.core.system.ext_manager
    "get_workspace_extension_reserved_names", "get_workspace_extensions_root",
    "snapshot_workspace_extension", "current_workspace_extension_fingerprint",
    "get_workspace_extension_approvals", "approve_workspace_extension",
    "revoke_workspace_extension", "describe_workspace_extension", "scan_workspace_extensions",
})

BANNED_ENGINE_SYSTEM_MOVED_IMPORTS = frozenset({
    "build_system_openapi_spec",
    "collect_process_memory_telemetry",
    "_StaticExtMeta",
    "_inspect_or_resolve_extension_meta",
    "_resolve_extension_module_and_bp",
    "_get_whitelisted_extension_packages",
    "_background_install_extension_deps",
    "_workspace_extensions_report",
    "api_system_install_extension_deps",
    "api_workspace_extensions",
    "api_workspace_extension_approve",
    "api_workspace_extension_revoke",
    "_handle_install_extension_deps",
    "_handle_workspace_extensions",
    "_handle_workspace_extension_approve",
    "_handle_workspace_extension_revoke",
})

# Pattern 2: Leaf modules whose symbols are lazily re-exported by the SDK barrel (`insetu/core/sdk/__init__.py`)
# must never import from `insetu.core.sdk` a symbol that `insetu.core.sdk` lazily re-exports from them.
SDK_BARREL_LEAF_FILES = frozenset({
    "insetu/core/utils_core.py",
    "insetu/core/system/security_io.py",
    "insetu/core/system/ext_manager.py",
})
SDK_BARREL_LAZY_REEXPORTS = _load_sdk_lazy_reexports_from_ast()

# Wave 1 A4.2: Shrinking allowlist of existing post-A1 direct `insetu.core.utils_core` imports in `insetu/extensions/*`.
# Extensions may never import from `insetu.core.system.*`, and may only import these remaining symbols from `utils_core`
# until they are migrated to `insetu.core.sdk`.
EXTENSION_UTILS_CORE_RATCHET: Dict[str, frozenset] = {
    "insetu/extensions/citations/engine_citations.py": frozenset({"InSetuURI", "parse_frontmatter"}),
    "insetu/extensions/cronic/engine_cronic.py": frozenset({"InSetuURI", "is_extension_enabled"}),
    "insetu/extensions/dev/engine_dev.py": frozenset({"InSetuURI", "execute_binary", "get_repo_path", "resolve_system_artifact_path"}),
    "insetu/extensions/favorites/engine_favorites.py": frozenset({"InSetuURI"}),
    "insetu/extensions/format/engine_format.py": frozenset({"InSetuURI"}),
    "insetu/extensions/hooks/engine_hooks.py": frozenset({"InSetuURI"}),
    "insetu/extensions/notes/engine_notes.py": frozenset({"InSetuURI", "parse_frontmatter", "update_frontmatter"}),
    "insetu/extensions/publish/engine_publish.py": frozenset({"InSetuURI", "parse_frontmatter"}),
    "insetu/extensions/research/engine_research.py": frozenset({"InSetuURI", "get_repeater_secret", "parse_frontmatter", "set_repeater_secret"}),
    "insetu/extensions/skills/engine_skills.py": frozenset({"InSetuURI", "parse_frontmatter", "slugify", "update_frontmatter"}),
    "insetu/extensions/tracker/engine_tracker.py": frozenset({
        "InSetuURI", "clean_date_str", "get_earlier_date", "get_repo_path", "get_safe_repo_id",
        "parse_frontmatter", "parse_list_field", "parse_string_enum", "update_frontmatter",
    }),
    "insetu/extensions/update/engine_update.py": frozenset({"InSetuURI", "get_repo_path"}),
}

# Wave 1 A4.3 (E2): Module size ratchet for the largest modules across insetu/core and insetu/extensions
# (excluding vendored files), plus an 800-line ceiling for all unlisted modules. Ceilings may only go down.
MAX_UNLISTED_MODULE_LINES = 800
MODULE_LINE_RATCHET: Dict[str, int] = {
    # Ceilings marked "Nov 9" were raised to the files' real sizes after the Nov 9 round added features
    # past the ceilings Gemini had just set. Each is owed back by a split (gemini_offline_bridge_followup.md).
    "insetu/core/fs/fs.js": 1529,  # Nov 19: ensureFreshContext drops cached text when a recompile starts
    "insetu/extensions/tracker/ext_tracker.js": 2932,
    "insetu/core/topology/engine_topology.py": 2244,  # Dec 19 (was 2245): the lazy mount hook mounts only the volume a lookup missed (bridge cut); Dec 8 (was 2202): +11, the ledger keeps a file that is on disk whichever writer's job runs first, and one slew loop starts; +15, each resolve job drains only its own writers' rows, one resolve at a time per workspace; +17, the slew loop starts clean and runs each writer's events, in order, under its origin and baggage; Nov 9 (was 2170)
    "insetu/core/agent/agent.js": 905,  # Dec 22 (was 985): sending and following turns moved to agent_turns.js; Nov 27 (was 1047): Extracted renderAgentMessageItem into agent_staged_stacks.js
    "insetu/core/system/components/ui_system_settings.js": 1808,  # Dec 7 (was 1845): the settings action handler moved to ui_settings_actions.js; Nov 19 (was 1864): gear menu moved to dropdown items
    "insetu/core/fs/fs_store.js": 802,  # Nov 19: copyTextFromPromise (U3); owed back by the fs split (Wave 3.1)

    "insetu/core/utils_core.py": 1497,  # Dec 8 (was 1495): +1, the repeater secret writer checks write_secret before encrypting (which can create the key); +1, the repeater secret writer holds the vault lock; Nov 9 (was 1476): inside-out interpolation that never rescans values
    "insetu/extensions/tracker/engine_tracker.py": 1464,
    "insetu/core/system/system.js": 1397,  # Dec 17 (was 1439): UI Refresh moved to app_update.js, panic test guarded (#151), new builds list their own modules (offline round); Nov 17 (was 1467): Migrated to AkasaBackendAdapter
    "insetu/core/gather/engine_gather.py": 1368,  # Dec 14 (was 1398): Extracted gather_bp & schemas into blueprint.py
    "insetu/core/bridge/bridge.js": 1237,  # Nov 15 (was 1275)
    "insetu/extensions/git/ext_git.js": 1085,  # Dec 12 (was 1270): branch and remote modals and branch card actions to git_branch_ui.js, the Commit & Push window to git_push_view.js
    "insetu/extensions/git/engine_git.py": 723,  # Dec 12 (was 1149): status to repo_status.py, reaching the remote before a pull to remote_sync.py, running git to git_exec.py, diff compilation to diff_compile.py
    "insetu/core/config/config.js": 1110,
    "insetu/extensions/update/ext_update.js": 1120,
    "insetu/extensions/update/engine_update.py": 957,
    "insetu/extensions/preview/engine_preview.py": 934,  # Dec 17 evening (was 940): -6, PreviewApprovalRequired moved to preview_launch_gate.py with the #148 stopgap (machines start static previews only); Dec 17 (was 939): +1, the read gate on the served folder (#145; an exception to ceilings only going down, by your call, with a proper cut earmarked); Dec 8 (was 931): +3, a machine run takes Tailscale and CORS as off; +5, a machine's start uses its overrides for that run and may not widen exposure; Dec 7 (was 928): +3 for origins (a machine's start keeps no port; the lease timer carries its context)
    "insetu/extensions/skills/ext_skills.js": 828,
    "insetu/core/bridge/engine_bridge.py": 867,  # Dec 4 (was 920): Removed bridge/test routes
    "insetu/core/bridge/bridge_fuzzy.py": 716,  # Dec 25 (was 754): Extracted bridge_textedit.py
    # Ring 1 (akasa) and Ring 2 (sutram) modules currently above 800 lines (shrinking in Wave 2):
    "sutram/sutram/js/primitives.js": 3151,  # U1+U3: SutramVariantBtn, computeFitActionCount, post-render clamping, SutramSubtabMenu 4-part quick bar, SutramSelectionTray confirmation settle; R1 reshoot: the deck header, numbered typed items and test handles
    "sutram/sutram/js/sutram_sdk.js": 2314,  # U1+U3: VariantDefaultStore, getManifestEntries, collectManifestField, getExtensionNames, setActionFilter, observeAssignedContainer
    "sutram/sutram/js/app_shell.js": 1476,  # Dec 12 (was 1549): pin identity moved to projection_engine.js (ADR-0037 work). U3: single-row .col-header, .position-bar, _checkInlineTabsOverflow, refreshProjection, chipRows & canonical surface intents; 2.12.0: column band containers, the drawn divider, the fixed tab menu and tabs that keep their place; R1 reshoot: a tab open off screen moves to the column that asks
    "akasa/akasa/vfs.py": 935,  # Dec 16 (was 1150): the in-memory view (pending overlay, read cache) split into vfs_view.py; Dec 13 (was 1151): akasa 0.15.0 as released; Dec 12 (was 1157): write tickets (+), with the ticket record and the merge-base store split into vfs_tickets.py and vfs_ancestors.py (-); Dec 8 (was 1128): +29, the configuration gate on every vfs write (by path), baggage on queued writes, mutations emitted in order, a bulk write checked whole before staging; Dec 7 (was 1119): +9, queued writes carry their origin to their hooks; Nov 18 (was 1117): +2 lines in the 0.11 hardening; Nov 11: the three-way merge moved to akasa/merge.py
    "akasa/akasa/extension.py": 995,  # Dec 19 (was 985): +10, akasa 0.16's ctx.resolve_path guesses nothing (real_path=, one entry point), shipped in the bridge cut's release train; Dec 8 (was 945): +1, a refusal raised inside a handler is 403 over HTTP; +4, each method keeps its own request schema; +12, a machine's write fields are refused rather than dropped on a read, and each method keeps its own path parameters; +23, the audience check fails closed (HEAD, unknown methods), audience declarations are validated, ctx.call runs the method it checked, and a machine's arguments go to the method it may call; Dec 7 (was 922): +23, per-method audience and the one machine-callable check (the security extension moved to akasa/security.py)
    "akasa/akasa/workers/__init__.py": 1222,  # Dec 8 (was 1216): +6, job arguments must be an object, public coalesces apart; Dec 7 (was 1200): +16, deferred jobs run as 'scheduled', coalescing keeps origin classes apart, chains keep their origin
    "sutram/sutram/js/offline.js": 1058,  # Nov 18 (was 1018): adapter routing and bounded shell sync; split the app-shell vault into its own module
}

_CROSS_MODULE_PRIVATE_REFS = None


def _cross_module_private_refs() -> set:
    """
    Underscore names that some module imports by name (`from x import _helper`) or reaches as an
    attribute (`mod._helper`) anywhere in the backend or tests. DEAD_PRIVATE_HELPER_BAN only sees one
    file at a time, so without this a helper used from another module looks dead.
    """
    global _CROSS_MODULE_PRIVATE_REFS
    if _CROSS_MODULE_PRIVATE_REFS is None:
        refs = set()
        for root in (BACKEND_DIR, PROJECT_ROOT / "tests"):
            for py_path in collect_unique_files([root], [".py"]):
                try:
                    tree = ast.parse(Path(py_path).read_text(encoding="utf-8"))
                except (OSError, SyntaxError, UnicodeDecodeError):
                    continue
                for n in ast.walk(tree):
                    if isinstance(n, ast.ImportFrom):
                        refs.update(a.name for a in n.names if a.name.startswith("_"))
                    elif isinstance(n, ast.Attribute) and n.attr.startswith("_"):
                        refs.add(n.attr)
        _CROSS_MODULE_PRIVATE_REFS = refs
    return _CROSS_MODULE_PRIVATE_REFS


def _package_scope_of_rel_path(rel_posix: str) -> str:
    """Returns the logical package boundary ('insetu.core.<pkg>' or 'insetu.extensions.<ext>') for a file path."""
    clean = str(rel_posix or "").replace("\\", "/").lstrip("/")
    parts = [p for p in clean.split("/") if p]
    if "insetu" in parts:
        idx = parts.index("insetu")
        sub = parts[idx:]
        if len(sub) >= 4 and sub[1] in ("core", "extensions"):
            return f"insetu.{sub[1]}.{sub[2]}"
        if len(sub) >= 3 and sub[1] == "core":
            return "insetu.core"
    return ""


def _package_scope_of_module(module_name: str) -> str:
    """Returns the logical package boundary ('insetu.core.<pkg>' or 'insetu.extensions.<ext>') for a dotted module name."""
    parts = [p for p in str(module_name or "").split(".") if p]
    if len(parts) >= 3 and parts[0] == "insetu" and parts[1] in ("core", "extensions"):
        return f"insetu.{parts[1]}.{parts[2]}"
    if len(parts) >= 2 and parts[0] == "insetu" and parts[1] == "core":
        return "insetu.core"
    return ""


DIRECT_WRITERS_SEEN: set = set()  # declared direct writers seen writing in this sweep (DIRECT_WRITER_STALE)
# The agent database's tables that only session_ledger.py reads and writes.
SESSION_TABLES = ("chat_sessions", "chat_messages", "session_json_quarantine", "waiting_prompts")

_IO_MODULES = ("os", "shutil", "io", "codecs", "tarfile", "gzip", "bz2", "lzma", "zipfile")
_MODE_SECOND = frozenset(["io.open", "codecs.open", "io.FileIO", "tarfile.open", "tarfile.TarFile", "gzip.open", "gzip.GzipFile", "bz2.open",
                          "bz2.BZ2File", "lzma.open", "lzma.LZMAFile", "zipfile.ZipFile", "zipfile.PyZipFile"])
_MODE_TEXT = re.compile(r"^[rwxabtU+]{1,4}$")  # what a mode looks like, as opposed to a name or a URL
_MEMORY_BUFFERS = {"BytesIO", "StringIO", "SpooledTemporaryFile", "TemporaryFile"}
_READ_FLAGS = {"O_RDONLY", "O_CLOEXEC", "O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK", "O_BINARY", "O_NOCTTY", "O_NOATIME"}
_DIRECT_WRITE_CALLS = frozenset(
    [f"os.{n}" for n in ("rename", "renames", "replace", "unlink", "remove", "removedirs", "rmdir", "symlink", "link", "truncate", "open", "mkfifo")]
    + [f"shutil.{n}" for n in ("copy", "copy2", "copyfile", "copytree", "copymode", "copystat", "move", "rmtree", "unpack_archive", "make_archive")])


class BackendFitnessVisitor(ast.NodeVisitor):
    def __init__(self, filepath, filename, is_test=False):
        self.filepath = filepath
        self.filename = filename
        self.is_test = is_test or "tests" in self.filepath.parts or self.filename.startswith("test_")
        self.is_ext_module = "extensions" in self.filepath.parts
        self.is_ext_engine = self.filename.startswith("engine_") and self.is_ext_module
        self.is_tier2 = not self.is_ext_module and self.filename not in ("cli.py", "app.py") and not self.is_test
        try:
            self.rel_posix = Path(filepath).resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
        except ValueError:
            self.rel_posix = Path(filepath).as_posix()
        self.is_membrane_whitelisted = any(self.rel_posix.endswith(w) for w in AKASA_MEMBRANE_WHITELIST)
        self.is_declared_writer = self.rel_posix in DECLARED_DIRECT_WRITERS
        self._io_module_aliases = {m: m for m in _IO_MODULES}
        self._io_name_aliases: dict = {}
        self._buffer_names: set = set()
        self.has_save_json = False
        self.has_cache_clear = False
        self.top_level_imports = set()
        self.route_function_names = set()
        self.current_function_name = None
        self.selection_item_vars = set()
        # Sub-field definitions nested in a setting (repeater item_schema, record fields) inherit their
        # parent's scope, so SETTINGS_SCOPE_MANDATE only applies to top-level setting fields.
        self.nested_setting_field_ids = set()
        self._nested_str_expr_ids = set()
        self._docstring_constant_ids = set()
        self._agent_db_aliases = set()
        self._uri_class_aliases = {"InSetuURI"}

    @staticmethod
    def _is_agent_db_expr(expr: ast.AST) -> bool:
        """True when `expr` is `ctx.db`, `ctx.get_db('agent')`, or `_agent_db(ctx)`."""
        if (
            isinstance(expr, ast.Attribute)
            and expr.attr == "db"
            and isinstance(expr.value, ast.Name)
            and expr.value.id == "ctx"
        ):
            return True
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "_agent_db"
        ):
            return True
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Attribute)
            and expr.func.attr == "get_db"
            and isinstance(expr.func.value, ast.Name)
            and expr.func.value.id == "ctx"
            and expr.args
            and isinstance(expr.args[0], ast.Constant)
            and expr.args[0].value == "agent"
        ):
            return True
        return False

    @classmethod
    def _collect_agent_db_aliases(cls, scope_node: ast.AST) -> set:
        """Collects local variable names assigned from `ctx.db` or `ctx.get_db('agent')` within `scope_node`."""
        aliases = set()
        for child in ast.walk(scope_node):
            if isinstance(child, ast.Assign) and cls._is_agent_db_expr(child.value):
                for tgt in child.targets:
                    if isinstance(tgt, ast.Name):
                        aliases.add(tgt.id)
            elif isinstance(child, ast.AnnAssign) and child.value is not None and cls._is_agent_db_expr(child.value):
                if isinstance(child.target, ast.Name):
                    aliases.add(child.target.id)
        return aliases

    @staticmethod
    def _extract_static_string_expr(node: ast.AST) -> str:
        """Flattens plain string constants, f-strings, and string '+' concatenations into static text for SQL write scanning."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            return "".join(
                part.value for part in node.values
                if isinstance(part, ast.Constant) and isinstance(part.value, str)
            )
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return (
                BackendFitnessVisitor._extract_static_string_expr(node.left)
                + BackendFitnessVisitor._extract_static_string_expr(node.right)
            )
        return ""

    def _check_session_table_sql_write(self, node: ast.AST) -> None:
        """Flags SQL writes to SESSION_TABLES outside session_ledger.py."""
        if self.is_test or self.filename in ("session_ledger.py", "rules_python.py"):
            return
        if id(node) in self._nested_str_expr_ids or id(node) in self._docstring_constant_ids:
            return
        text = self._extract_static_string_expr(node)
        if not text:
            return
        if re.search(
            r'\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+["`\[]?(?:' + '|'.join(SESSION_TABLES) + r')\b',
            text,
            re.IGNORECASE,
        ):
            report_violation(
                "SESSION_TABLE_SINGLE_WRITER",
                self.filepath,
                getattr(node, "lineno", 1),
                f"SQL write to {'/'.join(SESSION_TABLES)} outside session_ledger.py is banned. Route all session table mutations through session_ledger.py writers.",
            )

    def _check_llm_telemetry_sql(self, node: ast.AST) -> None:
        """Flags SQL on llm_telemetry, reads and writes, outside the llm domain (engine_llm.py and llm_telemetry.py)."""
        if self.is_test or self.filename in ("engine_llm.py", "llm_telemetry.py", "rules_python.py"):
            return
        if id(node) in self._nested_str_expr_ids or id(node) in self._docstring_constant_ids:
            return
        text = self._extract_static_string_expr(node)
        if text and re.search(
            r'(?:\bSELECT\b[\s\S]*?\b(?:FROM|JOIN)|\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO))'
            r'\s+["`\[]?llm_telemetry\b',
            text,
            re.IGNORECASE,
        ):
            report_violation(
                "TELEMETRY_DB_DOMAIN_ISOLATION",
                self.filepath,
                getattr(node, "lineno", 0),
                "SQL on 'llm_telemetry' outside engine_llm.py / llm_telemetry.py is banned, reads included. Write through "
                "record_llm_call_telemetry(); read through select_session_llm_calls() or select_turn_llm_calls().",
            )

    def _check_session_table_sql_read(self, node: ast.AST) -> None:
        """Flags direct SQL SELECT reads from SESSION_TABLES outside session_ledger.py."""
        if self.is_test or self.filename in ("session_ledger.py", "rules_python.py"):
            return
        if id(node) in self._nested_str_expr_ids or id(node) in self._docstring_constant_ids:
            return
        text = self._extract_static_string_expr(node)
        if not text:
            return
        if re.search(
            r'\bSELECT\b[\s\S]*?\b(?:FROM|JOIN)\s+["`\[]?(?:' + '|'.join(SESSION_TABLES) + r')\b',
            text,
            re.IGNORECASE,
        ):
            report_violation(
                "SESSION_TABLE_SINGLE_READER",
                self.filepath,
                getattr(node, "lineno", 1),
                f"Direct SELECT read of {'/'.join(SESSION_TABLES)} outside session_ledger.py is banned. Route all session table reads through session_ledger.py readers so superseded rows are filtered consistently.",
            )

    @staticmethod
    def _is_selection_iterable(iter_node) -> bool:
        """True when a loop/comprehension iterable represents a raw UI selection list (items, selection, selected_items)."""
        selection_names = ("items", "selection", "selected_items")
        if isinstance(iter_node, ast.Name):
            return iter_node.id in selection_names
        if isinstance(iter_node, ast.BoolOp):
            return any(BackendFitnessVisitor._is_selection_iterable(v) for v in iter_node.values)
        if isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Attribute):
            if iter_node.func.attr == "get" and iter_node.args and isinstance(iter_node.args[0], ast.Constant):
                return iter_node.args[0].value in selection_names
        if isinstance(iter_node, ast.Subscript) and isinstance(iter_node.slice, ast.Constant):
            return iter_node.slice.value in selection_names
        return False

    def _collect_selection_loop_vars(self, scope_node) -> set:
        """Collects loop target variable names bound to selection iterables within scope_node."""
        vars_found = set()
        for child in ast.walk(scope_node):
            if isinstance(child, (ast.For, ast.AsyncFor)) and isinstance(child.target, ast.Name):
                if self._is_selection_iterable(child.iter):
                    vars_found.add(child.target.id)
            elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                for gen in child.generators:
                    if isinstance(gen.target, ast.Name) and self._is_selection_iterable(gen.iter):
                        vars_found.add(gen.target.id)
        return vars_found

    def _mark_nested_setting_fields(self, list_node):
        if isinstance(list_node, ast.List):
            for elt in list_node.elts:
                if isinstance(elt, ast.Dict):
                    self.nested_setting_field_ids.add(id(elt))

    def visit_Module(self, node):
        self._docstring_constant_ids = _collect_docstring_constant_ids(node)
        # Pre-pass: sub-schemas defined as named module constants and referenced by item_schema/fields.
        subschema_names = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if isinstance(k, ast.Constant) and k.value in SETTING_SUBSCHEMA_KEYS and isinstance(v, ast.Name):
                        subschema_names.add(v.id)
        for stmt in node.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                if any(isinstance(t, ast.Name) and t.id in subschema_names for t in targets):
                    self._mark_nested_setting_fields(stmt.value)
        for n in ast.walk(node):
            if isinstance(n, ast.FunctionDef):
                for dec in n.decorator_list:
                    if (
                        isinstance(dec, ast.Call)
                        and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr == "route"
                        and isinstance(dec.func.value, ast.Name)
                        and dec.func.value.id != "app"
                    ):
                        self.route_function_names.add(n.name)
        if not self.is_test:
            referenced_names = {
                n.id for n in ast.walk(node)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
            }
            for stmt in node.body:
                if (
                    isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and stmt.name.startswith("_")
                    and not stmt.name.startswith("__")
                    and not stmt.decorator_list
                    and stmt.name not in referenced_names
                    and stmt.name not in _cross_module_private_refs()
                ):
                    report_violation(
                        "DEAD_PRIVATE_HELPER_BAN",
                        self.filepath,
                        stmt.lineno,
                        f"Unused private helper function '{stmt.name}()' is referenced nowhere in the backend or tests. Remove dead code or export it publicly."
                    )
        for stmt in node.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                for t in targets:
                    if isinstance(t, ast.Name) and t.id == "_BUILTIN_ROUTINES":
                        report_violation(
                            "HARDCODED_BUILTIN_ROUTINES_BAN",
                            self.filepath,
                            stmt.lineno,
                            "Hardcoded '_BUILTIN_ROUTINES' dictionary in Python is banned. All built-in routines must live as read-only Markdown-as-Code files in '<module>/routines/*.md'."
                        )
                    is_dict_init = isinstance(stmt.value, ast.Dict) or (
                        isinstance(stmt.value, ast.Call)
                        and isinstance(stmt.value.func, ast.Name)
                        and stmt.value.func.id in ("OrderedDict", "dict")
                    )
                    if (
                        not self.is_test
                        and isinstance(t, ast.Name)
                        and (t.id.endswith("_CACHE_LOCK") or (t.id.endswith("_CACHE") and is_dict_init))
                    ):
                        report_violation(
                            "BESPOKE_MODULE_CACHE_BAN",
                            self.filepath,
                            stmt.lineno,
                            f"Bespoke module-level cache primitive '{t.id}' is banned. Use 'BoundedCache' or '@thread_safe_cache' from 'insetu.core.sdk' / 'insetu.core.utils_core' so caches are bounded and auto-purged on reset_state()."
                        )
                    # Legacy Pattern Detector: Catch and remove duplicate JS symbol regexes outside insetu/core/languages/
                    if (
                        not self.is_test
                        and "languages" not in self.filepath.parts
                        and isinstance(t, ast.Name)
                        and t.id in ("_JS_SYMBOL_RE", "_RUST_FN_RE", "_RUST_TYPE_RE")
                    ):
                        report_violation(
                            "DUPLICATE_LANGUAGE_AST_HELPER_BAN",
                            self.filepath,
                            stmt.lineno,
                            f"Legacy duplicate language regex '{t.id}' detected outside 'insetu/core/languages/'. Remove it and delegate to 'insetu.core/languages'."
                        )
                    if (
                        not self.is_test
                        and any(seg in str(self.filepath).replace("\\", "/") for seg in ("/core/gather/", "/core/agent/"))
                        and isinstance(t, ast.Name)
                        and ("STOPWORDS" in t.id.upper() or "SECTION_NUM" in t.id.upper())
                    ):
                        report_violation(
                            "PROSE_HEURISTIC_BAN",
                            self.filepath,
                            stmt.lineno,
                            f"Natural-language stopword/section heuristic '{t.id}' in '{self.filename}' violates Input-Format & Prose-Structure Agnosticism. Delegate semantic text interpretation to declarative LLM nodes or BaseLanguageProvider."
                        )
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    self.top_level_imports.add(alias.asname or alias.name)
                    if not self.is_test and self.filename == "envelope.py" and alias.name.startswith(("insetu.core.gather", "insetu.core.bridge")):
                        report_violation(
                            "ENVELOPE_ZERO_GATHER_IO_BAN",
                            self.filepath,
                            stmt.lineno,
                            f"RoutineEnvelope (envelope.py) must remain a pure zero-I/O state container and cannot import '{alias.name}'.",
                        )
            elif isinstance(stmt, ast.ImportFrom):
                module = stmt.module or ""
                if not self.is_test and self.filename == "envelope.py" and module.startswith(("insetu.core.gather", "insetu.core.bridge")):
                    report_violation(
                        "ENVELOPE_ZERO_GATHER_IO_BAN",
                        self.filepath,
                        stmt.lineno,
                        f"RoutineEnvelope (envelope.py) must remain a pure zero-I/O state container and cannot import from '{module}'.",
                    )
                for alias in stmt.names:
                    self.top_level_imports.add(f"{module}.{alias.name}" if module else alias.name)
                    self.top_level_imports.add(alias.asname or alias.name)

        # UNDEFINED_TYPE_ANNOTATION_BAN & UNDEFINED_SYMBOL_CALL_BAN: Verify that all identifiers
        # referenced in type annotations or called as bare functions are bound in module/local scope.
        bound_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__", "__annotations__"}
        for n in ast.walk(node):
            if isinstance(n, ast.Import):
                for alias in n.names:
                    bound_names.add((alias.asname or alias.name).split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                for alias in n.names:
                    bound_names.add(alias.asname or alias.name)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound_names.add(n.name)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                bound_names.add(n.id)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                bound_names.add(n.name)
            elif isinstance(n, ast.arg):
                bound_names.add(n.arg)

        for n in ast.walk(node):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id not in bound_names:
                report_violation(
                    "UNDEFINED_SYMBOL_CALL_BAN",
                    self.filepath,
                    n.lineno,
                    f"Call to undefined or unimported symbol '{n.func.id}()'. Ensure imports and renames are updated across all callers."
                )

        annotation_exprs = []
        for n in ast.walk(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if n.returns:
                    annotation_exprs.append((n.lineno, n.returns))
                for a in (
                    list(n.args.posonlyargs)
                    + list(n.args.args)
                    + list(n.args.kwonlyargs)
                    + ([n.args.vararg] if n.args.vararg else [])
                    + ([n.args.kwarg] if n.args.kwarg else [])
                ):
                    if a and a.annotation:
                        annotation_exprs.append((a.lineno, a.annotation))
            elif isinstance(n, ast.AnnAssign) and n.annotation:
                annotation_exprs.append((n.lineno, n.annotation))

        for ann_lineno, ann_node in annotation_exprs:
            for sub in ast.walk(ann_node):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id not in bound_names:
                    report_violation(
                        "UNDEFINED_TYPE_ANNOTATION_BAN",
                        self.filepath,
                        ann_lineno,
                        f"Unimported or undefined symbol '{sub.id}' referenced in type annotation. Import '{sub.id}' at the top of the file."
                    )

        self.generic_visit(node)

    def visit_Dict(self, node):
        dict_keys = {}
        for k, v in zip(node.keys, node.values):
            if k and isinstance(k, ast.Constant) and isinstance(k.value, str):
                dict_keys[k.value] = v
        if self.is_test:
            self.generic_visit(node)
            return

        # A setting field's list-valued entries (item_schema, fields, columns...) hold sub-fields, never
        # top-level settings. 'default' and 'options' hold data, not schema, and are left alone.
        if 'id' in dict_keys and 'type' in dict_keys:
            for key_name, value_node in dict_keys.items():
                if key_name not in ('default', 'options'):
                    self._mark_nested_setting_fields(value_node)

        for uri_key in ('out_file',):
            if uri_key in dict_keys and isinstance(dict_keys[uri_key], ast.Constant) and isinstance(dict_keys[uri_key].value, str):
                val = dict_keys[uri_key].value
                if val and "://" not in val:
                    report_violation(
                        "CANONICAL_OUT_FILE_URI_MANDATE",
                        self.filepath,
                        node.lineno,
                        f"Dictionary key '{uri_key}' contains non-canonical path '{val}'. Must include explicit scheme:// prefix (e.g. 'ctx://contexts/...')."
                    )

        if 'id' in dict_keys and isinstance(dict_keys['id'], ast.Constant) and isinstance(dict_keys['id'].value, str):
            setting_id = dict_keys['id'].value.lower()

            sensitive_keywords = ['api_key', 'secret', 'password', 'token']
            if any(kw in setting_id for kw in sensitive_keywords):
                secure_val = dict_keys.get('secure')
                is_secure = isinstance(secure_val, ast.Constant) and secure_val.value is True

                if not is_secure:
                    report_violation(
                        "SENSITIVE_SETTING_SECURE_MANDATE",
                        self.filepath,
                        node.lineno,
                        f"Setting field '{setting_id}' contains sensitive keywords but is missing 'secure': True."
                    )
            # Hierarchical Scope Enforcement (includes 'type': 'hidden' settings)
            setting_type_node = dict_keys.get('type')
            is_setting_schema = ('label' in dict_keys and 'type' in dict_keys) or (
                isinstance(setting_type_node, ast.Constant)
                and setting_type_node.value == 'hidden'
                and ('default' in dict_keys or 'scope' in dict_keys)
            )
            if is_setting_schema and id(node) not in self.nested_setting_field_ids:
                if 'scope' not in dict_keys:
                    report_violation(
                        "SETTINGS_SCOPE_MANDATE",
                        self.filepath,
                        node.lineno,
                        f"Setting field '{setting_id}' is missing the mandatory 'scope' parameter ('daemon', 'workspace', or 'repo')."
                    )
                else:
                    scope_node = dict_keys['scope']
                    if not (isinstance(scope_node, ast.Constant) and scope_node.value in ('daemon', 'workspace', 'repo')):
                        report_violation(
                            "INVALID_SETTINGS_SCOPE",
                            self.filepath,
                            node.lineno,
                            f"Setting field '{setting_id}' has an invalid 'scope'. Must be 'daemon', 'workspace', or 'repo'."
                        )

        self.generic_visit(node)
    def visit_Subscript(self, node):
        if (
            not self.is_test
            and isinstance(node.ctx, ast.Store)
            and isinstance(node.slice, ast.Constant)
            and node.slice.value in ("_ledger_search", "_ledger_replace")
        ):
            report_violation(
                "PATCH_PAYLOAD_MUTATION_BAN",
                self.filepath,
                node.lineno,
                f"Mutating '{node.slice.value}' on a parsed patch block violates the Yomama Bridge Patch Payload Immutability invariant. Record transitions in file_transitions instead."
            )
        if self.filename not in ('extension.py', 'engine_hooks.py', 'engine_gather.py', 'utils_core.py', 'engine_fs.py'):
            if isinstance(node.value, ast.Name) and node.value.id in self.selection_item_vars:
                if isinstance(node.slice, ast.Constant) and node.slice.value in ('filepath', 'folderpath'):
                    report_violation("SELECTION_EXPANSION_MANDATE", self.filepath, node.lineno, "Manual selection parsing detected. You must use ctx.expand_selection(items) instead to prevent polymorphic chunking bugs.")
        # AkasaURI Migration Guardrails
        if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and node.value.func.attr == 'split':
            if len(node.value.args) > 0 and isinstance(node.value.args[0], ast.Constant) and node.value.args[0].value == '/':
                is_neg_one = isinstance(node.slice, ast.UnaryOp) and isinstance(node.slice.op, ast.USub) and isinstance(node.slice.operand, ast.Constant) and node.slice.operand.value == 1
                is_zero = isinstance(node.slice, ast.Constant) and node.slice.value == 0
                if self.filename not in ("fallback_bridge.py", "vfs.py", "uri.py") and not self.is_test:
                    if is_neg_one:
                        report_violation("URI_BASENAME_MANDATE", self.filepath, node.lineno, "Manual path splitting ([-1]) detected. Use InSetuURI(path).basename instead.")
                    elif is_zero:
                        report_violation("URI_VOLUME_MANDATE", self.filepath, node.lineno, "Manual path splitting ([0]) detected. Use InSetuURI(path).volume or .repo instead.")

        self.generic_visit(node)
    def _check_child_env_and_fetch(self, node):
        func = node.func
        environ_ref = lambda n: isinstance(n, ast.Attribute) and n.attr == "environ" and isinstance(n.value, ast.Name) and n.value.id == "os"
        copies_environ = (
            (isinstance(func, ast.Attribute) and func.attr == "copy" and environ_ref(func.value))
            or (isinstance(func, ast.Name) and func.id == "dict" and node.args and environ_ref(node.args[0]))
        )
        if copies_environ and self.rel_posix not in CHILD_ENV_BUILDER_FILES:
            report_violation(
                "CHILD_ENV_MANDATE",
                self.filepath,
                node.lineno,
                "Copy of os.environ for a child process. Use child_env('shell' | 'tool' | 'repo_code', ...) from insetu.core.utils_core, which decides what the child may inherit (S3)."
            )
        is_urlopen = (isinstance(func, ast.Attribute) and func.attr == "urlopen") or (isinstance(func, ast.Name) and func.id == "urlopen")
        if is_urlopen and self.rel_posix not in RAW_URLOPEN_REVIEWED:
            report_violation(
                "OUTBOUND_FETCH_MANDATE",
                self.filepath,
                node.lineno,
                "Raw urlopen(). Use fetch_url() from insetu.core.utils_core, which enforces schemes, timeouts, size caps and the private-address policy (S4)."
            )

    def _check_protected_write_homes(self, node):
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else None)
        homes = PROTECTED_WRITE_HOMES.get(name)
        if homes is not None and self.rel_posix not in homes:
            report_violation(
                "PROTECTED_WRITE_CHOKEPOINT",
                self.filepath,
                node.lineno,
                f"{name}() outside {', '.join(sorted(homes))}. A change to a protected file goes through the pending-change flow in insetu/core/protected_changes.py, where a person confirms it (S8)."
            )

    def _check_llm_call_origin(self, node):
        """LLM_CALL_ORIGIN_MANDATE: every llm.complete, llm.decide, and direct record_llm_call_telemetry call must pass a named origin constant (Name, Attribute, or f-string with constant prefix)."""
        if self.is_test or self.filename in ("rules_python.py", "llm_telemetry.py"):
            return
        is_gateway_call = (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "call"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value in ("llm.complete", "llm.decide")
        )
        is_direct_record = (
            self.filename != "engine_llm.py"
            and (
                (isinstance(node.func, ast.Name) and node.func.id == "record_llm_call_telemetry")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "record_llm_call_telemetry")
            )
        )
        if not (is_gateway_call or is_direct_record):
            return
        if is_gateway_call and self.filename == "engine_llm.py" and self.current_function_name == "api_llm_decide":
            return
        caller_kw = next((kw for kw in node.keywords if kw.arg == "caller_tag"), None)
        if caller_kw is None:
            report_violation(
                "LLM_CALL_ORIGIN_MANDATE",
                self.filepath,
                node.lineno,
                "LLM gateway/telemetry call is missing an explicit 'caller_tag' keyword referencing a named origin constant.",
            )
            return
        def _is_upper_const(expr: ast.AST) -> bool:
            sym = expr.id if isinstance(expr, ast.Name) else (expr.attr if isinstance(expr, ast.Attribute) else "")
            return bool(sym and re.fullmatch(r'[A-Z][A-Z0-9_]*', sym))

        val = caller_kw.value
        is_const_ref = _is_upper_const(val)
        is_const_prefix_fstr = (
            isinstance(val, ast.JoinedStr)
            and bool(val.values)
            and isinstance(val.values[0], ast.FormattedValue)
            and _is_upper_const(val.values[0].value)
        )
        if not (is_const_ref or is_const_prefix_fstr):
            report_violation(
                "LLM_CALL_ORIGIN_MANDATE",
                self.filepath,
                node.lineno,
                "LLM 'caller_tag' must be a named origin constant (Name, Attribute, or f-string with a constant prefix), never a bare string literal.",
            )

    def _declared_writer(self) -> bool:
        """Whether this file is a declared direct writer (DECLARED_DIRECT_WRITERS); records that it used the entry."""
        if self.is_declared_writer:
            DIRECT_WRITERS_SEEN.add(self.rel_posix)
        return self.is_declared_writer

    def _check_direct_write(self, node):
        """DIRECT_WRITE_BAN (write rules §4, round 4): any direct write outside the declared writers, whatever it is
        imported as. os and shutil writers, os.open unless only for reading, io/codecs/tarfile/gzip/bz2/lzma opens and
        ZipFile/FileIO for writing, builtin open with a mode the sweep can't read, Path.open for writing (bound or not),
        touch/symlink_to/hardlink_to/rename, one-argument replace (Path.replace; str.replace takes two), extractall
        and akasa's atomic writers. Forms the older checks below report as written stay theirs. Not caught: a writer
        reached by getattr or through a variable, and folders made (mkdir) or temp files placed (mkstemp(dir=))."""
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
        owner = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ""
        module = self._io_module_aliases.get(owner, "")
        canon = self._io_name_aliases.get(name, "") if isinstance(func, ast.Name) else (f"{module}.{name}" if module else "")
        builtin_open = isinstance(func, ast.Name) and name == "open" and not canon
        unbound_path_open = owner == "Path" and name == "open"  # Path.open(p, mode)
        path_open = isinstance(func, ast.Attribute) and not module and name == "open" and not unbound_path_open
        mode_at = 1 if (canon in _MODE_SECOND or builtin_open or unbound_path_open) else (0 if path_open else None)
        mode = node.args[mode_at] if mode_at is not None and len(node.args) > mode_at else None
        if path_open and not (isinstance(mode, ast.Constant) and _MODE_TEXT.match(str(mode.value))):
            mode = None  # x.open('data.json') or opener.open(request): an argument, not a mode
        mode = next((k.value for k in node.keywords if k.arg == "mode"), mode) if mode_at is not None else None
        target = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("file", "filename", "name")), None)
        if canon in _MODE_SECOND and (target is None or (isinstance(target, ast.Name) and target.id in self._buffer_names)
                                      or (isinstance(target, ast.Call) and getattr(target.func, "attr", getattr(target.func, "id", "")) in _MEMORY_BUFFERS)):
            mode = None  # into a BytesIO, a spooled temp file or a fileobj: nothing reaches a named file
        mode_kind = re.split(r"[:|]", str(mode.value))[0] if isinstance(mode, ast.Constant) else ""  # 'r:xz' reads
        writes_mode = mode is not None and (not isinstance(mode, ast.Constant) or any(m in mode_kind for m in "wax+"))
        older = (owner == "os" and name in ("remove", "rmdir")) or (owner == "shutil" and name in ("move", "rmtree"))
        flags = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "flags"), None)
        flag_names = [n.attr if isinstance(n, ast.Attribute) else n.id for n in ast.walk(flags) if isinstance(n, (ast.Attribute, ast.Name))] if flags is not None else []
        reads_only = (canon == "os.open" and bool(set(flag_names) - {"os"}) and set(flag_names) - {"os"} <= _READ_FLAGS
                      and all(isinstance(n, (ast.Attribute, ast.Name, ast.BinOp, ast.BitOr, ast.Load)) for n in ast.walk(flags)))
        hit = (name in ("atomic_write_text", "atomic_write_bytes")
               or (canon in _DIRECT_WRITE_CALLS and not older and not reads_only)
               or (canon in _MODE_SECOND and writes_mode)
               or (builtin_open and mode is not None and not isinstance(mode, ast.Constant))
               or ((path_open or unbound_path_open) and writes_mode)
               or (isinstance(func, ast.Attribute) and not module and (
                   name in ("rename", "touch", "symlink_to", "hardlink_to", "extractall")
                   or (name == "replace" and (owner == "Path" or (len(node.args) == 1 and not node.keywords))))))
        if hit and not self._declared_writer():
            report_violation("DIRECT_WRITE_BAN", self.filepath, node.lineno,
                             f"Direct write '{canon or name}' outside the declared writers. Write through the VFS, or declare the writer in DECLARED_DIRECT_WRITERS with why.")

    def _track_io_import(self, node):
        """Remembers what os, shutil, io and codecs (and their writers) are called here, for DIRECT_WRITE_BAN."""
        for alias in node.names:
            if isinstance(node, ast.Import) and alias.name in _IO_MODULES:
                self._io_module_aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.ImportFrom) and node.module in _IO_MODULES:
                self._io_name_aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"

    def visit_Call(self, node):
        if not self.is_test:
            self._check_direct_write(node)
        if not self.is_test:
            self._check_child_env_and_fetch(node)
            self._check_protected_write_homes(node)
            self._check_llm_call_origin(node)
            # SESSION_COMMIT_SINGLE_OWNER: agent DB commits are banned in engine_agent.py, plan_ledger.py, turn_settlement.py, session_housekeeping.py, session_views.py, session_heal.py, session_rewind.py, session_turns.py, prompt_entry.py, and session_ledger.py outside session_transaction()
            if (
                self.filename in ("engine_agent.py", "plan_ledger.py", "turn_settlement.py", "session_housekeeping.py", "session_views.py", "session_heal.py", "session_rewind.py", "session_turns.py", "prompt_entry.py", "session_ledger.py")
                and not (self.filename == "session_ledger.py" and self.current_function_name == "session_transaction")
                and isinstance(node.func, ast.Attribute)
                # The ctx.db wrapper's delete/update/insert_or_replace commit internally, so they count as commits.
                and node.func.attr in ("commit", "delete", "update", "insert_or_replace")
                and (
                    self._is_agent_db_expr(node.func.value)
                    or (isinstance(node.func.value, ast.Name) and node.func.value.id in self._agent_db_aliases)
                )
            ):
                report_violation(
                    "SESSION_COMMIT_SINGLE_OWNER",
                    self.filepath,
                    node.lineno,
                    f"Agent DB .{node.func.attr}() in '{self.filename}' commits (the ctx.db wrapper's delete/update/insert_or_replace commit internally). All agent DB commits are owned by session_ledger.session_transaction(); write with ctx.db.execute() inside it.",
                )
            # SESSION_TABLE_SINGLE_WRITER: ctx.db / aliased db / ctx.get_db('agent') wrapper writes targeting SESSION_TABLES
            if (
                self.filename not in ("session_ledger.py", "rules_python.py")
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("insert_or_replace", "delete", "update")
                and (
                    (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "db")
                    or self._is_agent_db_expr(node.func.value)
                    or (isinstance(node.func.value, ast.Name) and node.func.value.id in self._agent_db_aliases)
                )
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value in SESSION_TABLES
            ):
                report_violation(
                    "SESSION_TABLE_SINGLE_WRITER",
                    self.filepath,
                    node.lineno,
                    f"Direct agent DB .{node.func.attr}('{node.args[0].value}', ...) outside session_ledger.py is banned. Route through session_ledger.py writers.",
                )
            # SESSION_TABLE_SINGLE_READER: ctx.db / aliased db / ctx.get_db('agent') wrapper reads targeting SESSION_TABLES
            if (
                self.filename not in ("session_ledger.py", "rules_python.py")
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("get_by_id", "get_all")
                and (
                    (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "db")
                    or self._is_agent_db_expr(node.func.value)
                    or (isinstance(node.func.value, ast.Name) and node.func.value.id in self._agent_db_aliases)
                )
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value in SESSION_TABLES
            ):
                report_violation(
                    "SESSION_TABLE_SINGLE_READER",
                    self.filepath,
                    node.lineno,
                    f"Direct agent DB .{node.func.attr}('{node.args[0].value}', ...) outside session_ledger.py is banned. Route through session_ledger.py readers.",
                )
            if (
                "bridge" in self.filepath.parts
                and self.filename not in ("bridge_window.py", "bridge_fuzzy.py", "bridge_sandwich.py")
                and (
                    (isinstance(node.func, ast.Attribute) and node.func.attr == "SequenceMatcher")
                    or (isinstance(node.func, ast.Name) and node.func.id == "SequenceMatcher")
                )
            ):
                report_violation(
                    "SINGLE_WINDOW_LOCATOR_MANDATE",
                    self.filepath,
                    node.lineno,
                    "Raw difflib.SequenceMatcher() in insetu/core/bridge/ outside bridge_window.py / bridge_fuzzy.py is banned. Delegate to locate_closest_window() in bridge_window.py so indentation differences never blind anchor windowing."
                )
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if any(m in arg.value for m in ('manifest.json', 'manifest_cache.json')):
                    report_violation(
                        "MANIFEST_FILE_IO_BAN",
                        self.filepath,
                        node.lineno,
                        f"Direct file I/O on legacy '{arg.value}' detected. Use vfs_index.db, ctx.save_manifest, or request_manifest instead."
                    )
        if not self.is_test and isinstance(node.func, ast.Name) and node.func.id in self.route_function_names:
            report_violation(
                "DIRECT_ROUTE_FUNCTION_CALL_BAN",
                self.filepath,
                node.lineno,
                f"Direct Python call to @route-decorated function '{node.func.id}()' is banned because @route wraps functions for Flask HTTP transport. Invoke via 'ctx.call(\"<ext>.<action>\", ...)' instead."
            )
        if isinstance(node.func, ast.Name) and node.func.id == 'save_json_config':
            self.has_save_json = True
        if isinstance(node.func, ast.Name) and node.func.id == 'ExtensionContext':
            if ('core' in self.filepath.parts or 'extensions' in self.filepath.parts) and self.filename != 'extension.py':
                report_violation(
                    "EXTENSION_CONTEXT_ACCESSOR_MANDATE",
                    self.filepath,
                    node.lineno,
                    "Direct ExtensionContext(...) instantiation detected in core/extension module. Use bp.get_context(workspace_id) instead."
                )
        if not self.is_test and self.filename in ("engine_agent.py", "orchestrator.py"):
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("save", "delete", "move", "bulk")
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "vfs"
            ) or (
                isinstance(node.func, ast.Name)
                and node.func.id in ("execute_vfs_save", "execute_vfs_delete", "execute_vfs_move", "execute_vfs_bulk")
            ):
                allowed_agent_crud_fns = {
                    "_handle_routine_response_pre_save",
                    "_persist_turn_plan_artifact",
                    "_persist_routine_response",
                    "api_save_routine",
                    "api_delete_routine",
                    "api_ensure_plan_file",
                }
                if self.current_function_name not in allowed_agent_crud_fns:
                    report_violation(
                        "YOMAMA_PATCH_GATEWAY_MANDATE",
                        self.filepath,
                        node.lineno,
                        "Direct VFS mutation detected in Agent turn/orchestrator loop. All agent code modifications must route through 'bridge.sync' to guarantee AST validation and ledger parity."
                    )
        func_name = None
        if isinstance(node.func, ast.Name):
            func_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            func_name = node.func.attr

        # Ban manual next((... for ... in *.emit(...))) query comprehension loops
        if func_name == "next" and len(node.args) >= 1 and isinstance(node.args[0], ast.GeneratorExp):
            gen_exp = node.args[0]
            for gen in gen_exp.generators:
                if isinstance(gen.iter, ast.Call):
                    iter_fn = gen.iter.func.attr if isinstance(gen.iter.func, ast.Attribute) else (gen.iter.func.id if isinstance(gen.iter.func, ast.Name) else "")
                    if iter_fn == "emit":
                        report_violation(
                            "RAW_EMIT_QUERY_ACCUMULATION_BAN",
                            self.filepath,
                            node.lineno,
                            "Manual 'next((... for ... in *.emit(...)))' query loop detected. Use emit_first(), emit_merge_dict(), or emit_merge_list() instead."
                        )
        # Enforce declarative volume mounting for 'ctx' volumes in core/extension engines
        if (
            not self.is_test
            and not self.is_membrane_whitelisted
            and self.filename != "utils_core.py"
            and func_name == "mount_volume"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "ctx"
        ):
            report_violation(
                "DECLARATIVE_VOLUME_MOUNT_MANDATE",
                self.filepath,
                node.lineno,
                "Manual mount_volume(..., 'ctx', ...) detected in engine. Declare 'volumes={...}' on InSetuExtension instead."
            )

        if not self.is_test and func_name == "mount_volumes" and not self.rel_posix.endswith("insetu/core/sdk/__init__.py"):
            report_violation(
                "REDUNDANT_VOLUME_MOUNT_BAN",
                self.filepath,
                node.lineno,
                "Manual .mount_volumes() call detected. InSetuExtension mounts declarative volumes automatically via workspace_boot and get_context()."
            )

        if not self.is_test and func_name == "move_tree_contents" and not (
            self.rel_posix.endswith("insetu/core/sdk/__init__.py")
            or self.rel_posix.endswith("insetu/core/system/legacy.py")
        ):
            report_violation(
                "EXTENSION_MANUAL_LEGACY_MIGRATION_BAN",
                self.filepath,
                node.lineno,
                "Manual move_tree_contents() call detected. Declare 'legacy_dirs' on InSetuExtension(..., volumes={...}) instead."
            )
        is_jobs_submit = (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in ("submit", "submit_chain")
            and (
                (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "jobs")
                or (isinstance(node.func.value, ast.Name) and node.func.value.id == "jobs")
            )
        )

        if func_name == "ThreadPoolExecutor" and self.filename not in ("__init__.py", "hooks.py"):
            report_violation(
                "SHARED_IO_EXECUTOR_MANDATE",
                self.filepath,
                node.lineno,
                "Ad-hoc ThreadPoolExecutor() instantiation detected outside Akasa kernel. Use ctx.jobs.map_parallel() or akasa.workers.run_parallel() to prevent thread sprawl and SQLite connection leaks."
            )
        if func_name == "submit_immediate_job" or is_jobs_submit:
            has_category = any(kw.arg == "job_category" for kw in node.keywords if kw.arg)
            if not has_category:
                report_violation(
                    "EXPLICIT_JOB_CATEGORY_MANDATE",
                    self.filepath,
                    node.lineno,
                    f"Call to '{func_name}()' must explicitly specify a 'job_category' parameter."
                )

        if not self.is_test and func_name == "find_active_pipeline_job":
            if any(kw.arg == "force_full" for kw in node.keywords):
                report_violation(
                    "FIND_ACTIVE_PIPELINE_JOB_PREDICATE_MANDATE",
                    self.filepath,
                    node.lineno,
                    "Deprecated 'force_full=' keyword passed to find_active_pipeline_job(). Pass an IoC 'predicate=' callable instead."
                )

        if not self.is_test and self.is_ext_module and func_name == "execution_frame":
            if any(kw.arg == "origin" for kw in node.keywords):
                report_violation(
                    "EXTENSION_EXECUTION_FRAME_ORIGIN_BAN",
                    self.filepath,
                    node.lineno,
                    "Extensions must never call execution_frame(origin=...). Execution origins are set exclusively by core dispatchers."
                )

        if self.is_ext_engine:
            if isinstance(node.func, ast.Attribute) and getattr(node.func.value, 'id', '') == 'os' and node.func.attr in ('exists', 'isfile', 'isdir'):
                if len(node.args) > 0 and isinstance(node.args[0], ast.Call) and getattr(node.args[0].func, 'attr', '') == 'resolve_path':
                    report_violation("RESOLVE_PATH_MUST_EXIST_MANDATE", self.filepath, node.lineno, "Manual os.path.exists(ctx.resolve_path(...)) detected. Pass must_exist=True to ctx.resolve_path() instead.")

            if isinstance(node.func, ast.Attribute) and getattr(node.func.value, 'id', '') == 'os' and node.func.attr == 'walk':
                report_violation("SDK_VFS_WALK_MANDATE", self.filepath, node.lineno, "Raw os.walk() detected in extension. Use ctx.vfs.walk() instead.")
            if isinstance(node.func, ast.Name) and node.func.id == 'open':
                report_violation("SDK_VFS_READ_MANDATE", self.filepath, node.lineno, "Native open() detected in extension. Use ctx.vfs.read() instead.")
            if isinstance(node.func, ast.Attribute) and node.func.attr == 'save':
                for kw in node.keywords:
                    if kw.arg == 'data' and isinstance(kw.value, ast.Dict):
                        for k, v in zip(kw.value.keys, kw.value.values):
                            if isinstance(k, ast.Constant) and k.value == 'action' and isinstance(v, ast.Constant) and v.value == 'delete':
                                report_violation("DEPRECATED_VFS_DELETE_ACTION", self.filepath, node.lineno, "Passing data={'action': 'delete'} to ctx.vfs.save() is deprecated. Use ctx.vfs.delete() instead.")
            if isinstance(node.func, ast.Attribute) and node.func.attr == 'route':
                if len(node.args) > 0 and isinstance(node.args[0], ast.Constant) and node.args[0].value in ('', '/'):
                    report_violation("BANNED_EMPTY_ROUTE", self.filepath, node.lineno, f"Empty or root route selection ('{node.args[0].value}') detected in extension engine. Use an explicit endpoint name instead to prevent reverse proxy redirect traps.")
            if isinstance(node.func, ast.Attribute) and getattr(node.func.value, 'id', '') == 'hooks' and node.func.attr == 'emit':
                report_violation("BACKEND_EXTENSION_EVENT_EMIT_MANDATE", self.filepath, node.lineno, "Global hooks.emit() call detected in extension module. Use ctx.emit() instead.")
        if self.filename not in ('extension.py', 'engine_hooks.py', 'engine_gather.py', 'utils_core.py', 'engine_fs.py'):
            if isinstance(node.func, ast.Attribute) and getattr(node.func.value, 'id', '') in self.selection_item_vars and node.func.attr == 'get':
                if len(node.args) > 0 and isinstance(node.args[0], ast.Constant) and node.args[0].value in ('filepath', 'folderpath'):
                    report_violation("SELECTION_EXPANSION_MANDATE", self.filepath, node.lineno, "Manual selection parsing detected. You must use ctx.expand_selection(items) instead to prevent polymorphic chunking bugs.")

        # Markdown Entity Creation Helper Mandate
        if self.is_ext_engine and isinstance(node.func, ast.Name) and node.func.id == 'update_frontmatter':
            report_violation(
                "MANUAL_ENTITY_CREATION_BAN",
                self.filepath,
                node.lineno,
                "Manual frontmatter formatting detected in extension. Use 'ctx.create_entity_file(folder, title, yaml_data, ...)' instead."
            )
        # AkasaURI Migration Guardrails: Ban stripping vfs://, ctx://, or ws:// schemes via .replace()
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'replace':
            if len(node.args) >= 2 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                if any( node.args[0].value.startswith(s) for s in ('vfs://', 'ctx://', 'ws://', 'system://') ):
                    if isinstance(node.args[1], ast.Constant) and node.args[1].value == '':
                        report_violation("URI_SCHEME_STRIP_BAN", self.filepath, node.lineno, f"Stripping URI scheme ({node.args[0].value}) via .replace() is banned. Preserve canonical URIs or use InSetuURI(uri).path for internal math.")
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'endswith':
            if len(node.args) > 0 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                if node.args[0].value in ('_diffs.txt', '_context.txt'):
                    # diff_compile.py holds the diff compilation split from engine_git.py (Dec 12), with its exemption.
                    if self.filename not in ("utils_core.py", "engine_git.py", "diff_compile.py"):
                        report_violation("URI_EXTENSION_MATCHING_BAN", self.filepath, node.lineno, f"Manual suffix matching ('{node.args[0].value}') detected. Rely on InSetuURI(path) domain resolution instead.")
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'parse_uri':
            report_violation("PARSE_URI_DEPRECATION", self.filepath, node.lineno, "ctx.parse_uri() is deprecated. Instantiate InSetuURI(uri) to access .repo and .path natively.")
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'from_any':
            report_violation("BANNED_URI_FROM_ANY_COERCION", self.filepath, node.lineno, "InSetuURI.from_any() is banned. All internal paths must be canonical scheme:// URIs passed to InSetuURI(uri).")
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'from_external_input':
            allowed_external_ingress = (
                "insetu/core/utils_core.py",
                "insetu/core/bridge/parser.py",
                "insetu/core/bridge/bridge_parse.py",  # the bridge's edge (bridge cut): nothing past it turns loose input into a URI
                "insetu/core/fs/engine_fs.py",
                "insetu/core/cartographer/cartographer.py",
                "insetu/core/mcp/engine_mcp.py",
                "insetu/core/agent/schemas/plan.py",
                "insetu/core/gather/context_assemble.py",
                "insetu/core/gather/rag_proximity.py",
            )
            if not any(self.rel_posix.endswith(p) for p in allowed_external_ingress) and not self.is_test:
                report_violation("EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION", self.filepath, node.lineno, "InSetuURI.from_external_input() is restricted to authorized external ingress boundary modules. Use strict InSetuURI(uri) internally.")
        if (
            not self.is_test
            and self.filename != "rules_python.py"
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id in self._uri_class_aliases
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "canonicalize"
        ):
            self._check_legacy_uri_canonicalize(node.lineno)
        if (
            not self.is_test
            and self.filename != "rag_proximity.py"
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "find_path_candidates"
            and any(seg in str(self.filepath).replace("\\", "/") for seg in ("/core/gather/", "/core/agent/"))
        ):
            report_violation(
                "SINGLE_TOPOLOGY_CLAMP_MANDATE",
                self.filepath,
                node.lineno,
                "Direct find_path_candidates() in gather/ or agent/ outside rag_proximity.py is banned. Route through clamp_rag_files_to_topology() instead.",
            )
        if not self.is_test and self.filename == "envelope.py" and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("compile_context", "save_manifest", "sync_vfs_barrier", "call"):
                report_violation(
                    "ENVELOPE_ZERO_GATHER_IO_BAN",
                    self.filepath,
                    node.lineno,
                    f"RoutineEnvelope (envelope.py) must remain a pure zero-I/O state container; '{node.func.attr}()' belongs in gather/context_assemble.py.",
                )

        # Two-View VFS Mandate: Ban unconfined vfs.walk() on vfs://<repo> source trees outside engine_topology.py and .insetu-data/
        if (
            not self.is_test
            and self.filename not in ("engine_topology.py", "vfs.py")
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "walk"
            and len(node.args) >= 1
        ):
            first_arg = node.args[0]
            arg_str = None
            if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                arg_str = first_arg.value
            elif isinstance(first_arg, ast.JoinedStr):
                arg_str = "".join(
                    part.value for part in first_arg.values
                    if isinstance(part, ast.Constant) and isinstance(part.value, str)
                )
            if arg_str and arg_str.startswith("vfs://") and ".insetu-data" not in arg_str:
                report_violation(
                    "UNCONFINED_VFS_REPO_WALK_BAN",
                    self.filepath,
                    node.lineno,
                    f"Raw vfs.walk('{arg_str}') on repository source tree outside engine_topology.py bypasses the Topology Sieve. Query get_topology_files_for_repo() or clamp_uris_to_topology() instead."
                )

        if self.is_test:
            self.generic_visit(node)
            return

        if isinstance(node.func, ast.Name):
            if node.func.id == 'open' and not self._declared_writer():
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and any(m in node.args[1].value for m in ['w', 'a', 'x', '+']):
                    report_violation("EVENT_LEDGER_SENTINEL", self.filepath, node.lineno, "Native file write detected. Route through execute_vfs_save to maintain Event Ledger parity (ADR 0018).")
                for kw in node.keywords:
                    if kw.arg == 'mode' and isinstance(kw.value, ast.Constant) and any(m in kw.value.value for m in ['w', 'a', 'x', '+']):
                        report_violation("EVENT_LEDGER_SENTINEL", self.filepath, node.lineno, "Native file write detected. Route through execute_vfs_save to maintain Event Ledger parity (ADR 0018).")

            if node.func.id == '__import__' and self.filename not in SQLITE_WHITELIST:
                if len(node.args) > 0 and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'sqlite3':
                    report_violation("DB_CONNECTION_BAN_BYPASS", self.filepath, node.lineno, "__import__('sqlite3') bypass detected.")

        if isinstance(node.func, ast.Attribute):
            if node.func.attr in ('write_text', 'write_bytes', 'unlink', 'rmdir'):
                if not self._declared_writer():
                    report_violation("VFS_CONSTRAINT_BYPASS", self.filepath, node.lineno, f"pathlib.{node.func.attr}() bypass detected. Route through the async VFS queue.")

            if node.func.attr == 'import_module' and self.filename not in SQLITE_WHITELIST:
                if len(node.args) > 0 and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'sqlite3':
                    report_violation("DB_CONNECTION_BAN_BYPASS", self.filepath, node.lineno, "importlib.import_module('sqlite3') bypass detected.")

            if isinstance(node.func.value, ast.Name):
                if node.func.value.id == 'subprocess' and node.func.attr in ('run', 'Popen', 'call', 'check_output', 'check_call'):
                    if self.filename.startswith("routes_"):
                        report_violation("IO_BLOCK_BAN", self.filepath, node.lineno, "Synchronous subprocess execution in a REST route. Offload to background workers.")
                    elif self.filename not in SUBPROCESS_WHITELIST:
                        print(f"⚠️ [WARNING: IO_BLOCK_BAN] {self.filename}:{node.lineno}\n   ↳ Subprocess call outside of designated engines (permitted but flagged).")
                    if node.func.attr in ('run', 'Popen', 'call', 'check_output', 'check_call'):
                        if self.filename not in EXECUTE_BINARY_WHITELIST:
                            report_violation("EXECUTE_BINARY_MANDATE", self.filepath, node.lineno, f"Direct 'subprocess.{node.func.attr}()' invocation detected. Route through 'execute_binary()' in utils_core to resolve PATH binaries cleanly.")
                    if node.func.attr == 'run':
                        is_pull = False
                        if len(node.args) > 0 and isinstance(node.args[0], ast.List):
                            for elt in node.args[0].elts:
                                if isinstance(elt, ast.Constant) and 'pull' in str(elt.value):
                                    is_pull = True
                        if is_pull:
                            has_timeout = any(kw.arg == 'timeout' for kw in node.keywords)
                            if not has_timeout:
                                report_violation("PULL_TIMEOUT_CIRCUIT_BREAKER", self.filepath, node.lineno, "Subprocess 'git pull' invoked without an explicit timeout circuit breaker.")

                if node.func.value.id == 'os' and node.func.attr in ('system', 'popen'):
                    if self.filename.startswith("routes_"):
                        report_violation("IO_BLOCK_BAN", self.filepath, node.lineno, "Synchronous OS execution in a REST route.")
                    elif self.filename not in SUBPROCESS_WHITELIST:
                        print(f"⚠️ [WARNING: IO_BLOCK_BAN_BYPASS] {self.filename}:{node.lineno}\n   ↳ os.system/popen bypass detected (permitted but flagged).")

                if node.func.value.id == 'os' and node.func.attr in ('remove', 'rmdir'):
                    if not self._declared_writer():
                        report_violation("VFS_CONSTRAINT", self.filepath, node.lineno, "Synchronous os.remove/rmdir detected. Route through the async VFS queue.")
                if node.func.value.id == 'shutil' and node.func.attr in ('move', 'rmtree'):
                    if not self._declared_writer():
                        report_violation("VFS_CONSTRAINT", self.filepath, node.lineno, "Synchronous shutil.move/rmtree detected. Route through the async VFS queue.")
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Attribute):
            if getattr(node.func.value.value, 'id', '') == 'os' and node.func.value.attr == 'path':
                if node.func.attr in ('join', 'basename', 'dirname', 'splitext', 'getmtime', 'getsize'):
                    report_violation("PATHLIB_MANDATE", self.filepath, node.lineno, f"os.path.{node.func.attr} detected. Migrate to pathlib.Path.")
                elif self.is_ext_engine and node.func.attr in ('exists', 'relpath', 'expanduser', 'abspath', 'isdir', 'isfile'):
                    report_violation("PATHLIB_MANDATE", self.filepath, node.lineno, f"os.path.{node.func.attr} detected in extension. Migrate to pathlib.Path.")
        if "/core/agent/schemas/" in str(self.filepath).replace("\\", "/") and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "ctx" and node.func.attr == "call":
                report_violation(
                    "SCHEMA_MODULE_IO_BAN",
                    self.filepath,
                    node.lineno,
                    f"Schema/reducer module '{self.filename}' must remain pure and cannot invoke 'ctx.call()'.",
                )
            elif isinstance(node.func.value, ast.Attribute):
                sub_attr = node.func.value.attr
                call_attr = node.func.attr
                if sub_attr == "db" or (sub_attr == "vfs" and call_attr in ("save", "delete", "move")):
                    report_violation(
                        "SCHEMA_MODULE_IO_BAN",
                        self.filepath,
                        node.lineno,
                        f"Schema/reducer module '{self.filename}' must remain pure and cannot invoke 'ctx.{sub_attr}.{call_attr}()'. Perform DB/VFS persistence in session_ledger.py.",
                    )
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'get':
            if len(node.args) > 0 and isinstance(node.args[0], ast.Constant):
                arg_val = node.args[0].value
                caller_name = getattr(node.func.value, 'id', '') or getattr(node.func.value, 'attr', '')
                if arg_val == "targets" and self.filename != "rules_python.py" and caller_name in ("cfg", "config", "live_cfg", "raw_cfg", "ws_cfg", "workspace_cfg"):
                    report_violation("TARGET_REPOS_KEY_MANDATE", self.filepath, node.lineno, "Deprecated config key 'targets' accessed. Normalize to 'target_repos' instead.")
                if arg_val == "extension_config" and self.filename != "rules_python.py":
                    report_violation("LEGACY_EXTENSION_CONFIG_BAN", self.filepath, node.lineno, "Legacy 'extension_config' dictionary accessed. Use ctx.settings.get() with a declarative settings_schema instead.")
                # Ensure Tier 3 extensions only query topology keys on ctx.config
                if self.is_ext_engine and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'config':
                    allowed_topology_keys = {
                        "target_repos", "extensions", "managed_dirs",
                        "ignore_dirs", "ignore_files", "ignore_patterns", "include_extensions",
                        "workspace_root", "category_order", "tab_order", "hidden_outputs"
                    }
                    if isinstance(arg_val, str) and arg_val not in allowed_topology_keys:
                        report_violation(
                            "CTX_CONFIG_TOPOLOGY_ONLY_MANDATE",
                            self.filepath,
                            node.lineno,
                            f"Extension queries non-topology key '{arg_val}' via ctx.config.get(). Use ctx.settings.get('{arg_val}') instead."
                        )
            if isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'headers':
                if getattr(node.func.value.value, 'id', '') == 'request':
                    if len(node.args) > 0 and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'X-Workspace-ID':
                        report_violation("TENANT_SNIFF_MANDATE", self.filepath, node.lineno, "Raw request.headers.get('X-Workspace-ID') detected. Use sniff_tenant_id() from utils_core.")

        self.generic_visit(node)

    def visit_Compare(self, node):
        if self.filename.startswith("engine_") and self.filename != "utils_core.py":
            if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, ast.Div):
                for op, comparator in zip(node.ops, node.comparators):
                    if isinstance(op, (ast.Gt, ast.GtE)) and isinstance(comparator, ast.Constant):
                        if isinstance(comparator.value, float) and 0.0 < comparator.value < 1.0:
                            report_violation("CIRCUIT_BREAKER_CENTRALIZATION", self.filepath, node.lineno, "Inline ratio threshold math detected. Use utils_core.evaluate_circuit_breaker() instead.")
        self.generic_visit(node)

    def visit_With(self, node):
        for item in node.items:
            if isinstance(item.context_expr, ast.Call):
                func = item.context_expr.func
                if isinstance(func, ast.Name) and func.id == 'open':
                    args = item.context_expr.args
                    if len(args) > 1 and isinstance(args[1], ast.Constant) and any(m in args[1].value for m in ['w', 'a', 'x', '+']):
                        if not self._declared_writer():
                            report_violation("EVENT_LEDGER_SENTINEL", self.filepath, node.lineno, "Native 'open' in write mode detected. Route through execute_vfs_save to maintain Event Ledger parity (ADR 0018).")
        self.generic_visit(node)
    def visit_Import(self, node):
        self._check_sqlite_import(node)
        self._track_io_import(node)
        for alias in node.names:
            if not self.is_test and (alias.name == 'kiemma' or alias.name.startswith('kiemma.')):
                report_violation(
                    "KIEMMA_IMPORT_ISOLATION",
                    self.filepath,
                    node.lineno,
                    f"Production code in insetu must never import test kit '{alias.name}'."
                )
            if not self.is_test and not self.is_membrane_whitelisted and (alias.name == 'akasa' or alias.name.startswith('akasa.')):
                report_violation(
                    "AKASA_MEMBRANE_ISOLATION",
                    self.filepath,
                    node.lineno,
                    f"Direct import '{alias.name}' outside the Single-File SDK Membrane ('insetu/core/sdk/__init__.py'). Import from 'insetu.core.sdk' or 'insetu.core.utils_core' instead."
                )
            if alias.name in ('insetu.utils', 'insetu.vfs', 'insetu.db', 'insetu.hooks', 'insetu.workers', 'insetu.auth'):
                report_violation("DEPRECATED_ROOT_IMPORT", self.filepath, node.lineno, f"Importing from deprecated top-level '{alias.name}'. Import from 'akasa.{alias.name.split('.')[-1]}' instead.")
            # Legacy Pattern Detector: Find and remove any remaining imports from the retired insetu.core.gather.languages shim
            if alias.name == "insetu.core.gather.languages" or alias.name.startswith("insetu.core.gather.languages."):
                report_violation(
                    "LEGACY_GATHER_LANGUAGES_IMPORT_BAN",
                    self.filepath,
                    node.lineno,
                    f"Legacy import '{alias.name}' detected. Remove the shim reference and import from 'insetu.core.languages' instead."
                )
        if self.is_tier2 and any(alias.name.startswith('insetu.extensions') or alias.name.startswith('extensions') for alias in node.names):
            report_violation("TIER_ISOLATION_MANDATE", self.filepath, node.lineno, "Tier 2 Core Substrate modules cannot import from Tier 3 Domain Extensions.")
        if self.is_tier2 and any(alias.name.startswith('insetu.kernel') for alias in node.names):
            report_violation("AKASA_KERNEL_IMPORT_MANDATE", self.filepath, node.lineno, "Legacy import of 'insetu.kernel'. Core substrate modules must import from 'akasa.*'.")
        if not self.is_test and self.filename in ("engine_agent.py", "orchestrator.py"):
            for alias in node.names:
                if alias.name.startswith(("urllib", "anthropic", "openai", "google.generativeai")):
                    report_violation(
                        "AGENT_LLM_GATEWAY_MANDATE",
                        self.filepath,
                        node.lineno,
                        f"Direct LLM/HTTP import '{alias.name}' in '{self.filename}' is banned. Route all inference through 'llm.complete' (engine_llm.py)."
                    )
        if self.is_ext_engine and any(alias.name == 'flask' for alias in node.names):
            report_violation("FLASK_BLUEPRINT_BAN", self.filepath, node.lineno, "Raw flask import detected in extension engine. Use InSetuExtension framework instead.")
        if self.is_ext_engine and any(alias.name == 'socket' for alias in node.names):
            report_violation("BANNED_SOCKET_MANAGEMENT", self.filepath, node.lineno, "Raw socket management loop detected in extension. Multi-tenant endpoints must utilize brokered WebSocket schemas or standard API routes.")
        self.generic_visit(node)
    def visit_FunctionDef(self, node):
        if ast.get_docstring(node, clean=False) is None and len(node.body) > 1:
            for stmt in node.body[1:]:
                if isinstance(stmt, ast.Expr) and isinstance(getattr(stmt, "value", None), ast.Constant) and isinstance(stmt.value.value, str):
                    report_violation(
                        "MISPLACED_DOCSTRING_BAN",
                        self.filepath,
                        stmt.lineno,
                        f"Function '{node.name}' places a docstring literal after executable statements, leaving __doc__ as None.",
                    )
                    break
        prev_fn = self.current_function_name
        prev_sel_vars = self.selection_item_vars
        prev_db_aliases = self._agent_db_aliases
        self.current_function_name = node.name
        self.selection_item_vars = self._collect_selection_loop_vars(node)
        self._agent_db_aliases = self._collect_agent_db_aliases(node)
        if not self.is_test and node.name in ("interpolate_template", "_extract_prompt_arguments"):
            report_violation(
                "DUPLICATE_TEMPLATE_INTERPOLATOR_BAN",
                self.filepath,
                node.lineno,
                f"Legacy/duplicate template helper '{node.name}()' is banned. Use 'extract_template_variables' and 'interpolate_template_variables' from 'insetu.core.sdk' with '{{{{ ... }}}}' syntax."
            )
        if not self.is_test and node.name in ("_is_readonly_template_path", "_get_endpoint_secret_key", "_set_endpoint_secret_key"):
            report_violation(
                "LEGACY_DUPLICATE_HELPER_BAN",
                self.filepath,
                node.lineno,
                f"Retired duplicate helper '{node.name}()' detected. Use 'InSetuURI.is_readonly_template' or 'get_repeater_secret'/'set_repeater_secret' from 'insetu.core.utils_core'."
            )
        if (
            not self.is_test
            and "languages" not in self.filepath.parts
            and node.name in ("find_brace_balanced_end", "_find_brace_balanced_end", "_extract_python_symbols", "_extract_js_symbols")
        ):
            report_violation(
                "DUPLICATE_LANGUAGE_AST_HELPER_BAN",
                self.filepath,
                node.lineno,
                f"Duplicate AST/language helper '{node.name}()' outside 'insetu/core/languages/'. Delegate to 'insetu.core.languages' instead."
            )
        hook_events = []
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                dec_obj_id = getattr(dec.func.value, 'id', '')
                if (dec_obj_id == 'hooks' or dec_obj_id.endswith('_bp')) and dec.func.attr == 'on':
                    if len(dec.args) > 0 and isinstance(dec.args[0], ast.Constant):
                        hook_events.append(dec.args[0].value)
        for child in ast.walk(node):
            if isinstance(child, ast.Import):
                for alias in child.names:
                    name = alias.asname or alias.name
                    if name in self.top_level_imports or alias.name in self.top_level_imports:
                        report_violation("REDUNDANT_INLINE_IMPORT", self.filepath, child.lineno, f"Redundant inline import '{alias.name}' inside '{node.name}' (already imported at module level).")
                    elif not (alias.asname and alias.asname.startswith('_')):
                        report_violation("UNALIASED_INLINE_IMPORT", self.filepath, child.lineno, f"Inline import '{alias.name}' inside '{node.name}' must be placed at the module top-level or aliased with a leading underscore (e.g. 'import {alias.name} as _{alias.name}').")
            elif isinstance(child, ast.ImportFrom):
                module = child.module or ""
                for alias in child.names:
                    full_name = f"{module}.{alias.name}" if module else alias.name
                    name = alias.asname or alias.name
                    if full_name in self.top_level_imports or name in self.top_level_imports:
                        report_violation("REDUNDANT_INLINE_IMPORT", self.filepath, child.lineno, f"Redundant inline import 'from {module} import {alias.name}' inside '{node.name}' (already imported at module level).")
                    elif not (alias.asname and alias.asname.startswith('_')):
                        report_violation("UNALIASED_INLINE_IMPORT", self.filepath, child.lineno, f"Inline import 'from {module} import {alias.name}' inside '{node.name}' must be placed at the module top-level or aliased with a leading underscore (e.g. 'from {module} import {alias.name} as _{alias.name}').")
        for legacy_hook in ['vfs_transaction_committed', 'post_file_save', 'post_file_delete', 'coerce_naked_uri']:
            if legacy_hook in hook_events:
                report_violation("LEGACY_HOOK_BAN", self.filepath, node.lineno, f"Function subscribes to deprecated '{legacy_hook}'. Use canonical URIs natively instead.")
        if 'compile_contexts' in hook_events:
            report_violation(
                "DEAD_COMPILE_CONTEXTS_HOOK_BAN",
                self.filepath,
                node.lineno,
                "Function subscribes to dead hook 'compile_contexts'. Use '@*.on(\"gather_declare_topology\")' with generator_callback and recall_callback instead."
            )

        if 'vfs_mutated' in hook_events or 'topology_resolved' in hook_events:
            has_uri_check = False
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    func_name = child.func.id if isinstance(child.func, ast.Name) else (child.func.attr if isinstance(child.func, ast.Attribute) else "")
                    if func_name in ('parse_uri', '_to_canonical_event', '_get_fp', 'startswith', 'InSetuURI', 'from_any'):
                        has_uri_check = True
                        break
                    elif isinstance(getattr(child.func, 'value', None), ast.Name) and getattr(child.func.value, 'id', '') == 'InSetuURI':
                        has_uri_check = True
                        break
                elif isinstance(child, ast.Constant) and isinstance(child.value, str) and 'vfs://' in child.value:
                    has_uri_check = True
                    break
            if not has_uri_check:
                report_violation("CANONICAL_URI_EVENT_MANDATE", self.filepath, node.lineno, "Event handler for 'vfs_mutated' or 'topology_resolved' must process paths through InSetuURI or explicit canonical validation.")
        for sys_event in ('system_boot', 'system_shutdown'):
            if sys_event in hook_events and not node.args.kwarg:
                report_violation("SYSTEM_HOOK_KWARGS_MANDATE", self.filepath, node.lineno, f"System hook handler '{node.name}' subscribing to '{sys_event}' must accept **kwargs.")
        if 'system_boot' in hook_events:
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    func_name = child.func.id if isinstance(child.func, ast.Name) else (child.func.attr if isinstance(child.func, ast.Attribute) else "")
                    if func_name in ('generate_context_file', 'walk'):
                        report_violation("BOOT_HOOK_NONBLOCKING_MANDATE", self.filepath, child.lineno, f"Synchronous execution '{func_name}' detected in system_boot hook. Offload heavy operations to background workers via submit_immediate_job.")

        if 'workspace_boot' in hook_events:
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    func_name = getattr(child.func, 'attr', '') or getattr(child.func, 'id', '')
                    if func_name in ('save', 'delete', 'move', 'archive') and isinstance(getattr(child.func, 'value', None), ast.Attribute) and getattr(child.func.value, 'attr', '') == 'vfs':
                        report_violation("WORKSPACE_BOOT_VFS_BAN", self.filepath, child.lineno, "Phase 1 Boot Violation: VFS mutations are strictly banned during 'workspace_boot'. Defer physical disk I/O to 'topology_boot_complete' (ADR 0045).")
                    elif func_name in ('execute_vfs_save', 'execute_vfs_delete', 'execute_vfs_move', 'execute_vfs_archive'):
                        report_violation("WORKSPACE_BOOT_VFS_BAN", self.filepath, child.lineno, "Phase 1 Boot Violation: Direct VFS execution is strictly banned during 'workspace_boot'. Defer physical disk I/O to 'topology_boot_complete' (ADR 0045).")

        if 'request_paths' in hook_events:
            for child in ast.walk(node):
                if isinstance(child, ast.Call) and getattr(child.func, 'id', '') == 'ExtensionContext':
                    report_violation("STATELESS_EVENT_ISOLATION", self.filepath, child.lineno, "ExtensionContext instantiated inside request_paths hook. This triggers an infinite recursion loop.")
                elif isinstance(child, ast.Attribute) and child.attr == 'paths':
                    report_violation("STATELESS_EVENT_ISOLATION", self.filepath, child.lineno, "Accessing .paths inside request_paths hook triggers an infinite recursion loop.")
        is_worker = any(
            isinstance(dec, ast.Call) and getattr(dec.func, 'attr', '') == 'worker'
            for dec in node.decorator_list
        )
        if is_worker and not self.is_test:
            all_pos_args = list(node.args.posonlyargs) + list(node.args.args)
            if not all_pos_args or all_pos_args[0].arg != "ctx":
                report_violation(
                    "WORKER_CTX_FIRST_PARAM_MANDATE",
                    self.filepath,
                    node.lineno,
                    f"Worker function '{node.name}' decorated with @*.worker must declare 'ctx' as its first parameter."
                )
            if "core" in self.filepath.parts or "extensions" in self.filepath.parts:
                all_declared_args = all_pos_args[1:] + list(node.args.kwonlyargs)
                for arg_node in all_declared_args:
                    if arg_node.arg in ("job_id", "workspace_id"):
                        continue
                    if arg_node.annotation is None:
                        report_violation(
                            "WORKER_TYPED_SIGNATURE_MANDATE",
                            self.filepath,
                            node.lineno,
                            f"Worker '{node.name}' parameter '{arg_node.arg}' is missing an explicit type annotation. Worker signatures are the SSOT for synchronous contract validation."
                        )
            for child in ast.walk(node):
                if isinstance(child, ast.Yield):
                    report_violation("BANNED_MAGIC_GENERATOR", self.filepath, child.lineno, "Yield detected in worker task. Use ctx.jobs.update_progress() to prevent generator hijacking.")
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Name)
                    and child.func.id == "isinstance"
                    and len(child.args) >= 2
                    and isinstance(child.args[0], ast.Name)
                    and child.args[0].id == "force_full"
                    and isinstance(child.args[1], ast.Name)
                    and child.args[1].id == "list"
                ):
                    report_violation(
                        "WORKER_PARAMETER_OVERLOAD_BAN",
                        self.filepath,
                        child.lineno,
                        "Legacy 'isinstance(force_full, list)' parameter overloading detected. Use explicit 'target_repos: Optional[List[str]] = None' instead."
                    )

        if self.is_ext_engine:
            if 'system_boot' in hook_events:
                report_violation("SYSTEM_BOOT_EXTENSION_BAN", self.filepath, node.lineno, "Extensions are banned from subscribing to 'system_boot'. Subscribe to tenant-scoped 'workspace_boot' instead.")
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == 'route':
                    if not ast.get_docstring(node):
                        report_violation("API_DOCSTRING_MANDATE", self.filepath, node.lineno, f"Route function '{node.name}' is missing a mandatory docstring for OpenAPI spec generation.")
                    methods_arg = next((kw.value for kw in dec.keywords if kw.arg == 'methods'), None)
                    if methods_arg and isinstance(methods_arg, ast.List):
                        methods = [e.value for e in methods_arg.elts if isinstance(e, ast.Constant)]
                        if any(m in ('POST', 'PUT', 'PATCH') for m in methods):
                            has_schema = any(kw.arg == 'request_schema' for kw in dec.keywords)
                            if not has_schema:
                                report_violation("ROUTE_REQUEST_SCHEMA_MANDATE", self.filepath, node.lineno, f"Mutating route '{node.name}' ({', '.join(methods)}) is missing a mandatory 'request_schema' contract.")
        self.generic_visit(node)
        self.current_function_name = prev_fn
        self.selection_item_vars = prev_sel_vars
        self._agent_db_aliases = prev_db_aliases

    def visit_Assign(self, node):
        if isinstance(node.value, ast.Call) and getattr(node.value.func, "attr", getattr(node.value.func, "id", "")) in _MEMORY_BUFFERS:
            self._buffer_names.update(t.id for t in node.targets if isinstance(t, ast.Name))  # an archive written into memory
        if isinstance(node.value, ast.Name) and node.value.id in self._uri_class_aliases:
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    self._uri_class_aliases.add(tgt.id)
        self.generic_visit(node)

    def _check_legacy_uri_canonicalize(self, lineno: int) -> None:
        """LEGACY_URI_CANONICALIZE_BAN: restricts InSetuURI.canonicalize to the 4 readers of pre-A2 stored rows."""
        if self.is_test or self.filename == "rules_python.py":
            return
        legacy_readers = (
            ("insetu/core/utils_core.py", "extract_manifest_files"),
            ("insetu/core/agent/working_set.py", "reconcile_working_set_ttl"),
            ("insetu/core/gather/engine_gather.py", "_canonicalize_manifest_entry"),
            ("insetu/extensions/favorites/engine_favorites.py", "_ensure_favorites_hydrated"),
        )
        if any(self.rel_posix.endswith(p) and self.current_function_name == fn for p, fn in legacy_readers):
            return
        report_violation(
            "LEGACY_URI_CANONICALIZE_BAN",
            self.filepath,
            lineno,
            "InSetuURI.canonicalize() is restricted to legacy pre-A2 row readers. Use normalize_plan_uri() for plan fields, resolve_prompt_uri() for prompt references, InSetuURI.from_external_input() at raw boundaries, or strict InSetuURI() internally.",
        )

    def visit_Attribute(self, node):
        if node.attr == "canonicalize" and isinstance(node.value, ast.Name) and node.value.id in self._uri_class_aliases:
            self._check_legacy_uri_canonicalize(node.lineno)
        if isinstance(node.ctx, ast.Store) and node.attr == "_cwd":
            report_violation(
                "DIRECT_CWD_MUTATION_BAN",
                self.filepath,
                node.lineno,
                "Direct assignment to '._cwd' detected. Use 'akasa.reset_state(cwd=...)' or 'set_daemon_cwd()' instead."
            )
        if (
            not self.is_test
            and self.rel_posix.endswith("insetu/core/sdk/__init__.py")
            and isinstance(node.ctx, ast.Store)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and node.attr.endswith("_cache")
        ):
            report_violation(
                "CONTEXT_INSTANCE_CACHE_BAN",
                self.filepath,
                node.lineno,
                f"Caching '{node.attr}' on InSetuContext instance causes stale reads across workers. Delegate caching to event-invalidated @thread_safe_cache hooks."
            )
        if (
            not self.is_test
            and ("core" in self.filepath.parts or "extensions" in self.filepath.parts or self.filename == "engine_template_py.txt")
            and isinstance(node.value, ast.Name)
            and node.value.id == "ctx"
            and node.attr == "req"
        ):
            report_violation(
                "FLASK_TRANSPORT_LEAK_BAN",
                self.filepath,
                node.lineno,
                "Direct 'ctx.req' access detected in core/extension module. Read unified parameters from 'ctx.payload' instead."
            )
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        self._check_sqlite_import(node)
        self._track_io_import(node)
        for alias in node.names:
            if alias.name == "InSetuURI":
                self._uri_class_aliases.add(alias.asname or alias.name)
        if not self.is_test and node.module and (node.module == 'kiemma' or node.module.startswith('kiemma.')):
            report_violation(
                "KIEMMA_IMPORT_ISOLATION",
                self.filepath,
                node.lineno,
                f"Production code in insetu must never import test kit '{node.module}'."
            )
        if node.module == "insetu.core.sdk" and self.rel_posix in SDK_BARREL_LEAF_FILES:
            for alias in node.names:
                if alias.name in SDK_BARREL_LAZY_REEXPORTS:
                    report_violation(
                        "BARREL_CYCLE_BAN",
                        self.filepath,
                        node.lineno,
                        f"Leaf module '{self.rel_posix}' is re-exported by 'insetu.core.sdk' and cannot import barrel-re-exported symbol '{alias.name}' from 'insetu.core.sdk'. Import directly from the peer leaf module instead."
                    )
        if node.module == "insetu.core.utils_core":
            for alias in node.names:
                if alias.name in BANNED_UTILS_CORE_MOVED_IMPORTS:
                    report_violation(
                        "BANNED_WAVE1_LEGACY_IMPORT",
                        self.filepath,
                        node.lineno,
                        f"Importing moved symbol '{alias.name}' from 'insetu.core.utils_core' is banned (Wave 1 A1). Import from its canonical module in 'insetu.core.system.*' (or 'insetu.core.sdk' in extensions)."
                    )
        elif node.module == "insetu.core.system.engine_system":
            for alias in node.names:
                if alias.name in BANNED_ENGINE_SYSTEM_MOVED_IMPORTS:
                    report_violation(
                        "BANNED_WAVE1_LEGACY_IMPORT",
                        self.filepath,
                        node.lineno,
                        f"Importing moved symbol '{alias.name}' from 'insetu.core.system.engine_system' is banned (Wave 1 A2). Import from 'insetu.core.system.openapi', 'ext_manager', or 'memory_profiler'."
                    )
        if not self.is_test and self.is_ext_module and node.module:
            if node.module == "insetu.core.system" or node.module.startswith("insetu.core.system."):
                report_violation(
                    "EXTENSION_MEMBRANE_RATCHET",
                    self.filepath,
                    node.lineno,
                    f"Extension '{self.rel_posix}' imports internal module '{node.module}' directly. Extensions must import through 'insetu.core.sdk'."
                )
            elif node.module == "insetu.core.utils_core":
                allowed_syms = EXTENSION_UTILS_CORE_RATCHET.get(self.rel_posix, frozenset())
                for alias in node.names:
                    if alias.name not in allowed_syms:
                        report_violation(
                            "EXTENSION_MEMBRANE_RATCHET",
                            self.filepath,
                            node.lineno,
                            f"Extension '{self.rel_posix}' imports '{alias.name}' from 'insetu.core.utils_core', which is not in EXTENSION_UTILS_CORE_RATCHET. Import from 'insetu.core.sdk' instead."
                        )
        if (
            not self.is_test
            and node.module
            and node.module.startswith("insetu.")
            and node.module != "insetu.core.utils_core"
            and node.level == 0
        ):
            importer_pkg = _package_scope_of_rel_path(self.rel_posix)
            target_pkg = _package_scope_of_module(node.module)
            is_same_package = bool(importer_pkg and target_pkg and importer_pkg == target_pkg)
            if not is_same_package:
                for alias in node.names:
                    if alias.name.startswith("_"):
                        report_violation(
                            "CROSS_MODULE_PRIVATE_IMPORT_BAN",
                            self.filepath,
                            node.lineno,
                            f"Cross-package import of private symbol '{alias.name}' from '{node.module}' is banned. Keep '_' helpers internal to '{target_pkg or node.module}' or expose a public API / ctx.call()."
                        )
        if (
            not self.is_test
            and ("core" in self.filepath.parts or "extensions" in self.filepath.parts or self.filename == "engine_template_py.txt")
            and self.filename != "engine_system.py"  # api_system_openapi uses @system_bp.bp.route directly
            and node.module == "flask"
            and any(alias.name == "jsonify" for alias in node.names)
        ):
            report_violation(
                "FLASK_TRANSPORT_LEAK_BAN",
                self.filepath,
                node.lineno,
                "Direct 'from flask import jsonify' in core and extension modules is banned. Return plain Python dicts and let AkasaExtension.route marshal at the HTTP edge."
            )
        if node.module and (node.module == 'akasa' or node.module.startswith('akasa.')):
            if not self.is_test and not self.is_membrane_whitelisted:
                report_violation(
                    "AKASA_MEMBRANE_ISOLATION",
                    self.filepath,
                    node.lineno,
                    f"Direct import from '{node.module}' outside the Single-File SDK Membrane ('insetu/core/sdk/__init__.py'). Import from 'insetu.core.sdk' or 'insetu.core.utils_core' instead."
                )
            if not self.is_test:
                for alias in node.names:
                    if alias.name.startswith('_'):
                        report_violation(
                            "PRIVATE_KERNEL_ATTR_BAN",
                            self.filepath,
                            node.lineno,
                            f"Importing private underscore symbol '{alias.name}' from '{node.module}' is banned. Use public kernel APIs instead."
                        )
        if node.module and node.module.endswith('utils') and any(alias.name == '_cwd' for alias in node.names):
            report_violation(
                "BANNED_CWD_VALUE_IMPORT",
                self.filepath,
                node.lineno,
                "Importing '_cwd' by value freezes the working directory at import time. Use get_daemon_cwd() / set_daemon_cwd() instead."
            )
        if node.module in ("insetu.core.utils_core", "insetu.core.sdk") and any(
            alias.name in ("parse_blocks", "_get_base_step_and_diffs", "get_base_step_and_diffs")
            for alias in node.names
        ):
            report_violation(
                "LEGACY_UTILS_PARSE_BLOCKS_IMPORT_BAN",
                self.filepath,
                node.lineno,
                f"Importing Yomama parser symbol from '{node.module}' is banned. Import directly from 'insetu.core.bridge.parser' instead."
            )
        if node.module in ('insetu.utils', 'insetu.vfs', 'insetu.db', 'insetu.hooks', 'insetu.workers', 'insetu.auth'):
            report_violation("DEPRECATED_ROOT_IMPORT", self.filepath, node.lineno, f"Importing from deprecated top-level '{node.module}'. Import from 'akasa.{node.module.split('.')[-1]}' instead.")
        # Legacy Pattern Detector: Find and remove any remaining imports from the retired insetu.core.gather.languages shim
        if (
            node.module == "insetu.core.gather.languages"
            or (node.module and node.module.startswith("insetu.core.gather.languages."))
            or ("gather" in self.filepath.parts and node.level >= 1 and node.module in ("languages", "languages.base", "languages.python", "languages.javascript", "languages.rust"))
        ):
            report_violation(
                "LEGACY_GATHER_LANGUAGES_IMPORT_BAN",
                self.filepath,
                node.lineno,
                f"Legacy import from '{node.module}' detected. Remove the shim reference and import from 'insetu.core.languages' instead."
            )
        if not self.is_test and self.filename in ("engine_agent.py", "orchestrator.py") and node.module:
            if node.module.startswith(("urllib", "anthropic", "openai", "google.generativeai")):
                report_violation(
                    "AGENT_LLM_GATEWAY_MANDATE",
                    self.filepath,
                    node.lineno,
                    f"Direct LLM/HTTP import from '{node.module}' in '{self.filename}' is banned. Route all inference through 'llm.complete' (engine_llm.py)."
                )
        if node.module == 'os.path' and any(alias.name == 'join' for alias in node.names):
            report_violation("PATHLIB_MANDATE_BYPASS", self.filepath, node.lineno, "from os.path import join detected. Migrate to pathlib.Path.")
        if self.is_tier2 and node.module and (node.module.startswith('insetu.extensions') or node.module.startswith('extensions')):
            report_violation("TIER_ISOLATION_MANDATE", self.filepath, node.lineno, "Tier 2 Core Substrate modules cannot import from Tier 3 Domain Extensions.")
        if self.is_tier2 and node.module and node.module.startswith('insetu.kernel'):
            report_violation("AKASA_KERNEL_IMPORT_MANDATE", self.filepath, node.lineno, "Legacy import from 'insetu.kernel'. Core substrate modules must import from 'akasa.*'.")
        if self.is_ext_engine:
            if node.module in ('typing', 'typing_extensions'):
                banned_type_aliases = {'WorkspaceID', 'FilePath', 'TenantPath', 'VFSStorageEngine'}
                imported = {alias.name for alias in node.names}
                overlap = banned_type_aliases.intersection(imported)
                if overlap:
                    report_violation(
                        "TYPE_CONTRACT_IMPORT_MANDATE",
                        self.filepath,
                        node.lineno,
                        f"Redundant type alias imports {overlap} detected. Import canonical type contracts from 'akasa.types' instead."
                    )
            if node.module in ('insetu.sdk', 'insetu.utils', 'insetu.hooks', 'insetu.workers'):
                report_violation("DEPRECATED_TIER_IMPORT", self.filepath, node.lineno, f"Extension imports from un-tiered '{node.module}'. Import from 'insetu.core.sdk' or 'akasa.*' instead.")
            if node.module == 'flask' and any(alias.name == 'Blueprint' for alias in node.names):
                report_violation("FLASK_BLUEPRINT_BAN", self.filepath, node.lineno, "Flask Blueprint detected in extension engine. Use InSetuExtension instead.")
            if node.module == 'socket':
                report_violation("BANNED_SOCKET_MANAGEMENT", self.filepath, node.lineno, "Raw socket management loop detected in extension.")
            banned_imports = {
                'load_config', 'resolve_workspace_path', 'get_gather_paths', 'get_connection',
                'VFSTransaction', 'execute_vfs_save', 'execute_vfs_delete',
                'submit_immediate_job', 'update_immediate_job_status',
                'engine_gather', 'engine_bridge', 'cartographer'
            }
            imported_names = {alias.name for alias in node.names}
            violations = banned_imports.intersection(imported_names)
            if violations:
                report_violation("SDK_CONTEXT_MANDATE", self.filepath, node.lineno, f"Banned SDK imports detected: {violations}. Use ctx.config, ctx.resolve_path(), ctx.paths, ctx.db, ctx.vfs, or ctx.jobs instead.")

        self.generic_visit(node)
    def visit_JoinedStr(self, node):
        for part in node.values:
            if isinstance(part, ast.Constant):
                self._nested_str_expr_ids.add(id(part))
        self._check_session_table_sql_write(node)
        self._check_session_table_sql_read(node)
        self._check_llm_telemetry_sql(node)
        self.generic_visit(node)

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.Add) and id(node) not in self._nested_str_expr_ids:
            if isinstance(node.left, (ast.Constant, ast.JoinedStr, ast.BinOp)) and isinstance(node.right, (ast.Constant, ast.JoinedStr, ast.BinOp)):
                self._check_session_table_sql_write(node)
                self._check_session_table_sql_read(node)
                self._check_llm_telemetry_sql(node)
                for child in ast.walk(node):
                    if child is not node and isinstance(child, (ast.Constant, ast.JoinedStr, ast.BinOp)):
                        self._nested_str_expr_ids.add(id(child))
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            self._check_session_table_sql_write(node)
            self._check_session_table_sql_read(node)
            self._check_llm_telemetry_sql(node)
        if isinstance(node.value, str) and not self.is_test and any(f"://{host}" in node.value for host in REMOTE_CODE_HOSTS):
            report_violation(
                "REMOTE_CODE_URL_BAN",
                self.filepath,
                node.lineno,
                "CDN URL in shipped code. insetu loads no code from the network at runtime; vendor it under static/vendor/ instead (S4)."
            )
        if isinstance(node.value, str):
            if not self.is_test and node.value.strip().lower() in FORWARDED_CLIENT_HEADERS:
                report_violation(
                    "FORWARDED_HEADER_MEMBRANE",
                    self.filepath,
                    node.lineno,
                    f"Forwarding header '{node.value}' read in inSetu. Use classify_peer() from insetu.core.sdk (the request's PeerInfo) instead."
                )
            if 'core' in self.filepath.parts and not self.is_test and self.filename != "legacy.py":
                ext_dir = BACKEND_DIR / "extensions"
                tier3_names = {
                    d.name for d in ext_dir.iterdir()
                    if d.is_dir() and not d.name.startswith("__")
                } if ext_dir.exists() else set()
                if any(
                    f"ctx://{ext_n}/" in node.value or f".insetu-data/{ext_n}/" in node.value
                    for ext_n in tier3_names
                ):
                    report_violation(
                        "TIER2_EXTENSION_NAME_LEAK_BAN",
                        self.filepath,
                        node.lineno,
                        f"Tier 2 core module hardcodes Tier 3 extension URI path '{node.value}'. Use declarative extension attributes or IoC hooks instead."
                    )
            if "system://" in node.value and self.filename not in ("routes_fs.py", "fallback_bridge.py"):
                report_violation(
                    "LEGACY_SYSTEM_URI_BAN",
                    self.filepath,
                    node.lineno,
                    "Legacy 'system://' URI scheme detected. Migrate to 'ctx://' URI scheme."
                )
            if "::" in node.value and any(p in node.value for p in ("repo::", "path::")) and self.filename != "rules_python.py":
                report_violation(
                    "LEGACY_BOUNDARY_SYNTAX_BAN",
                    self.filepath,
                    node.lineno,
                    "Legacy '::' repository boundary syntax detected in string literal. Use canonical 'vfs://' URI scheme."
                )
            if "system.json" in node.value and self.filename not in ("legacy.py", "utils.py") and not self.is_test:
                report_violation(
                    "LEGACY_SYSTEM_JSON_BAN",
                    self.filepath,
                    node.lineno,
                    f"Hardcoded reference to legacy 'system.json' detected in '{node.value}'. "
                    "Use 'host.json' (get_daemon_host_config_path()) or 'workspaces.json' (get_system_index_path()) instead."
                )
            if any(sql in node.value for sql in ("INSERT INTO jobs", "INSERT OR REPLACE INTO jobs", "DELETE FROM jobs")) and self.filename not in ("workers.py", "__init__.py") and not self.is_test:
                report_violation(
                    "DIRECT_JOB_TABLE_MUTATION_BAN",
                    self.filepath,
                    node.lineno,
                    "Direct SQL manipulation of the 'jobs' table detected. Use submit_job() or submit_one_shot_job() from akasa.workers instead."
                )
            if "UPDATE topology_ledger SET git_status" in node.value and "timestamp" in node.value and not self.is_test:
                report_violation(
                    "TOPOLOGY_GIT_STATUS_TIMESTAMP_CLOBBER_BAN",
                    self.filepath,
                    node.lineno,
                    "SQL update to topology_ledger.git_status must not overwrite the 'timestamp' column, as doing so clobbers physical file mutation watermarks."
                )
            if not self.is_test and self.filename != "rules_python.py" and node.value == "__DELETED_FILE__":
                report_violation(
                    "MAGIC_DELETED_FILE_SENTINEL_BAN",
                    self.filepath,
                    node.lineno,
                    "String-band deletion sentinel '__DELETED_FILE__' is banned. Represent absent/deleted VFS buffers as None (Optional[str])."
                )
            if (
                not self.is_test
                and "/core/gather/" in str(self.filepath).replace("\\", "/")
                and isinstance(node.value, str)
                and node.value in ("scout_targets", "load_overview")
            ):
                report_violation(
                    "ORCHESTRATOR_NODE_NAME_COUPLE_BAN",
                    self.filepath,
                    node.lineno,
                    f"Gather module '{self.filename}' must not hardcode routine node ID '{node.value}'; read state from RoutineEnvelope instead.",
                )
            if (
                not self.is_test
                and any(seg in str(self.filepath).replace("\\", "/") for seg in ("/core/agent/", "/core/gather/"))
                and isinstance(node.value, str)
                and node.value in ("chain_context", "prior_chain_context")
            ):
                report_violation(
                    "LEGACY_CHAIN_CONTEXT_BAN",
                    self.filepath,
                    node.lineno,
                    f"Legacy '{node.value}' dictionary key is retired; use RoutineEnvelope directly.",
                )
        self.generic_visit(node)

    def _check_sqlite_import(self, node):
        if self.filename not in SQLITE_WHITELIST:
            module_name = getattr(node, 'module', None)
            names = [alias.name for alias in node.names]
            if module_name == 'sqlite3' or 'sqlite3' in names:
                report_violation("DB_CONNECTION_BAN", self.filepath, node.lineno, "Direct sqlite3 import detected. Use 'from insetu.db import get_connection'.")
def check_python_files():
    print("🔍 Sweeping Python Backend (AST Analysis)...")
    # Tests are app code run under the app's rules. scripts/ holds standalone developer tools that run without the
    # app (no VFS, no execute_binary), so the backend's runtime rules do not apply to them.
    scan_roots = [BACKEND_DIR] + [root for root in (PROJECT_ROOT / "tests",) if root.exists()]
    for filepath in collect_unique_files(scan_roots, [".py"]):
        for file in [filepath.name]:
            if file.endswith(".py"):
                if "venv" in str(filepath) or "__pycache__" in str(filepath) or "fitness" in filepath.parts:
                    continue
                with open(filepath, "r", encoding="utf-8") as f:
                    try:
                        tree = ast.parse(f.read(), filename=str(filepath))
                        visitor = BackendFitnessVisitor(filepath, file)
                        visitor.visit(tree)
                        if file == "app.py":
                            has_token_gate = any(
                                (isinstance(n, ast.FunctionDef) and n.name == "enforce_token_gate")
                                or (isinstance(n, ast.Call) and getattr(n.func, 'attr', '') == "init_app")
                                for n in ast.walk(tree)
                            )
                            if not has_token_gate:
                                report_violation("REST_SECURITY_GATE_MANDATE", filepath, 1, "Core app.py is missing the mandatory akasa.init_app() or enforce_token_gate() security gate.")
                        if file == "utils_core.py" and "core" in filepath.parts:
                            has_vfs_hook = any(
                                isinstance(n, ast.FunctionDef) and any(
                                    isinstance(dec, ast.Call) and getattr(dec.func, 'attr', '') == 'on'
                                    and len(dec.args) > 0 and getattr(dec.args[0], 'value', '') == 'vfs_resolve_path'
                                    for dec in n.decorator_list
                                )
                                for n in ast.walk(tree)
                            )
                            if not has_vfs_hook:
                                report_violation("VFS_HOOK_MANDATE", filepath, 1, "Tier 2 core/utils_core.py is missing the mandatory @hooks.on('vfs_resolve_path') hook.")
                            banned_utils = {"get_gather_paths", "search_workspace_files", "get_valid_workspace_files", "get_omniscient_workspace_files", "resolve_file_bucket"}
                            found_banned = [
                                n.name for n in ast.walk(tree)
                                if isinstance(n, ast.FunctionDef) and n.name in banned_utils
                            ]
                            for banned_func in found_banned:
                                report_violation(
                                    "DECOUPLED_UTIL_BAN",
                                    filepath,
                                    1,
                                    f"Banned decoupled domain function '{banned_func}' found in core/utils_core.py. Route through event bus hooks instead."
                                )
                        is_ext = file.startswith("engine_") and 'extensions' in filepath.parts
                        if is_ext:
                            has_depends = any(
                                isinstance(n, ast.Assign) and 
                                any(isinstance(t, ast.Name) and t.id == '__depends__' for t in n.targets) 
                                for n in tree.body
                            )
                            if not has_depends:
                                report_violation("EXTENSION_DAG", filepath, 1, f"Missing '__depends__ = []' declaration in extension engine.")
                            declared_ext_deps = set()
                            for n in ast.walk(tree):
                                if isinstance(n, ast.Assign):
                                    for t in n.targets:
                                        if isinstance(t, ast.Name) and t.id in ('__external_depends__', '__external_binaries__'):
                                            report_violation(
                                                "LEGACY_EXTERNAL_DUNDER_BAN",
                                                filepath,
                                                n.lineno,
                                                f"Legacy module-level '{t.id}' global detected. Declare 'external_dependencies' / 'external_binaries' directly on InSetuExtension(...) instead."
                                            )
                                elif isinstance(n, ast.Call) and (getattr(n.func, 'id', '') == 'InSetuExtension' or getattr(n.func, 'attr', '') == 'InSetuExtension'):
                                    for kw in n.keywords:
                                        if kw.arg == 'external_dependencies' and isinstance(kw.value, (ast.List, ast.Tuple)):
                                            for elt in kw.value.elts:
                                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                                    declared_ext_deps.add(elt.value.lower().replace('-', '_'))

                            # Enforce Strategy Subclass Signature Parity within the module
                            class_defs = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
                            for cls_name, cls_node in class_defs.items():
                                for base in cls_node.bases:
                                    base_name = getattr(base, 'id', None)
                                    if base_name and base_name in class_defs:
                                        base_cls = class_defs[base_name]
                                        base_methods = {
                                            m.name: m for m in base_cls.body
                                            if isinstance(m, ast.FunctionDef) and not m.name.startswith('_')
                                        }
                                        for sub_m in cls_node.body:
                                            if isinstance(sub_m, ast.FunctionDef) and sub_m.name in base_methods:
                                                if sub_m.args.kwarg is not None:
                                                    continue
                                                base_m = base_methods[sub_m.name]
                                                base_arg_Count = len(base_m.args.args)
                                                sub_arg_count = len(sub_m.args.args)
                                                if sub_arg_count < base_arg_Count:
                                                    report_violation(
                                                        "SUBCLASS_SIGNATURE_PARITY_MANDATE",
                                                        filepath,
                                                        sub_m.lineno,
                                                        f"Subclass '{cls_name}.{sub_m.name}' accepts fewer parameters ({sub_arg_count}) than base '{base_name}.{sub_m.name}' ({base_arg_Count})."
                                                    )
                            if 'beautifulsoup4' in declared_ext_deps:
                                declared_ext_deps.add('bs4')
                            if 'python_semantic_release' in declared_ext_deps:
                                declared_ext_deps.add('semantic_release')

                            tracked_third_party = {'bs4', 'markdownify', 'playwright', 'mistune', 'jsbeautifier', 'autopep8', 'flask_sock', 'semantic_release'}
                            for n in ast.walk(tree):
                                if isinstance(n, ast.Import):
                                    for alias in n.names:
                                        root_pkg = alias.name.split('.')[0].lower()
                                        if root_pkg in tracked_third_party and root_pkg not in declared_ext_deps:
                                            report_violation("UNDECLARED_EXTERNAL_DEPENDENCY_IMPORT", filepath, n.lineno, f"Extension imports optional package '{root_pkg}' without declaring it in InSetuExtension(..., external_dependencies=[...]) or __external_depends__.")
                                elif isinstance(n, ast.ImportFrom) and n.module:
                                    root_pkg = n.module.split('.')[0].lower()
                                    if root_pkg in tracked_third_party and root_pkg not in declared_ext_deps:
                                        report_violation("UNDECLARED_EXTERNAL_DEPENDENCY_IMPORT", filepath, n.lineno, f"Extension imports from optional package '{root_pkg}' without declaring it in InSetuExtension(..., external_dependencies=[...]) or __external_depends__.")

                            has_insetu_ext = False
                            for n in ast.walk(tree):
                                if isinstance(n, ast.Call) and (getattr(n.func, 'id', '') == 'InSetuExtension' or getattr(n.func, 'attr', '') == 'InSetuExtension'):
                                    has_insetu_ext = True
                                    break
                            if not has_insetu_ext:
                                report_violation("SDK_EXTENSION_MANDATE", filepath, 1, "Extension engine does not utilize InSetuExtension framework.")
                    except SyntaxError:
                        print(f"⚠️  Skipping {file} due to SyntaxError.")
    # Validate defaults/ templates for 3-Tier Configuration Cascade compliance
    defaults_dir = BACKEND_DIR / "defaults"
    engine_tpl_path = defaults_dir / "engine_template_py.txt"
    if engine_tpl_path.exists():
        tpl_source = engine_tpl_path.read_text(encoding="utf-8").replace("{{ext_name}}", "sample").replace("{{cap_name}}", "Sample")
        try:
            tpl_tree = ast.parse(tpl_source, filename=str(engine_tpl_path))
            BackendFitnessVisitor(engine_tpl_path, engine_tpl_path.name).visit(tpl_tree)
        except SyntaxError as e:
            report_violation("TEMPLATE_SYNTAX_ERROR", engine_tpl_path, e.lineno or 1, f"Syntax error in engine_template_py.txt: {e}")
    # Validate unit test files for pytest discovery and import safety compliance
    unit_tests_dir = PROJECT_ROOT / "tests" / "unit"
    if unit_tests_dir.exists():
        for test_fp in sorted(unit_tests_dir.glob("test_*.py")):
            try:
                t_tree = ast.parse(test_fp.read_text(encoding="utf-8"), filename=str(test_fp))
                BackendFitnessVisitor(test_fp, test_fp.name).visit(t_tree)
            except SyntaxError as e:
                report_violation("UNITTEST_SYNTAX_ERROR", test_fp, e.lineno or 1, f"Syntax error in unit test file: {e}")
    check_pytest_discovery_mandate(PROJECT_ROOT, report=True)
    check_single_test_runner_mandate(PROJECT_ROOT, report=True)
    # Legacy Directory Detector: Ensure the retired insetu/core/gather/languages/ shim directory does not exist on disk
    legacy_gather_langs_dir = BACKEND_DIR / "core" / "gather" / "languages"
    if legacy_gather_langs_dir.exists():
        leftover_py = list(legacy_gather_langs_dir.glob("*.py"))
        if leftover_py:
            report_violation(
                "LEGACY_GATHER_LANGUAGES_SHIM_DIR_BAN",
                leftover_py[0],
                1,
                "Retired compatibility shim directory 'insetu/core/gather/languages/' still contains Python files. Delete them and use 'insetu/core/languages/' exclusively."
            )
    # Verify all internal `from insetu... import <symbol>` statements resolve to an exported symbol in the target module
    check_internal_imports_resolve(PROJECT_ROOT, report=True)
    # Enforce SETTINGS_ACCESS_RATCHET across all Python files in insetu/
    check_settings_access_ratchet(PROJECT_ROOT, report=True)
    # Enforce Wave 1 A4.3 Module Size Ratchet across core and extensions
    check_module_size_ratchet(PROJECT_ROOT, report=True)
    # DIRECT_WRITER_STALE: a declared direct writer that no longer writes directly comes off the list (it may only shrink)
    for stale in sorted(set(DECLARED_DIRECT_WRITERS) - DIRECT_WRITERS_SEEN):
        report_violation("DIRECT_WRITER_STALE", PROJECT_ROOT / stale, 1, f"'{stale}' is a declared direct writer but writes nothing directly now: remove its entry.")
    # EXEC_ROUTE_RISK_MANDATE: routes that can run a command are hidden from MCP and banned in routines, or reviewed (until S5)
    check_exec_routes(PROJECT_ROOT, report=True)
    # THREAD_ORIGIN_MANDATE: one-off threads carry their starter's context; long-lived loops start clean (reviewed)
    check_thread_context(PROJECT_ROOT, report=True)
    # CODE_INDEX.md's undescribed entries are the index's own to-do list, never a fitness failure (owner's call, 12-17).

def _collect_module_exports(py_path: Path) -> Optional[set]:
    """Collects all top-level bound names (defs, classes, imports, assignments) and lazy SDK re-exports for a Python file."""
    try:
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    except (OSError, SyntaxError):
        return None
    exports = {"__all__", "__name__", "__file__", "__doc__", "__package__"}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            exports.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                exports.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    return None
                exports.add(alias.asname or alias.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    exports.add(t.id)
                elif isinstance(t, (ast.Tuple, ast.List)):
                    for elt in t.elts:
                        if isinstance(elt, ast.Name):
                            exports.add(elt.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            exports.add(node.target.id)
    if py_path.as_posix().endswith("insetu/core/sdk/__init__.py"):
        exports.update(SDK_BARREL_LAZY_REEXPORTS)
    if py_path.name == "__init__.py":
        for child in py_path.parent.iterdir():
            if child.is_file() and child.suffix == ".py" and child.stem != "__init__":
                exports.add(child.stem)
            elif child.is_dir() and (child / "__init__.py").is_file():
                exports.add(child.name)
    return exports


def check_internal_imports_resolve(repo_root: Path = PROJECT_ROOT, report: bool = False) -> List[str]:
    """Verifies that every `from insetu.<mod> import <name>` across `insetu/` and `tests/` resolves to an existing symbol in `<mod>`."""
    violations: List[str] = []
    export_cache: Dict[Path, Optional[set]] = {}

    def _resolve_mod_file(mod_name: str) -> Optional[Path]:
        rel = mod_name.replace(".", "/")
        cand_py = Path(repo_root) / f"{rel}.py"
        if cand_py.is_file():
            return cand_py
        cand_init = Path(repo_root) / rel / "__init__.py"
        if cand_init.is_file():
            return cand_init
        return None

    scan_dirs = [Path(repo_root) / "insetu", Path(repo_root) / "tests"]
    for py_file in collect_unique_files([d for d in scan_dirs if d.exists()], [".py"]):
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module or node.level > 0:
                continue
            if not node.module.startswith("insetu."):
                continue
            target_fp = _resolve_mod_file(node.module)
            if target_fp is None:
                continue
            if target_fp not in export_cache:
                export_cache[target_fp] = _collect_module_exports(target_fp)
            target_exports = export_cache[target_fp]
            if target_exports is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                if alias.name not in target_exports:
                    rel_src = py_file.relative_to(repo_root).as_posix()
                    msg = f"Cannot import name '{alias.name}' from '{node.module}' (symbol does not exist in {target_fp.relative_to(repo_root).as_posix()})."
                    violations.append(f"❌ [VIOLATION: BROKEN_INTERNAL_IMPORT_BAN] {rel_src}:{node.lineno} — {msg}")
                    if report:
                        report_violation("BROKEN_INTERNAL_IMPORT_BAN", py_file, node.lineno, msg)
    return violations


def check_pytest_discovery_mandate(repo_root: Path = PROJECT_ROOT, report: bool = False) -> List[str]:
    """PYTEST_DISCOVERY_MANDATE: flags patterns in tests/unit/ that pytest would silently skip."""
    violations: List[str] = []
    unit_dir = Path(repo_root) / "tests" / "unit"
    if not unit_dir.is_dir():
        return violations

    def _flag(fp: Path, line: int, msg: str) -> None:
        rel = fp.relative_to(repo_root).as_posix()
        violations.append(f"❌ [VIOLATION: PYTEST_DISCOVERY_MANDATE] {rel}:{line} — {msg}")
        if report:
            report_violation("PYTEST_DISCOVERY_MANDATE", fp, line, msg)

    def _is_testcase_base(base: ast.expr) -> bool:
        name = base.id if isinstance(base, ast.Name) else (base.attr if isinstance(base, ast.Attribute) else "")
        return name in ("TestCase", "IsolatedAsyncioTestCase")

    for py_file in sorted(unit_dir.glob("*.py")):
        if py_file.name in ("__init__.py", "conftest.py"):
            continue
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        except (OSError, SyntaxError):
            continue
        is_test_file = py_file.name.startswith("test_")
        collectable = 0
        seen_top = set()
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name.startswith("test_"):
                if not is_test_file:
                    _flag(py_file, stmt.lineno, f"Test function '{stmt.name}' in non-test file '{py_file.name}' is skipped by pytest.")
                if stmt.name in seen_top:
                    _flag(py_file, stmt.lineno, f"Duplicate test function name '{stmt.name}' in '{py_file.name}'.")
                seen_top.add(stmt.name)
                collectable += 1
                for dec in stmt.decorator_list:
                    if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "parametrize":
                        if len(dec.args) >= 2 and isinstance(dec.args[1], (ast.List, ast.Tuple)) and len(dec.args[1].elts) == 0:
                            _flag(py_file, dec.lineno, f"Empty parametrize list on '{stmt.name}' collects 0 tests.")
            elif isinstance(stmt, ast.ClassDef):
                is_tc = any(_is_testcase_base(b) for b in stmt.bases)
                is_test_cls = stmt.name.startswith("Test")
                test_methods = [m for m in stmt.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")]
                has_init = any(isinstance(m, ast.FunctionDef) and m.name == "__init__" for m in stmt.body)
                if not is_test_file and (is_test_cls or test_methods):
                    _flag(py_file, stmt.lineno, f"Test class '{stmt.name}' in non-test file '{py_file.name}' is skipped by pytest.")
                if test_methods and not is_test_cls and not is_tc:
                    _flag(py_file, stmt.lineno, f"Class '{stmt.name}' has test_ methods but is neither named Test* nor a TestCase subclass.")
                if is_test_cls and not is_tc and has_init:
                    _flag(py_file, stmt.lineno, f"Test class '{stmt.name}' defines __init__ and will be skipped by pytest.")
                seen_m = set()
                for m in test_methods:
                    if m.name in seen_m:
                        _flag(py_file, m.lineno, f"Duplicate test method '{m.name}' in '{stmt.name}'.")
                    seen_m.add(m.name)
                    collectable += 1
        if is_test_file and collectable == 0:
            _flag(py_file, 1, f"Test file '{py_file.name}' contains no collectable tests.")
    return violations


def check_single_test_runner_mandate(repo_root: Path = PROJECT_ROOT, report: bool = False) -> List[str]:
    """SINGLE_TEST_RUNNER_MANDATE: bans running test commands outside insetu/core/testing/ (exempting tests/, scripts/, .github/)."""
    violations: List[str] = []
    insetu_dir = Path(repo_root) / "insetu"
    if not insetu_dir.is_dir():
        return violations

    def _flag(fp: Path, line: int, msg: str) -> None:
        rel = fp.relative_to(repo_root).as_posix()
        violations.append(f"❌ [VIOLATION: SINGLE_TEST_RUNNER_MANDATE] {rel}:{line} — {msg}")
        if report:
            report_violation("SINGLE_TEST_RUNNER_MANDATE", fp, line, msg)

    def _is_test_cmd_arg(node: ast.AST) -> bool:
        tokens: List[str] = []
        if isinstance(node, (ast.List, ast.Tuple)):
            for elt in node.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    tokens.append(elt.value)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            tokens.append(node.value)
        joined = " ".join(tokens)
        return any(tok in joined for tok in ("pytest", "run_unit_tests", "-m unittest"))

    for fp in sorted(insetu_dir.rglob("*")):
        if not fp.is_file() or "__pycache__" in fp.parts or "vendor" in fp.parts:
            continue
        rel = fp.relative_to(repo_root).as_posix()
        if rel.startswith(("tests/", "scripts/", ".github/", "insetu/core/testing/")):
            continue
        if fp.suffix == ".py":
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8"), filename=str(fp))
            except (OSError, SyntaxError):
                continue
            exec_aliases = {"execute_binary"}
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom):
                    for a in n.names:
                        if a.name == "execute_binary":
                            exec_aliases.add(a.asname or a.name)
                        if a.name == "run_repo_test_diagnostics":
                            _flag(fp, n.lineno, "Direct import of retired 'run_repo_test_diagnostics' is banned; use testing.run.")
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call):
                    continue
                is_exec = (
                    (isinstance(n.func, ast.Name) and n.func.id in exec_aliases)
                    or (isinstance(n.func, ast.Attribute) and n.func.attr in ("run", "popen") and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == "exec")
                )
                if is_exec and n.args and _is_test_cmd_arg(n.args[0]):
                    _flag(fp, n.lineno, "Test runner command executed outside insetu/core/testing/.")
                if isinstance(n.func, ast.Attribute) and n.func.attr == "call" and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value in ("bridge.test", "agent.run_test"):
                    _flag(fp, n.lineno, f"Legacy test capability '{n.args[0].value}' invoked outside insetu/core/testing/.")
        elif fp.suffix == ".md" and "routines" in fp.parts:
            for idx, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), start=1):
                if re.search(r"capability:\s*(?:bridge\.test|agent\.run_test)\b", line):
                    _flag(fp, idx, "Legacy test capability in routine YAML; use testing.request.")
        elif fp.suffix == ".js":
            for idx, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), start=1):
                if re.search(r'["\'](?:bridge/test|agent/run_test)["\']', line):
                    _flag(fp, idx, "Legacy test route called from JS; use testing/* routes.")
    return violations


def check_module_size_ratchet(repo_root: Path = PROJECT_ROOT, report: bool = False) -> List[str]:
    """
    Wave 1 A4.3 (E2): Enforces shrinking line-count ceilings on MODULE_LINE_RATCHET entries
    and fails if any unlisted Python or JS module across akasa, sutram, insetu/core, or insetu/extensions
    exceeds MAX_UNLISTED_MODULE_LINES (800).
    """
    violations: List[str] = []
    insetu_pkg = Path(repo_root) / "insetu"
    scan_targets: List[Tuple[Path, Path]] = []
    if insetu_pkg.exists():
        for sub in ("core", "extensions"):
            if (insetu_pkg / sub).exists():
                scan_targets.append((insetu_pkg / sub, Path(repo_root)))
    if repo_root == PROJECT_ROOT:
        if AKASA_DIR.exists():
            scan_targets.append((AKASA_DIR, PROJECT_ROOT.parent))
        if (PROJECT_ROOT.parent / "sutram" / "sutram" / "js").exists():
            scan_targets.append((PROJECT_ROOT.parent / "sutram" / "sutram" / "js", PROJECT_ROOT.parent))

    for scan_dir, rel_base in scan_targets:
        for fp in sorted(scan_dir.rglob("*")):
            if not fp.is_file() or fp.suffix not in (".py", ".js"):
                continue
            if "vendor" in fp.parts or "__pycache__" in fp.parts or "node_modules" in fp.parts:
                continue
            rel = fp.relative_to(rel_base).as_posix()
            try:
                line_count = len(fp.read_text(encoding="utf-8").splitlines())
            except OSError:
                continue
            ceiling = MODULE_LINE_RATCHET.get(rel, MAX_UNLISTED_MODULE_LINES)
            if line_count > ceiling:
                msg = f"Module '{rel}' has {line_count} lines, exceeding its ceiling of {ceiling} lines."
                violations.append(f"❌ [VIOLATION: MODULE_SIZE_RATCHET] {rel}:1 — {msg}")
                if report:
                    report_violation("MODULE_SIZE_RATCHET", fp, 1, msg)
            elif rel in MODULE_LINE_RATCHET and rel.startswith("insetu/") and line_count < ceiling - 25:
                msg = (
                    f"Module '{rel}' shrank from {ceiling} to {line_count} lines: "
                    f"lower its MODULE_LINE_RATCHET ceiling to {line_count}."
                )
                violations.append(f"❌ [VIOLATION: MODULE_SIZE_RATCHET] {rel}:1 — {msg}")
                if report:
                    report_violation("MODULE_SIZE_RATCHET", fp, 1, msg)
    return violations
