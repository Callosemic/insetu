"""Reaching the remote before a pull: Fetch & Pull's preview of incoming work, and what a pull targets.

Through a git runner, so it lifts into git in core unchanged; the git extension keeps job wiring and pull strategy.
"""
from typing import Any, Dict, Tuple

from insetu.extensions.git.branch_identity import Run, describe_missing_upstream, read_branch_identity, refresh_remote
from insetu.extensions.git.repo_status import pending_operation


def _require_remote(run: Run, repo_label: str) -> None:
    if not run(['remote'], check=False).stdout.strip():
        raise RuntimeError(f"No remote configured for '{repo_label}'. Please add a remote (e.g., 'git remote add origin <url>') via the terminal first.")


def preview_incoming(run: Run, repo_label: str) -> Dict[str, Any]:
    """Fetches (pruning gone branches, re-reading the remote's default) and describes what a pull would bring in."""
    # Pre-flight check: intercept active rebase indicators
    if pending_operation(run) == "rebase":
        raise RuntimeError(f"Active rebase in progress for '{repo_label}'. Please resolve conflicts and run 'git rebase --continue' or 'git rebase --abort' in the terminal before pulling.")
    _require_remote(run, repo_label)
    # Fetch and prune dead tracking branches and re-read the remote's default; a local upstream needs no fetch
    identity = read_branch_identity(run)
    if (identity["upstream"] or {}).get("remote") != ".":
        refresh_remote(run, identity["remote"] or 'origin')
    # The upstream must exist: a gone one is explained (with the branch to switch to), never pointed back at
    identity = read_branch_identity(run)
    if identity["upstream_state"] != "tracking":
        raise RuntimeError(describe_missing_upstream(identity, repo_label))

    remote_target = "@{u}"  # incoming commits and file statistics are read against the configured upstream

    log_res = run(['log', f'HEAD..{remote_target}', '--oneline'], check=False)
    stat_res = run(['diff', '--stat', f'HEAD..{remote_target}'], check=False)

    incoming_log = log_res.stdout.strip()
    if not incoming_log:
        # Fallback to an outright verification if git tracking is desynced but upstream reports commits
        ab_res = run(['rev-list', '--left-right', '--count', 'HEAD...@{u}'], check=False)
        parts = ab_res.stdout.strip().split()
        behind_count = int(parts[1]) if len(parts) == 2 else 0

        if behind_count > 0:
            incoming_log = f"[{behind_count} Incoming commits detected via tracking ref mismatch]"
            stat_res_text = "[Run pull to reconcile divergence]"
        else:
            stat_res_text = ""

    if not incoming_log:
        return {"message": "Already up to date.", "artifact": {"has_changes": False}}
    else:
        stat_out = stat_res.stdout.strip() if 'stat_res_text' not in locals() else stat_res_text
        msg = f"Incoming Commits:\n{incoming_log}\n\nFiles Changed:\n{stat_out}"
        return {"message": msg, "artifact": {"has_changes": True}}


def pull_target(run: Run, repo_label: str) -> Tuple[str, str]:
    """The remote and branch a pull should take, after refusing a rebase in progress and refreshing the remote,
    so an upstream deleted on the remote is explained (with the branch to switch to), not failed inside git pull."""
    if pending_operation(run) == "rebase":
        raise RuntimeError(f"Active rebase in progress for '{repo_label}'. Please resolve conflicts and run 'git rebase --continue' or 'git rebase --abort' in the terminal before pulling.")
    _require_remote(run, repo_label)
    identity = read_branch_identity(run)
    if identity["upstream"] and identity["upstream"]["remote"] != ".":
        refresh_remote(run, identity["upstream"]["remote"])
        identity = read_branch_identity(run)
    # A gone upstream, no upstream or a detached HEAD is explained here, never handed to git pull to guess.
    if identity["upstream_state"] != "tracking":
        raise RuntimeError(describe_missing_upstream(identity, repo_label))
    return identity["upstream"]["remote"], identity["upstream"]["branch"]
