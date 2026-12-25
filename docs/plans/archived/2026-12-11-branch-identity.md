# Branch identity: master, main and gone upstreams

Status: completed (2026-12-12). Built in the git extension (`branch_identity.py`), written to the interface git in core will take.
Out of scope: #71 to #74 (push-only path, stalled push, force-push guard, uncaptured 403s); they stay with git in core.

## The problem

A repository first pushed as `master` cannot be moved to `main` from the Git tab, and the move does not stick when made elsewhere.
Reproduced against a bare stand-in remote (the remote copies `master` to `main`, makes it the default, deletes `master`):

1. Status never fetches, so a stale `origin/master` still resolves and the card says "Sync". "Publish / Fix Remote" is hidden; only "Fetch & Pull" shows.
2. Fetch & Pull prunes, sees no upstream, and advises `git branch --set-upstream-to=origin/master master`, the branch just deleted.
3. Every push brings `master` back: the commit-and-push paths and Connect Remote push the current branch under its own name.
4. Switch Branch lists local branches only, so `main` on the remote is not offered.
5. `git branch -m master main` keeps `branch.main.merge = refs/heads/master`, and pull reads that, so it still pulls master.
6. Connect Remote publishes whatever the local branch is called, so a repository made outside inSetu (git's default name is `master` without `init.defaultBranch`) puts `master` on a new GitHub repository.

## Model (proto, for git in core)

A repository's **branch identity** is four facts, read from local refs and config only (no network):

| Fact | Read from |
| --- | --- |
| Current branch (or none when detached) | `git symbolic-ref --quiet --short HEAD` |
| Its upstream: remote and branch | `branch.<b>.remote`, `branch.<b>.merge` |
| Upstream state: `tracking`, `gone` or `none` | whether `refs/remotes/<remote>/<branch>` exists |
| The remote's default branch, and its other branches | `refs/remotes/<remote>/HEAD`, `refs/remotes/<remote>/*` |

Local refs go stale, so anything about to touch the network first refreshes them (`fetch --prune`, then `remote set-head -a`). Status stays offline and reports what the last refresh saw.

Rules:

- **A gone upstream is never recreated by a push.** Pushes stop and point at the fix.
- **The fix is one action, "Switch to `<default>`":** rename the current branch to the remote's default and track it, keeping local commits. If a local branch of that name already exists, refuse and say so; nothing is deleted.
- **Publishing uses one branch name for both sides.** The name is the one the person gives. Otherwise a branch called `master` (git's own default name) takes the remote's default, or `main` when the remote has none. Any other branch keeps its own name. A local branch whose name changes is renamed before the push.
- **A branch left behind can be cleaned up, after a warning to check.** A local branch other than the current one whose upstream is gone (say `master`, after checking out `main` from the remote) gets a "Clean up `<branch>`" action. The warning names what deleting loses: its commits that the current branch lacks, or that it has none. Commits of its own need that yes, and the server checks again before deleting. Decided 2026-12-11.
- inSetu never relies on the person's global git config for branch names (roadmap note, 2026-12-10).

## Work

Tests first, against real temporary repositories and a bare remote, in `tests/unit/test_git_branch_identity.py`.

1. `insetu/extensions/git/branch_identity.py`: `read_branch_identity(run)`, the push, switch, publish, clean-up and refresh rules, taking a git runner, so they lift into core unchanged. `repo_status.py` reads one repository's status and `remote_sync.py` previews Fetch & Pull the same way. Size splits made on the way, each a stated responsibility: `git_exec.py` runs git (environment, `execute_git`, the runner, failure text), `diff_compile.py` compiles `ctx://diffs/` buckets, and `git_push_view.js` is the Commit & Push window; `engine_git.py` keeps routes and workers, `ext_git.js` the Git tab.
2. Status adds `upstream`, `upstream_state`, `remote_default`, `remote_branches`, `stale_branches`; a gone upstream shows as "Upstream gone".
3. Fetch & Pull refreshes the remote's default; with a gone upstream it says which branch to switch to, not a command naming the deleted one. Pull refuses a gone upstream, a branch with no upstream and a detached HEAD, each with the same explanation as Fetch & Pull, and its network failures (the refresh included) come back as job errors.
4. Both commit-and-push paths refresh first and refuse to push to a gone upstream, or a branch that tracks a local branch. A failed refresh after the commit still says the commit was made; the sweep logs it and pushes the other repositories.
5. New hidden exec routes (machines cannot call them), which take only configured repositories and refuse wrong payload types with a 400: `git/branch/track_default` does the switch; `git/branch/delete_stale` does the clean-up; `git/remotes/refresh` refreshes remote branches.
6. Connect Remote takes an optional "Publish as" branch name and applies the naming rule. It checks everything first (the URL answers, the name is valid and free) and only then changes anything local: the first commit of an empty repository, the remote's URL, the rename.
7. UI (`git_branch_ui.js`): "Switch to `<default>`" when the upstream is gone (or the branch is master with no upstream, as the naming rule has it), offered by status (`offer_track_default`) so the card and the messages follow one rule; "Clean up `<branch>`" with its warning; Switch Branch also lists remote branches not checked out locally; the Connect Remote modal gains the "Publish as" field.

## Refreshing remote branches when the Git tab is shown

Decided 2026-12-11: status stays offline, and the Git tab refreshes remote branches when it comes on screen, not on a timer. The server skips a repository fetched in the last five minutes (by anything: Fetch & Pull, a push, an earlier refresh), so flipping between tabs costs nothing; a failure shows in the status line while you are looking.

"Comes on screen" is sutram's (ADR-0037): the shell calls `onProjectionShown()` on a surface when it becomes visible (a tab switch, a phone swipe into its column, a window opened) and `onProjectionHidden()` when it leaves; not on first mount, where `connectedCallback` already loads. insetu's `onViewActivated()` was never called by anything; all seventeen handlers move to `onProjectionShown()`, and `LEGACY_VIEW_ACTIVATED_BAN` keeps the old name out. Term no longer takes focus when shown, so a swipe does not raise a phone's keyboard.

Order: apply the sutram patch and vendor sutram into insetu, then this patch.
