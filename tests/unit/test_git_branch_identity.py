"""Branch identity: a repository moved from master to main can follow the move, and no push brings master back.

Every test runs real git against temporary repositories and a bare stand-in remote, with the person's global git
config switched off, so git names the first branch master, as it does on a machine without init.defaultBranch.
"""
import inspect
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from insetu.core.sdk import ExtensionContext
from insetu.extensions.git import branch_identity as bi
from insetu.extensions.git import engine_git
from insetu.extensions.git import remote_sync
from insetu.extensions.git import repo_status

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_TERMINAL_PROMPT": "0",
}


def git(cwd, *args, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True, env=GIT_ENV)


def runner(cwd):
    """The runner shape the helpers take: run(args, check=False, timeout=None) -> CompletedProcess."""
    def run(args, check=False, timeout=None, **_):
        return subprocess.run(["git", *args], cwd=cwd, check=check, timeout=timeout, capture_output=True, text=True, env=GIT_ENV)
    return run


def remote_heads(bare):
    out = git(bare, "for-each-ref", "--format=%(refname:short)", "refs/heads/").stdout
    return sorted(line for line in out.splitlines() if line)


class RepoCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name).resolve()
        self.bare = self.root / "remote.git"
        git(self.root, "init", "-q", "--bare", str(self.bare))
        self.local = self.root / "local"
        self.local.mkdir()
        git(self.local, "init", "-q")
        git(self.local, "commit", "-q", "--allow-empty", "-m", "init")
        self.run_git = runner(self.local)

    def tearDown(self):
        self._td.cleanup()

    def push_master(self):
        git(self.local, "remote", "add", "origin", str(self.bare))
        git(self.local, "push", "-q", "-u", "origin", "master")

    def move_remote_to_main(self):
        """What happens on GitHub: main copied from master, made the default, master deleted."""
        git(self.bare, "branch", "main", "master")
        git(self.bare, "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.bare, "branch", "-D", "master")

    def upstream_merge(self, branch):
        return git(self.local, "config", "--get", f"branch.{branch}.merge", check=False).stdout.strip()


class TestReadBranchIdentity(RepoCase):

    def test_starts_on_master_without_global_config(self):
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "master")

    def test_no_remote_means_no_upstream(self):
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["upstream_state"], "none")
        self.assertIsNone(ident["upstream"])
        self.assertIsNone(ident["remote"])

    def test_tracking_after_first_push_and_default_after_refresh(self):
        self.push_master()
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["upstream_state"], "tracking")
        self.assertEqual(ident["upstream"], {"remote": "origin", "branch": "master"})
        bi.refresh_remote(self.run_git, "origin")
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["remote_default"], "master")
        self.assertEqual(ident["remote_branches"], ["master"])

    def test_moved_remote_reads_as_gone_once_refreshed(self):
        self.push_master()
        self.move_remote_to_main()
        # Offline, the stale origin/master still resolves: status cannot know until something refreshes.
        self.assertEqual(bi.read_branch_identity(self.run_git)["upstream_state"], "tracking")
        bi.refresh_remote(self.run_git, "origin")
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["upstream_state"], "gone")
        self.assertEqual(ident["remote_default"], "main")
        self.assertEqual(ident["remote_branches"], ["main"])

    def test_hand_rename_keeps_the_old_upstream_and_reads_as_gone(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "branch", "-m", "master", "main")
        bi.refresh_remote(self.run_git, "origin")
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["branch"], "main")
        self.assertEqual(ident["upstream"], {"remote": "origin", "branch": "master"})
        self.assertEqual(ident["upstream_state"], "gone")

    def test_detached_head_has_no_branch(self):
        git(self.local, "checkout", "-q", "--detach")
        ident = bi.read_branch_identity(self.run_git)
        self.assertIsNone(ident["branch"])
        self.assertEqual(ident["upstream_state"], "none")


class TestPushNeverRecreatesAGoneUpstream(RepoCase):

    def test_push_to_a_moved_remote_refuses_and_leaves_master_deleted(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "commit", "-q", "--allow-empty", "-m", "local work")
        with self.assertRaises(bi.UpstreamGone) as caught:
            bi.push_current_branch(self.run_git, "alpha")
        self.assertIn("main", str(caught.exception))
        self.assertIn("Switch to main", str(caught.exception))
        self.assertEqual(remote_heads(self.bare), ["main"])

    def test_push_after_a_hand_rename_refuses_too(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "branch", "-m", "master", "main")
        with self.assertRaises(bi.UpstreamGone):
            bi.push_current_branch(self.run_git, "alpha")
        self.assertEqual(remote_heads(self.bare), ["main"])

    def test_push_to_a_live_upstream_goes_to_that_branch(self):
        self.push_master()
        git(self.local, "commit", "-q", "--allow-empty", "-m", "more")
        bi.push_current_branch(self.run_git, "alpha")
        self.assertEqual(git(self.bare, "rev-parse", "master").stdout, git(self.local, "rev-parse", "HEAD").stdout)

    def test_push_without_upstream_publishes_under_its_own_name(self):
        git(self.local, "remote", "add", "origin", str(self.bare))
        git(self.local, "checkout", "-q", "-b", "feature")
        bi.push_current_branch(self.run_git, "alpha")
        self.assertIn("feature", remote_heads(self.bare))
        self.assertEqual(self.upstream_merge("feature"), "refs/heads/feature")

    def test_push_refuses_detached_head(self):
        self.push_master()
        git(self.local, "checkout", "-q", "--detach")
        with self.assertRaises(RuntimeError):
            bi.push_current_branch(self.run_git, "alpha")


class TestTrackRemoteDefault(RepoCase):

    def test_renames_master_to_main_and_keeps_local_commits(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "commit", "-q", "--allow-empty", "-m", "local work")
        head = git(self.local, "rev-parse", "HEAD").stdout
        ident = bi.track_remote_default(self.run_git)
        self.assertEqual(ident["branch"], "main")
        self.assertEqual(ident["upstream"], {"remote": "origin", "branch": "main"})
        self.assertEqual(ident["upstream_state"], "tracking")
        self.assertEqual(git(self.local, "rev-parse", "HEAD").stdout, head)
        self.assertEqual(git(self.local, "rev-list", "--count", "@{u}..HEAD").stdout.strip(), "1")
        self.assertNotIn("master", git(self.local, "branch", "--format=%(refname:short)").stdout.split())

    def test_then_pushing_goes_to_main(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "commit", "-q", "--allow-empty", "-m", "local work")
        bi.track_remote_default(self.run_git)
        bi.push_current_branch(self.run_git, "alpha")
        self.assertEqual(remote_heads(self.bare), ["main"])
        self.assertEqual(git(self.bare, "rev-parse", "main").stdout, git(self.local, "rev-parse", "HEAD").stdout)

    def test_fixes_the_upstream_left_by_a_hand_rename(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "branch", "-m", "master", "main")
        bi.track_remote_default(self.run_git)
        self.assertEqual(self.upstream_merge("main"), "refs/heads/main")

    def test_refuses_when_a_local_branch_already_has_the_name(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "branch", "main")
        with self.assertRaises(RuntimeError):
            bi.track_remote_default(self.run_git)
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "master")

    def test_refuses_while_the_upstream_is_still_live(self):
        self.push_master()
        with self.assertRaises(RuntimeError):
            bi.track_remote_default(self.run_git, "master")
        self.assertEqual(self.upstream_merge("master"), "refs/heads/master")

    def test_refuses_a_branch_the_remote_does_not_have(self):
        self.push_master()
        self.move_remote_to_main()
        with self.assertRaises(RuntimeError):
            bi.track_remote_default(self.run_git, "trunk")


class TestStaleBranchCleanup(RepoCase):
    """After moving to main, a local master left behind can be deleted, but only after a warning about its own work."""

    def leave_master_behind(self):
        """The Switch Branch route: check out main from the remote, so master stays with a gone upstream."""
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        git(self.local, "checkout", "-q", "main")

    def test_master_left_behind_is_listed_with_nothing_unmerged(self):
        self.leave_master_behind()
        stale = bi.stale_branches(self.run_git)
        self.assertEqual(stale, [{"branch": "master", "upstream": {"remote": "origin", "branch": "master"}, "unmerged": []}])

    def test_current_and_live_branches_are_never_listed(self):
        self.push_master()
        git(self.local, "checkout", "-q", "-b", "feature")
        self.assertEqual(bi.stale_branches(self.run_git), [])

    def test_unmerged_commits_are_listed_newest_first(self):
        self.leave_master_behind()
        git(self.local, "checkout", "-q", "master")
        git(self.local, "commit", "-q", "--allow-empty", "-m", "only on master one")
        git(self.local, "commit", "-q", "--allow-empty", "-m", "only on master two")
        git(self.local, "checkout", "-q", "main")
        unmerged = bi.stale_branches(self.run_git)[0]["unmerged"]
        self.assertEqual([line.split(" ", 1)[1] for line in unmerged], ["only on master two", "only on master one"])

    def test_merged_stale_branch_is_deleted(self):
        self.leave_master_behind()
        bi.delete_stale_branch(self.run_git, "master")
        self.assertNotIn("master", git(self.local, "branch", "--format=%(refname:short)").stdout.split())

    def test_unmerged_work_needs_a_second_yes(self):
        self.leave_master_behind()
        git(self.local, "checkout", "-q", "master")
        git(self.local, "commit", "-q", "--allow-empty", "-m", "only on master")
        git(self.local, "checkout", "-q", "main")
        with self.assertRaises(bi.UnmergedWork) as caught:
            bi.delete_stale_branch(self.run_git, "master")
        self.assertEqual(len(caught.exception.unmerged), 1)
        self.assertIn("git log main..master", str(caught.exception))
        self.assertIn("master", git(self.local, "branch", "--format=%(refname:short)").stdout.split())
        bi.delete_stale_branch(self.run_git, "master", confirm_unmerged=caught.exception.unmerged)
        self.assertNotIn("master", git(self.local, "branch", "--format=%(refname:short)").stdout.split())

    def test_refuses_the_current_branch_and_a_branch_whose_upstream_is_live(self):
        self.push_master()
        with self.assertRaises(RuntimeError):
            bi.delete_stale_branch(self.run_git, "master", confirm_unmerged=[])
        git(self.local, "checkout", "-q", "-b", "feature")
        with self.assertRaises(RuntimeError):
            bi.delete_stale_branch(self.run_git, "master", confirm_unmerged=[])
        self.assertIn("master", git(self.local, "branch", "--format=%(refname:short)").stdout.split())

    def test_status_lists_stale_branches(self):
        self.leave_master_behind()
        status = engine_git.repo_git_status(str(self.local))
        self.assertEqual([s["branch"] for s in status["stale_branches"]], ["master"])


class TestRefreshWhenShown(RepoCase):
    """Opening the Git tab refreshes remote branches, at most once per interval, so a gone upstream shows."""

    def test_refreshes_when_never_fetched_then_waits_out_the_interval(self):
        self.push_master()
        self.move_remote_to_main()
        self.assertEqual(bi.refresh_if_stale(self.run_git, min_age_seconds=300), "refreshed")
        self.assertEqual(bi.read_branch_identity(self.run_git)["upstream_state"], "gone")
        self.assertEqual(bi.refresh_if_stale(self.run_git, min_age_seconds=300), "fresh")

    def test_refreshes_again_once_the_last_fetch_is_old(self):
        self.push_master()
        bi.refresh_if_stale(self.run_git, min_age_seconds=300)
        fetch_head = self.local / ".git" / "FETCH_HEAD"
        old = fetch_head.stat().st_mtime - 600
        os.utime(fetch_head, (old, old))
        self.assertEqual(bi.refresh_if_stale(self.run_git, min_age_seconds=300), "refreshed")

    def test_a_repo_without_a_remote_is_left_alone(self):
        self.assertEqual(bi.refresh_if_stale(self.run_git, min_age_seconds=300), "no_remote")

    def test_an_unreachable_remote_raises_for_the_caller_to_report(self):
        git(self.local, "remote", "add", "origin", str(self.root / "missing.git"))
        with self.assertRaises(subprocess.CalledProcessError):
            bi.refresh_if_stale(self.run_git, min_age_seconds=300)


class TestPreviewIncoming(RepoCase):
    """Fetch & Pull's preview, moved out of engine_git unchanged in behaviour."""

    def setUp(self):
        super().setUp()
        self.push_master()
        self.other = self.root / "other"
        git(self.root, "clone", "-q", str(self.bare), str(self.other))

    def test_up_to_date(self):
        out = remote_sync.preview_incoming(self.run_git, "alpha")
        self.assertEqual(out, {"message": "Already up to date.", "artifact": {"has_changes": False}})

    def test_lists_incoming_commits_and_files(self):
        (self.other / "new.txt").write_text("x\n")
        git(self.other, "add", "new.txt")
        git(self.other, "commit", "-q", "-m", "add new file")
        git(self.other, "push", "-q")
        out = remote_sync.preview_incoming(self.run_git, "alpha")
        self.assertTrue(out["artifact"]["has_changes"])
        self.assertIn("add new file", out["message"])
        self.assertIn("new.txt", out["message"])

    def test_gone_upstream_names_the_branch_to_switch_to(self):
        self.move_remote_to_main()
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.preview_incoming(self.run_git, "alpha")
        self.assertIn("Switch to main", str(caught.exception))

    def test_refuses_during_a_rebase_and_without_a_remote(self):
        (self.local / ".git" / "rebase-merge").mkdir()
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.preview_incoming(self.run_git, "alpha")
        self.assertIn("Active rebase", str(caught.exception))
        (self.local / ".git" / "rebase-merge").rmdir()
        git(self.local, "remote", "remove", "origin")
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.preview_incoming(self.run_git, "alpha")
        self.assertIn("No remote configured", str(caught.exception))


class FakeExec:
    def run(self, cmd, cwd=None, check=True, env=None, **kw):
        kw.pop("volume", None)
        return subprocess.run(cmd, cwd=cwd, check=check, capture_output=True, text=True,
                              env={**(env or {}), **GIT_ENV}, timeout=kw.get("timeout"))


def fake_ctx(repo_paths, configured=None, settings=None, payload=None, submitted=None):
    """A real ExtensionContext subclass, so the SDK's worker wrapper accepts it, with only what git workers touch."""
    submitted = [] if submitted is None else submitted
    # Class attributes shadow ExtensionContext's read-only properties.
    attrs = {
        "__init__": lambda self: None,
        "workspace_id": "default",
        "exec": FakeExec(),
        "jobs": SimpleNamespace(update_progress=lambda *a, **k: None, current_job_id="job"),
        "settings": SimpleNamespace(get=lambda key, default=None, **k: (settings or {}).get(key, default)),
        "sync_vfs_barrier": lambda self: None,
        "config": {"target_repos": [{"repo_dir": r} for r in (configured or repo_paths)]},
        "payload": payload,
    }
    attrs["jobs"].submit = lambda name, **kw: submitted.append((name, kw)) or "job-1"
    return type("Ctx", (ExtensionContext,), attrs)()


class TestSecondReviewFixes(RepoCase):
    """Fixes from the insetu blind review of the branch identity work."""

    def test_publish_refuses_a_remote_url_that_looks_like_an_option(self):
        with self.assertRaises(RuntimeError):
            bi.publish_to_remote(self.run_git, "--mirror=push")
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "master")
        self.assertEqual(git(self.local, "remote").stdout.strip(), "")

    def test_publish_checks_the_remote_before_renaming_anything(self):
        with self.assertRaises(subprocess.CalledProcessError):
            bi.publish_to_remote(self.run_git, str(self.root / "no-such-remote.git"))
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "master")

    def test_publish_refuses_a_branch_name_that_looks_like_an_option(self):
        with self.assertRaises(RuntimeError):
            bi.publish_to_remote(self.run_git, str(self.bare), requested="--force")
        self.assertEqual(remote_heads(self.bare), [])

    def test_unmerged_confirmation_covers_only_the_commits_shown(self):
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        git(self.local, "checkout", "-q", "main")
        git(self.local, "checkout", "-q", "master")
        git(self.local, "commit", "-q", "--allow-empty", "-m", "first")
        git(self.local, "checkout", "-q", "main")
        shown = bi.stale_branches(self.run_git)[0]["unmerged"]
        git(self.local, "checkout", "-q", "master")
        git(self.local, "commit", "-q", "--allow-empty", "-m", "second, after the warning")
        git(self.local, "checkout", "-q", "main")
        with self.assertRaises(bi.UnmergedWork) as caught:
            bi.delete_stale_branch(self.run_git, "master", confirm_unmerged=shown)
        self.assertEqual(len(caught.exception.unmerged), 2)
        self.assertIn("master", git(self.local, "branch", "--format=%(refname:short)").stdout.split())

    def test_pending_operation_is_found_in_a_worktree(self):
        self.push_master()
        wt = self.root / "wt"
        git(self.local, "worktree", "add", "-q", "-b", "side", str(wt))
        wt_run = runner(wt)
        self.assertIsNone(repo_status.pending_operation(wt_run))
        git_dir = Path(git(wt, "rev-parse", "--absolute-git-dir").stdout.strip())
        (git_dir / "rebase-merge").mkdir()
        self.assertEqual(repo_status.pending_operation(wt_run), "rebase")
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.preview_incoming(wt_run, "alpha")
        self.assertIn("Active rebase", str(caught.exception))
        (git_dir / "rebase-merge").rmdir()
        (git_dir / "MERGE_HEAD").write_text("0" * 40 + "\n")
        self.assertEqual(repo_status.pending_operation(wt_run), "merge")

    def test_pull_refreshes_first_and_names_the_branch_to_switch_to(self):
        self.push_master()
        self.move_remote_to_main()  # no fetch since: the local copy of origin/master still resolves
        ctx = fake_ctx(["alpha"])
        with patch.object(engine_git, "get_repo_path", return_value=str(self.local)):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_git_pull(ctx, repo="alpha")
        self.assertIn("Switch to main", str(caught.exception))

    def test_refresh_only_touches_configured_repositories_once_each(self):
        self.push_master()
        seen = []
        ctx = fake_ctx(["alpha"], configured=["alpha"])

        def path_for(repo, ws=None):
            seen.append(repo)
            return str(self.local)
        with patch.object(engine_git, "get_repo_path", side_effect=path_for), \
             patch.object(engine_git, "get_sister_repos", return_value=["alpha"]):
            out = engine_git._background_git_refresh_remotes(ctx, repos=["alpha", "alpha", "../../etc", "beta"])
        self.assertEqual(seen, ["alpha"])
        self.assertEqual(out["artifact"]["repos"], {"alpha": "refreshed"})

    def test_sweep_push_logs_a_detached_repo_and_carries_on(self):
        self.push_master()
        other = self.root / "other"
        git(self.root, "clone", "-q", str(self.bare), str(other))
        (self.local / "a.txt").write_text("a\n")
        git(self.local, "checkout", "-q", "--detach")
        (other / "b.txt").write_text("b\n")
        paths = {"alpha": str(self.local), "beta": str(other)}
        ctx = fake_ctx(["alpha", "beta"])
        with patch.object(engine_git, "get_repo_path", side_effect=lambda r, ws=None: paths[r]), \
             patch.object(engine_git, "map_repositories", return_value=None):
            out = engine_git._background_sweep_push(ctx, selections={"alpha": ["a.txt"], "beta": ["b.txt"]}, message="sweep")
        text = out if isinstance(out, str) else str(out)
        self.assertIn("alpha", text)
        self.assertIn("beta", text)
        self.assertIn("b.txt", git(self.bare, "ls-tree", "--name-only", "-r", "master").stdout)


class TestThirdReviewFixes(RepoCase):
    """Fixes from the second insetu blind review of the branch identity work."""

    def origin_url(self):
        return git(self.local, "remote", "get-url", "origin", check=False).stdout.strip()

    def test_publish_leaves_the_existing_origin_alone_when_the_new_url_does_not_answer(self):
        self.push_master()
        with self.assertRaises(subprocess.CalledProcessError):
            bi.publish_to_remote(self.run_git, str(self.root / "typo.git"))
        self.assertEqual(self.origin_url(), str(self.bare))
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "master")

    def test_publish_with_an_invalid_name_changes_nothing_local(self):
        self.push_master()
        other = self.root / "other.git"
        git(self.root, "init", "-q", "--bare", str(other))
        with self.assertRaises(RuntimeError):
            bi.publish_to_remote(self.run_git, str(other), requested="bad..name")
        self.assertEqual(self.origin_url(), str(self.bare))
        self.assertEqual(remote_heads(other), [])

    def test_publish_on_an_empty_repo_commits_nothing_until_the_remote_answers(self):
        fresh = self.root / "fresh"
        fresh.mkdir()
        git(fresh, "init", "-q")
        with self.assertRaises(subprocess.CalledProcessError):
            bi.publish_to_remote(runner(fresh), str(self.root / "typo.git"))
        self.assertNotEqual(git(fresh, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode, 0)
        self.assertEqual(git(fresh, "remote").stdout.strip(), "")

    def test_publish_refuses_an_unknown_resolution(self):
        with self.assertRaises(RuntimeError):
            bi.publish_to_remote(self.run_git, str(self.bare), resolution="overwrite")
        self.assertEqual(git(self.local, "remote").stdout.strip(), "")

    def test_push_refuses_a_branch_that_tracks_a_local_branch(self):
        self.push_master()
        git(self.local, "checkout", "-q", "-b", "feat", "--track", "master")
        with self.assertRaises(RuntimeError) as caught:
            bi.push_current_branch(self.run_git, "alpha")
        self.assertIn("master", str(caught.exception))
        self.assertEqual(git(self.local, "config", "--get", "branch.feat.remote").stdout.strip(), ".")
        self.assertEqual(remote_heads(self.bare), ["master"])

    def test_pull_refuses_a_detached_head_and_a_branch_with_no_upstream(self):
        self.push_master()
        git(self.local, "checkout", "-q", "--detach")
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.pull_target(self.run_git, "alpha")
        self.assertIn("detached", str(caught.exception))
        git(self.local, "checkout", "-q", "-b", "loose")
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.pull_target(self.run_git, "alpha")
        self.assertIn("no upstream", str(caught.exception))

    def test_pull_reports_an_unreachable_remote_as_a_job_error(self):
        self.push_master()
        git(self.local, "remote", "set-url", "origin", str(self.root / "gone.git"))
        with patch.object(engine_git, "get_repo_path", return_value=str(self.local)):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_git_pull(fake_ctx(["alpha"]), repo="alpha")
        self.assertNotIsInstance(caught.exception, subprocess.CalledProcessError)
        self.assertIn("gone.git", str(caught.exception))

    def _push_with_refresh_failing(self, error, name):
        (self.local / name).write_text("new\n")
        with patch.object(engine_git, "get_repo_path", return_value=str(self.local)), \
             patch.object(engine_git, "map_repositories", return_value=None), \
             patch.object(engine_git, "push_current_branch", side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_git_push(fake_ctx(["alpha"]), repo="alpha", message="m")
        return str(caught.exception)

    def test_a_push_whose_refresh_fails_still_says_the_commit_was_made(self):
        self.push_master()
        msg = self._push_with_refresh_failing(subprocess.CalledProcessError(128, ["git", "fetch", "--prune", "origin"], "", "fatal: unreachable"), "a.txt")
        self.assertIn("Local commit succeeded", msg)
        msg = self._push_with_refresh_failing(subprocess.TimeoutExpired(["git", "fetch", "--prune", "origin"], 30), "b.txt")
        self.assertIn("Local commit succeeded", msg)

    def test_sweep_push_carries_on_after_a_refresh_timeout(self):
        self.push_master()
        other = self.root / "other"
        git(self.root, "clone", "-q", str(self.bare), str(other))
        (self.local / "a.txt").write_text("a\n")
        (other / "b.txt").write_text("b\n")
        paths = {"alpha": str(self.local), "beta": str(other)}
        real_push = bi.push_current_branch

        def push(run, label):
            if label == "alpha":
                raise subprocess.TimeoutExpired(["git", "fetch"], 30)
            return real_push(run, label)
        with patch.object(engine_git, "get_repo_path", side_effect=lambda r, ws=None: paths[r]), \
             patch.object(engine_git, "map_repositories", return_value=None), \
             patch.object(engine_git, "push_current_branch", side_effect=push):
            out = engine_git._background_sweep_push(fake_ctx(["alpha", "beta"]), selections={"alpha": ["a.txt"], "beta": ["b.txt"]}, message="sweep")
        self.assertIn("alpha", out["message"])
        self.assertIn("b.txt", git(self.bare, "ls-tree", "--name-only", "-r", "master").stdout)

    def stale_master(self):
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        git(self.local, "checkout", "-q", "main")

    def test_delete_stale_explains_a_branch_git_will_not_delete(self):
        self.stale_master()
        git(self.local, "worktree", "add", "-q", str(self.root / "wt"), "master")
        with patch.object(engine_git, "get_repo_path", return_value=str(self.local)):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_git_delete_stale(fake_ctx(["alpha"]), repo="alpha", branch="master")
        self.assertNotIsInstance(caught.exception, subprocess.CalledProcessError)
        self.assertIn("master", str(caught.exception))

    def test_resolve_state_finds_a_rebase_in_a_worktree(self):
        self.push_master()
        wt = self.root / "wt"
        git(self.local, "worktree", "add", "-q", "-b", "side", str(wt))
        (Path(git(wt, "rev-parse", "--absolute-git-dir").stdout.strip()) / "rebase-merge").mkdir()
        with patch.object(engine_git, "get_repo_path", return_value=str(wt)):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_resolve_state(fake_ctx(["alpha"]), repo="alpha", action="abort")
        self.assertNotIn("No active rebase", str(caught.exception))

    def test_an_unborn_head_counts_every_commit_on_a_stale_branch_as_unmerged(self):
        self.stale_master()
        git(self.local, "checkout", "-q", "--orphan", "fresh")
        stale = {s["branch"]: s for s in bi.stale_branches(self.run_git)}
        self.assertEqual([line.split(" ", 1)[1] for line in stale["master"]["unmerged"]], ["init"])

    def test_track_default_explains_an_unborn_branch(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "checkout", "-q", "--orphan", "fresh")
        with self.assertRaises(RuntimeError) as caught:
            bi.track_remote_default(self.run_git)
        self.assertIn("no commits", str(caught.exception))
        self.assertEqual(git(self.local, "symbolic-ref", "--short", "HEAD").stdout.strip(), "fresh")

    def test_refresh_if_stale_refreshes_when_fetch_head_vanishes_mid_check(self):
        self.push_master()
        real_stat = Path.stat

        def stat(path, *a, **k):
            if path.name == "FETCH_HEAD":
                raise FileNotFoundError(path)
            return real_stat(path, *a, **k)
        with patch.object(Path, "exists", lambda path: True if path.name == "FETCH_HEAD" else os.path.exists(path)), \
             patch.object(Path, "stat", stat):
            self.assertEqual(bi.refresh_if_stale(self.run_git), "refreshed")

    def test_stale_branches_reads_every_branch_in_one_pass(self):
        self.push_master()
        for i in range(12):
            git(self.local, "branch", f"b{i}")
        calls = []

        def counting(args, check=False, timeout=None, **kw):
            calls.append(args)
            return self.run_git(args, check=check, timeout=timeout)
        self.assertEqual(bi.stale_branches(counting), [])
        self.assertLessEqual(len(calls), 3, calls)

    def test_status_takes_only_the_runner(self):
        self.push_master()
        self.assertTrue(repo_status.read_repo_status(self.run_git)["is_git"])


class TestFourthReviewFixes(RepoCase):
    """Fixes from the third insetu blind review of the branch identity work."""

    def test_stale_branches_reads_no_localized_text(self):
        # git translates %(upstream:track) ("[gone]"); the check reads refs instead, so any locale works.
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        git(self.local, "checkout", "-q", "main")
        calls = []

        def counting(args, check=False, timeout=None, **kw):
            calls.append(args)
            return self.run_git(args, check=check, timeout=timeout)
        self.assertEqual([s["branch"] for s in bi.stale_branches(counting)], ["master"])
        self.assertFalse(any("track" in a for args in calls for a in args), calls)

    def test_switch_is_offered_for_master_without_an_upstream_but_not_for_a_feature_branch(self):
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        git(self.local, "branch", "--unset-upstream")
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["upstream_state"], "none")
        self.assertTrue(bi.offers_track_default(ident))
        self.assertIn('Switch to main', bi.describe_missing_upstream(ident, "alpha"))
        self.assertTrue(repo_status.read_repo_status(self.run_git)["offer_track_default"])
        git(self.local, "checkout", "-q", "-b", "feature")
        ident = bi.read_branch_identity(self.run_git)
        self.assertFalse(bi.offers_track_default(ident))
        msg = bi.describe_missing_upstream(ident, "alpha")
        self.assertNotIn('Switch to', msg)
        self.assertIn("Switch Branch", msg)
        self.assertFalse(repo_status.read_repo_status(self.run_git)["offer_track_default"])

    def test_switch_is_offered_for_a_gone_upstream_with_a_different_default(self):
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        self.assertTrue(bi.offers_track_default(bi.read_branch_identity(self.run_git)))

    def test_a_push_refused_after_the_commit_still_says_the_commit_was_made(self):
        self.push_master()
        git(self.local, "checkout", "-q", "--detach")
        (self.local / "a.txt").write_text("a\n")
        with patch.object(engine_git, "get_repo_path", return_value=str(self.local)), \
             patch.object(engine_git, "map_repositories", return_value=None):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_git_push(fake_ctx(["alpha"]), repo="alpha", message="m")
        self.assertIn("Local commit succeeded", str(caught.exception))
        self.assertIn("detached", str(caught.exception))


class TestFifthReviewFixes(RepoCase):
    """Fixes from the fourth insetu blind review of the branch identity work."""

    def test_pushing_master_with_no_upstream_follows_the_remote_default(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "branch", "--unset-upstream")  # and no fetch since: the remote's move is not seen yet
        with self.assertRaises(RuntimeError) as caught:
            bi.push_current_branch(self.run_git, "alpha")
        self.assertIn("Switch to main", str(caught.exception))
        self.assertEqual(remote_heads(self.bare), ["main"], "master is not recreated on the remote")

    def test_a_feature_branch_with_no_upstream_still_publishes(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "checkout", "-q", "-b", "feature")
        bi.push_current_branch(self.run_git, "alpha")
        self.assertEqual(remote_heads(self.bare), ["feature", "main"])

    def test_pull_with_no_remote_says_so(self):
        with self.assertRaises(RuntimeError) as caught:
            remote_sync.pull_target(self.run_git, "alpha")
        self.assertIn("No remote configured", str(caught.exception))

    def test_preview_of_a_branch_tracking_a_local_branch_does_not_fetch(self):
        self.push_master()
        git(self.local, "checkout", "-q", "-b", "feat", "--track", "master")
        git(self.local, "remote", "set-url", "origin", str(self.root / "unreachable.git"))
        out = remote_sync.preview_incoming(self.run_git, "alpha")
        self.assertFalse(out["artifact"]["has_changes"])

    def test_a_rejected_push_after_the_commit_still_says_the_commit_was_made(self):
        self.push_master()
        (self.local / "a.txt").write_text("a\n")
        rejected = subprocess.CalledProcessError(1, ["git", "push"], "", "! [rejected] master -> master (fetch first)\nUpdates were rejected")
        with patch.object(engine_git, "get_repo_path", return_value=str(self.local)), \
             patch.object(engine_git, "map_repositories", return_value=None), \
             patch.object(engine_git, "push_current_branch", side_effect=rejected):
            with self.assertRaises(RuntimeError) as caught:
                engine_git._background_git_push(fake_ctx(["alpha"]), repo="alpha", message="m")
        self.assertIn("Local commit succeeded", str(caught.exception))
        self.assertIn("pull first", str(caught.exception))

    def test_publish_refuses_a_name_that_is_not_a_branch_ref(self):
        git(self.local, "checkout", "-q", "-b", "other")
        git(self.local, "checkout", "-q", "master")  # so @{-1} resolves
        with self.assertRaises(RuntimeError):
            bi.publish_to_remote(self.run_git, str(self.bare), requested="@{-1}")
        self.assertEqual(git(self.local, "remote").stdout.strip(), "")

    def test_delete_stale_says_why_a_branch_is_not_stale(self):
        self.stale_master_with_extras()
        for branch, why in (("nope", "no local branch"), ("main", "current branch"), ("live", "still tracks"), ("loose", "no upstream")):
            with self.assertRaises(RuntimeError) as caught:
                bi.delete_stale_branch(self.run_git, branch)
            self.assertIn(why, str(caught.exception), branch)

    def stale_master_with_extras(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.bare, "branch", "live", "main")
        bi.refresh_remote(self.run_git, "origin")
        git(self.local, "branch", "live", "--track", "origin/live")
        git(self.local, "branch", "loose")
        git(self.local, "checkout", "-q", "main")


class TestBranchRouteValidation(unittest.TestCase):
    """The new branch routes refuse what they cannot use with a 400, before any job is queued."""

    def call(self, route, payload):
        submitted = []
        with patch.object(engine_git, "get_sister_repos", return_value=["alpha"]):
            out = inspect.unwrap(route)(fake_ctx(["alpha"], payload=payload, submitted=submitted))
        return out, submitted

    def assert_refused(self, route, payload):
        out, submitted = self.call(route, payload)
        self.assertIsInstance(out, tuple, out)
        self.assertEqual(out[1], 400, out)
        self.assertEqual(submitted, [])

    def test_track_default(self):
        self.assert_refused(engine_git.api_git_track_default, {"repo": "../../etc"})
        self.assert_refused(engine_git.api_git_track_default, {"repo": "alpha", "branch": 5})
        out, submitted = self.call(engine_git.api_git_track_default, {"repo": "alpha", "branch": " main "})
        self.assertEqual(submitted[0][1]["branch"], "main")

    def test_delete_stale(self):
        self.assert_refused(engine_git.api_git_delete_stale, {"repo": "beta", "branch": "master"})
        self.assert_refused(engine_git.api_git_delete_stale, {"repo": "alpha", "branch": ["master"]})
        self.assert_refused(engine_git.api_git_delete_stale, {"repo": "alpha", "branch": "master", "confirm_unmerged": 3})
        self.assert_refused(engine_git.api_git_delete_stale, {"repo": "alpha", "branch": "master", "confirm_unmerged": "abc first"})
        out, submitted = self.call(engine_git.api_git_delete_stale, {"repo": "alpha", "branch": "master", "confirm_unmerged": ["abc first"]})
        self.assertEqual(submitted[0][1]["confirm_unmerged"], ["abc first"])

    def test_refresh_remotes(self):
        for bad in ("alpha", 7, 0, False, "", {}, ["alpha", 3]):
            self.assert_refused(engine_git.api_git_refresh_remotes, {"repos": bad})
        out, submitted = self.call(engine_git.api_git_refresh_remotes, {"repos": ["alpha", "../../etc", "beta"]})
        self.assertEqual(submitted[0][1]["repos"], ["alpha"], "only configured repositories are queued")
        out, submitted = self.call(engine_git.api_git_refresh_remotes, {"repos": ["beta"]})
        self.assertEqual(submitted, [])

    def test_refresh_remotes_force_skips_the_five_minute_window(self):
        out, submitted = self.call(engine_git.api_git_refresh_remotes, {"repos": ["alpha"], "force": True})
        self.assertEqual(submitted[0][1]["min_age_seconds"], 0)
        out, submitted = self.call(engine_git.api_git_refresh_remotes, {"repos": ["alpha"]})
        self.assertEqual(submitted[0][1].get("min_age_seconds", 300), 300)
        self.assert_refused(engine_git.api_git_refresh_remotes, {"repos": ["alpha"], "force": "yes"})

    def test_delete_stale_refuses_falsy_wrong_types(self):
        for bad in (0, False, "", {}):
            self.assert_refused(engine_git.api_git_delete_stale, {"repo": "alpha", "branch": "master", "confirm_unmerged": bad})
        out, submitted = self.call(engine_git.api_git_delete_stale, {"repo": "alpha", "branch": "master"})
        self.assertEqual(submitted[0][1]["confirm_unmerged"], [])

    def test_remote_add_publish_as(self):
        self.assert_refused(engine_git.api_git_remote_add, {"repo": "alpha", "url": "x", "publish_as": 9})


class TestGitTabJs(unittest.TestCase):
    """The Git tab's branch UI in Node through insetu's ESM loader, with the store and API stubbed."""

    PRELUDE = r"""
import assert from 'node:assert/strict';
window.inSetu = window.inSetu || {};
let activeWs = 'default';
window.inSetu.utils = Object.assign(window.inSetu.utils || {}, {
    getActiveWorkspace: () => activeWs, coalescedAsync: (fn) => fn, debounce: (fn) => fn,
});
const statusCalls = [];
window.inSetu.ui = { setGlobalStatus: (...args) => statusCalls.push(args) };
let fetches = 0;
window.inSetu.stores = { Git: { getState: () => ({ reposStatus: { alpha: {}, beta: {} }, fetchStatus: async () => { fetches += 1; } }), setState: () => {} } };
const ui = await import('/static/extensions/git/git_branch_ui.js');
const hostWith = (result, sent = []) => ({ api: { bindJobAction: (endpoint, payload, cbs) => async () => {
    sent.push(typeof payload === 'function' ? payload() : payload);
    if (result === 'pending') return;
    cbs.onComplete(result);
} } });
"""

    def _run(self, body):
        if not shutil.which("node"):
            self.skipTest("Node.js is not installed")
        loader = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "case.mjs"
            script.write_text(self.PRELUDE + body, encoding="utf-8")
            res = subprocess.run(["node", f"--import={loader.as_uri()}", str(script)], cwd=Path(__file__).resolve().parents[2],
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_status_is_reread_only_when_a_remote_was_refreshed(self):
        self._run(r"""
await ui.refreshRemotes(hostWith({ artifact: { repos: { alpha: 'fresh', beta: 'no_remote' } } }));
assert.equal(fetches, 0);
await ui.refreshRemotes(hostWith({ artifact: { repos: { alpha: 'refreshed', beta: 'fresh' } } }));
assert.equal(fetches, 1);
""")

    def test_an_unreachable_remote_warns_as_an_error_that_fades(self):
        self._run(r"""
await ui.refreshRemotes(hostWith({ artifact: { repos: { alpha: 'error: could not read from remote' } } }));
assert.equal(statusCalls.length, 1);
const [message, timeout, isError] = statusCalls[0];
assert.match(message, /alpha/);
assert.equal(typeof timeout, 'number');
assert.equal(isError, true);
""")

    def test_a_refresh_left_in_flight_by_a_workspace_switch_does_not_block_the_next(self):
        self._run(r"""
const sent = [];
const host = hostWith('pending', sent);
await ui.refreshRemotes(host);
await ui.refreshRemotes(host);
assert.equal(sent.length, 1, 'one refresh at a time in a workspace');
activeWs = 'other';  // the first job's callbacks are dropped on the switch
await ui.refreshRemotes(host);
assert.equal(sent.length, 2);
""")

    def test_clean_up_confirms_exactly_the_commits_it_showed(self):
        self._run(r"""
const sent = [];
globalThis.confirm = () => true;
const host = hostWith({ message: 'Deleted', artifact: {} }, sent);
host.reposStatus = { alpha: { current: 'main', stale_branches: [
    { branch: 'master', upstream: { remote: 'origin', branch: 'master' }, unmerged: ['abc123 first'] },
] } };
await ui.deleteStale(host, 'alpha', 'master');
assert.deepEqual(sent[0].confirm_unmerged, ['abc123 first']);
""")

    def test_refreshing_the_diffs_keeps_the_files_you_deselected(self):
        self._run(r"""
const git = await import('/static/extensions/git/ext_git.js');
const el = new git.InSetuExtGitDiffs();
Object.defineProperty(el, 'api', { value: { post: async () => ({ ok: true, json: async () => ({ job_id: 'j' }) }) } });
window.inSetu.utils.pollJob = (id, cbs) => cbs.onComplete({ artifact: { repos: { r: [{ path: 'a' }, { path: 'b' }, { path: 'c' }] } } });
el.sweepFiles = { r: [{ path: 'a' }, { path: 'b' }] };
el.selectedSweepFiles = { r: ['a'] };
await el._fetchSweepStatusSilent();
assert.deepEqual(el.selectedSweepFiles, { r: ['a', 'c'] }, 'b stays deselected; c is new, so it starts selected');
""")


    def test_no_repositories_means_no_refresh_and_no_lock_left_behind(self):
        self._run(r"""
const sent = [];
const host = hostWith({ artifact: { repos: {} } }, sent);
const store = window.inSetu.stores.Git;
let repos = {};
window.inSetu.stores.Git = { getState: () => ({ reposStatus: repos, fetchStatus: async () => {} }), setState: () => {} };
await ui.refreshRemotes(host);
assert.equal(sent.length, 0);
repos = { alpha: {} };
await ui.refreshRemotes(host);
assert.deepEqual(sent, [{ repos: ['alpha'] }]);
window.inSetu.stores.Git = store;
""")

    def test_a_refresh_dropped_by_a_switch_to_an_empty_workspace_does_not_block_the_first(self):
        self._run(r"""
const sent = [];
const host = hostWith('pending', sent);
const store = window.inSetu.stores.Git;
let repos = { alpha: {} };
window.inSetu.stores.Git = { getState: () => ({ reposStatus: repos, fetchStatus: async () => {} }), setState: () => {} };
await ui.refreshRemotes(host);            // workspace A: a refresh starts, then its callbacks are dropped
activeWs = 'empty'; repos = {};
await ui.refreshRemotes(host);            // a workspace with no repositories: nothing to refresh
activeWs = 'default'; repos = { alpha: {} };
await ui.refreshRemotes(host);            // back in A: refreshes again
assert.equal(sent.length, 2);
window.inSetu.stores.Git = store;
""")

    def test_the_switch_action_follows_the_status_offer(self):
        self._run(r"""
const action = ui.branchEntityActions.find(a => a.id === 'git-ctrl-track-default');
const store = window.inSetu.stores.Git;
let status = {};
window.inSetu.stores.Git = { getState: () => ({ reposStatus: { alpha: status } }), setState: () => {} };
status = { upstream_state: 'none', remote_default: 'main', offer_track_default: true };
assert.equal(action.match({ isGitCtrl: true, repoDir: 'alpha' }), true);
status = { upstream_state: 'gone', remote_default: 'main', offer_track_default: false };
assert.equal(action.match({ isGitCtrl: true, repoDir: 'alpha' }), false);
window.inSetu.stores.Git = store;
""")

    def test_clean_up_offers_every_stale_branch_in_turn(self):
        self._run(r"""
const sent = [];
const asked = [];
globalThis.alert = () => {};
globalThis.confirm = (msg) => { asked.push(msg); return asked.length === 2; };  // keep the first, delete the second
const host = hostWith({ message: 'Deleted', artifact: {} }, sent);
host.reposStatus = { alpha: { current: 'main', stale_branches: [
    { branch: 'keep', upstream: { remote: 'origin', branch: 'keep' }, unmerged: ['abc work'] },
    { branch: 'old', upstream: { remote: 'origin', branch: 'old' }, unmerged: [] },
] } };
await ui.deleteStale(host, 'alpha');
assert.equal(asked.length, 2);
assert.deepEqual(sent.map(p => p.branch), ['old']);
const action = ui.branchEntityActions.find(a => a.id === 'git-ctrl-delete-stale');
const store = window.inSetu.stores.Git;
window.inSetu.stores.Git = { getState: () => ({ reposStatus: host.reposStatus }), setState: () => {} };
assert.equal(action.label({ repoDir: 'alpha' }), 'Clean up 2 old branches');
assert.equal(action.emitEvent({ repoDir: 'alpha' }).detail.branch, undefined, 'the handler walks them all');
window.inSetu.stores.Git = store;
""")

    def test_force_refresh_asks_the_server_to_skip_the_window(self):
        self._run(r"""
const sent = [];
await ui.refreshRemotes(hostWith({ artifact: { repos: {} } }, sent), { force: true });
assert.equal(sent[0].force, true);
""")

    def test_a_workspace_switch_starts_the_sweep_selection_afresh(self):
        self._run(r"""
const git = await import('/static/extensions/git/ext_git.js');
const el = new git.InSetuExtGitDiffs();
Object.defineProperty(el, 'api', { value: { post: async () => ({ ok: true, json: async () => ({ job_id: 'j' }) }) } });
window.inSetu.utils.pollJob = (id, cbs) => cbs.onComplete({ artifact: { repos: { r: [{ path: 'a' }, { path: 'b' }] } } });
el.sweepFiles = { r: [{ path: 'a' }, { path: 'b' }] };
el.selectedSweepFiles = { r: ['a'] };
el._resetSweepSelection();
await el._fetchSweepStatusSilent();
assert.deepEqual(el.selectedSweepFiles, { r: ['a', 'b'] }, "the old workspace's deselection does not carry over");
""")

    def test_the_push_window_still_registers_when_the_git_tab_loads(self):
        self._run(r"""
await import('/static/extensions/git/ext_git.js');
const Push = customElements.get('insetu-git-push-projection');
assert.ok(Push, 'ext_git.js loads git_push_view.js');
window.inSetu.stores.Git.setState({ gitPushMessage: 'msg', currentPushRepo: 'alpha' });
const el = new Push();
assert.equal(el.gitPushMessage, 'msg');
assert.equal(el.currentPushRepo, 'alpha');
""")

    def test_branch_options_list_remote_only_branches_after_local_ones(self):
        self._run(r"""
const opts = ui.branchOptions({ branches: ['main', 'feature'], remote_branches: ['main', 'release'] });
assert.deepEqual(opts.map(o => o.label), ['-- Select Branch --', 'main', 'feature', 'release (remote)']);
assert.deepEqual(ui.branchOptions(undefined).map(o => o.value), ['']);
""")

    def test_the_clean_up_warning_names_what_deleting_loses(self):
        self._run(r"""
const status = { current: 'main', stale_branches: [
    { branch: 'master', upstream: { remote: 'origin', branch: 'master' }, unmerged: [] },
    { branch: 'old', upstream: { remote: 'origin', branch: 'old' }, unmerged: Array.from({ length: 10 }, (_, i) => `c${i} commit ${i}`) },
] };
assert.match(ui.staleBranchWarning(status, 'master'), /already on 'main'/);
const many = ui.staleBranchWarning(status, 'old');
assert.match(many, /10 commits/);
assert.match(many, /…and 2 more/);
assert.match(many, /git log main\.\.old/);
""")

    def test_the_backend_log_refreshes_silently_when_shown(self):
        self._run(r"""
const dev = await import('/static/extensions/dev/ext_dev.js');
const el = new dev.InSetuExtDevLogs();
const seen = [];
Object.defineProperty(el, 'api', { value: { get: async () => { seen.push(el.loading); return { ok: true, json: async () => ({ logs: '' }) }; } } });
await el.onProjectionShown();
assert.deepEqual(seen, [false], 'no spinner when the tab comes back on screen');
await el.fetchLogs();
assert.deepEqual(seen, [false, true], 'the Refresh button still shows it');
""")


class TestPublishBranchName(unittest.TestCase):

    def test_naming_rule(self):
        cases = [
            # (local, remote default, requested) -> name
            (("master", None, None), "main"),
            (("master", "main", None), "main"),
            (("master", "master", None), "master"),
            (("feature", None, None), "feature"),
            (("feature", "main", None), "feature"),
            (("main", "trunk", None), "main"),
            (("master", "main", "trunk"), "trunk"),
            (("master", None, "  dev  "), "dev"),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(bi.publish_branch_name(*args), expected)


class TestPublishToRemote(RepoCase):

    def test_new_repo_on_master_publishes_as_main(self):
        bi.publish_to_remote(self.run_git, str(self.bare))
        self.assertEqual(remote_heads(self.bare), ["main"])
        ident = bi.read_branch_identity(self.run_git)
        self.assertEqual(ident["branch"], "main")
        self.assertEqual(ident["upstream"], {"remote": "origin", "branch": "main"})

    def test_requested_name_wins(self):
        bi.publish_to_remote(self.run_git, str(self.bare), requested="trunk")
        self.assertEqual(remote_heads(self.bare), ["trunk"])
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "trunk")

    def test_remote_with_its_own_first_commit_is_rejected_then_merged(self):
        seed = self.root / "seed"
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        (seed / "README.md").write_text("hi\n")
        git(seed, "add", "README.md")
        git(seed, "commit", "-q", "-m", "readme")
        git(seed, "push", "-q", str(self.bare), "main")
        git(self.bare, "symbolic-ref", "HEAD", "refs/heads/main")

        with self.assertRaises(subprocess.CalledProcessError) as caught:
            bi.publish_to_remote(self.run_git, str(self.bare))
        self.assertIn("rejected", caught.exception.stderr)
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "main")

        bi.publish_to_remote(self.run_git, str(self.bare), resolution="pull")
        self.assertEqual(remote_heads(self.bare), ["main"])
        self.assertTrue((self.local / "README.md").exists())
        self.assertEqual(bi.read_branch_identity(self.run_git)["upstream_state"], "tracking")

    def test_reconnecting_a_moved_repo_follows_the_remote_default(self):
        self.push_master()
        self.move_remote_to_main()
        bi.publish_to_remote(self.run_git, str(self.bare))
        self.assertEqual(remote_heads(self.bare), ["main"])
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "main")

    def test_a_feature_branch_publishes_under_its_own_name(self):
        self.push_master()
        self.move_remote_to_main()
        git(self.local, "checkout", "-q", "-b", "feature")
        bi.publish_to_remote(self.run_git, str(self.bare))
        self.assertEqual(remote_heads(self.bare), ["feature", "main"])
        self.assertEqual(bi.read_branch_identity(self.run_git)["branch"], "feature")

    def test_refuses_to_rename_onto_an_existing_local_branch(self):
        git(self.local, "branch", "main")
        with self.assertRaises(RuntimeError):
            bi.publish_to_remote(self.run_git, str(self.bare))
        self.assertEqual(remote_heads(self.bare), [])


class TestMessages(unittest.TestCase):

    def test_missing_upstream_advice_never_names_the_deleted_branch(self):
        ident = {"branch": "master", "upstream": {"remote": "origin", "branch": "master"}, "upstream_state": "gone",
                 "remote": "origin", "remote_default": "main", "remote_branches": ["main"]}
        msg = bi.describe_missing_upstream(ident, "alpha")
        self.assertIn("Switch to main", msg)
        self.assertNotIn("--set-upstream-to=origin/master", msg)

    def test_no_upstream_advice_uses_the_remote_branch_when_it_exists(self):
        ident = {"branch": "feature", "upstream": None, "upstream_state": "none",
                 "remote": "origin", "remote_default": "main", "remote_branches": ["feature", "main"]}
        self.assertIn("--set-upstream-to=origin/feature feature", bi.describe_missing_upstream(ident, "alpha"))


class TestStatusReportsIdentity(RepoCase):
    """The status route carries the identity, and a gone upstream is not shown as in sync."""

    def test_status_shows_gone_upstream(self):
        self.push_master()
        self.move_remote_to_main()
        bi.refresh_remote(self.run_git, "origin")
        status = engine_git.repo_git_status(str(self.local))
        self.assertEqual(status["current"], "master")
        self.assertEqual(status["upstream_state"], "gone")
        self.assertEqual(status["remote_default"], "main")
        self.assertEqual(status["sync_status"], "⚠️ Upstream gone")
        self.assertIn("main", status["remote_branches"])

    def test_status_of_a_tracking_repo_is_not_gone(self):
        self.push_master()
        status = engine_git.repo_git_status(str(self.local))
        self.assertEqual(status["upstream_state"], "tracking")
        self.assertEqual(status["upstream"], {"remote": "origin", "branch": "master"})
        self.assertNotEqual(status["sync_status"], "⚠️ Upstream gone")


if __name__ == "__main__":
    unittest.main()
