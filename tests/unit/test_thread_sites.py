"""Tests for THREAD_ORIGIN_MANDATE coverage across akasa and workspace extensions."""
from pathlib import Path
from unittest.mock import patch

import pytest

import insetu.core.system.ext_manager as ext_manager
from insetu.core.system.ext_manager import (
    describe_workspace_extension,
    snapshot_workspace_extension,
)
from tests.fitness import rules_threads
from tests.fitness.core import PROJECT_ROOT


def _make_fake_repos(tmp_path: Path):
    fake_insetu = tmp_path / "insetu"
    (fake_insetu / "insetu").mkdir(parents=True)
    fake_akasa = tmp_path / "akasa"
    (fake_akasa / "akasa").mkdir(parents=True)
    return fake_insetu, fake_akasa


def _all_reviewed_sites():
    reviewed = dict(rules_threads.THREAD_SITES_REVIEWED)
    reviewed.update(getattr(rules_threads, "AKASA_THREAD_SITES_REVIEWED", {}))
    return reviewed


def test_akasa_unreviewed_thread_is_flagged(tmp_path: Path):
    fake_insetu, fake_akasa = _make_fake_repos(tmp_path)
    (fake_akasa / "akasa" / "rogue.py").write_text(
        "import threading\n\ndef spawn():\n    threading.Thread(target=lambda: None).start()\n",
        encoding="utf-8",
    )

    violations = rules_threads.check_thread_context(fake_insetu)
    assert any("rogue.py" in v and rules_threads.RULE in v for v in violations), (
        "Expected THREAD_ORIGIN_MANDATE to flag unreviewed threading.Thread in akasa/akasa/rogue.py"
    )


def test_akasa_unreviewed_timer_and_subclass_are_flagged(tmp_path: Path):
    fake_insetu, fake_akasa = _make_fake_repos(tmp_path)
    (fake_akasa / "akasa" / "rogue_timer.py").write_text(
        "from threading import Thread, Timer as T\n\n"
        "class RogueThread(Thread):\n"
        "    pass\n\n"
        "def later():\n"
        "    T(1.0, lambda: None).start()\n",
        encoding="utf-8",
    )

    violations = rules_threads.check_thread_context(fake_insetu)
    matching = [v for v in violations if "rogue_timer.py" in v]
    assert len(matching) >= 2, (
        f"Expected both Thread subclass and Timer call in akasa/akasa/rogue_timer.py to be flagged; got {matching}"
    )


def test_akasa_reviewed_sites_exist_and_require_explicit_context(tmp_path: Path):
    reviewed = _all_reviewed_sites()
    akasa_keys = [k for k in reviewed if k.startswith("akasa/")]
    assert akasa_keys, "Expected akasa thread sites to be reviewed under THREAD_ORIGIN_MANDATE"
    assert any(k.endswith("context.py::start_thread") for k in akasa_keys)
    assert any(k.endswith("context.py::start_timer") for k in akasa_keys)

    fake_insetu, fake_akasa = _make_fake_repos(tmp_path)
    (fake_akasa / "akasa" / "context.py").write_text(
        "import threading\n\n"
        "def start_thread(target):\n"
        "    threading.Thread(target=target).start()\n",
        encoding="utf-8",
    )

    violations = rules_threads.check_thread_context(fake_insetu)
    assert any("context.py:4" in v and "Reviewed as 'wrapper'" in v for v in violations), (
        "Expected reviewed akasa start_thread without contextvars.copy_context().run to be flagged"
    )


def test_real_insetu_and_akasa_trees_pass_with_akasa_covered():
    if not (PROJECT_ROOT.parent / "akasa" / "akasa").is_dir():
        pytest.skip("akasa isn't checked out beside insetu")
    reviewed = _all_reviewed_sites()
    assert any(k.startswith("akasa/") for k in reviewed), (
        "Expected akasa reviewed sites to be registered before asserting real-tree compliance"
    )
    violations = rules_threads.check_thread_context(PROJECT_ROOT)
    assert violations == [], f"Unexpected THREAD_ORIGIN_MANDATE violations:\n" + "\n".join(violations)


def _describe_approved_ext(ext_dir: Path, name: str):
    snap = snapshot_workspace_extension(ext_dir, with_contents=True)
    approval = (
        {"fingerprint": snap["fingerprint"], "files": snap["files"]}
        if snap.get("fingerprint")
        else None
    )
    return describe_workspace_extension(name, snap, approval=approval)


def test_workspace_extension_raw_thread_rejected_before_import(tmp_path: Path):
    ext_dir = tmp_path / "bad_ext"
    ext_dir.mkdir()
    (ext_dir / "engine_bad_ext.py").write_text(
        "import threading\n\n"
        "def run():\n"
        "    threading.Thread(target=lambda: None).start()\n",
        encoding="utf-8",
    )

    entry = _describe_approved_ext(ext_dir, "bad_ext")
    assert entry["status"] == "invalid", f"Expected raw Thread extension to be rejected; got {entry}"
    assert "thread" in (entry.get("reason") or "").lower()


def test_workspace_extension_raw_timer_in_helper_rejected_before_import(tmp_path: Path):
    ext_dir = tmp_path / "bad_helper_ext"
    ext_dir.mkdir()
    (ext_dir / "engine_bad_helper_ext.py").write_text(
        "from insetu.core.sdk import start_thread\n\ndef run():\n    start_thread(lambda: None)\n",
        encoding="utf-8",
    )
    (ext_dir / "helper.py").write_text(
        "from threading import Timer\n\ndef later():\n    Timer(1.0, lambda: None).start()\n",
        encoding="utf-8",
    )

    entry = _describe_approved_ext(ext_dir, "bad_helper_ext")
    assert entry["status"] == "invalid", f"Expected raw Timer in helper.py to be rejected; got {entry}"
    reason = (entry.get("reason") or "").lower()
    assert "helper.py" in reason or "thread" in reason or "timer" in reason


def test_workspace_extension_thread_subclass_rejected_before_import(tmp_path: Path):
    ext_dir = tmp_path / "sub_ext"
    ext_dir.mkdir()
    (ext_dir / "engine_sub_ext.py").write_text(
        "import threading\n\nclass Worker(threading.Thread):\n    pass\n",
        encoding="utf-8",
    )

    entry = _describe_approved_ext(ext_dir, "sub_ext")
    assert entry["status"] == "invalid", f"Expected Thread subclass extension to be rejected; got {entry}"


def test_workspace_extension_using_start_thread_and_start_timer_is_allowed(tmp_path: Path):
    ext_dir = tmp_path / "good_ext"
    ext_dir.mkdir()
    (ext_dir / "engine_good_ext.py").write_text(
        "from insetu.core.sdk import start_thread, start_timer\n\n"
        "def run():\n"
        "    start_thread(lambda: None)\n"
        "    start_timer(1.0, lambda: None)\n",
        encoding="utf-8",
    )

    entry = _describe_approved_ext(ext_dir, "good_ext")
    assert entry["status"] == "approved", f"Expected valid SDK thread usage to pass; got {entry}"


def _snapshot_error(tmp_path: Path, files):
    ext_dir = tmp_path / "some_ext"
    for rel, data in {"engine_some_ext.py": b"__depends__ = []\n", **files}.items():
        path = ext_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return snapshot_workspace_extension(ext_dir)["error"] or ""


_RAW = b"import threading\ndef go():\n    threading.Thread(target=print).start()\n"


def test_workspace_extension_loop_with_a_clean_context_is_allowed(tmp_path: Path):
    loop = b"import contextvars, threading\ndef go():\n    threading.Thread(target=contextvars.%s().run, args=(print,)).start()\n"
    assert _snapshot_error(tmp_path / "clean", {"loop.py": loop % b"Context"}) == ""
    assert "loop.py:3" in _snapshot_error(tmp_path / "copied", {"loop.py": loop % b"copy_context"})


def test_workspace_extension_file_python_can_read_is_checked_in_any_encoding(tmp_path: Path):
    assert "h.py:3" in _snapshot_error(tmp_path / "bom", {"h.py": b"\xef\xbb\xbf" + _RAW})
    assert "h.py:5" in _snapshot_error(tmp_path / "latin", {"h.py": b"# -*- coding: latin-1 -*-\n# \xe9\n" + _RAW})


def test_workspace_extension_file_too_deep_to_parse_does_not_raise(tmp_path: Path):
    """Unapproved files are read at boot too: an exception here kept insetu from starting."""
    assert _snapshot_error(tmp_path / "sum", {"h.py": b"x = 1" + b" + 1" * 60000 + b"  # threading\n"}) == ""
    assert _snapshot_error(tmp_path / "minus", {"h.py": b"x = " + b"-" * 200000 + b"1  # threading\n"}) == ""
    deep_but_valid = b"y = 1" + b" + 1" * 900 + b"\n"
    assert "h.py:4" in _snapshot_error(tmp_path / "valid", {"h.py": deep_but_valid + _RAW})


def test_workspace_extension_check_parses_no_file_that_could_hold_up_the_start(tmp_path: Path):
    """Parsing 1 MB takes seconds and hundreds of MB, and the scan runs before anything is approved."""
    limit = ext_manager.WORKSPACE_EXTENSION_THREAD_CHECK_MAX_BYTES
    with patch.object(ext_manager.ast, "parse", side_effect=AssertionError("parsed")):
        assert _snapshot_error(tmp_path / "data", {"h.py": b"x = 1\n"}) == ""
        assert _snapshot_error(tmp_path / "large", {"h.py": _RAW + b"#" * limit}) == ""
    # Looking the variable up anew for each thread takes minutes here, and the suite's time limit ends the test.
    many = b"import contextvars, threading\nc = contextvars.Context()\n" + b"threading.Thread(target=c.run, args=(print,))\n" * 5000
    assert len(many) < limit
    assert _snapshot_error(tmp_path / "many", {"h.py": many}) == ""


def test_workspace_extension_context_variable_is_followed_by_scope(tmp_path: Path):
    start = b"import contextvars, threading\n"
    clean = start + b"c = contextvars.Context()\ndef go():\n    threading.Thread(None, c.run, args=(print,)).start()\n"
    hidden = start + (b"def go():\n    c = contextvars.copy_context()\n    threading.Thread(target=c.run).start()\n"
                      b"    def other():\n        c = contextvars.Context()\n")
    mixed = start + b"c = contextvars.Context()\nc = contextvars.copy_context()\nthreading.Thread(target=c.run).start()\n"
    assert _snapshot_error(tmp_path / "clean", {"h.py": clean}) == ""
    assert "h.py:4" in _snapshot_error(tmp_path / "hidden", {"h.py": hidden})
    assert "h.py:4" in _snapshot_error(tmp_path / "mixed", {"h.py": mixed})


def test_a_parameter_hides_an_outer_context_variable(tmp_path: Path):
    start = b"import contextvars, threading\nc = contextvars.Context()\n"
    for i, params in enumerate((b"c", b"c, /", b"*, c=None", b"*c", b"**c")):
        source = start + b"def go(" + params + b"):\n    threading.Thread(target=c.run).start()\n"
        assert "h.py:4" in _snapshot_error(tmp_path / f"hidden{i}", {"h.py": source}), params
    own = start + b"def go(c=None):\n    c = contextvars.Context()\n    threading.Thread(target=c.run).start()\n"
    assert _snapshot_error(tmp_path / "own", {"h.py": own}) == ""


def test_workspace_extension_own_tests_and_vendor_folder_are_not_checked(tmp_path: Path):
    assert _snapshot_error(tmp_path / "skipped", {"tests/test_h.py": _RAW, "vendor/lib/a.py": _RAW}) == ""
    assert "lib/tests.py:3" in _snapshot_error(tmp_path / "checked", {"lib/tests.py": _RAW})


def test_akasa_kernel_loop_may_not_copy_its_starters_context(tmp_path: Path):
    fake_insetu, fake_akasa = _make_fake_repos(tmp_path)
    text = ("import contextvars, threading\n\ndef start_vfs_pipeline():\n"
            "    threading.Thread(target={}).start()\n")
    path = fake_akasa / "akasa" / "vfs.py"
    for target, flagged in (("print", False), ("contextvars.copy_context().run", True)):
        path.write_text(text.format(target), encoding="utf-8")
        found = [v for v in rules_threads.check_thread_context(fake_insetu) if "akasa/vfs.py:4" in v]
        assert bool(found) == flagged, found
