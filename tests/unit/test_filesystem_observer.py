"""Which file changes made outside inSetu its filesystem observer passes on."""
from types import SimpleNamespace
from unittest.mock import patch

from insetu.core.system import watchdog


def _seen(repo, *changed):
    """The logical paths the observer passes on for a repository where each of `changed` was just saved."""
    handlers = []
    observer = SimpleNamespace(schedule=lambda handler, *a, **k: handlers.append(handler), start=lambda: None, stop=lambda: None, join=lambda *a, **k: None)
    repos = {"target_repos": [{"repo_dir": "alpha", "physical_path": repo.as_posix()}]}
    pending = {}
    with patch("watchdog.observers.Observer", lambda: observer), patch.object(watchdog, "SettingsManager", lambda *a: {}), patch.object(watchdog, "load_config", return_value=repos), \
            patch.object(watchdog, "get_all_workspace_ids", return_value=["default"]), patch.object(watchdog, "_WATCHDOG_PENDING", pending), \
            patch.object(watchdog, "_WATCHDOG_OBSERVER", None), patch.object(watchdog, "_WATCHDOG_THREAD", SimpleNamespace(is_alive=lambda: True)):
        watchdog.start_filesystem_observer()
        for path in changed:
            target = repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("changed\n", encoding="utf-8")
            handlers[0].on_modified(SimpleNamespace(src_path=target.as_posix(), is_directory=False, event_type="modified"))
    return [change["logical_path"] for change in pending.values()]


def test_a_test_run_is_not_an_edit(tmp_path):
    """pytest rewrites its cache in the repository on every run; the edit beside it is still seen."""
    changed = (".pytest_cache/v/cache/nodeids", "sub/.pytest_cache/v/cache/lastfailed", "app.py")
    assert _seen(tmp_path, *changed) == ["vfs://alpha/app.py"]
