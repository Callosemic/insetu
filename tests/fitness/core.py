import os
from pathlib import Path
def collect_unique_files(directories, extensions):
    seen = set()
    for directory in directories:
        for root, dirs, files in os.walk(directory):
            if "vendor" in dirs: dirs.remove("vendor")
            if "node_modules" in dirs: dirs.remove("node_modules")
            for file in files:
                if any(file.endswith(ext) for ext in extensions):
                    fp = (Path(root) / file).resolve()
                    if fp not in seen:
                        seen.add(fp)
                        yield fp

# --- CONFIGURATION ---
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = PROJECT_ROOT / "insetu"
AKASA_DIR = PROJECT_ROOT.parent / "akasa" / "akasa"
SUTRAM_DIR = PROJECT_ROOT.parent / "sutram"
FRONTEND_DIR = BACKEND_DIR / "static" / "js"
# Whitelists for legitimate use-cases to prevent false positives
AKASA_MEMBRANE_WHITELIST = (
    "insetu/core/sdk/__init__.py",
)
# DIRECT_WRITE_BAN (write rules model §4, round 4): code in inSetu's own process writes through the VFS, without
# exception, except these declared writers, each with why. Keyed by path from the project root; the list may only
# shrink: an entry whose file no longer writes directly is reported (DIRECT_WRITER_STALE) so it comes off.
DECLARED_DIRECT_WRITERS = {
    "insetu/cli.py": "The CLI: sets up the control folder before any kernel exists.",
    "insetu/core/system/cli_commands.py": "The CLI's commands: init, service files, scaffolds; a person runs them.",
    "insetu/fallback_bridge.py": "The lifeboat: works when inSetu itself is broken.",
    "insetu/app.py": "The fire drill's .panic_lock, a control store in the control folder (12-22), part of the lifeboat's path.",
    "insetu/core/system/legacy.py": "The control folder's legacy migration at boot: runs while an old .insetu/ext/ remains ('no legacy before 1.0').",
    "insetu/core/attestations.py": "The install's sealing key under ~/.insetu, owner-only and created exclusively; a control store, never in a workspace.",
    "insetu/extensions/publish/engine_publish.py": "Writes only its scratch folder and the control cache's publish output.",
    "insetu/extensions/update/engine_update.py": "Removes a repository's dist/ before a build; its routes are a person's (risk exec).",
    "insetu/core/cartographer/index_claim.py": "The index claim file in a repository's .git: inSetu's own bookkeeping, never a tracked file.",
    "insetu/core/llm/llm_catalog.py": "The headless catalog export for CI: writes the path its caller names, outside any workspace.",
}
SQLITE_WHITELIST = ["db.py", "workers.py", "__init__.py"]
SUBPROCESS_WHITELIST = ["engine_git.py", "engine_format.py", "cartographer.py", "cli.py", "cli_commands.py", "engine_bridge.py", "utils_core.py", "engine_term.py", "engine_hooks.py", "engine_topology.py", "engine_remote.py", "engine_update.py", "engine_publish.py", "engine_cronic.py", "engine_preview.py", "process.py"]
EXECUTE_BINARY_WHITELIST = ["utils_core.py", "cli.py", "cli_commands.py", "engine_remote.py", "engine_preview.py", "fallback_bridge.py", "process.py"]
HEX_COLOR_WHITELIST = ["style.css"]

class FitnessState:
    violations_found = 0
def report_violation(rule_name, filepath, line_num, message):
    FitnessState.violations_found += 1
    try:
        # Sanitize absolute local system paths to prevent environmental leakage
        rel_path = Path(filepath).resolve().relative_to(PROJECT_ROOT.resolve())
        display_path = f"[workspace]/insetu/{rel_path.as_posix()}"
    except ValueError:
        display_path = Path(filepath).as_posix()

    print(f"❌ [VIOLATION: {rule_name}] {display_path}:{line_num}")
    print(f"   ↳ {message}\n")