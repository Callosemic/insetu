"""#142: insetu's git calls don't run a command a repository's config names in core.fsmonitor.

git status, ls-files and check-ignore run core.fsmonitor from .git/config. akasa refuses machine writes there; as a
second line, every git call insetu makes passes `-c core.fsmonitor=false`, written out where the call is made so the
exec-route rule (#129) can still judge it.
"""
import ast
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from insetu.core.sdk import execute_binary
from insetu.core.system.security_io import child_env
from insetu.extensions.git.git_exec import execute_git

REPO_ROOT = Path(__file__).resolve().parents[2]
# Right after "git", in this order: the monitor off, and no repository git finds by itself in a bare folder (#142).
PREFIX = ["git", "-c", "core.fsmonitor=false", "-c", "safe.bareRepository=explicit"]


def _git_argv_lists(tree: ast.AST):
    """List or tuple literals that are a git command line: an argument of a call (positional or keyword), the left
    side of `+`, or a value assigned to a name. A lone ['git'] counts only on the left of `+` (['git'] + args)."""
    for node in ast.walk(tree):
        candidates = []
        if isinstance(node, ast.Call):
            candidates += list(node.args) + [kw.value for kw in node.keywords]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            candidates.append(node.left)
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            candidates.append(node.value)
        for cand in candidates:
            if not (isinstance(cand, (ast.List, ast.Tuple)) and cand.elts):
                continue
            first = cand.elts[0]
            if not (isinstance(first, ast.Constant) and first.value == "git"):
                continue
            if len(cand.elts) > 1 or (isinstance(node, ast.BinOp) and cand is node.left):
                yield cand


def _git_shell_strings(tree: ast.AST):
    """A string handed to a call that starts with 'git ' (a shell command line, which can't carry the prefix)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("git "):
                    yield arg


def _has_prefix(lst) -> bool:
    values = [e.value if isinstance(e, ast.Constant) else None for e in lst.elts[:len(PREFIX)]]
    return values == PREFIX


class TestEveryGitCallTurnsFsmonitorOff(unittest.TestCase):
    """Every git command line in insetu starts with the safe prefix, and no git shell strings appear."""

    def test_every_git_command_line_in_insetu_sets_it(self):
        missing, seen = [], 0
        for fp in sorted((REPO_ROOT / "insetu").rglob("*.py")):
            if "vendor" in fp.parts or "__pycache__" in fp.parts:
                continue
            tree = ast.parse(fp.read_text(encoding="utf-8"))
            for lst in _git_argv_lists(tree):
                seen += 1
                if not _has_prefix(lst):
                    missing.append(f"{fp.relative_to(REPO_ROOT).as_posix()}:{lst.lineno}")
            missing += [f"{fp.relative_to(REPO_ROOT).as_posix()}:{node.lineno} (shell string)" for node in _git_shell_strings(tree)]
        self.assertGreater(seen, 5, "the scan found the git calls")
        self.assertEqual(missing, [], f"Start every git command line with {PREFIX} (#142).")

    def test_the_scan_recognises_each_way_of_writing_a_git_call(self):
        good = "'git', '-c', 'core.fsmonitor=false', '-c', 'safe.bareRepository=explicit'"
        source = (
            "execute_binary(['git', 'status'])\n"                                   # no prefix
            "execute_binary(['git'] + args)\n"                                      # lone git on the left of +
            "cmd = ['git', 'status']\n"                                             # assigned, then passed
            "execute_binary(cmd=['git', 'status'])\n"                               # keyword
            "subprocess.run(('git', 'status'))\n"                                   # tuple
            "execute_binary(['git', 'ls-files', '-c', 'core.fsmonitor=false', '-c', 'safe.bareRepository=explicit'])\n"  # -c there is --cached
            "execute_binary(['git', '-c', 'core.fsmonitor=false', 'status'])\n"     # half the prefix
            f"execute_binary([{good}, 'status'])\n"
            f"run = [{good}] + args\n"
            "deps = ['git']\n"                                                      # not a command line
            "os.system('git status')\n"
        )
        tree = ast.parse(source)
        self.assertEqual([_has_prefix(lst) for lst in sorted(_git_argv_lists(tree), key=lambda n: n.lineno)], [False] * 7 + [True, True])
        self.assertEqual(len(list(_git_shell_strings(tree))), 1)


class TestToolEnvironmentCarriesTheGitSettings(unittest.TestCase):
    """child_env("tool") appends the two git settings after any already given; a person's shell gets none."""

    def _git_config(self, env):
        count = int(env.get("GIT_CONFIG_COUNT", "0"))
        return [(env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"]) for i in range(count)]

    def test_tools_get_both_settings_and_keep_settings_already_given(self):
        saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0")}
        try:
            os.environ.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "Someone"})
            self.assertEqual(self._git_config(child_env("tool")), [
                ("user.name", "Someone"), ("core.fsmonitor", "false"), ("safe.bareRepository", "explicit")])
            for key in saved:
                os.environ.pop(key, None)
            self.assertEqual(self._git_config(child_env("tool")), [("core.fsmonitor", "false"), ("safe.bareRepository", "explicit")])
            self.assertEqual(self._git_config(child_env("shell")), [], "the person's own terminal is left alone")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


@unittest.skipUnless(shutil.which("git") and os.name == "posix", "needs git and a POSIX shell")
class TestFsmonitorDoesNotRun(unittest.TestCase):
    """With a hostile .git/config, insetu's git runner and topology's listing run nothing; a planted bare repository
    is refused."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        self.marker = Path(self.tmp.name) / "ran"
        hook = Path(self.tmp.name) / "monitor.sh"
        hook.write_text(f"#!/bin/sh\ntouch '{self.marker}'\nexit 1\n", encoding="utf-8")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        subprocess.run(["git", "config", "core.fsmonitor", hook.as_posix()], cwd=self.repo, check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_harness_fires_without_the_flag(self):
        subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, capture_output=True)
        self.assertTrue(self.marker.exists(), "control: git runs core.fsmonitor here")

    def test_execute_git_runs_nothing(self):
        for args in (["status", "--porcelain"], ["ls-files"], ["check-ignore", "a.txt"]):
            with self.subTest(args=args):
                self.marker.unlink(missing_ok=True)
                execute_git(self.repo.as_posix(), args, check=False)
                self.assertFalse(self.marker.exists())

    def test_a_planted_bare_repository_is_refused(self):
        # None of these files is named .git, so akasa's gate lets a machine write them (#142, check 4).
        sub = self.repo / "sub"
        for folder in ("objects", "refs"):
            (sub / folder).mkdir(parents=True)
        (sub / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        hook = Path(self.tmp.name) / "monitor.sh"
        (sub / "config").write_text(
            "[core]\n\tbare = true\n"
            f"\tfsmonitor = {hook.as_posix()}\n"
            f"[remote \"origin\"]\n\turl = {self.repo.as_posix()}\n\tuploadpack = {hook.as_posix()}; git-upload-pack\n"
            "\tfetch = +refs/heads/*:refs/remotes/origin/*\n", encoding="utf-8")
        for args in (["status", "--porcelain"], ["fetch", "origin"], ["ls-files"]):
            with self.subTest(args=args):
                self.marker.unlink(missing_ok=True)
                execute_git(sub.as_posix(), args, check=False)
                self.assertFalse(self.marker.exists())

    def test_git_that_a_tool_starts_refuses_the_planted_repository_too(self):
        # semantic-release, hooks and CLIs run git themselves, without insetu's -c flags; child_env("tool") carries them.
        sub = self.repo / "sub"
        for folder in ("objects", "refs"):
            (sub / folder).mkdir(parents=True)
        (sub / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        hook = Path(self.tmp.name) / "monitor.sh"
        (sub / "config").write_text(
            f"[core]\n\tbare = true\n[remote \"origin\"]\n\turl = {self.repo.as_posix()}\n"
            f"\tuploadpack = {hook.as_posix()}; git-upload-pack\n", encoding="utf-8")
        subprocess.run(["git", "fetch", "origin"], cwd=sub, capture_output=True)
        self.assertTrue(self.marker.exists(), "control: a plain git finds the planted repository")
        self.marker.unlink()
        subprocess.run(["git", "fetch", "origin"], cwd=sub, capture_output=True, env=child_env("tool"))
        self.assertFalse(self.marker.exists())
        subprocess.run(["git", "status"], cwd=self.repo, capture_output=True, env=child_env("tool"))
        self.assertFalse(self.marker.exists(), "the repository's own .git/config fsmonitor stays off")

    def test_topology_listing_runs_nothing(self):
        for fp in (REPO_ROOT / "insetu" / "core" / "topology" / "engine_topology.py",):
            for lst in _git_argv_lists(ast.parse(fp.read_text(encoding="utf-8"))):
                argv = [e.value for e in lst.elts if isinstance(e, ast.Constant)]
                if len(argv) != len(lst.elts) or "init" in argv:
                    continue
                with self.subTest(argv=argv):
                    self.marker.unlink(missing_ok=True)
                    execute_binary(argv, cwd=self.repo.as_posix(), capture_output=True, input="a.txt\0" if "--stdin" in argv else None, text=True)
                    self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
