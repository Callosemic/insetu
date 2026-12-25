"""Branch identity: which branch a repository is on, what it tracks, and what the remote calls its default.

Plan: docs/plans/archived/2026-12-11-branch-identity.md. Written to lift into git in core unchanged: nothing here knows about
workspaces, jobs or the UI. Every function takes `run(args, check=False, timeout=None) -> CompletedProcess`, a git
runner already bound to one repository.

Rules this module enforces:
- A gone upstream is never recreated by a push.
- The fix is one move: rename the current branch to the remote's default and track it, keeping local commits.
- Publishing uses one branch name on both sides, and never relies on the person's global git config for it.
"""
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

Run = Callable[..., subprocess.CompletedProcess]

NETWORK_TIMEOUT = 30
_HEADS = "refs/heads/"


class UpstreamGone(RuntimeError):
    """The current branch tracks a remote branch that no longer exists."""

    def __init__(self, message: str, identity: Dict):
        super().__init__(message)
        self.identity = identity


def _out(run: Run, args: List[str]) -> Optional[str]:
    res = run(args, check=False)
    if res.returncode != 0:
        return None
    return (res.stdout or "").strip() or None


def _ref_exists(run: Run, ref: str) -> bool:
    return run(["show-ref", "--verify", "--quiet", ref], check=False).returncode == 0


def git_dir(run: Run) -> Optional[Path]:
    """The repository's git directory, also right in worktrees and submodules, where `.git` is a file."""
    found = _out(run, ["rev-parse", "--absolute-git-dir"])
    return Path(found) if found else None


def _remotes(run: Run) -> List[str]:
    return [r for r in (_out(run, ["remote"]) or "").splitlines() if r.strip()]


def read_branch_identity(run: Run) -> Dict:
    """Reads the identity from local refs and config only. Refresh first (refresh_remote) when it must be current."""
    branch = _out(run, ["symbolic-ref", "--quiet", "--short", "HEAD"])
    upstream = None
    state = "none"
    if branch:
        up_remote = _out(run, ["config", "--get", f"branch.{branch}.remote"])
        merge = _out(run, ["config", "--get", f"branch.{branch}.merge"])
        if up_remote and merge and merge.startswith(_HEADS):
            up_branch = merge[len(_HEADS):]
            upstream = {"remote": up_remote, "branch": up_branch}
            tracking_ref = f"{_HEADS}{up_branch}" if up_remote == "." else f"refs/remotes/{up_remote}/{up_branch}"
            state = "tracking" if _ref_exists(run, tracking_ref) else "gone"

    remotes = _remotes(run)
    if upstream and upstream["remote"] != ".":
        remote = upstream["remote"]
    else:
        remote = "origin" if "origin" in remotes else (remotes[0] if remotes else None)

    remote_default = None
    remote_branches: List[str] = []
    if remote:
        prefix = f"{remote}/"
        head = _out(run, ["symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD"])
        if head and head.startswith(prefix):
            remote_default = head[len(prefix):]
        listed = _out(run, ["for-each-ref", "--format=%(refname)", f"refs/remotes/{remote}/"]) or ""
        full_prefix = f"refs/remotes/{remote}/"
        remote_branches = sorted(
            line[len(full_prefix):] for line in listed.splitlines()
            if line.startswith(full_prefix) and line != f"{full_prefix}HEAD"
        )

    return {
        "branch": branch,
        "upstream": upstream,
        "upstream_state": state,
        "remote": remote,
        "remote_default": remote_default,
        "remote_branches": remote_branches,
    }


def refresh_remote(run: Run, remote: str, timeout: int = NETWORK_TIMEOUT) -> None:
    """Brings remote-tracking refs up to date: drops deleted branches and re-reads the remote's default."""
    run(["fetch", "--prune", remote], check=True, timeout=timeout)
    # Fails harmlessly on an empty remote, which has no default yet.
    run(["remote", "set-head", remote, "--auto"], check=False, timeout=timeout)


def refresh_if_stale(run: Run, min_age_seconds: int = 300, now: Optional[float] = None) -> str:
    """Refreshes the remote's branches unless they were fetched within `min_age_seconds` (by anything that fetches).

    Returns "refreshed", "fresh" or "no_remote"; a failed fetch raises for the caller to report.
    """
    remote = read_branch_identity(run)["remote"]
    if not remote:
        return "no_remote"
    found = git_dir(run)
    fetch_head = found / "FETCH_HEAD" if found else None
    now = time.time() if now is None else now
    try:
        if fetch_head and fetch_head.exists() and now - fetch_head.stat().st_mtime < min_age_seconds:
            return "fresh"
    except FileNotFoundError:  # removed between the check and the read: treat as never fetched
        pass
    refresh_remote(run, remote)
    return "refreshed"


def offers_track_default(identity: Dict) -> bool:
    """Whether "Switch to <default>" fits: the upstream is gone and the remote's default is another branch, or the
    branch is master with no upstream (git's own default name follows the remote's default, as when publishing)."""
    branch, default, state = identity.get("branch"), identity.get("remote_default"), identity.get("upstream_state")
    if not branch or not default:
        return False
    if state == "gone":
        return default != (identity.get("upstream") or {}).get("branch")
    return state == "none" and branch == "master" and default != "master" and branch not in identity.get("remote_branches", [])


def describe_missing_upstream(identity: Dict, repo_label: str) -> str:
    """What to tell the person when the branch has no usable upstream. Never points back at a deleted branch."""
    branch = identity.get("branch")
    if not branch:
        return f"'{repo_label}' is in a detached HEAD state, so there is no branch to pull into or push."
    remote = identity.get("remote") or "origin"
    default = identity.get("remote_default")
    if identity.get("upstream_state") == "gone":
        up = identity["upstream"]
        msg = f"'{repo_label}': branch '{branch}' tracks {up['remote']}/{up['branch']}, which no longer exists on the remote."
        if offers_track_default(identity):
            msg += f" The remote's default branch is '{default}'. Use \"Switch to {default}\" on the repository card."
        else:
            msg += " Switch to a branch the remote has before pulling or pushing."
        return msg
    if branch in identity.get("remote_branches", []):
        return (f"'{repo_label}': branch '{branch}' has no upstream. To track the remote's copy, run:\n\n"
                f"git branch --set-upstream-to={remote}/{branch} {branch}")
    if offers_track_default(identity):
        return (f"'{repo_label}': branch '{branch}' has no upstream and the remote has no branch of that name. "
                f"The remote's default branch is '{default}'; use \"Switch to {default}\" on the repository card.")
    if default:
        return (f"'{repo_label}': branch '{branch}' has no upstream and the remote has no branch of that name. "
                f"Push it to publish it, or check out '{default}' with Switch Branch.")
    return f"'{repo_label}': branch '{branch}' has no upstream. Push it to publish it."


def push_current_branch(run: Run, repo_label: str) -> subprocess.CompletedProcess:
    """Pushes HEAD to its upstream, or publishes the branch under its own name when it has none.

    Refuses a gone upstream instead of recreating it. Raises CalledProcessError for git's own refusals
    (rejected, authentication), which callers already explain.
    """
    identity = read_branch_identity(run)
    branch = identity["branch"]
    if not branch:
        raise RuntimeError(describe_missing_upstream(identity, repo_label))
    upstream = identity["upstream"]
    if upstream and upstream["remote"] == ".":
        # Pushing would publish it and replace that tracking; the person decides, not a push.
        raise RuntimeError(f"'{repo_label}': branch '{branch}' tracks the local branch '{upstream['branch']}', so there "
                           f"is no remote to push it to. Push from '{upstream['branch']}', or set an upstream first.")
    if upstream:
        refresh_remote(run, upstream["remote"])
        identity = read_branch_identity(run)
        if identity["upstream_state"] == "gone":
            raise UpstreamGone(describe_missing_upstream(identity, repo_label), identity)
        return run(["push", upstream["remote"], f"HEAD:{_HEADS}{upstream['branch']}"], check=True)
    remote = identity["remote"]
    if not remote:
        raise RuntimeError(f"No remote configured for '{repo_label}'. Use \"Connect Remote\" on the repository card first.")
    # Publishing: refresh first, so master follows the remote's default (as Connect Remote does), never recreating it.
    refresh_remote(run, remote)
    identity = read_branch_identity(run)
    if offers_track_default(identity):
        raise RuntimeError(describe_missing_upstream(identity, repo_label))
    return run(["push", "-u", remote, branch], check=True)


def track_remote_default(run: Run, target: Optional[str] = None) -> Dict:
    """Renames the current branch to the remote's default (or `target`) and tracks it. Keeps every local commit.

    Refuses while the upstream is still live, when a different local branch already has the name, or when the
    remote has no such branch. Deletes nothing.
    """
    identity = read_branch_identity(run)
    branch = identity["branch"]
    if not branch:
        raise RuntimeError("Detached HEAD: check out a branch first.")
    if not _has_commits(run):
        raise RuntimeError(f"'{branch}' has no commits yet, so there is nothing to rename. Check out the remote's "
                           f"branch with Switch Branch instead.")
    remote = identity["remote"]
    if not remote:
        raise RuntimeError("No remote configured.")
    refresh_remote(run, remote)
    identity = read_branch_identity(run)
    if identity["upstream_state"] == "tracking":
        up = identity["upstream"]
        raise RuntimeError(f"'{branch}' still tracks {up['remote']}/{up['branch']}, which exists. Use Switch Branch instead.")
    target = (target or identity["remote_default"] or "").strip()
    if not target:
        raise RuntimeError(f"The remote '{remote}' reports no default branch. Name the branch to track.")
    if target not in identity["remote_branches"]:
        raise RuntimeError(f"The remote '{remote}' has no branch '{target}'.")
    if target != branch:
        if _ref_exists(run, f"{_HEADS}{target}"):
            raise RuntimeError(f"A local branch '{target}' already exists. Check it out with Switch Branch, or rename it first.")
        run(["branch", "-m", "--", branch, target], check=True)
    run(["branch", f"--set-upstream-to={remote}/{target}", "--", target], check=True)
    return read_branch_identity(run)


class UnmergedWork(RuntimeError):
    """A stale branch holds commits the current branch does not have; deleting it needs a second yes."""

    def __init__(self, message: str, branch: str, unmerged: List[str]):
        super().__init__(message)
        self.branch = branch
        self.unmerged = unmerged


def _has_commits(run: Run) -> bool:
    return run(["rev-parse", "--verify", "--quiet", "HEAD"], check=False).returncode == 0


def _unmerged(run: Run, branch: str) -> List[str]:
    """Commits on `branch` that HEAD does not have, newest first, as "<short sha> <subject>".
    With no commits on HEAD yet (an unborn branch), every commit on `branch` counts."""
    since = f"HEAD..{_HEADS}{branch}" if _has_commits(run) else f"{_HEADS}{branch}"
    out = _out(run, ["log", "--format=%h %s", since]) or ""
    return [line for line in out.splitlines() if line.strip()]


def stale_branches(run: Run) -> List[Dict]:
    """Local branches, other than the current one, whose upstream is gone (read offline, like status).

    One for-each-ref reads every branch's upstream and one the remote-tracking refs; only the stale branches cost a
    further call (their unmerged commits). Gone is read from refs, not from git's localized "[gone]" text.
    """
    current = _out(run, ["symbolic-ref", "--quiet", "--short", "HEAD"])
    fmt = "%(refname:short)%00%(upstream:remotename)%00%(upstream:remoteref)"
    listed = _out(run, ["for-each-ref", f"--format={fmt}", _HEADS]) or ""
    tracking = set((_out(run, ["for-each-ref", "--format=%(refname)", "refs/remotes/"]) or "").splitlines())
    stale = []
    for line in listed.splitlines():
        parts = line.split("\0")
        if len(parts) != 3:
            continue
        branch, remote, merge = (p.strip() for p in parts)
        if not branch or branch == current or not remote or remote == "." or not merge.startswith(_HEADS):
            continue
        if f"refs/remotes/{remote}/{merge[len(_HEADS):]}" in tracking:
            continue
        stale.append({"branch": branch, "upstream": {"remote": remote, "branch": merge[len(_HEADS):]},
                      "unmerged": _unmerged(run, branch)})
    return stale


def _why_not_stale(run: Run, branch: str, current: str) -> str:
    if not _ref_exists(run, f"{_HEADS}{branch}"):
        return f"There is no local branch '{branch}'."
    if branch == current:
        return f"'{branch}' is the current branch; switch to another branch before deleting it."
    remote = _out(run, ["config", "--get", f"branch.{branch}.remote"])
    merge = _out(run, ["config", "--get", f"branch.{branch}.merge"]) or ""
    if not remote or remote == "." or not merge.startswith(_HEADS):
        return f"'{branch}' has no upstream on a remote, so it is not a branch left behind; it is not deleted here."
    return f"'{branch}' still tracks {remote}/{merge[len(_HEADS):]}, which exists, so it is not deleted here."


def delete_stale_branch(run: Run, branch: str, confirm_unmerged: Optional[List[str]] = None) -> str:
    """Deletes a local branch whose upstream is gone.

    A branch with commits of its own is deleted only when `confirm_unmerged` lists exactly those commits, as the
    warning showed them; a commit added since the warning stops the delete.
    """
    match = next((s for s in stale_branches(run) if s["branch"] == branch), None)
    current = _out(run, ["symbolic-ref", "--quiet", "--short", "HEAD"]) or "HEAD"
    if match is None:
        raise RuntimeError(_why_not_stale(run, branch, current))
    if match["unmerged"] and list(confirm_unmerged or []) != match["unmerged"]:
        count = len(match["unmerged"])
        raise UnmergedWork(
            f"'{branch}' has {count} commit{'s' if count != 1 else ''} that '{current}' does not have. "
            f"Check them first (git log {current}..{branch}); after deleting, only the reflog can bring them back.",
            branch, match["unmerged"])
    run(["branch", "-D", "--", branch], check=True)
    return f"Deleted local branch '{branch}'."


def publish_branch_name(local_branch: Optional[str], remote_default: Optional[str], requested: Optional[str] = None) -> str:
    """The one name a branch is published under.

    The name asked for wins. A branch called master (git's own default name) follows the remote's default, or
    becomes main when the remote has none. Any other branch keeps its own name.
    """
    requested = (requested or "").strip()
    if requested:
        return requested
    if not local_branch or local_branch == "master":
        return remote_default or "main"
    return local_branch


def _reach_remote(run: Run, remote: str) -> Optional[str]:
    """Checks the remote (a name or a URL) answers (raising git's error if not) and returns its default branch, if it has one."""
    res = run(["ls-remote", "--symref", remote, "HEAD"], check=False, timeout=NETWORK_TIMEOUT)
    if res.returncode != 0:
        raise subprocess.CalledProcessError(res.returncode, res.args, res.stdout, res.stderr)
    for line in (res.stdout or "").splitlines():
        if line.startswith("ref: ") and line.endswith("\tHEAD"):
            ref = line[len("ref: "):-len("\tHEAD")]
            if ref.startswith(_HEADS):
                return ref[len(_HEADS):]
    return None


PUBLISH_RESOLUTIONS = (None, "pull", "force")


def publish_to_remote(run: Run, remote_url: str, resolution: Optional[str] = None,
                      requested: Optional[str] = None, remote: str = "origin") -> subprocess.CompletedProcess:
    """Connects `remote` to `remote_url` and publishes the current branch under one name on both sides.

    resolution: None pushes normally; "pull" merges the remote's unrelated history first; "force" overwrites it.
    Everything is checked first (the URL answers, the name is valid and free); only then does anything local change.
    """
    remote_url = (remote_url or "").strip()
    if not remote_url or remote_url.startswith("-"):
        raise RuntimeError(f"'{remote_url}' is not a remote URL.")
    if (requested or "").strip().startswith("-"):
        raise RuntimeError(f"'{requested.strip()}' is not a valid branch name.")
    if resolution not in PUBLISH_RESOLUTIONS:
        raise RuntimeError(f"Unknown resolution '{resolution}': use pull or force, or none.")
    local = read_branch_identity(run)["branch"]
    if not local:
        raise RuntimeError("Detached HEAD: check out a branch before connecting a remote.")
    # Checks, in order, before any local change: the URL answers (by URL, so an existing remote is untouched).
    name = publish_branch_name(local, _reach_remote(run, remote_url), requested)
    # --branch alone accepts shorthands such as @{-1}; the full ref must be a valid branch name too.
    if (run(["check-ref-format", "--branch", name], check=False).returncode != 0
            or run(["check-ref-format", f"{_HEADS}{name}"], check=False).returncode != 0):
        raise RuntimeError(f"'{name}' is not a valid branch name.")
    if name != local and _ref_exists(run, f"{_HEADS}{name}"):
        raise RuntimeError(f"A local branch '{name}' already exists, so '{local}' cannot be published as '{name}'. "
                           f"Check out '{name}' first, or publish under another name.")

    if not _has_commits(run):
        run(["commit", "--allow-empty", "-m", "chore: initial commit"], check=True)
    if remote in _remotes(run):
        run(["remote", "set-url", "--", remote, remote_url], check=True)
    else:
        run(["remote", "add", "--", remote, remote_url], check=True)
    if name != local:
        run(["branch", "-m", "--", local, name], check=True)

    if resolution == "force":
        return run(["push", "-u", remote, name, "--force"], check=True)
    if resolution == "pull":
        run(["pull", remote, name, "--allow-unrelated-histories", "--no-edit", "--no-rebase"], check=True, timeout=NETWORK_TIMEOUT)
    return run(["push", "-u", remote, name], check=True)
