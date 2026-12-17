"""Running git for the git extension: the headless environment, execute_git, the runner branch_identity takes, and
what a failed call said, as text.

Split from engine_git.py (Dec 12) so the git-running layer is one module, as git in core will take it; engine_git keeps
routes, workers and diff compilation, and re-exports these names for existing importers.
"""
import inspect
import subprocess
from pathlib import Path

from insetu.core.sdk import child_env, execute_binary


def get_headless_git_env():
    """Returns a secure OS environment block pre-configured for non-interactive SSH connections."""
    env = child_env("tool")
    env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new"
    return env
def explain_git_failure(e: Exception) -> str:
    """What a failed git call said, as text, with the fix for the failures people hit most (auth, a dead remote)."""
    if isinstance(e, subprocess.TimeoutExpired):
        return f"Git timed out after {e.timeout:g}s reaching the remote. Check the network and the remote URL."
    out = getattr(e, "stderr", None) or getattr(e, "stdout", None) or str(e)
    text = out.decode('utf-8', errors='replace') if isinstance(out, bytes) else str(out)
    if "could not read Username" in text or "No such device" in text:
        return "Authentication failed. Headless Git requires SSH URLs (git@github.com:...) instead of HTTPS, or a cached credential helper."
    return text
def execute_git(*args_tuple, **kwargs):
    """Universal Git command wrapper supporting both logical volumes and physical paths."""
    env = get_headless_git_env()

    # Handle overloaded signatures: (ctx, repo, args) vs (repo_path, args)
    if hasattr(args_tuple[0], 'exec'):
        ctx, target, args = args_tuple[0], args_tuple[1], args_tuple[2]
    else:
        target, args = args_tuple[0], args_tuple[1]
        ctx = None
        # Attempt to dynamically resolve ctx from caller to prevent refactoring 60+ calls
        frame = inspect.currentframe().f_back
        while frame:
            if 'ctx' in frame.f_locals:
                ctx = frame.f_locals['ctx']
                break
            frame = frame.f_back
    check = kwargs.pop('check', True)
    cmd = ['git', '-c', 'core.fsmonitor=false', '-c', 'safe.bareRepository=explicit', '--no-optional-locks'] + args

    target_str = str(target)
    if ctx:
        if target_str.startswith('/') or target_str[1:3] == ':\\' or Path(target_str).is_absolute():
            return ctx.exec.run(cmd, cwd=target_str, check=check, env=env, **kwargs)
        else:
            return ctx.exec.run(cmd, volume=target_str, check=check, env=env, **kwargs)
    else:
        # Fallback for purely decoupled physical executions
        kwargs.setdefault('capture_output', True)
        kwargs.setdefault('text', True)
        return execute_binary(cmd, cwd=target_str, check=check, env=env, **kwargs)
def git_runner(repo_path):
    """Binds execute_git to one repository in the runner shape branch_identity takes."""
    def run(args, check=False, timeout=None, **kwargs):
        if timeout is not None:
            kwargs['timeout'] = timeout
        return execute_git(repo_path, args, check=check, **kwargs)
    return run
