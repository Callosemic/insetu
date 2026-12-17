import os
import re
import shlex
import time
import zipfile
import tarfile
import subprocess
import sys
import shutil
import json
from pathlib import Path
from typing import TypedDict, Optional
from insetu.core.protected_changes import save_from_ui_tool_or_raise
from insetu.core.sdk import InSetuExtension, child_env, execute_binary, fetch_url, get_repo_path
from insetu.extensions.git.engine_git import configured_repo, execute_git
# Declarative schema for Semantic Release parameters
UPDATE_SETTINGS_SCHEMA = [
    {
        "id": "commit_parser",
        "label": "Commit Parser Style",
        "type": "select",
        "scope": "repo",
        "options": [
            {"value": "conventional", "label": "Conventional Commits (Angular)"},
            {"value": "emoji", "label": "Emoji"},
            {"value": "scipy", "label": "SciPy"}
        ],
        "default": "conventional",
        "description": "The commit parsing convention utilized to calculate the next semantic version."
    },
    {
        "id": "auto_publish",
        "label": "Auto-Publish after Bump",
        "type": "boolean",
        "scope": "repo",
        "default": False,
        "description": "If enabled, successfully bumping the version will immediately trigger distribution."
    },
    {
        "id": "distribution_target",
        "label": "Distribution Target",
        "type": "select",
        "scope": "repo",
        "options": [
            {"value": "python_pypi", "label": "Python (PyPI + VCS)"},
            {"value": "vcs_only", "label": "VCS Only (Git Tag & GitHub Release)"},
            {"value": "disabled", "label": "Disabled (Version Bump Only)"}
        ],
        "default": "python_pypi",
        "description": "Destination registry for package artifacts upon release."
    },
    {
        "id": "pypi_token",
        "label": "PyPI Distribution Token",
        "type": "password",
        "scope": "workspace",
        "secure": True,
        "default": "",
        "description": "Token utilized for authentication during the PyPI publishing phase."
    },
    {
        "id": "github_token",
        "label": "GitHub Personal Access Token",
        "type": "password",
        "scope": "workspace",
        "secure": True,
        "default": "",
        "description": "Token utilized to authenticate with the GitHub API for Release card creation."
    }
]
update_bp = InSetuExtension(
    'update', 
    __name__, 
    title="Semantic Update", 
    description="Automated semantic versioning and package distribution.", 
    settings_schema=UPDATE_SETTINGS_SCHEMA,
    external_dependencies=['semantic_release', 'build', 'twine'],
    external_binaries=['git'],
)
__depends__ = ['git']

class UpdateRepoPayload(TypedDict):
    repo: str

class UpdatePreviewBumpPayload(TypedDict, total=False):
    repo: str
    prerelease: Optional[bool]
def _save_pyproject(ctx, logical_pyproject: str, content: str) -> None:
    save_from_ui_tool_or_raise(ctx.workspace_id, logical_pyproject, content, source="update")
    ctx.sync_vfs_barrier()


def _get_valid_repo_path(ctx, repo):
    """Helper to resolve and validate physical repository boundaries."""
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")
    return repo_path

def _require_clean_tree(repo_path, action_name):
    """Helper to enforce strict working tree cleanliness."""
    status_check = execute_git(repo_path, ['status', '--porcelain', '-uall'], check=False)
    if status_check.stdout.strip():
        raise RuntimeError(f"Working tree is not clean. Please commit or stash your changes before {action_name}.")
def _clean_semantic_release_logs(log_text):
    """Helper to strip timestamps, file references, and commit parsing verbosity from semantic-release output."""
    if not log_text: return ""

    noise_patterns = [
        r'^\s*INFO\s+parsing commit',
        r'^\s*INFO\s+\[.*?\]\s+(?:adding|excluding) commit',
        r'^\s*INFO\s+Excluding commit',
        r'^\s*INFO\s+found \d+ previous tags',
        r'^\s*WARNING\s+Token value is missing!',
        r'^\s*INFO\s+Forcing use of .* as the prerelease token'
    ]
    combined_noise = re.compile('|'.join(noise_patterns), re.IGNORECASE)

    filtered_lines = [
        line for line in log_text.splitlines() 
        if not combined_noise.search(line)
    ]

    clean_log = "\n".join(filtered_lines)
    clean_log = re.sub(r'\[\d{2}:\d{2}:\d{2}\]\s*', '', clean_log)
    clean_log = re.sub(r'\b[a-zA-Z_]+\.py:\d+\b', '', clean_log)
    return re.sub(r'\n{3,}', '\n\n', clean_log).strip()
@update_bp.worker("bump_task")
def _background_bump_task(ctx, repo: str, prerelease: bool = False):
    """Phase 1: Validates tree integrity, calculates versions, and updates the changelog."""
    repo_path = _get_valid_repo_path(ctx, repo)
    ctx.jobs.update_progress("Validating working tree integrity...")
    _require_clean_tree(repo_path, "initiating a release bump")
    delayed_job_id = f"cmp_del_{ctx.workspace_id}"
    ctx.jobs.cancel(delayed_job_id)

    dist_dir = Path(repo_path) / "dist"
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    ctx.jobs.update_progress("Calculating semantic version and bumping repository...")
    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    pyproject_content = ctx.vfs.read(logical_pyproject) or ""
    cp_match = re.search(r'^commit_parser\s*=\s*[\'"]([^\'"]*)[\'"]', pyproject_content, re.MULTILINE)
    toml_commit_parser = cp_match.group(1) if cp_match else None
    # Environment Variable Injection for Parser Settings
    env = child_env("tool")
    parser_style = ctx.settings.get("commit_parser", None, repo=repo) or toml_commit_parser or "conventional"
    if parser_style == "angular": parser_style = "conventional"
    env["PSR_COMMIT_PARSER"] = parser_style
    auto_publish = bool(ctx.settings.get("auto_publish", False, repo=repo))
    dist_target = ctx.settings.get("distribution_target", "python_pypi", repo=repo)

    pr_match = re.search(r'^prerelease_token\s*=\s*[\'"]([^\'"]*)[\'"]', pyproject_content, re.MULTILINE)
    prerelease_token = pr_match.group(1) if pr_match else "rc"
    cmd = ['semantic-release', 'version']

    if prerelease:
        cmd.extend(['--as-prerelease', '--prerelease-token', prerelease_token])

    if dist_target == "disabled":
        cmd.extend(['--no-push', '--skip-build'])
    elif dist_target == "vcs_only":
        cmd.append('--skip-build')
    res = execute_binary(
        cmd, 
        cwd=repo_path, 
        capture_output=True, 
        text=True, 
        check=False,
        env=env
    )
    clean_log = _clean_semantic_release_logs(res.stderr)

    # Combine stderr (evaluation logs) and stdout (raw version)
    output = f"{clean_log}\n\nNext Version: {res.stdout.strip()}".strip()

    if res.returncode != 0:
        if "no release" in clean_log.lower() or "nothing to do" in clean_log.lower():
            return {"message": "No version bump required.", "artifact": {"output": output}}

        tag_check = execute_git(repo_path, ['tag', '--points-at', 'HEAD'], check=False)
        if tag_check.returncode == 0 and tag_check.stdout.strip():
            output += f"\n\n⚠️ Local version bump and tag ({tag_check.stdout.strip()}) succeeded, but remote VCS publishing/pushing failed."
            return {"message": "Version bumped locally with VCS warnings.", "artifact": {"output": output}}

        err_msg = res.stderr.strip() if res.stderr else res.stdout.strip()
        raise RuntimeError(f"Semantic Release Engine Failed:\n{err_msg}")
    # Cancel any delayed compile queued by the watchdog during semantic-release writes
    ctx.jobs.cancel(delayed_job_id)

    # Reconcile code index and RAG contexts with the newly committed release artifacts
    ordered_steps = ctx.resolve_dag_chain('register_compilation_steps')
    if ordered_steps:
        ctx.jobs.submit_chain(
            ordered_steps,
            on_complete_hook="compilation_sequence_complete",
            job_category="system_background",
            force_full=False
        )
    # Evaluate Phase 2 Automation
    if auto_publish:
        ctx.jobs.update_progress("Auto-publish enabled. Routing to distribution pipeline...")
        ctx.jobs.submit("publish_task", repo=repo, job_category="system_background")
        output += "\n\nAuto-publish workflow triggered."
    return {"message": "Version bumped successfully.", "artifact": {"output": output}}
def _execute_twine_upload(ctx, repo, repo_path, base_env):
    """Helper function to standardize PyPI distribution via Twine."""
    ctx.jobs.update_progress("Uploading to PyPI via twine...")
    env = base_env.copy()

    pypi_token = ctx.settings.get("pypi_token", "") or os.getenv("TWINE_PASSWORD", "") or os.getenv("PYPI_TOKEN", "")
    if pypi_token:
        env["TWINE_PASSWORD"] = pypi_token
        env["TWINE_USERNAME"] = "__token__"
    upload_res = execute_binary(["twine", "upload", "dist/*"], cwd=repo_path, capture_output=True, text=True, check=False, env=env)

    log = f"=== TWINE UPLOAD STDOUT ===\n{upload_res.stdout}\n=== TWINE UPLOAD STDERR ===\n{upload_res.stderr}"
    if upload_res.returncode != 0:
        raise RuntimeError(f"PyPI upload failed:\n{upload_res.stderr or upload_res.stdout}")

    return log
def _build_and_validate_distribution(ctx, repo_path):
    dist_dir = Path(repo_path) / "dist"
    if dist_dir.exists():
        shutil.rmtree(dist_dir)

    log_lines = []
    ctx.jobs.update_progress("Building distribution artifacts (sdist & wheel)...")
    build_res = execute_binary(["build"], cwd=repo_path, capture_output=True, text=True, check=False)
    log_lines.append(f"=== BUILD STDOUT ===\n{build_res.stdout}\n=== BUILD STDERR ===\n{build_res.stderr}")
    if build_res.returncode != 0:
        raise RuntimeError(f"Build failed:\n{build_res.stderr or build_res.stdout}")

    ctx.jobs.update_progress("Validating package data in wheel distribution...")
    wheels = list(dist_dir.glob("*.whl"))
    if not wheels:
        raise RuntimeError("No .whl package found in dist/ after build.")

    latest_wheel = max(wheels, key=lambda p: p.stat().st_mtime)
    with zipfile.ZipFile(latest_wheel, 'r') as z:
        archived_files = z.namelist()
        has_package_payload = any(not f.endswith('/') and '.dist-info/' not in f and '.data/' not in f for f in archived_files)
        if not has_package_payload:
            raise RuntimeError(f"Package validation failed: No active code or asset payload found in {latest_wheel.name}.")
    log_lines.append(f"=== WHEEL VALIDATION ===\nVerified package payload present in {latest_wheel.name}")

    ctx.jobs.update_progress("Running twine check on distribution artifacts...")
    twine_check = execute_binary(["twine", "check", "dist/*"], cwd=repo_path, capture_output=True, text=True, check=False)
    log_lines.append(f"=== TWINE CHECK STDOUT ===\n{twine_check.stdout}\n=== TWINE CHECK STDERR ===\n{twine_check.stderr}")
    if twine_check.returncode != 0:
        raise RuntimeError(f"Twine validation failed:\n{twine_check.stderr or twine_check.stdout}")

    return log_lines
@update_bp.worker("first_release_task")
def _background_first_release_task(ctx, repo: str):
    """Initial Release: Builds distribution, validates wheel contents, uploads to PyPI, and tags baseline version."""
    repo_path = _get_valid_repo_path(ctx, repo)
    log_lines = []

    ctx.jobs.update_progress("Validating working tree cleanliness...")
    _require_clean_tree(repo_path, "issuing the initial release")

    dist_target = ctx.settings.get("distribution_target", "python_pypi", repo=repo)
    if dist_target == "python_pypi":
        log_lines.extend(_build_and_validate_distribution(ctx, repo_path))
        log_lines.append(_execute_twine_upload(ctx, repo, repo_path, child_env("tool")))
    else:
        log_lines.append(f"=== BUILD & UPLOAD [SKIPPED] ===\nDistribution target is set to '{dist_target}'.")
    ctx.jobs.update_progress("Tagging initial release in Git...")
    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    content = ctx.vfs.read(logical_pyproject) or ""
    v_match = re.search(r'^version\s*=\s*[\'"]([^\'"]+)[\'"]', content, re.MULTILINE)
    version_str = v_match.group(1) if v_match else "0.1.0"

    tag_res = execute_git(repo_path, ['tag', '-a', f'v{version_str}', '-m', f'v{version_str} initial release baseline'], check=False)
    log_lines.append(f"=== GIT TAG ===\n{tag_res.stdout}")
    if dist_target != "disabled":
        push_res = execute_git(repo_path, ['push', 'origin', f'v{version_str}'], check=False)
        log_lines.append(f"=== GIT PUSH ===\n{push_res.stdout} {push_res.stderr}")
        msg_suffix = "published to PyPI and tagged Git" if dist_target == "python_pypi" else "tagged and pushed to VCS"
    else:
        log_lines.append(f"=== GIT PUSH [SKIPPED] ===\nTarget is 'disabled'. Local tag only.")
        msg_suffix = "tagged locally (VCS push disabled)"

    if dist_target == "python_pypi":
        ctx.store.set(f"update_{repo}.json", "last_publish_time", time.time())

    full_output = "\n\n".join(log_lines)
    return {"message": f"Successfully {msg_suffix}!", "artifact": {"version": version_str, "output": full_output}}
@update_bp.worker("preview_first_release_task")
def _background_preview_first_release_task(ctx, repo: str):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")
    ctx.jobs.update_progress("Evaluating dry-run initial release...")
    status_check = execute_git(repo_path, ['status', '--porcelain', '-uall'], check=False)
    if status_check.stdout.strip():
        raise RuntimeError("Working tree is not clean. Please commit or stash your changes before previewing an initial release.")

    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    content = ctx.vfs.read(logical_pyproject) or ""
    v_match = re.search(r'^version\s*=\s*[\'"]([^\'"]+)[\'"]', content, re.MULTILINE)
    version_str = v_match.group(1) if v_match else "0.1.0"
    log_lines = [
        f"=== DRY RUN: INITIAL PyPI RELEASE ===",
        f"Target Repository: {repo}",
        f"Target Version: v{version_str}"
    ]
    dist_target = ctx.settings.get("distribution_target", "python_pypi", repo=repo)
    if dist_target == "python_pypi":
        log_lines.extend(_build_and_validate_distribution(ctx, repo_path))
        log_lines.append(f"\n=== NEXT STEPS [SKIPPED IN PREVIEW] ===\n- Upload release v{version_str} to PyPI via twine\n- Tag Git with baseline v{version_str}\n- Push tags to origin")
    elif dist_target == "vcs_only":
        log_lines.append(f"\n=== NEXT STEPS [SKIPPED IN PREVIEW] ===\n- Tag Git with baseline v{version_str}\n- Push tags to origin")
    else:
        log_lines.append(f"\n=== NEXT STEPS [SKIPPED IN PREVIEW] ===\n- Tag Git with baseline v{version_str} locally")

    output = "\n\n".join(log_lines)
    return {"message": "Initial release preview generated.", "artifact": {"output": output}}
@update_bp.route('preview_first_release', methods=['POST'], risk="exec", request_schema=UpdateRepoPayload, docstring="Evaluates a dry-run of an initial semantic release and PyPI distribution.")
def api_update_preview_first_release(ctx):
    """Evaluates a dry-run of an initial semantic release and PyPI distribution."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    if not repo:
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("preview_first_release_task", repo=repo, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.worker("publish_task")
def _background_publish_task(ctx, repo: str):
    """Phase 2: Distributes the updated package to configured registries."""
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")
    dist_target = ctx.settings.get("distribution_target", "python_pypi", repo=repo)

    if dist_target == "disabled":
        return {"message": "Publish skipped (Distribution Target is 'disabled').", "artifact": {"output": "No publish actions configured."}}

    ctx.jobs.update_progress("Publishing package to registry...")

    env = child_env("tool")
    pypi_token = ctx.settings.get("pypi_token", "")
    gh_token = ctx.settings.get("github_token", "")

    if pypi_token and dist_target == "python_pypi":
        env["TWINE_PASSWORD"] = pypi_token
        env["TWINE_USERNAME"] = "__token__"

    if gh_token:
        env["GH_TOKEN"] = gh_token

    try:
        log_lines = []

        if dist_target == "python_pypi":
            log_lines.append(_execute_twine_upload(ctx, repo, repo_path, env))

        # Let PSR handle any subsequent VCS/GitHub Release actions if configured
        ctx.jobs.update_progress("Executing semantic-release publish...")
        vcs_res = execute_binary(
            ['semantic-release', 'publish'], 
            cwd=repo_path, 
            capture_output=True, 
            text=True, 
            check=False,
            env=env
        )
        clean_log = _clean_semantic_release_logs(vcs_res.stderr)
        if clean_log or vcs_res.stdout.strip():
            log_lines.append(f"=== VCS PUBLISH ===\n{clean_log}\n{vcs_res.stdout.strip()}".strip())
        if vcs_res.returncode != 0:
            err_msg = vcs_res.stderr.strip() if vcs_res.stderr else vcs_res.stdout.strip()
            raise RuntimeError(f"Semantic Release Publish Failed:\n{err_msg}")

        if dist_target == "python_pypi":
            ctx.store.set(f"update_{repo}.json", "last_publish_time", time.time())

        return {"message": "Package distributed successfully.", "artifact": {"output": "\n\n".join(log_lines)}}

    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else e.stdout.strip()
        raise RuntimeError(f"Semantic Release Publish Failed:\n{err_msg}")
@update_bp.worker("preview_bump_task")
def _background_preview_bump_task(ctx, repo: str, prerelease: bool = False):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")
    ctx.jobs.update_progress("Evaluating dry-run semantic version bump...")
    status_check = execute_git(repo_path, ['status', '--porcelain', '-uall'], check=False)
    if status_check.stdout.strip():
        raise RuntimeError("Working tree is not clean. Please commit or stash your changes before previewing a release bump.")

    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    pyproject_content = ctx.vfs.read(logical_pyproject) or ""
    cp_match = re.search(r'^commit_parser\s*=\s*[\'"]([^\'"]*)[\'"]', pyproject_content, re.MULTILINE)
    toml_commit_parser = cp_match.group(1) if cp_match else None
    env = child_env("tool")
    parser_style = ctx.settings.get("commit_parser", None, repo=repo) or toml_commit_parser or "conventional"
    if parser_style == "angular": parser_style = "conventional"
    env["PSR_COMMIT_PARSER"] = parser_style

    pr_match = re.search(r'^prerelease_token\s*=\s*[\'"]([^\'"]*)[\'"]', pyproject_content, re.MULTILINE)
    prerelease_token = pr_match.group(1) if pr_match else "rc"
    cmd = ['semantic-release', '-v', '--noop', 'version']
    if prerelease:
        cmd.extend(['--as-prerelease', '--prerelease-token', prerelease_token])

    try:
        res = execute_binary(
            cmd, 
            cwd=repo_path, 
            capture_output=True, 
            text=True, 
            check=True,
            env=env
        )
        clean_log = _clean_semantic_release_logs(res.stderr)

        # Extract the release notes / changelog block
        changelog_match = re.search(r'(?:with the following notes|release notes|changelog):\s*\n(.*?)(?=\n\s*(?:INFO|\[🛡 NOP\]|Next Version:|$))', clean_log, re.DOTALL | re.IGNORECASE)
        if changelog_match and changelog_match.group(1).strip():
            changelog = changelog_match.group(1).strip()
        else:
            changelog = clean_log if clean_log else f"Next Version: {res.stdout.strip()}"

        # Combine stderr (evaluation logs) and stdout (raw version)
        combined_output = f"{clean_log}\n\nNext Version: {res.stdout.strip()}".strip()
        return {"message": "Preview generated.", "artifact": {"output": combined_output, "changelog": changelog}}
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else e.stdout.strip()
        raise RuntimeError(f"Semantic Release Preview Failed:\n{err_msg}")
@update_bp.route('preview_bump', methods=['POST'], request_schema=UpdatePreviewBumpPayload, docstring="Evaluates a dry-run semantic version bump based on commit logs.")
def api_update_preview_bump(ctx):
    """Evaluates a dry-run semantic version bump based on commit logs."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    prerelease = bool(data.get('prerelease', False))
    if not repo: 
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("preview_bump_task", repo=repo, prerelease=prerelease, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.route('bump', methods=['POST'], risk="exec", request_schema=UpdatePreviewBumpPayload, docstring="Calculates semantic version, bumps pyproject.toml, generates changelog, and pushes the release tag.")
def api_update_bump(ctx):
    """Calculates semantic version, bumps pyproject.toml, generates changelog, and pushes the release tag."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    prerelease = bool(data.get('prerelease', False))
    if not repo: 
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("bump_task", repo=repo, prerelease=prerelease, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.worker("preview_publish_task")
def _background_preview_publish_task(ctx, repo: str):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")

    dist_target = ctx.settings.get("distribution_target", "python_pypi", repo=repo)
    if dist_target == "disabled":
        return {
            "message": "Publish preview skipped (Distribution Target is 'disabled').",
            "artifact": {"output": "Distribution Target is set to 'disabled'. No external registry or VCS publish actions will be executed."}
        }

    ctx.jobs.update_progress("Evaluating dry-run semantic publish...")

    env = child_env("tool")
    pypi_token = ctx.settings.get("pypi_token", "")
    gh_token = ctx.settings.get("github_token", "")
    if pypi_token and dist_target == "python_pypi":
        env["TWINE_PASSWORD"] = pypi_token
        env["TWINE_USERNAME"] = "__token__"
    if gh_token:
        env["GH_TOKEN"] = gh_token

    try:
        log_sections = [f"=== DRY RUN: PUBLISH ({dist_target}) ==="]
        if dist_target == "python_pypi":
            dist_dir = Path(repo_path) / "dist"
            wheels = [p.name for p in dist_dir.glob("*.whl")] if dist_dir.exists() else []
            artifacts_str = ", ".join(wheels) if wheels else "dist/*"
            log_sections.append(f"- Will upload {artifacts_str} to PyPI via twine")

        res = execute_binary(
            ['semantic-release', '-v', '--noop', 'publish'], 
            cwd=repo_path, 
            capture_output=True, 
            text=True, 
            check=True,
            env=env
        )
        clean_log = _clean_semantic_release_logs(res.stderr)
        psr_out = f"{clean_log}\n\n{res.stdout.strip()}".strip()
        if psr_out:
            log_sections.append(f"=== VCS RELEASE PREVIEW ===\n{psr_out}")

        combined_output = "\n\n".join(log_sections).strip()
        return {"message": "Publish preview generated.", "artifact": {"output": combined_output}}
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else e.stdout.strip()
        raise RuntimeError(f"Semantic Release Publish Preview Failed:\n{err_msg}")
@update_bp.route('preview_publish', methods=['POST'], request_schema=UpdateRepoPayload, docstring="Evaluates a dry-run distribution publish sequence.")
def api_update_preview_publish(ctx):
    """Evaluates a dry-run distribution publish sequence."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    if not repo: 
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("preview_publish_task", repo=repo, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.route('first_release', methods=['POST'], risk="exec", request_schema=UpdateRepoPayload, docstring="Builds and distributes the initial baseline release and pushes Git tags.")
def api_update_first_release(ctx):
    """Builds and distributes the initial baseline release and pushes Git tags."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    if not repo:
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("first_release_task", repo=repo, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.route('publish', methods=['POST'], risk="exec", request_schema=UpdateRepoPayload, docstring="Distributes the compiled package to configured registries (e.g. PyPI).")
def api_update_publish(ctx):
    """Distributes the compiled package to configured registries (e.g. PyPI)."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    if not repo: 
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("publish_task", repo=repo, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.worker("status_task")
def _background_status_task(ctx, repo: str):
    """Runs the semantic-release CLI off-thread to retrieve the current version."""
    dist_target = ctx.settings.get("distribution_target", "python_pypi", repo=repo)
    repo_path = get_repo_path(repo, ctx.workspace_id)

    if not Path(repo_path).exists():
        return {"message": "Repo not found.", "artifact": {"version": None, "configured": False, "has_pyproject": False, "is_clean": True, "distribution_target": dist_target}}

    is_clean = True
    try:
        status_res = execute_git(repo_path, ['status', '--porcelain', '-uall'], check=False)
        if status_res.stdout.strip():
            is_clean = False
    except Exception:
        pass
    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    content = ctx.vfs.read(logical_pyproject)
    has_pyproject = content is not None
    if content is None:
        content = ""
    configured = "[tool.semantic_release]" in content
    version = None
    has_release = False
    # 1. Parse package name and static baseline version from pyproject.toml
    name_match = re.search(r'^name\s*=\s*[\'"]([^\'"]+)[\'"]', content, re.MULTILINE)
    package_name = name_match.group(1) if name_match else repo

    v_match = re.search(r'^version\s*=\s*[\'"]([^\'"]+)[\'"]', content, re.MULTILINE)
    if v_match:
        version = v_match.group(1)
    b_match = re.search(r'^build_command\s*=\s*[\'"]([^\'"]*)[\'"]', content, re.MULTILINE)
    build_command = b_match.group(1) if b_match else ""
    pr_match = re.search(r'^prerelease_token\s*=\s*[\'"]([^\'"]*)[\'"]', content, re.MULTILINE)
    prerelease_token = pr_match.group(1) if pr_match else "rc"
    cp_match = re.search(r'^commit_parser\s*=\s*[\'"]([^\'"]*)[\'"]', content, re.MULTILINE)
    toml_commit_parser = cp_match.group(1) if cp_match else None
    vcs_match = re.search(r'^vcs_release\s*=\s*(true|false)', content, re.MULTILINE | re.IGNORECASE)
    vcs_release = vcs_match.group(1).lower() == 'true' if vcs_match else True
    has_pypi_token = bool(ctx.settings.get("pypi_token") or os.getenv("TWINE_PASSWORD") or os.getenv("PYPI_TOKEN"))
    has_token = bool(ctx.settings.get("github_token") or os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN"))
    # Check for existing build artifacts to validate Phase 1 success
    latest_build_artifact = None
    if dist_target == "python_pypi":
        dist_dir = Path(repo_path) / "dist"
        if dist_dir.exists():
            wheels = list(dist_dir.glob("*.whl"))
            if wheels:
                latest_build_artifact = max(wheels, key=lambda p: p.stat().st_mtime).name
    env = child_env("tool")
    parser_style = ctx.settings.get("commit_parser", None, repo=repo) or toml_commit_parser or "conventional"
    if parser_style == "angular": parser_style = "conventional"
    env["PSR_COMMIT_PARSER"] = parser_style
    auto_publish = bool(ctx.settings.get("auto_publish", False, repo=repo))

    # 2. If configured, let the CLI take precedence (as it resolves Git tags accurately)
    next_version = None
    has_pending_bump = False
    bump_reason = None

    if configured:
        try:
            res = execute_binary(
                ['semantic-release', 'version', '--print-last-released'], 
                cwd=repo_path, 
                capture_output=True, 
                text=True, 
                check=True,
                env=env
            )
            if res.stdout.strip():
                version = res.stdout.strip()
                has_release = True
        except Exception:
            pass

        if not has_release:
            tag_res = execute_git(repo_path, ['tag', '-l'], check=False)
            if tag_res.returncode == 0 and tag_res.stdout.strip():
                has_release = True

        if is_clean:
            try:
                preview_res = execute_binary(
                    ['semantic-release', '-v', '--noop', 'version'],
                    cwd=repo_path,
                    capture_output=True,
                    text=True,
                    check=False,
                    env=env
                )
                clean_log = _clean_semantic_release_logs(preview_res.stderr)
                calc_v = preview_res.stdout.strip()
                if calc_v and calc_v != version and "no release" not in clean_log.lower() and "nothing to do" not in clean_log.lower():
                    next_version = calc_v
                    has_pending_bump = True
                    bump_reason = f"Unreleased commits detected. Ready to bump version to v{next_version}."
            except Exception as e:
                print(f"⚠️ [Semantic Update] Dry-run version evaluation skipped for '{repo}': {e}")

    # 3. Query PyPI JSON API to verify if the package exists and if this version is published
    pypi_published = False
    pypi_package_exists = False
    if version:
        try:
            clean_version = version.lstrip('v')
            response = fetch_url(f"https://pypi.org/pypi/{package_name}/json", timeout=3)
            if response.status == 200:
                pypi_package_exists = True
                releases = response.json().get("releases", {})
                pypi_published = clean_version in releases or f"v{clean_version}" in releases or version in releases
        except Exception as e:
            print(f"⚠️ [Semantic Update] PyPI validation ping failed for '{package_name}': {e}")
            pypi_published = False
            pypi_package_exists = False
    return {"message": "Status resolved.", "artifact": {"repo": repo,
        "version": version, 
        "next_version": next_version,
        "has_pending_bump": has_pending_bump,
        "bump_reason": bump_reason,
        "package_name": package_name,
        "configured": configured, 
        "has_pyproject": has_pyproject, 
        "is_clean": is_clean, 
        "has_release": has_release, 
        "pypi_published": pypi_published,
        "pypi_package_exists": pypi_package_exists,
        "build_command": build_command,
        "prerelease_token": prerelease_token,
        "latest_build_artifact": latest_build_artifact,
        "vcs_release": vcs_release,
        "has_pypi_token": has_pypi_token,
        "has_token": has_token,
        "distribution_target": dist_target,
        "commit_parser": parser_style,
        "auto_publish": auto_publish,
        "last_publish_time": ctx.store.get(f"update_{repo}.json", "last_publish_time", 0.0)
    }}
@update_bp.worker("update_toml_config_task")
def _background_update_toml_config(
    ctx,
    repo: str,
    build_command: Optional[str] = None,
    vcs_release: Optional[bool] = None,
    prerelease_token: Optional[str] = None,
    commit_parser: Optional[str] = None,
):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")
    ctx.jobs.update_progress("Updating pyproject.toml...")
    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    content = ctx.vfs.read(logical_pyproject)
    if content is None:
        raise ValueError("pyproject.toml not found.")

    new_content = content
    if build_command is not None:
        if re.search(r'^build_command\s*=', new_content, re.MULTILINE):
            new_content = re.sub(r'^build_command\s*=\s*[\'"][^\'"]*[\'"]', f'build_command = "{build_command}"', new_content, flags=re.MULTILINE)
        else:
            new_content = re.sub(r'(\[tool\.semantic_release\])', r'\1\nbuild_command = "' + build_command + '"', new_content)
    if prerelease_token is not None:
        if re.search(r'^prerelease_token\s*=', new_content, re.MULTILINE):
            new_content = re.sub(r'^prerelease_token\s*=\s*[\'"][^\'"]*[\'"]', f'prerelease_token = "{prerelease_token}"', new_content, flags=re.MULTILINE)
        else:
            new_content = re.sub(r'(\[tool\.semantic_release\])', r'\1\nprerelease_token = "' + prerelease_token + '"', new_content)
    if commit_parser is not None:
        ctx.settings.set("commit_parser", commit_parser, repo=repo)
        if re.search(r'^commit_parser\s*=', new_content, re.MULTILINE):
            new_content = re.sub(r'^commit_parser\s*=\s*[\'"][^\'"]*[\'"]', f'commit_parser = "{commit_parser}"', new_content, flags=re.MULTILINE)
        else:
            new_content = re.sub(r'(\[tool\.semantic_release\])', r'\1\ncommit_parser = "' + commit_parser + '"', new_content)
    if vcs_release is not None:
        vcs_str = "true" if vcs_release else "false"
        if re.search(r'^vcs_release\s*=', new_content, re.MULTILINE):
            new_content = re.sub(r'^vcs_release\s*=\s*(true|false)', f'vcs_release = {vcs_str}', new_content, flags=re.MULTILINE | re.IGNORECASE)
        else:
            new_content = re.sub(r'(\[tool\.semantic_release\])', r'\1\nvcs_release = ' + vcs_str, new_content)
    _save_pyproject(ctx, logical_pyproject, new_content)

    execute_git(repo_path, ['add', 'pyproject.toml'], check=False)
    status_res = execute_git(repo_path, ['status', '--porcelain', 'pyproject.toml'], check=False)
    if status_res.stdout.strip():
        execute_git(repo_path, ['commit', '-m', f'chore: update semantic_release config in pyproject.toml [skip ci]'], check=False)
    return {"message": "Configuration updated successfully.", "artifact": {"build_command": build_command, "vcs_release": vcs_release, "commit_parser": commit_parser}}
class UpdateTomlPayload(TypedDict, total=False):
    repo: str
    build_command: Optional[str]
    vcs_release: Optional[bool]
    prerelease_token: Optional[str]
    commit_parser: Optional[str]
@update_bp.route('update_toml_config', methods=['POST'], risk="exec", request_schema=UpdateTomlPayload, docstring="Updates semantic release configuration natively in pyproject.toml.")
def api_update_toml_config(ctx):
    """Updates semantic release configuration natively in pyproject.toml."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    build_command = data.get('build_command')
    vcs_release = data.get('vcs_release')
    prerelease_token = data.get('prerelease_token')
    commit_parser = data.get('commit_parser')
    if not repo:
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("update_toml_config_task", repo=repo, build_command=build_command, vcs_release=vcs_release, prerelease_token=prerelease_token, commit_parser=commit_parser, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.worker("manual_build_task")
def _background_manual_build(ctx, repo: str, build_command: Optional[str] = None):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")

    if not build_command:
        build_command = "python -m build"

    ctx.jobs.update_progress(f"Executing manual build: {build_command}...")

    try:
        res = execute_binary(
            shlex.split(build_command),
            cwd=repo_path, 
            capture_output=True, 
            text=True, 
            check=False
        )
        output = f"=== COMMAND: {build_command} ===\n\n=== STDOUT ===\n{res.stdout}\n=== STDERR ===\n{res.stderr}"
        if res.returncode != 0:
            raise RuntimeError(f"Manual build failed with exit code {res.returncode}:\n{output}")

        return {"message": "Manual build completed.", "artifact": {"output": output}}
    except Exception as e:
        raise RuntimeError(f"Manual Build Failed:\n{str(e)}")
class UpdateManualBuildPayload(TypedDict):
    repo: str
    build_command: str
@update_bp.route('manual_build', methods=['POST'], risk="exec", request_schema=UpdateManualBuildPayload, docstring="Executes a manual packaging build via the configured build command.")
def api_update_manual_build(ctx):
    """Executes a manual packaging build via the configured build command."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    build_command = data.get('build_command')
    if not repo:
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("manual_build_task", repo=repo, build_command=build_command, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.route('status', methods=['POST'], request_schema=UpdateRepoPayload, docstring="Retrieves the current semantic versioning and build status of a repository.")
def api_update_status(ctx):
    """Retrieves the current semantic versioning and build status of a repository."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    if not repo: 
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("status_task", repo=repo, job_category="system_background", coalesce="args")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.worker("force_version_task")
def _background_force_version(ctx, repo: str, new_version: str):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError(f"Target repository path not found: {repo}")
    ctx.jobs.update_progress(f"Forcing version to {new_version}...")
    logical_pyproject = f"vfs://{repo}/pyproject.toml"

    content = ctx.vfs.read(logical_pyproject)
    if content is None:
        raise ValueError("pyproject.toml not found.")

    new_content = re.sub(r'^version\s*=\s*[\'"][^\'"]+[\'"]', f'version = "{new_version}"', content, flags=re.MULTILINE)
    _save_pyproject(ctx, logical_pyproject, new_content)
    ctx.jobs.update_progress("Committing and tagging new version...")

    execute_git(repo_path, ['add', 'pyproject.toml'])

    status_res = execute_git(repo_path, ['status', '--porcelain', 'pyproject.toml'], check=False)
    if status_res.stdout.strip():
        execute_git(repo_path, ['commit', '-m', f'chore: force version bump to {new_version} [skip ci]'])

    # Tag the release so semantic-release uses it as the new baseline
    execute_git(repo_path, ['tag', f'v{new_version}'])

    return {"message": f"Successfully forced version to v{new_version}.", "artifact": {"version": new_version}}
class UpdateForceVersionPayload(TypedDict):
    repo: str
    version: str
@update_bp.route('force_version', methods=['POST'], risk="exec", request_schema=UpdateForceVersionPayload, docstring="Forces an explicit version bump and Git tag.")
def api_update_force_version(ctx):
    """Forces an explicit version bump and Git tag."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    version = data.get('version')
    if not repo or not version: 
        return {"error": "A configured repo and a version are required"}, 400

    job_id = ctx.jobs.submit("force_version_task", repo=repo, new_version=version, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.worker("scaffold_task")
def _background_scaffold_task(ctx, repo: str, initial_version: str = "0.1.0"):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError("Target repository path not found.")
    ctx.jobs.update_progress(f"Scaffolding semantic-release (v{initial_version})...")
    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    content = ctx.vfs.read(logical_pyproject)
    if content is None:
        content = ""

    if "[tool.semantic_release]" in content:
        raise ValueError("Semantic release is already configured for this repository.")

    if "[project]" not in content:
        content += f'\n[project]\nname = "{repo}"\nversion = "{initial_version}"\n'
    else:
        if not re.search(r'^version\s*=', content, re.MULTILINE):
            content = re.sub(r'(\[project\])', r'\1\nversion = "' + initial_version + '"', content)
        else:
            content = re.sub(r'^version\s*=\s*[\'"][^\'"]+[\'"]', f'version = "{initial_version}"', content, flags=re.MULTILINE)
    allow_zero = 'allow_zero_version = true\nmajor_on_zero = false' if initial_version.startswith('0.') else ''
    psr_config = f'''
[tool.semantic_release]
version_toml = [
    "pyproject.toml:project.version"
]
assets = [
    "CODE_INDEX.md"
]
commit_parser = "conventional"
vcs_release = false
prerelease_token = "rc"
{allow_zero}
[tool.semantic_release.changelog]
exclude_commit_patterns = [
    \'\'\'(?i)chore(?:\\([^)]*?\\))?: .+$\'\'\',
    \'\'\'(?i)ci(?:\\([^)]*?\\))?: .+$\'\'\'
]
'''
    content += psr_config
    _save_pyproject(ctx, logical_pyproject, content)
    ctx.jobs.update_progress("Committing and tagging initial version...")
    execute_git(repo_path, ['add', 'pyproject.toml'])
    status_res = execute_git(repo_path, ['status', '--porcelain', 'pyproject.toml'], check=False)
    if status_res.stdout.strip():
        execute_git(repo_path, ['commit', '-m', f'chore: initialize semantic versioning at v{initial_version} [skip ci]'])

    # Force the SemVer baseline immediately so the engine respects arbitrary initial numbers
    execute_git(repo_path, ['tag', f'v{initial_version}'], check=False)

    return {"message": f"Successfully initialized at v{initial_version}. Ready for distribution."}
@update_bp.worker("create_dummy_toml_task")
def _background_create_dummy_toml(ctx, repo: str, initial_version: str = "0.1.0"):
    repo_path = get_repo_path(repo, ctx.workspace_id)
    if not Path(repo_path).exists():
        raise ValueError("Target repository path not found.")
    ctx.jobs.update_progress(f"Creating basic pyproject.toml for {repo} (v{initial_version})...")
    logical_pyproject = f"vfs://{repo}/pyproject.toml"
    allow_zero = 'allow_zero_version = true\nmajor_on_zero = false' if initial_version.startswith('0.') else ''
    content = f'''[project]
name = "{repo}"
version = "{initial_version}"
description = "Auto-generated project configuration"
[tool.semantic_release]
version_toml = [
    "pyproject.toml:project.version"
]
assets = [
    "CODE_INDEX.md"
]
commit_parser = "conventional"
vcs_release = false
build_command = ""
prerelease_token = "rc"
{allow_zero}
'''
    _save_pyproject(ctx, logical_pyproject, content)
    ctx.jobs.update_progress("Committing and tagging basic pyproject.toml...")
    execute_git(repo_path, ['add', 'pyproject.toml'])
    status_res = execute_git(repo_path, ['status', '--porcelain', 'pyproject.toml'], check=False)
    if status_res.stdout.strip():
        execute_git(repo_path, ['commit', '-m', f'chore: add basic pyproject.toml [skip ci]'])
    # Force the SemVer baseline immediately so the engine respects arbitrary initial numbers
    execute_git(repo_path, ['tag', f'v{initial_version}'])

    # Default polyglot dummy TOML repositories to VCS-only distribution unless explicitly configured
    if ctx.settings.get("distribution_target", None, repo=repo) is None:
        ctx.settings.set("distribution_target", "vcs_only", repo=repo)

    return {"message": f"Successfully created pyproject.toml and established baseline v{initial_version}."}
class UpdateInitPayload(TypedDict, total=False):
    repo: str
    initial_version: Optional[str]
@update_bp.route('create_dummy_toml', methods=['POST'], risk="exec", request_schema=UpdateInitPayload, docstring="Creates a basic pyproject.toml to establish semantic versioning baseline.")
def api_update_create_dummy_toml(ctx):
    """Creates a basic pyproject.toml to establish semantic versioning baseline."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    initial_version = data.get('initial_version', '0.1.0')
    if not repo: return {"error": "A configured repo is required"}, 400
    job_id = ctx.jobs.submit("create_dummy_toml_task", repo=repo, initial_version=initial_version, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202
@update_bp.route('eligible_repos', methods=['GET'], docstring="Returns a mapping of repositories eligible for semantic updates based on the presence of a pyproject.toml file.")
def api_update_eligible_repos(ctx):
    """Returns a mapping of repositories eligible for semantic updates based on the presence of a pyproject.toml file."""
    eligibility = {}
    for r in ctx.config.get("target_repos", []):
        repo = r.get("repo_dir")
        if not repo: continue
        repo_path = get_repo_path(repo, ctx.workspace_id)
        pyproject_file = Path(repo_path).joinpath("pyproject.toml")
        eligibility[repo] = pyproject_file.exists()
    return {"eligibility": eligibility}
@update_bp.route('scaffold', methods=['POST'], risk="exec", request_schema=UpdateInitPayload, docstring="Injects semantic-release configuration into an existing pyproject.toml.")
def api_update_scaffold(ctx):
    """Injects the semantic-release configuration and establishes the initial version directly through the Event Ledger."""
    data = ctx.payload or {}
    repo = configured_repo(ctx, data.get('repo'))
    initial_version = data.get('initial_version', '0.1.0')
    if not repo: 
        return {"error": "A configured repo is required"}, 400

    job_id = ctx.jobs.submit("scaffold_task", repo=repo, initial_version=initial_version, job_category="ui_blocking")
    return {"status": "accepted", "job_id": job_id}, 202