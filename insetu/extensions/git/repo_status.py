"""One repository's status for the Git tab: working tree, pending operation, sync, conflicts and branch identity.

Read from local state only (no network). Takes the same git runner as branch_identity, so it lifts into git in core
unchanged.
"""
from typing import Any, Dict, Optional

from insetu.extensions.git.branch_identity import Run, git_dir, offers_track_default, read_branch_identity, stale_branches


def pending_operation(run: Run) -> Optional[str]:
    """"rebase" or "merge" when one is under way, else None; reads the real git dir, so worktrees count."""
    found = git_dir(run)
    if not found:
        return None
    if (found / 'rebase-merge').exists() or (found / 'rebase-apply').exists():
        return "rebase"
    if (found / 'MERGE_HEAD').exists():
        return "merge"
    return None


def read_repo_status(run: Run) -> Dict[str, Any]:
    """One repository's working-tree status and branch identity, read from local state only (no network)."""
    try:
        check_git = run(['rev-parse', '--is-inside-work-tree'], check=False)
        if check_git.returncode != 0 or 'true' not in check_git.stdout.lower():
            return {"is_git": False}
        identity = read_branch_identity(run)
        current_branch = identity["branch"] or ""
        operation = pending_operation(run)
        if not current_branch:
            if operation == "rebase":
                try:
                    head_name = (git_dir(run) / 'rebase-merge' / 'head-name').read_text().strip()
                    current_branch = f"REBASING {head_name.replace('refs/heads/', '')}"
                except Exception:
                    current_branch = "REBASING"
            elif operation == "merge":
                current_branch = "MERGING"
            else:
                current_branch = "DETACHED HEAD"

        br_res = run(['branch', '--format=%(refname:short)'], check=False)
        branches = [b.strip() for b in br_res.stdout.splitlines() if b.strip()]
        ahead_behind = ""
        try:
            remote_res = run(['remote', '-v'], check=False)
            remotes_out = remote_res.stdout.lower()

            # 1. Verify a remote exists and has an online network protocol
            has_remote = bool(remotes_out.strip())
            is_online = any(proto in remotes_out for proto in ['http://', 'https://', 'git@', 'ssh://', 'github.com', 'gitlab.com'])

            if has_remote and identity["upstream_state"] == "gone":
                # The branch tracks a remote branch that no longer exists: never shown as in sync.
                ahead_behind = "⚠️ Upstream gone"
            elif not has_remote or not is_online:
                ahead_behind = "☁️ Local Only"
            else:
                try:
                    # 2. Compare HEAD against its configured upstream tracking branch
                    ab_res = run(['rev-list', '--left-right', '--count', 'HEAD...@{u}'], check=True)
                    parts = ab_res.stdout.strip().split()
                    if len(parts) == 2:
                        ahead, behind = int(parts[0]), int(parts[1])
                        if ahead > 0 or behind > 0:
                            ahead_behind = f"{f'⬆️ {ahead}' if ahead > 0 else ''} {f'⬇️ {behind}' if behind > 0 else ''}".strip()
                        else:
                            ahead_behind = "✔️ Sync"
                    else:
                        ahead_behind = "☁️ Local Only"
                except Exception:
                    ahead_behind = "☁️ Local Only" # No upstream configured or no commits yet
        except Exception:
            has_remote = False
            ahead_behind = "☁️ Local Only"

        try:
            status_res = run(['status', '--porcelain'], check=False)
            # Detect unmerged states: DD, AU, UD, UA, DU, AA, UU
            conflicts = [line[3:] for line in status_res.stdout.splitlines() if len(line) >= 2 and line[:2] in ('DD', 'AU', 'UD', 'UA', 'DU', 'AA', 'UU')]
        except Exception:
            conflicts = []
        return {
            "is_git": True, "current": current_branch, "branches": branches, "sync_status": ahead_behind,
            "conflicts": conflicts, "has_remote": has_remote, "pending_operation": operation,
            "upstream": identity["upstream"], "upstream_state": identity["upstream_state"],
            "remote_default": identity["remote_default"], "remote_branches": identity["remote_branches"],
            "stale_branches": stale_branches(run), "offer_track_default": offers_track_default(identity),
        }
    except Exception:
        return {"is_git": False}
