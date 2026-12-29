---
title: "Mental Model: The Order of Write Rules"
description: "Every write gets one decision, made in a fixed order. Read-only is checked before any exemption; upkeep that meets a step's read-only file is deferred, never blocked or skipped."
domain: "Security"
tags: [mental-model, authority, read-only, protected, write-gate, upkeep, invariants]
---

# The Order of Write Rules

A write gets one decision, made in a fixed order. Each step can stop it; no exemption comes before a rule and skips it. What a write that is allowed may replace or delete is a model of its own (`replacing_claiming_and_sending.md`).

## 1. The order

1. **Resolve every path the write touches to one file identity.** A path that doesn't resolve is refused, not skipped. (How identity is decided belongs to the URI model.)
2. **Configuration and secret files:** only a person or `system` writes them (akasa's configuration gate, as today).
3. **Read-only:** a target in the active step's read-only set is refused, unless a person saw and okayed that content (the authorship model). Nothing is exempt from this step.
4. **Protected files:** a machine's write becomes a proposal that waits for a person to confirm it.
5. **No session:** a machine writes workspace files only inside a session a person started. Control folders are exempt here, and only here; the check matches the real control folders, not any folder with the same name.
6. **Otherwise, the write goes ahead.**

## 2. The words

- **Protected:** a fixed list of files a machine can never write directly, only propose changes to, because a machine edit could rewrite the rules the machine runs under (the lifeboat and CLI, credentials, the agent directive documents, test entry points and project config, testing settings, the control stores, the prompt and routine folders (`ctx://prompts`, `ctx://routines`) and the workspace's own extensions folder (`.insetu/extensions/`), 12-22). The same for everyone, always. A person's own writes to those folders are ordinary writes.
- **Read-only:** a session's own set (the active step's reads, run pins outside the targets, the person's reference attachments), for the length of the step.

## 3. Upkeep (`system`)

- **`system` is inSetu's own upkeep, on its own account.** It never inherits the authority of whatever triggered it, and is never blocked by it.
- **It skips the no-session rule (step 5) but respects the active step's read-only set (step 3).**
- **Upkeep is tracked by the system, not by whatever triggered it** (21:34 to 21:37). A save, a pull or an outside edit only marks a file stale ("`CODE_INDEX.md` for repo X is out of date"). The system keeps its own list of what is stale, and runs each job as `system` when nothing holds the file: at once if no step holds it, otherwise between steps, when the step that holds it releases its read-only set. Repeated marks collapse into one job. Nothing waits in place, so nothing can deadlock, and staleness can be recomputed at start, so a crash loses nothing.
- **A step's read-only set is the hold, and sessions own their holds as leases** (12-18 21:53 to 21:55; 12-19 16:23).
  Registering a step's read-only set holds those files under the session's lease. The lease is a generic akasa
  primitive; the file holds, the stale list and the backgrounder stay in insetu.
- **Only activity renews a lease** (12-19 20:10). Any activity in the session (a turn, a step event) renews it; after an
  idle timeout (default 30 minutes, configurable) it lapses, with nothing to clean up.
- **Work a session starts holds its lease until that work ends** (12-19 15:11, 17:38, 17:53, 20:10). Anything akasa
  queues on the session's behalf holds it: jobs (a cancelled job until its thread exits), delayed one-shot jobs while
  they wait and run, background hooks, queued writes (whatever came of the write). Recurring schedules don't: they
  outlive the session. One table lists every way work is queued, each holding or excluded on purpose.
- **A hold belongs to a run** (invariant 1, 12-20 06:14). A hold is taken when the work is queued and ends when that run
  ends, however it ends. Job records are for people and tools; nothing about leases is read from them.
- **A hold only delays a lapse, and only until the run's deadline** (12-19 20:10; 12-20 06:18). Every run has a deadline;
  past it the run counts as failed: its hold ends, it is cancelled, and the failure is reported. Deadline figures are
  placeholders until measured (1 hour for a job, which may ask for longer; 10 minutes for a hook; 5 minutes for a write
  batch).
- **A lease has instances** (invariant 2, 12-20 06:21). Each time a session's lease is taken anew (after a lapse, a
  release or a restart) it is a new instance with its own id; a renewal keeps the id. Work holds only the instance it
  was queued under, and an ended instance never comes back.
- **A lapse is a fact of time** (invariant 3, 12-20 06:24). A lease ends at the later of its last renewal plus the idle
  timeout and the end of its last open hold. Nothing after that moment revives it: new work under that instance holds
  nothing, and the session takes a new instance. The "lease ended" notice goes out when the end is found (the next
  check or insetu's upkeep sweep) and carries the real end time; finding it must never block or slow anything down.
- **A session whose lease lapsed takes a new instance on its next activity, re-registers its holds, and is told which
  held files changed while it was away,** so the agent knows its context may be stale.
- **A session write whose lease instance has ended is refused, and never sooner** (12-20 16:14). The write door refuses
  only once the instance has ended (as above). A live session's own writes are activity and renew the lease; a run
  within its deadline holds it; a write queued before the end holds it until it lands. So what is cut is a run past its
  deadline in a session idle past its timeout, or a host thread writing for an ended lease; the cut is reported.
- **The backgrounder retries on an interval** (about a minute): each pass runs whatever is stale and not held, and leaves the rest for the next pass. A step that releases its set may nudge the backgrounder to run at once; a lost nudge only means waiting for the next pass. Nothing depends on an event arriving.
- **A session whose lease lapsed re-registers its holds when it resumes, and is told which held files changed while it was away,** so the agent knows its context may be stale.
- **Upkeep a plan asks for is the step's own action.** A step that needs fresh cartography runs it as part of the step, under its rules (the index can't be read-only in the step that writes it); the plan orders it as a step.
- **Deferred work is reported as deferred.** Anything reading a stale file can see "stale, rebuild pending"; upkeep never reports "completed" over a stale file.

## 3a. When a step's read-only set was wrong

*Dictated 2026-12-18 (20:17 to 20:19).*

- **A machine's write to a file that is read-only in the step is refused, even if the file is also protected.** The refusal says why and what would change it: the step has to target the file.
- **The refusal is a scope gap:** the plan changes (the file moves from the step's reads to its targets) under the dial, and the agent can't reclassify a file on its own.
- **Approvals coalesce.** When one change needs several approvals (the plan change, then a protected file), they come as one card with the diff.
- **Yolo never pre-approves a protected file.** A protected change waits for a person, whatever the dial. Eventually the agent carries on with everything else and the protected changes wait for the person at the end.
- **Protection guards the real working tree, not a sandbox** (20:20). Editing `pyproject.toml` in a staged stack, a scratch copy or a temporary branch isn't the same as editing it on the main working tree. Inside the sandbox the agent may edit protected files and carry on; the protected confirmation comes when the change would land on the real tree. Two conditions (confirmed 20:21), from the testing-profiles model: running code that a changed protected file affects (new dependencies, test configuration) needs a contained sandbox, not just a copy; and until P18's staging exists, there is no sandbox, so every protected write is on the real tree and waits.

## 4. Every writer, by how it writes

*Dictated 2026-12-18 (18:22 to 18:58), "as long as the code bears it out".* Every way of changing a workspace file goes through the VFS gate or is declared here by name, and a fitness rule keeps the list complete.

1. **Code in inSetu's own process writes through the VFS, without exception.** A fitness rule bans direct writes (`open(..., "w")`, `write_text`, `write_bytes`, `shutil` copies, moves and deletes, `os.remove`, `os.rename`) outside akasa, with a short allowlist of declared writers.
2. **External tools that produce file changes run against a scratch copy, and their changes come back through the gate as one transaction.** inSetu compares the copy before and after and applies the difference as a write, under the authorship, read-only and protected rules. The tool never touches the real tree, so it doesn't have to cooperate. This is the same staging as the testing-profiles model (P18). A test run that changes workspace files shows up as a diff instead of landing silently.
3. **Writers that need the real tree are declared, person-only and named:** git's checkout, pull, merge and rebase aborts, and the lifeboat. Git rewrites the work tree as a whole; the lifeboat exists to work when inSetu itself is broken.

**Until P18's staging exists, no machine triggers a tier-2 or tier-3 writer** (confirmed 20:25): formatters and generators that shell out, test commands that write files, hooks, preview (a machine may start only its static mode, which serves files read-only), update and git's tree-changing commands start only for a person, as MCP is read-only. Test runs already work this way through the testing profiles (a machine's auto acts as request until P18).

**What the code shows (insetu main `77d4a5f`, by search, 2026-12-18):**
- **Direct writes in-process** are in a handful of files: the CLI (`cli.py`, `cli_commands.py`) and the lifeboat, which are declared; `legacy.py`'s migration, which goes under "no legacy before 1.0"; `app.py`'s `.panic_lock` (a control store in the control folder since 12-22); the attestation store (a control store); publish (writes into temporary folders, and an output path still to check); update (deletes a `dist` folder, still to check whether inside a repository); cronic (a log line written by the script it runs).
- **Subprocess writers:** git (`engine_git`, `git_exec`, `diff_compile`, `branch_identity`), testing, hooks, preview, update, remote, and the CLI. Format, which this model first listed, writes through the VFS.

## 5. A live apply that steps down to a dry run

*Agreed 2026-12-22.* Today one thing steps a call down: a person's live apply whose repair went beyond a match fix (the healer's sandwich rule).

- **One way only.** A live apply can step down to a dry run; a dry run never becomes live.
- **All or nothing.** Once a call steps down, nothing in the patch is written.
- **It says so.** The result has its own status, `held_for_review`, never the status of a dry run the person asked for, with the reason and the blocks that wait on the person. Nothing retries it on its own, and no AI repair starts on it.
- **Only the person releases it.** Applying the held blocks is a new apply, and counts as their okay.
- **An error is not a step-down.** When an apply fails (the sync job's error path), the patch may be evaluated again to describe it, without writing; the result is reported as failed.

## Open

- **Traced in round 4:** publish (its scratch folder and the control cache's output), update (`dist/`, from a person's route), `.panic_lock` (moved to the control folder). **Still to trace:** what remote's and preview's subprocesses write. Each goes in tier 1 (move to the VFS), 2 (scratch copy) or 3 (declared), on what the trace shows.
