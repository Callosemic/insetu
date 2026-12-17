"""Routes that run commands are a person's tools until S5: hidden from MCP, banned in routines, and found by a fitness rule.

Also cronic's crontab writer: a schedule is five plain fields, and every path in a crontab line is shell-quoted,
so no payload or stored row can add a crontab line or a command of its own.
"""
import hashlib
import inspect
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import insetu.core.attestations as _real_attestations
import akasa.db as akasa_db
from tests.unit.test_attestations import _StoreCase
from insetu.core.mcp import engine_mcp
from insetu.core.sdk import get_registered_capabilities, is_machine_callable, is_routine_banned_capability
import insetu.core.remote.engine_remote  # noqa: F401  (registers remote.tailscale.bind)
import insetu.core.system.ext_manager  # noqa: F401  (registers system.extensions.install_deps)
from insetu.extensions.dev import engine_dev
import insetu.extensions.git.engine_git  # noqa: F401
import insetu.extensions.update.engine_update  # noqa: F401
import insetu.extensions.tracker.engine_tracker  # noqa: F401  (registers tracker.restore_metadata)
import insetu.core.system.engine_system  # noqa: F401  (registers system.config.test_bucketing)
from insetu.extensions.cronic import engine_cronic
from tests.fitness.rules_exec_routes import EXEC_ROUTE_REVIEWED, check_exec_routes, scan_module

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _unwrapped(fn, name: str):
    """The function a route or worker decorator wrapped: routes keep __wrapped__, workers keep it in their closure."""
    if hasattr(fn, "__wrapped__"):
        return inspect.unwrap(fn)
    for cell in fn.__closure__ or ():
        inner = cell.cell_contents
        if callable(inner) and getattr(inner, "__name__", "") == name:
            return inner
    raise AssertionError(f"cannot unwrap {name}")

HIDDEN_CAPABILITIES = (
    "cronic.schedule", "cronic.toggle", "cronic.delete", "cronic.run_now", "cronic.kill",
    "update.bump", "update.first_release", "update.preview_first_release", "update.publish",
    "update.manual_build", "update.force_version", "update.update_toml_config",
    "update.create_dummy_toml", "update.scaffold",
    "dev.sql.query",
    "git.push", "git.sweep.push", "git.pull", "git.remote.add", "git.checkout", "git.init", "git.branch.track_default", "git.branch.delete_stale", "git.remotes.refresh",
    "remote.tailscale.bind", "system.extensions.install_deps",
    # #129: both run topology's listing, whose git init (#20) a caller could aim, or rewrite every ticket.
    "tracker.restore_metadata", "system.config.test_bucketing",
)


class TestExecRoutesAreHidden(unittest.TestCase):
    """MCP neither lists nor calls a route that runs a command, and routines cannot use it."""

    def test_each_is_hidden_from_mcp_and_banned_in_routines(self):
        capabilities = get_registered_capabilities()
        ctx = SimpleNamespace(workspace_id="default")
        with patch.object(engine_mcp, "list_available_routines", return_value=[]), \
                patch.object(engine_mcp, "is_extension_enabled", return_value=True):
            listed = {t["name"] for t in engine_mcp._build_mcp_tools_list(ctx)}
        for cap in HIDDEN_CAPABILITIES:
            with self.subTest(capability=cap):
                spec = capabilities.get(cap)
                self.assertIsNotNone(spec, f"{cap} is not registered")
                self.assertFalse(is_machine_callable(cap))
                self.assertNotIn(cap, listed)
                reply = engine_mcp.handle_mcp_jsonrpc(ctx, {
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": cap, "arguments": {}},
                })
                self.assertEqual(reply["error"]["code"], -32601)
                self.assertTrue(is_routine_banned_capability(cap))

    def test_read_only_neighbours_stay_visible(self):
        """The tag is per route: the dry runs and git queries routines use are still MCP tools."""
        capabilities = get_registered_capabilities()
        for cap in ("git.compile_diffs", "git.status", "update.status", "update.preview_bump"):
            with self.subTest(capability=cap):
                self.assertIn(cap, capabilities)
                self.assertTrue(is_machine_callable(cap))


class TestExecRouteFitnessRule(unittest.TestCase):
    """EXEC_ROUTE_RISK_MANDATE holds on the tree and catches workers, git subcommands, unsafe -c options, aliased sinks, and nested/stacked routes."""

    def test_tree_is_clean(self):
        self.assertEqual(check_exec_routes(REPO_ROOT), [])

    def test_reviewed_entries_say_why(self):
        for key, reason in EXEC_ROUTE_REVIEWED.items():
            with self.subTest(key=key):
                self.assertIn("::", key)
                self.assertTrue(reason.strip())

    def test_finds_a_route_that_runs_a_command_through_a_worker(self):
        source = (
            "@bp.worker('build_task')\n"
            "def _build(ctx, cmd):\n"
            "    return _run(ctx, cmd)\n"
            "def _run(ctx, cmd):\n"
            "    return ctx.exec.run(cmd)\n"
            "@bp.route('build', methods=['POST'])\n"
            "def build(ctx):\n"
            "    return ctx.jobs.submit('build_task', cmd=ctx.payload['cmd'])\n"
            "@bp.route('safe', methods=['POST'], risk=\"exec\")\n"
            "def safe(ctx):\n"
            "    return execute_binary(['true'])\n"
            "@bp.route('quiet', methods=['GET'])\n"
            "def quiet(ctx):\n"
            "    return {}\n"
        )
        found = {rule: hidden for rule, _line, hidden in scan_module(source)}
        self.assertEqual(found, {"build": False, "safe": True})

    def test_a_route_that_builds_a_git_runner_reaches_a_command(self):
        # git_runner lives in git_exec.py; the cross-module pass finds it reaches a command and passes its name in.
        source = (
            "@bp.route('status', methods=['GET'])\n"
            "def status(ctx):\n"
            "    return read_repo_status(git_runner(ctx.payload['path']))\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source, frozenset({"git_runner"}))}, {"status"})
        self.assertEqual(scan_module(source), [])

    def test_a_route_that_compiles_diffs_reaches_a_command(self):
        # compile_diff_context lives in diff_compile.py and runs git diff there.
        source = (
            "def generate_diff_context(workspace_id=None):\n"
            "    return compile_diff_context(bp.get_context(workspace_id))\n"
            "@bp.route('compile_diffs', methods=['POST'])\n"
            "def compile_diffs(ctx):\n"
            "    return generate_diff_context(ctx.workspace_id)\n"
        )
        found = {rule for rule, _l, _h in scan_module(source, frozenset({"compile_diff_context"}))}
        self.assertEqual(found, {"compile_diffs"})

    def test_human_audience_and_delete_only_routes_count_as_hidden(self):
        # The SDK hides these the same way (InSetuExtension.route): audience="human", or DELETE with no declaration.
        source = (
            "@bp.route('a', methods=['POST'], audience=\"human\")\n"
            "def a(ctx):\n"
            "    return execute_binary(['make'])\n"
            "@bp.route('b', methods=['DELETE'])\n"
            "def b(ctx):\n"
            "    return execute_binary(['make'])\n"
            "@bp.route('c', methods=['POST'])\n"
            "def c(ctx):\n"
            "    return execute_binary(['make'])\n"
        )
        self.assertEqual({rule: hidden for rule, _l, hidden in scan_module(source)}, {"a": True, "b": True, "c": False})

    def test_git_is_judged_by_its_subcommand(self):
        # Decisions 12-12 23:38: rev-parse, ls-files, check-ignore and status written out in full don't count.
        source = (
            "@bp.route('read', methods=['GET'])\n"
            "def read(ctx):\n"
            "    execute_binary(['git', '-c', 'core.quotepath=false', 'status', '--porcelain'], cwd='.')\n"
            "    execute_binary(['git', 'rev-parse', '--is-inside-work-tree'])\n"
            "    execute_git(ctx.root, ['ls-files', '--cached'])\n"
            "    return execute_git(ctx, 'vol', ['--no-optional-locks', 'check-ignore', '--stdin'])\n"
            "@bp.route('init', methods=['POST'])\n"
            "def init(ctx):\n"
            "    return execute_binary(['git', 'init'], cwd='.')\n"
            "@bp.route('built', methods=['POST'])\n"
            "def built(ctx):\n"
            "    return execute_git(ctx.root, ['status'] + ctx.payload['extra'])\n"
            "@bp.route('variable', methods=['POST'])\n"
            "def variable(ctx):\n"
            "    return execute_git(ctx.root, ctx.payload['args'])\n"
            "@bp.route('diff', methods=['GET'])\n"
            "def diff(ctx):\n"
            "    return execute_git(ctx.root, ['diff', 'HEAD'])\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"init", "built", "variable", "diff"})

    def test_git_with_variable_options_or_trailing_arguments_counts(self):
        # A git call is read only only when every argument is written out, and no -c sets a command (#142).
        source = (
            "@bp.route('opt', methods=['GET'])\n"
            "def opt(ctx):\n"
            "    return execute_git(ctx.root, ['-c', ctx.payload['cfg'], 'status'])\n"
            "@bp.route('tail', methods=['GET'])\n"
            "def tail(ctx):\n"
            "    return execute_binary(['git', 'status', ctx.payload['path']])\n"
            "@bp.route('star', methods=['GET'])\n"
            "def star(ctx):\n"
            "    return execute_binary(['git', 'ls-files', *ctx.payload['paths']])\n"
            "@bp.route('monitor', methods=['GET'])\n"
            "def monitor(ctx):\n"
            "    return execute_binary(['git', '-c', 'core.fsmonitor=/x', 'status'])\n"
            "@bp.route('plain', methods=['GET'])\n"
            "def plain(ctx):\n"
            "    return execute_binary(['git', '-c', 'core.quotepath=false', 'status', '--porcelain'])\n"
            "@bp.route('extra', methods=['GET'])\n"
            "def extra(ctx):\n"
            "    return execute_git(ctx.root, ['status'], ctx.payload['more'])\n"
            "try:\n"
            "    import fast\n"
            "except ImportError:\n"
            "    fast = None\n"
            "else:\n"
            "    @bp.route('later', methods=['POST'])\n"
            "    def later(ctx):\n"
            "        return execute_binary(['make'])\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"opt", "tail", "star", "monitor", "extra", "later"})

    def test_an_aliased_sink_name_is_a_sink(self):
        source = (
            "from insetu.core.sdk import execute_binary as _run\n"
            "@bp.route('make', methods=['POST'])\n"
            "def make(ctx):\n"
            "    return _run(['make'])\n"
            "@bp.route('listing', methods=['GET'])\n"
            "def listing(ctx):\n"
            "    from insetu.extensions.git.engine_git import execute_git as _git\n"
            "    return _git(ctx.root, ['ls-files'])\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"make"})

    def test_a_route_nested_under_a_condition_is_seen(self):
        source = (
            "if HAS_SOCK:\n"
            "    @sock.route('/api/<workspace_id>/stream')\n"
            "    def stream(ws, workspace_id):\n"
            "        return ctx.exec.popen(['bash', '-l'])\n"
            "try:\n"
            "    @thing_bp.route('build', methods=['POST'])\n"
            "    def build(ctx):\n"
            "        return execute_binary(['make'])\n"
            "except ImportError:\n"
            "    pass\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"build", "/api/<workspace_id>/stream"})

    def test_only_known_safe_git_settings_keep_a_call_read_only(self):
        # include.path, --config-env and filter.*.clean made `git status` run a command in a scratch repository (12-14
        # rechecks); --exec-path is refused as the cautious choice.
        source = (
            "@bp.route('env', methods=['GET'])\n"
            "def env(ctx):\n"
            "    return execute_binary(['git', '--config-env=core.fsmonitor=HOOK', 'status'])\n"
            "@bp.route('env2', methods=['GET'])\n"
            "def env2(ctx):\n"
            "    return execute_binary(['git', '--config-env', 'core.fsmonitor=HOOK', 'status'])\n"
            "@bp.route('include', methods=['GET'])\n"
            "def include(ctx):\n"
            "    return execute_binary(['git', '-c', 'include.path=/tmp/x', 'status'])\n"
            "@bp.route('filter', methods=['GET'])\n"
            "def filter_(ctx):\n"
            "    return execute_git(ctx.root, ['-c', 'filter.x.clean=/tmp/x', 'status'])\n"
            "@bp.route('exec_path', methods=['GET'])\n"
            "def exec_path(ctx):\n"
            "    return execute_binary(['git', '--exec-path=/tmp', 'status'])\n"
            "@bp.route('quotepath', methods=['GET'])\n"
            "def quotepath(ctx):\n"
            "    return execute_binary(['git', '-c', 'core.quotepath=false', 'ls-files'])\n"
            "@bp.route('monitor_off', methods=['GET'])\n"
            "def monitor_off(ctx):\n"
            "    return execute_binary(['git', '-c', 'core.fsmonitor=false', '-c', 'safe.bareRepository=explicit', '-c', 'core.quotepath=false', 'status'])\n"
            "@bp.route('monitor_path', methods=['GET'])\n"
            "def monitor_path(ctx):\n"
            "    return execute_binary(['git', '-c', 'core.fsmonitor=falsehood', 'status'])\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)},
                         {"env", "env2", "include", "filter", "exec_path", "monitor_path"})

    def test_a_function_defined_twice_reaches_if_either_definition_does(self):
        source = (
            "try:\n"
            "    from fast import helper\n"
            "except ImportError:\n"
            "    def helper():\n"
            "        return execute_binary(['make'])\n"
            "if FLAG:\n"
            "    def other():\n"
            "        return None\n"
            "else:\n"
            "    def other():\n"
            "        return execute_binary(['make'])\n"
            "@bp.route('go', methods=['POST'])\n"
            "def go(ctx):\n"
            "    return helper()\n"
            "@bp.route('also', methods=['POST'])\n"
            "def also(ctx):\n"
            "    return other()\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"go", "also"})

    def test_stacked_route_decorators_are_each_judged(self):
        source = (
            "@bp.route('one', methods=['POST'])\n"
            "@bp.route('two', methods=['POST'])\n"
            "def both(ctx):\n"
            "    return execute_binary(['make'])\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"one", "two"})

    def test_aliased_standard_library_calls_are_sinks(self):
        source = (
            "import subprocess as sp\n"
            "from subprocess import check_output as co\n"
            "from os import system\n"
            "@bp.route('a', methods=['POST'])\n"
            "def a(ctx):\n"
            "    return sp.run(['make'])\n"
            "@bp.route('b', methods=['POST'])\n"
            "def b(ctx):\n"
            "    return co(['make'])\n"
            "@bp.route('c', methods=['POST'])\n"
            "def c(ctx):\n"
            "    return system('make')\n"
            "@bp.route('d', methods=['GET'])\n"
            "def d(ctx):\n"
            "    return run_query()\n"
        )
        self.assertEqual({rule for rule, _l, _h in scan_module(source)}, {"a", "b", "c"})


def _tree(root: Path, files: dict) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


_HELPER = (
    "from insetu.core.sdk import execute_binary\n"
    "def build_all(path):\n"
    "    return execute_binary(['make', '-C', path])\n"
    "def list_files(path):\n"
    "    return execute_binary(['git', 'ls-files'], cwd=path)\n"
)


class TestExecRouteRuleAcrossModules(unittest.TestCase):
    """#129: a route that reaches a command through a function in another module is found."""

    def _violations(self, files: dict):
        with tempfile.TemporaryDirectory() as tmp:
            return check_exec_routes(_tree(Path(tmp), files), reviewed={})

    def test_a_from_import_helper_in_another_module_is_followed(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/routes.py": (
                "from insetu.pkg.helpers import build_all as _build, list_files\n"
                "def _job(path):\n"
                "    return _build(path)\n"
                "@bp.route('build', methods=['POST'])\n"
                "def build(ctx):\n"
                "    return _job(ctx.payload['path'])\n"
                "@bp.route('listing', methods=['GET'])\n"
                "def listing(ctx):\n"
                "    return list_files(ctx.root)\n"
            ),
        })
        self.assertEqual(len(found), 1, found)
        self.assertIn("insetu/pkg/routes.py:4", found[0])
        self.assertIn("Route 'build'", found[0])

    def test_helpers_chain_across_three_modules(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/middle.py": "from insetu.pkg import helpers\ndef prepare(path):\n    return helpers.build_all(path)\n",
            "insetu/pkg/routes.py": (
                "@bp.route('go', methods=['POST'])\n"
                "def go(ctx):\n"
                "    from insetu.pkg.middle import prepare as _prepare\n"
                "    return _prepare(ctx.root)\n"
            ),
        })
        self.assertEqual(len(found), 1, found)
        self.assertIn("Route 'go'", found[0])

    def test_a_module_alias_import_is_followed(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/routes.py": (
                "import insetu.pkg.helpers as _helpers\n"
                "@bp.route('go', methods=['POST'])\n"
                "def go(ctx):\n"
                "    return _helpers.build_all(ctx.root)\n"
            ),
        })
        self.assertEqual(len(found), 1, found)

    def test_a_plain_flask_route_that_reaches_a_command_must_be_listed(self):
        # Decisions 12-12 23:50: routes registered straight on Flask stay tracked; they can't declare risk.
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/routes.py": (
                "from insetu.pkg.helpers import build_all\n"
                "@pkg_bp.bp.route('/api/<workspace_id>/go', methods=['POST'])\n"
                "def go(workspace_id):\n"
                "    return build_all('.')\n"
            ),
        })
        self.assertEqual(len(found), 1, found)
        self.assertIn("Plain Flask route '/api/<workspace_id>/go'", found[0])

    def test_a_plain_route_cannot_hide_and_any_non_capability_decorator_is_plain(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/routes.py": (
                "from insetu.pkg.helpers import build_all\n"
                "@pkg_bp.bp.route('/api/a', methods=['POST'], risk='exec')\n"
                "def a():\n"
                "    return build_all('.')\n"
                "if HAS_SOCK:\n"
                "    @sock.route('/api/<workspace_id>/stream')\n"
                "    def stream(ws, workspace_id):\n"
                "        return build_all('.')\n"
            ),
        })
        self.assertEqual(len(found), 2, found)
        self.assertTrue(all("Plain Flask route" in m for m in found), found)

    def test_a_re_exported_helper_is_followed_to_where_it_is_defined(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/middle.py": "from insetu.pkg.helpers import build_all\n__all__ = ['build_all']\n",
            "insetu/pkg/routes.py": (
                "from insetu.pkg.middle import build_all as _build\n"
                "@bp.route('go', methods=['POST'])\n"
                "def go(ctx):\n"
                "    return _build(ctx.root)\n"
            ),
        })
        self.assertEqual(len(found), 1, found)
        self.assertIn("Route 'go'", found[0])

    def test_a_re_exported_sink_name_is_a_sink(self):
        found = self._violations({
            "insetu/pkg/runner.py": "from insetu.core.sdk import execute_binary\ndef execute_git(path, args):\n    return execute_binary(['git'] + args, cwd=path)\n",
            "insetu/pkg/facade.py": "from insetu.pkg.runner import execute_git\n",
            "insetu/pkg/routes.py": (
                "@bp.route('log', methods=['POST'])\n"
                "def log(ctx):\n"
                "    from insetu.pkg.facade import execute_git as _git\n"
                "    return _git(ctx.root, ['log', '-p'])\n"
                "@bp.route('listing', methods=['GET'])\n"
                "def listing(ctx):\n"
                "    from insetu.pkg.facade import execute_git as _git\n"
                "    return _git(ctx.root, ['ls-files'])\n"
            ),
        })
        self.assertEqual(len(found), 1, found)
        self.assertIn("Route 'log'", found[0])

    def test_a_relative_import_inside_a_package_init_is_followed(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/__init__.py": (
                "from .helpers import build_all\n"
                "@bp.route('go', methods=['POST'])\n"
                "def go(ctx):\n"
                "    return build_all(ctx.root)\n"
            ),
        })
        self.assertEqual(len(found), 1, found)

    def test_a_re_exported_name_called_through_a_module_alias_is_followed(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/__init__.py": "from insetu.pkg.helpers import build_all\n",
            "insetu/routes.py": (
                "from insetu import pkg\n"
                "@bp.route('go', methods=['POST'])\n"
                "def go(ctx):\n"
                "    return pkg.build_all(ctx.root)\n"
            ),
        })
        self.assertEqual(len(found), 1, found)
        self.assertIn("Route 'go'", found[0])

    def test_a_name_both_imported_and_defined_reaches_if_either_does(self):
        fallback = (
            "try:\n"
            "    from insetu.pkg.helpers import build_all\n"
            "except ImportError:\n"
            "    def build_all(path):\n"
            "        return None\n"
        )
        for caller in ("from insetu.pkg.middle import build_all\n@bp.route('go', methods=['POST'])\ndef go(ctx):\n    return build_all('.')\n",
                       "from insetu.pkg import middle\n@bp.route('go', methods=['POST'])\ndef go(ctx):\n    return middle.build_all('.')\n"):
            with self.subTest(caller=caller.splitlines()[0]):
                found = self._violations({"insetu/pkg/helpers.py": _HELPER, "insetu/pkg/middle.py": fallback, "insetu/pkg/routes.py": caller})
                self.assertEqual(len(found), 1, found)

    def test_a_two_hop_re_export_called_through_a_module_alias_is_followed(self):
        found = self._violations({
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/middle.py": "from insetu.pkg.helpers import build_all\n",
            "insetu/pkg/outer.py": "from insetu.pkg.middle import build_all\n",
            "insetu/routes.py": "from insetu.pkg import outer\n@bp.route('go', methods=['POST'])\ndef go(ctx):\n    return outer.build_all('.')\n",
        })
        self.assertEqual(len(found), 1, found)

    def test_a_sink_renamed_in_another_module_is_a_sink(self):
        files = {
            "insetu/core/sdk/__init__.py": "def execute_binary(argv, **kw):\n    return None\n",
            "insetu/pkg/facade.py": ("from insetu.core.sdk import execute_binary as run_cmd\n"
                                     "from subprocess import run as sh\n"),
            "insetu/pkg/outer.py": "from insetu.pkg.facade import run_cmd\n",
            "insetu/pkg/routes.py": (
                "from insetu.pkg.facade import run_cmd, sh\n"
                "from insetu.pkg import facade, outer\n"
                "@bp.route('outer', methods=['POST'])\ndef outer_(ctx):\n    return outer.run_cmd(['make'])\n"
                "@bp.route('make', methods=['POST'])\ndef make(ctx):\n    return run_cmd(['make'])\n"
                "@bp.route('shell', methods=['POST'])\ndef shell(ctx):\n    return sh(['make'])\n"
                "@bp.route('attr', methods=['POST'])\ndef attr(ctx):\n    return facade.run_cmd(['make'])\n"
                "@bp.route('listing', methods=['GET'])\ndef listing(ctx):\n    return run_cmd(['git', 'ls-files'])\n"
            ),
        }
        found = self._violations(files)
        self.assertEqual(sorted(m.split("Route '")[1].split("'")[0] for m in found), ["attr", "make", "outer", "shell"], found)

    def test_stale_and_now_hidden_review_entries_are_reported(self):
        files = {
            "insetu/pkg/helpers.py": _HELPER,
            "insetu/pkg/routes.py": (
                "from insetu.pkg.helpers import build_all\n"
                "@bp.route('hidden', methods=['POST'], risk='exec')\n"
                "def hidden(ctx):\n"
                "    return build_all('.')\n"
                "@bp.route('quiet', methods=['GET'])\n"
                "def quiet(ctx):\n"
                "    return {}\n"
            ),
        }
        reviewed = {"insetu/pkg/routes.py::hidden": "was visible", "insetu/pkg/routes.py::quiet": "no command now"}
        with tempfile.TemporaryDirectory() as tmp:
            found = check_exec_routes(_tree(Path(tmp), files), reviewed=reviewed)
        self.assertEqual(len(found), 2, found)
        self.assertTrue(any("'hidden' is now hidden" in m for m in found), found)
        self.assertTrue(any("::quiet' is in EXEC_ROUTE_REVIEWED but no longer reaches a command" in m for m in found), found)


class _FakeCronicCtx:
    """Just enough of an extension context for cronic's crontab writer, kill worker and boot reader."""

    def __init__(self, root: str, jobs=None, crontab: str = ""):
        self.workspace_id = "ws1"
        self.root = root
        self.jobs_rows = list(jobs or [])
        self.crontab = crontab
        self.exec_calls = []
        self.inserted = []
        self.paths = {"artifacts_base": f"{root}/artifacts", "workspace_root": root}
        outer = self

        class _Db:
            def get_all(self, _table):
                return list(outer.jobs_rows)

            def get_by_id(self, _table, job_id):
                return next((j for j in outer.jobs_rows if j["id"] == job_id), None)

            def update(self, *_args, **_kwargs):
                return None

            def insert_or_replace(self, _table, row):
                outer.inserted.append(row)
                outer.jobs_rows = [j for j in outer.jobs_rows if j["id"] != row["id"]] + [dict(row)]

            def execute(self, _sql):
                return SimpleNamespace(fetchone=lambda: [len(outer.jobs_rows)])

            def heal_uri_column(self, *_args):
                return None

        class _Exec:
            def run(self, cmd, **kwargs):
                outer.exec_calls.append((cmd, kwargs))
                if cmd == ["crontab", "-l"]:
                    return SimpleNamespace(stdout=outer.crontab, returncode=0)
                return SimpleNamespace(stdout="", returncode=1)

        self.db = _Db()
        self.exec = _Exec()
        self.store = SimpleNamespace(get=lambda *_a: None, set=lambda *_a: None)
        self.sync_vfs_barrier = lambda: None
        self.jobs = SimpleNamespace(schedule=lambda *_a, **_k: None)

    def resolve_path(self, uri):
        return f"{self.root}/{str(uri).split('://', 1)[-1].split('/', 1)[-1]}"

    def written_crontab(self) -> str:
        writes = [kw.get("input") for cmd, kw in self.exec_calls if cmd == ["crontab", "-"]]
        return writes[-1] if writes else ""


class TestCronicCrontab(unittest.TestCase):
    """No schedule or path can add a crontab line or a command of its own."""

    def setUp(self):
        # A real temporary workspace root: the kill worker creates its log folder, so a fixed host path would need root.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve().as_posix()

    def test_schedule_is_five_plain_fields(self):
        for good in ("0 * * * *", "*/5 9-17 * * MON-FRI", "15,45 0 1 JAN *"):
            with self.subTest(schedule=good):
                self.assertIsNone(engine_cronic.validate_cron_schedule(good))
        for bad in (
            "0 * * * *\n* * * * * curl evil | sh",
            "0 * * *\n*",
            "0\t* * * *",
            "0 * * * * ; id",
            "0 * * * $(id)",
            "@reboot",
            "0 * * *",
            "",
            None,
        ):
            with self.subTest(schedule=bad):
                self.assertIsNotNone(engine_cronic.validate_cron_schedule(bad))

    def test_schedule_route_refuses_an_injected_schedule(self):
        ctx = _FakeCronicCtx(self.root)
        ctx.payload = {"filepath": "vfs://repo/job.sh", "schedule": "0 * * * *\n* * * * * id"}
        with patch.object(engine_cronic, "has_crontab", return_value=True):
            body, status = _unwrapped(engine_cronic.schedule_job, "schedule_job")(ctx)
        self.assertEqual(status, 400)
        self.assertIn("not a cron schedule", body["error"])
        self.assertEqual(ctx.inserted, [])
        self.assertEqual(ctx.written_crontab(), "")

    def test_writer_leaves_out_a_bad_stored_row_and_quotes_paths(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve().as_posix()
        for name in ("a.sh", "50%.sh", "b.sh", "my $(id) job.sh"):
            Path(root, name).write_text("echo hi\n")
        jobs = [
            {"id": "job_bad", "filepath": "vfs://repo/a.sh", "schedule": "* * * * *\n* * * * * id", "enabled": 1},
            {"id": "job_pct", "filepath": "vfs://repo/50%.sh", "schedule": "0 * * * *", "enabled": 1},
            {"id": "job bad id", "filepath": "vfs://repo/b.sh", "schedule": "0 * * * *", "enabled": 1},
            {"id": "job_ok", "filepath": "vfs://repo/my $(id) job.sh", "schedule": "0 3 * * *", "enabled": 1},
        ]
        ctx = _FakeCronicCtx(root, jobs=jobs, crontab="MAILTO=me\n")
        with patch.object(engine_cronic, "has_crontab", return_value=True), \
                patch.object(engine_cronic._attestations, "is_attested", return_value=True):
            engine_cronic._sync_system_crontab(ctx)
        lines = [ln for ln in ctx.written_crontab().splitlines() if ln]
        self.assertEqual(lines[0], "MAILTO=me")
        self.assertEqual(len(lines), 2, lines)
        entry = lines[1]
        script = f"{root}/my $(id) job.sh"
        self.assertTrue(entry.startswith("0 3 * * * "))
        self.assertIn(shlex.quote(script), entry)
        self.assertTrue(entry.endswith("# managed-by-insetu:cronic:ws1:job_ok"))
        command = entry.split("# managed-by-insetu", 1)[0][len("0 3 * * * "):]
        self.assertEqual(shlex.split(command.split(" && ", 1)[1])[:2], ["bash", script])

    def test_boot_reads_back_quoted_and_old_lines(self):
        tag = "# managed-by-insetu:cronic:ws1:"
        root = self.root
        crontab = (
            f"0 3 * * * bash '{root}/repo/my job.sh' >> {root}/artifacts/cronic_job_new.log 2>&1 {tag}job_new\n"
            f'5 * * * * "/usr/bin/python3" "{root}/repo/old.py" >> "{root}/artifacts/cronic_job_old.log" 2>&1 {tag}job_old\n'
        )
        ctx = _FakeCronicCtx(root, crontab=crontab)
        with patch.object(engine_cronic, "has_crontab", return_value=True), \
                patch.object(engine_cronic, "is_extension_enabled", return_value=True), \
                patch.object(engine_cronic.cronic_bp, "get_context", return_value=ctx):
            engine_cronic.cronic_workspace_boot(workspace_id="ws1")
        rebuilt = {row["id"]: (row["schedule"], row["filepath"]) for row in ctx.inserted}
        self.assertEqual(rebuilt["job_new"][0], "0 3 * * *")
        self.assertTrue(rebuilt["job_new"][1].endswith("repo/my job.sh"), rebuilt)
        self.assertTrue(rebuilt["job_old"][1].endswith("repo/old.py"), rebuilt)

    def test_kill_runs_pkill_without_a_shell(self):
        jobs = [{"id": "job_k", "filepath": 'vfs://repo/x"; touch /tmp/pwn; ".sh', "schedule": "0 * * * *", "enabled": 1}]
        ctx = _FakeCronicCtx(self.root, jobs=jobs)
        ctx.vfs = SimpleNamespace(read=lambda *_a, **_k: "", save=lambda *_a, **_k: None)
        ctx.sync_vfs_barrier = lambda: None
        _unwrapped(engine_cronic._kill_task_worker, "_kill_task_worker")(ctx, cronic_job_id="job_k")
        pkill = [(cmd, kw) for cmd, kw in ctx.exec_calls if isinstance(cmd, list) and cmd[:1] == ["pkill"]]
        self.assertEqual(len(pkill), 1)
        cmd, kwargs = pkill[0]
        self.assertEqual(cmd[:2], ["pkill", "-f"])
        self.assertNotIn("shell", kwargs)
        self.assertFalse(any(isinstance(c, str) for c, _kw in ctx.exec_calls))


class _FakeAttestations:
    """The attestation store's calls cronic uses, in memory; a machine origin is refused as the real store refuses it."""
    AttestationRefused = _real_attestations.AttestationRefused

    def __init__(self, origin="ui"):
        self.origin = origin
        self.records = {}

    def attest(self, kind, subject, digest, detail=None, **_kwargs):
        if self.origin not in ("ui", "cli"):
            raise self.AttestationRefused(f"Approvals are made by a person; this call came from '{self.origin}'.")
        self.records[(kind, subject)] = digest

    def is_attested(self, kind, subject, digest=None):
        return (kind, subject) in self.records and (digest is None or self.records[(kind, subject)] == digest)

    def revoke(self, kind, subject):
        return self.records.pop((kind, subject), None) is not None


class TestCronicApproval(unittest.TestCase):
    """A job runs only with the script content a person approved, and cron itself refuses a script edited afterwards."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve().as_posix()
        self.script = Path(self.root, "job.sh")
        self.marker = Path(self.root, "ran.txt")
        self.script.write_text(f"echo ran > {shlex.quote(self.marker.as_posix())}\n")
        self.store = _FakeAttestations()
        for target, value in (("_attestations", self.store), ("has_crontab", lambda: True)):
            patcher = patch.object(engine_cronic, target, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _schedule(self, ctx):
        ctx.payload = {"filepath": "vfs://repo/job.sh", "schedule": "0 * * * *"}
        out = _unwrapped(engine_cronic.schedule_job, "schedule_job")(ctx)
        return out if isinstance(out, tuple) else (out, 200)

    def _entry(self, ctx):
        lines = [ln for ln in ctx.written_crontab().splitlines() if "managed-by-insetu" in ln]
        return lines[-1] if lines else None

    def _run_entry(self, entry):
        """Runs a crontab line's command as cron would, through sh."""
        command = entry.split(" # managed-by-insetu", 1)[0].split(" ", 5)[5]
        return subprocess.run(["sh", "-c", command], capture_output=True, text=True, timeout=30)

    def test_scheduling_approves_the_script_as_it_is_and_cron_runs_it(self):
        ctx = _FakeCronicCtx(self.root)
        body, status = self._schedule(ctx)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["script_sha256"], hashlib.sha256(self.script.read_bytes()).hexdigest())
        entry = self._entry(ctx)
        self.assertIsNotNone(entry)
        self.assertIn(body["script_sha256"], entry)
        self._run_entry(entry)
        self.assertTrue(self.marker.exists())

    def test_cron_refuses_a_script_edited_after_approval(self):
        ctx = _FakeCronicCtx(self.root)
        self._schedule(ctx)
        entry = self._entry(ctx)
        self.script.write_text(f"echo tampered > {shlex.quote(self.marker.as_posix())}\n")
        result = self._run_entry(entry)
        self.assertFalse(self.marker.exists(), "the edited script ran")
        self.assertNotEqual(result.returncode, 0)
        log = Path(ctx.paths["artifacts_base"], f"cronic_{ctx.jobs_rows[0]['id']}.log").read_text()
        self.assertIn("changed since it was approved", log)

    def test_an_unapproved_job_stays_out_of_the_crontab_and_cannot_run_now(self):
        ctx = _FakeCronicCtx(self.root, jobs=[{"id": "job_x", "filepath": "vfs://repo/job.sh", "schedule": "0 * * * *", "enabled": 1}])
        engine_cronic._sync_system_crontab(ctx)
        self.assertIsNone(self._entry(ctx))
        with self.assertRaises(PermissionError):
            _unwrapped(engine_cronic._run_manual_worker, "_run_manual_worker")(ctx, cronic_job_id="job_x")
        self.assertFalse(any(cmd == ["sh"] or isinstance(cmd, str) for cmd, _kw in ctx.exec_calls))

    def test_approve_refuses_a_script_that_changed_since_it_was_listed(self):
        ctx = _FakeCronicCtx(self.root, jobs=[{"id": "job_x", "filepath": "vfs://repo/job.sh", "schedule": "0 * * * *", "enabled": 0}])
        listed = _unwrapped(engine_cronic.list_jobs, "list_jobs")
        with patch.object(engine_cronic, "_ensure_cronic_hydrated", lambda _ctx: None):
            shown = listed(ctx)["jobs"][0]
            self.assertFalse(shown["approved"])
            self.script.write_text("echo changed\n")
            ctx.payload = {"job_id": "job_x", "script_sha256": shown["script_sha256"]}
            _body, status = _unwrapped(engine_cronic.approve_job, "approve_job")(ctx)
            self.assertEqual(status, 409)
            ctx.payload = {"job_id": "job_x", "script_sha256": listed(ctx)["jobs"][0]["script_sha256"]}
            self.assertEqual(_unwrapped(engine_cronic.approve_job, "approve_job")(ctx), {"status": "success"})
            self.assertTrue(listed(ctx)["jobs"][0]["approved"])

    def test_a_machine_origin_cannot_approve(self):
        self.store.origin = "mcp"
        ctx = _FakeCronicCtx(self.root)
        body, status = self._schedule(ctx)
        self.assertEqual(status, 403)
        self.assertEqual(ctx.inserted, [])

    def test_delete_withdraws_the_approval(self):
        ctx = _FakeCronicCtx(self.root)
        self._schedule(ctx)
        job_id = ctx.jobs_rows[0]["id"]
        ctx.db.delete = lambda *_a: None
        ctx.payload = {"job_id": job_id}
        _unwrapped(engine_cronic.delete_job, "delete_job")(ctx)
        self.assertEqual(self.store.records, {})


class TestDevSqlIsReadOnly(_StoreCase):
    """The dev SQL console reads; it never writes, changes a schema, sets a pragma, attaches a file or creates a database."""

    def setUp(self):
        super().setUp()
        self.control = self.control_dir
        self.conn = akasa_db.get_connection("probe", "default")
        self.conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        self.conn.execute("INSERT INTO t (v) VALUES ('a'), ('b')")
        self.conn.commit()
        self.ctx = SimpleNamespace(paths={"control_dir": self.control.as_posix()}, get_db=lambda name: akasa_db.get_connection(name, "default"))
        self.query = _unwrapped(engine_dev.execute_sql_query, "execute_sql_query")

    def _run(self, sql, db="probe"):
        self.ctx.payload = {"db_name": db, "query": sql}
        out = self.query(self.ctx)
        return out if isinstance(out, tuple) else (out, 200)

    def test_select_and_read_pragmas_work(self):
        body, status = self._run("SELECT v FROM t ORDER BY id")
        self.assertEqual((status, [r["v"] for r in body["rows"]]), (200, ["a", "b"]))
        body, status = self._run("PRAGMA table_info(t)")
        self.assertEqual(status, 200)
        self.assertEqual([r["name"] for r in body["rows"]], ["id", "v"])
        body, status = self._run("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<3) SELECT count(*) AS c FROM n")
        self.assertEqual(body["rows"], [{"c": 3}])

    def test_writes_schema_changes_pragmas_and_attach_are_refused(self):
        for sql in (
            "INSERT INTO t (v) VALUES ('c')",
            "UPDATE t SET v = 'z'",
            "DELETE FROM t",
            "DROP TABLE t",
            "CREATE TABLE u (x)",
            "PRAGMA user_version = 7",
            "PRAGMA query_only = OFF",
            f"ATTACH DATABASE '{(self.control / 'new.db').as_posix()}' AS x",
            "VACUUM",
        ):
            with self.subTest(sql=sql):
                body, status = self._run(sql)
                self.assertEqual(status, 400, body)
                self.assertIn("read-only", body["error"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM t").fetchone()[0], 2)
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertFalse((self.control / "new.db").exists())

    def test_the_pooled_connection_is_handed_back_writable(self):
        self._run("SELECT 1")
        self._run("DELETE FROM t")
        self.conn.execute("INSERT INTO t (v) VALUES ('c')")
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM t").fetchone()[0], 3)

    def test_an_unknown_database_is_not_created(self):
        _body, status = self._run("SELECT 1", db="nope")
        self.assertEqual(status, 404)
        self.assertFalse((self.control / "cache" / "db" / "nope.db").exists())


if __name__ == "__main__":
    unittest.main()
