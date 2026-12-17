"""#142 (decided 2026-12-14 06:14): git and release tooling run only in configured repositories.

get_repo_path used to fall back to `vfs://<name>` and then to the workspace folder joined with the name, so any path
under the workspace (alpha/sub) could pass for a repository, and a machine could point git at a folder it had planted.
It now resolves only a configured repo_dir; any other name raises UnknownRepository.
"""
import unittest
from unittest import mock

import insetu.core.utils_core as utils_core
from insetu.core.utils_core import UnknownRepository, get_repo_path

CONFIG = {"target_repos": [
    {"repo_dir": "alpha", "physical_path": "/srv/alpha"},
    {"repo_dir": "beta"},                                  # no override: its folder comes from the VFS
    {"physical_path": "/srv/nameless"},                    # no repo_dir: names nothing
]}


class TestOnlyConfiguredRepositoriesResolve(unittest.TestCase):
    """get_repo_path resolves only configured repositories and raises UnknownRepository for any other name."""

    def setUp(self):
        patches = [
            mock.patch.object(utils_core, "load_config", return_value=CONFIG),
            mock.patch.object(utils_core, "_vfs_resolve_physical_path", side_effect=lambda uri, wid: f"/vfs/{uri[6:]}"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_configured_repositories_resolve(self):
        self.assertEqual(get_repo_path("alpha"), "/srv/alpha")
        self.assertEqual(get_repo_path("beta"), "/vfs/beta")

    def test_any_other_name_is_refused(self):
        for name in ("alpha/sub", "beta/x", "../alpha", "gamma", "global", "", None, "ALPHA", " alpha"):
            with self.subTest(name=name), self.assertRaises(UnknownRepository) as caught:
                get_repo_path(name)
            self.assertIn("not a configured repository", str(caught.exception))

    def test_a_null_repository_list_refuses_rather_than_crashing(self):
        with mock.patch.object(utils_core, "load_config", return_value={"target_repos": None}):
            with self.assertRaises(UnknownRepository):
                get_repo_path("alpha")

    def test_the_refusal_is_a_value_error(self):
        self.assertTrue(issubclass(UnknownRepository, ValueError))


if __name__ == "__main__":
    unittest.main()
