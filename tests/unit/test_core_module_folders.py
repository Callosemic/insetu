"""Tests for CORE_MODULE_FOLDER_MANDATE: no new file may sit loose in insetu/core."""
import pytest

from tests import fitness
from tests.fitness import rules_core_folders
from tests.fitness.rules_core_folders import check_core_module_folders

LISTED = frozenset({"clock.py", "names.py"})  # The tests' own list, so they hold when a file comes off the real one.


@pytest.fixture
def repo(tmp_path):
    """A repository whose insetu/core holds a module folder, its __init__.py and the listed files."""
    core = tmp_path / "insetu" / "core"
    (core / "agent").mkdir(parents=True)
    for name in ("agent/engine_agent.py", "__init__.py", *LISTED):
        (core / name).write_text("", encoding="utf-8")
    return tmp_path


def test_insetu_has_no_loose_core_file_beyond_the_listed_ones():
    assert check_core_module_folders() == []


def test_module_folders_listed_files_and_dot_files_pass(repo):
    for name in ("agent/helpers.py", ".DS_Store"):
        (repo / "insetu/core" / name).write_text("", encoding="utf-8")
    assert check_core_module_folders(repo, listed=LISTED) == []


@pytest.mark.parametrize("name", ["helpers.py", "helpers.js", "notes.md"])
def test_a_new_loose_file_is_reported(repo, name):
    (repo / "insetu/core" / name).write_text("", encoding="utf-8")
    [message] = check_core_module_folders(repo, listed=LISTED)
    assert name in message and "no module folder" in message


def test_a_listed_file_that_moved_has_to_come_off_the_list(repo):
    (repo / "insetu/core/clock.py").rename(repo / "insetu/core/agent/clock.py")
    [message] = check_core_module_folders(repo, listed=LISTED)
    assert "clock.py is gone" in message
    assert check_core_module_folders(repo, listed=LISTED - {"clock.py"}) == []


def test_a_violation_is_reported_only_when_asked(repo, monkeypatch):
    reported = []
    monkeypatch.setattr(rules_core_folders, "report_violation", lambda rule, path, line, message: reported.append((rule, path.name)))
    (repo / "insetu/core/helpers.py").write_text("", encoding="utf-8")
    check_core_module_folders(repo, listed=LISTED)
    assert reported == []
    check_core_module_folders(repo, report=True, listed=LISTED)
    assert reported == [("CORE_MODULE_FOLDER_MANDATE", "helpers.py")]


def test_the_fitness_run_reports_the_rule(monkeypatch):
    reports = []
    for name in ("check_python_files", "check_python_version_floor", "check_javascript_files", "check_css_files"):
        monkeypatch.setattr(fitness, name, lambda: None)
    monkeypatch.setattr(fitness, "check_core_module_folders", lambda report=False: reports.append(report))
    fitness.run_all()
    assert reports == [True]
