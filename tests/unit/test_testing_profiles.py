"""Testing profiles, first slice (2026-12-17; model draft claude/testing-profiles-model-draft.md).

A repository's testing.md declares named commands (profiles). The Tests tab lists them and starts the one picked,
so a long profile such as insetu's release check runs in the background and reports pass or fail per Python version
and suite, from a phone, with no terminal.
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

import pytest

from insetu.core.sdk import execution_frame
from insetu.core.testing.engine_testing import _prior_selection_context, _resolve_baseline_record, testing_bp
from insetu.core.testing.run_ledger import get_run_record, insert_run_record, sweep_old_unpinned_runs
from insetu.core.testing.runner import MAX_RUN_TIMEOUT_SECONDS, validate_command_timeout
from insetu.core.agent.schemas.diagnostics import parse_junit_xml
from insetu.core.utils_core import execute_binary

from tests.unit.test_testing_card import _run_node
from tests.unit.test_testing_runner import _poll_run_final, testing_client, testing_workspace  # noqa: F401 (fixtures)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _load_junit_writer():
    spec = importlib.util.spec_from_file_location("release_check_junit", REPO_ROOT / "scripts" / "release_check_junit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_check_writes_one_case_per_version_and_suite(tmp_path):
    """The release check's results become JUnit, one case per Python version and suite, so the Tests tab can say
    which version and suite failed, with the end of that suite's log as the reason."""
    log = tmp_path / "last_fitness_functions.log"
    log.write_text("\n".join(f"line {n}" for n in range(200)) + "\n\x1b[31mVIOLATION: MODULE_SIZE_RATCHET\x1b[0m\n", encoding="utf-8")
    ok_log = tmp_path / "last_run_unit_tests.log"
    ok_log.write_text("1359 passed\n", encoding="utf-8")
    out = tmp_path / "junit.xml"
    writer = _load_junit_writer()
    writer.write_junit(out, "insetu", [
        ("3.11", "run_unit_tests", "ok", ok_log.as_posix()),
        ("3.11", "fitness_functions", "fail", log.as_posix()),
        ("3.12", "run_unit_tests", "ok", ok_log.as_posix()),
    ])
    xml_text = out.read_text(encoding="utf-8")
    assert 'classname="py3_11"' in xml_text and "fitness_functions" in xml_text
    assert "VIOLATION: MODULE_SIZE_RATCHET" in xml_text
    assert "line 0\n" not in xml_text, "only the end of a failing log is carried"
    assert "\x1b" not in xml_text, "colour codes are not XML; one would make the file unreadable"
    ok, diag, err = parse_junit_xml(xml_text, exit_code=1, repo_root=tmp_path)
    assert ok, err
    assert diag.total_count == 3 and diag.failed_count == 1


def test_a_long_profile_may_declare_up_to_an_hour():
    """A profile across environments takes longer than a scoped run; the cap is an hour (it was 600 s)."""
    assert MAX_RUN_TIMEOUT_SECONDS == 3600
    assert validate_command_timeout(2400)[1] == 2400
    assert validate_command_timeout(99999)[1] == 3600


def test_the_commands_route_lists_a_repositorys_profiles(testing_workspace, testing_client):  # noqa: F811
    root, repo = testing_workspace
    unit = f"{sys.executable} -m pytest {{tests}} --junitxml={{junit_xml}}"
    release = "scripts/release_check.sh --junitxml={junit_xml}"
    settings = repo / ".insetu-data" / "settings"
    settings.mkdir(parents=True, exist_ok=True)
    (settings / "testing.md").write_text(
        f"---\ncommands:\n  unit:\n    template: {json.dumps(unit)}\n    timeout: 60\n"
        f"  release:\n    template: {json.dumps(release)}\n    timeout: 2400\n---\n",
        encoding="utf-8",
    )
    local = repo / ".insetu-data" / "settings.local"
    local.mkdir(parents=True, exist_ok=True)
    (local / "testing.md").write_text("---\ncommands:\n  quick:\n    template: \"pytest -x {tests} --junitxml={junit_xml}\"\n---\n", encoding="utf-8")
    with execution_frame(origin="ui"):
        testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "unit", "template": unit})
    with execution_frame(origin="agent"):  # a read: machines may see which profiles exist
        res = testing_client.get("/api/default/testing/commands?repo=alpha")
    assert res.status_code == 200
    rows = {row["name"]: row for row in res.get_json()["commands"]}
    assert set(rows) == {"unit", "release", "quick"}
    assert rows["unit"]["approved"] is True and rows["release"]["approved"] is False
    assert rows["release"]["timeout"] == 2400 and rows["release"]["template"] == release
    assert rows["quick"]["local"] is True and rows["unit"]["local"] is False
    assert rows["release"]["accepts_selection"] is False and rows["unit"]["accepts_selection"] is True


def test_the_commands_route_refuses_an_unknown_repository(testing_workspace, testing_client):  # noqa: F811
    with execution_frame(origin="ui"):
        res = testing_client.get("/api/default/testing/commands?repo=nowhere")
    assert res.status_code == 400


def test_insetu_declares_its_release_check_as_a_profile():
    text = (REPO_ROOT / ".insetu-data" / "settings" / "testing.md").read_text(encoding="utf-8")
    assert "release:" in text
    assert "bash scripts/release_check.sh --junitxml={junit_xml}" in text


def test_insetu_profiles_name_a_program_the_runner_can_find():
    """The runner (akasa's execute_binary) looks the first word up on PATH from the server's folder, not the run's, and
    otherwise tries `python -m <word>`. A bare `scripts/release_check.sh` therefore ran as `python -m scripts/...` and
    failed at once, so each profile must start with a program name (bash, python3, pytest), not a relative path."""
    text = (REPO_ROOT / ".insetu-data" / "settings" / "testing.md").read_text(encoding="utf-8")
    templates = re.findall(r'template:\s*"([^"]+)"', text)
    assert len(templates) >= 2
    for template in templates:
        first = shlex.split(template)[0]
        assert "/" not in first, f"{template!r} starts with a path the runner cannot resolve"


def test_the_tests_tab_runs_the_profile_picked_for_the_selected_repository():
    """The Tests tab used to send 'unit' always. With one repository selected it lists that repository's profiles and
    runs the one picked; across all repositories it still runs each one's 'unit'."""
    out = _run_node("""
await import('/static/extensions/fs/fs.js');
const { TestingStore } = await import('/static/extensions/testing/testing.js');
const seen = [];
mockApi({
    get: async (url) => {
        seen.push(url);
        return new Response(JSON.stringify({ repo: 'insetu', commands: [
            { name: 'unit', template: 'x {tests}', approved: true, accepts_selection: true, local: false },
            { name: 'release', template: 'scripts/release_check.sh --junitxml={junit_xml}', approved: false, accepts_selection: false, local: false },
        ] }), { status: 200 });
    },
});
TestingStore.setState({ selectedCommand: 'gone' });
const cmds = await TestingStore.getState().fetchCommands('insetu');
assert.deepEqual(cmds.map(c => c.name), ['unit', 'release']);
assert.equal(seen[0], 'testing/commands?repo=insetu');
assert.equal(TestingStore.getState().selectedCommand, 'unit', 'a pick that no longer exists falls back to unit');
TestingStore.setState({ selectedCommand: 'release' });
await TestingStore.getState().fetchCommands('insetu');
assert.equal(TestingStore.getState().selectedCommand, 'release', 'a pick that still exists is kept');

const one = TestingStore.getState().runPayloadFor('insetu', ['insetu', 'akasa'], 'release');
assert.deepEqual(one, { repo: 'insetu', target: 'working_tree', command_name: 'release' });
const all = TestingStore.getState().runPayloadFor('', ['insetu', 'akasa'], 'release');
assert.deepEqual(all, { repos: ['insetu', 'akasa'], target: 'working_tree' });
console.log('ok');
""")
    assert "ok" in out


def test_the_selected_runs_log_opens_in_place_of_its_card():
    """The log used to render below every run card, at the foot of the tab; it now opens where the run is."""
    out = _run_node("""
await import('/static/extensions/fs/fs.js');
const { InSetuCoreTesting } = await import('/static/extensions/testing/testing.js');
mockApi({});
const tab = new InSetuCoreTesting();
tab.runs = ['r1', 'r2', 'r3'].map((id, i) => ({ run_id: id, repo: 'insetu', status: 'passed', target_kind: 'working_tree', finished_at: 100 + i }));
tab.selectedRunId = 'r2';
tab.activeLogByRun = { r2: { text: 'LOG-R2' } };
// Walk the template in order, noting each run card's surface and where the log lands.
const order = [];
const walk = (node) => {
    if (!node) return;
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (typeof node === 'object' && Array.isArray(node.strings)) {
        const joined = node.strings.join('');
        if (joined.includes('<insetu-test-run-card')) order.push(joined.includes('surface="tests_detail"') ? 'detail' : 'card');
        (node.values || []).forEach(v => { if (v === 'LOG-R2') order.push('log'); walk(v); });
    }
};
walk(tab.render());
assert.deepEqual(order, ['card', 'detail', 'log', 'card'], `the selected run opens in its own place, got ${order}`);
tab.selectedRunId = null;
order.length = 0;
walk(tab.render());
assert.deepEqual(order, ['card', 'card', 'card']);
console.log('ok');
""")
    assert "ok" in out


def _fake_repo(tmp_path, fitness_body: str) -> Path:
    repo = tmp_path / "demo"
    (repo / "tests").mkdir(parents=True)
    (repo / "pyproject.toml").write_text(
        '[project]\nname="demo"\nversion="0"\n[build-system]\nrequires=["setuptools"]\nbuild-backend="setuptools.build_meta"\n'
        "[tool.setuptools]\npy-modules=[]\n",
        encoding="utf-8",
    )
    (repo / "tests" / "run_unit_tests.py").write_text('print("unit fine")\n', encoding="utf-8")
    (repo / "tests" / "fitness_functions.py").write_text(fitness_body, encoding="utf-8")
    return repo


def _release_check(tmp_path, *args, pythons=None):
    env = {**os.environ, "XDG_CACHE_HOME": (tmp_path / "cache").as_posix(),
           "PYTHONS": pythons or f"{sys.version_info[0]}.{sys.version_info[1]}"}
    return execute_binary(["bash", (REPO_ROOT / "scripts" / "release_check.sh").as_posix(), *args],
                          capture_output=True, text=True, timeout=300, env=env)


@pytest.mark.skipif(not shutil.which("uv"), reason="the release check needs uv")
def test_release_check_reports_each_step_and_keeps_the_logs(tmp_path):
    """End to end on a tiny repository: a failing suite, and a Python version that cannot be set up, are each their
    own result, the other steps still run, and every log is kept beside the JUnit file."""
    repo = _fake_repo(tmp_path, 'import sys\nprint("VIOLATION: X")\nsys.exit(1)\n')
    out = tmp_path / "run" / "junit.xml"
    out.parent.mkdir()
    here = f"{sys.version_info[0]}.{sys.version_info[1]}"
    res = _release_check(tmp_path, repo.as_posix(), "--junitxml", out.as_posix(), pythons=f"2.1 {here}")
    assert res.returncode == 1, res.stdout + res.stderr
    assert "unit fine" in res.stdout, "suite output also reaches the script's own output, for the live log"
    ok, diag, err = parse_junit_xml(out.read_text(encoding="utf-8"), exit_code=1, repo_root=repo)
    assert ok, err
    assert (diag.total_count, diag.failed_count) == (3, 2)
    kept = sorted(p.name for p in out.parent.glob("release_check-demo-*.log"))
    assert kept == sorted([f"release_check-demo-py2.1-setup.log", f"release_check-demo-py{here}-fitness_functions.log",
                           f"release_check-demo-py{here}-run_unit_tests.log"])
    assert not (tmp_path / "cache" / "callosemic-release-check" / "demo.lock").exists()


def test_release_check_refuses_a_missing_junit_path(tmp_path):
    res = _release_check(tmp_path, "--junitxml")
    assert res.returncode == 2 and "--junitxml needs a path" in res.stderr


@pytest.mark.skipif(not shutil.which("uv"), reason="the release check needs uv")
def test_release_check_runs_one_check_per_repository_at_a_time(tmp_path):
    repo = _fake_repo(tmp_path, 'print("fine")\n')
    lock = tmp_path / "cache" / "callosemic-release-check" / "demo.lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(str(os.getpid()), encoding="utf-8")  # a live holder
    res = _release_check(tmp_path, repo.as_posix())
    assert res.returncode == 2 and "another check of demo is running" in res.stderr
    (lock / "pid").write_text("999999", encoding="utf-8")  # a holder that was killed
    res = _release_check(tmp_path, repo.as_posix())
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_runs_default_baseline_comes_from_the_same_profile(testing_workspace, testing_client):  # noqa: F811
    """A release run's results say nothing about a unit run's tests, so a unit run's default baseline comes only from
    earlier unit runs (the ids 'last_failed' expands to are drawn the same way)."""
    root, repo = testing_workspace
    unit = f"{sys.executable} -m pytest {{tests}} --junitxml={{junit_xml}}"
    other = f"{sys.executable} -m pytest tests --junitxml={{junit_xml}} -q"
    settings = repo / ".insetu-data" / "settings"
    settings.mkdir(parents=True, exist_ok=True)
    (settings / "testing.md").write_text(
        f"---\ncommands:\n  unit:\n    template: {json.dumps(unit)}\n    timeout: 60\n"
        f"  other:\n    template: {json.dumps(other)}\n    timeout: 60\n---\n",
        encoding="utf-8",
    )
    with execution_frame(origin="ui"):
        for tpl in (unit, other):
            testing_client.post("/api/default/testing/approve", json={"repo": "alpha", "command_name": "x", "template": tpl})
        first = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "other"})
        assert first.status_code == 202
        _poll_run_final(testing_client, first.get_json()["run_id"], timeout=30.0)
        second = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
        assert second.status_code == 202
        settled = _poll_run_final(testing_client, second.get_json()["run_id"], timeout=30.0)
        assert settled.get("status") == "passed", settled.get("result")
        assert not settled.get("comparison"), "the other profile's run is no baseline for a unit run"
        cmp = testing_client.get(f"/api/default/testing/compare?run_id={second.get_json()['run_id']}")
        assert cmp.status_code == 404
        third = testing_client.post("/api/default/testing/run", json={"repo": "alpha", "command_name": "unit"})
        settled = _poll_run_final(testing_client, third.get_json()["run_id"], timeout=30.0)
        assert settled.get("comparison") is not None, f"an earlier unit run is: {settled.get('result')}"


def test_the_run_list_is_keyed_by_run_id():
    """The run list is keyed by run id, so when a new run arrives the open log keeps its place, scroll and baseline
    pick instead of being rebuilt for whichever run now sits at its index."""
    source = (REPO_ROOT / "insetu" / "core" / "testing" / "testing.js").read_text(encoding="utf-8")
    assert "repeat(visibleRuns, r => r.run_id," in source
    assert "visibleRuns.map(" not in source


def test_a_profiles_history_survives_many_runs_of_another(testing_workspace):  # noqa: F811
    """Each profile's history is its own: a dozen release runs neither hide the last unit runs from baselines and
    'last_failed' (the history query filtered after its LIMIT), nor sweep them away (retention counted every profile)."""
    ctx = testing_bp.get_context("default")
    failed = json.dumps({"passed_ids": ["tests/test_ok.py::test_one"], "failed_ids": ["tests/test_ok.py::test_two"]})
    insert_run_record(ctx, {"run_id": "run_unit", "repo": "alpha", "command_name": "unit", "status": "failed",
                            "target_kind": "working_tree", "result_json": failed, "created_at": 1.0})
    for idx in range(25):
        insert_run_record(ctx, {"run_id": f"run_rel_{idx:02d}", "repo": "alpha", "command_name": "release",
                                "status": "passed", "target_kind": "working_tree", "created_at": 10.0 + idx})
    _, last_failed, _ = _prior_selection_context(ctx, "alpha", "", "unit")
    assert last_failed == ["tests/test_ok.py::test_two"]
    assert (_resolve_baseline_record(ctx, "alpha", "run_new", command_name="unit") or {}).get("run_id") == "run_unit"
    assert sweep_old_unpinned_runs(ctx, "alpha", keep=20) == 5
    assert get_run_record(ctx, "run_unit") is not None, "the newest unit run is kept, whatever release did"
    assert get_run_record(ctx, "run_rel_04") is None and get_run_record(ctx, "run_rel_05") is not None
