"""Write-isolation tests: the test suite must never write into the checkout or the real home directory."""
import os
import subprocess
import sys
from pathlib import Path

from insetu.core.attestations import (
    INSTALL_KEY_DIR_ENV,
    INSTALL_KEY_FILENAME,
    control_dir_path,
    ensure_install_key,
)
from insetu.core.sdk import (
    execution_frame,
    get_daemon_cwd,
    get_daemon_host_config_path,
    get_tenant_control_dir,
    save_json_config,
    sync_vfs_barrier,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
# It imports insetu.app at the top, which boots the app while pytest is still collecting, and it makes the install key.
TEST_FILE_THAT_BOOTS_THE_APP = PROJECT_ROOT / "tests" / "unit" / "test_dag_fault_quarantine.py"


def _run_probe(probe_name: str, *, cwd: Path, home: Path) -> subprocess.CompletedProcess:
    return _run_pytest("-o", "python_functions=probe_*", f"{Path(__file__).resolve()}::{probe_name}", cwd=cwd, home=home)


def _run_pytest(*args: str, cwd: Path, home: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env.pop(INSTALL_KEY_DIR_ENV, None)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{PROJECT_ROOT}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else str(PROJECT_ROOT)
    )
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--no-fitness", "-q", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def probe_control_dir_write():
    """Subprocess probe invoked with -o python_functions=probe_* to exercise a daemon control-dir write."""
    with execution_frame(workspace_id="default", origin="system"):
        ticket = save_json_config(get_daemon_host_config_path(), {"write_isolation_probe": True}, workspace_id="default")
        sync_vfs_barrier(seqs=[ticket])  # the save only queues the write, and this process could end before it lands
    assert Path(get_daemon_host_config_path()).is_file()


def probe_install_key_write():
    """Subprocess probe invoked with -o python_functions=probe_* to exercise install.key creation."""
    key_id = ensure_install_key()
    assert key_id, "ensure_install_key() should return a key fingerprint"


def test_daemon_control_dir_is_not_inside_checkout():
    """Under tests/conftest.py, daemon cwd and control-directory paths must resolve outside the repo checkout."""
    daemon_cwd = Path(get_daemon_cwd()).resolve()
    control_dir = control_dir_path().resolve()
    tenant_control_dir = Path(get_tenant_control_dir("default")).resolve()
    host_config = Path(get_daemon_host_config_path()).resolve()

    assert not daemon_cwd.is_relative_to(PROJECT_ROOT), (
        f"Daemon cwd {daemon_cwd} resolves inside checkout {PROJECT_ROOT}"
    )
    assert not control_dir.is_relative_to(PROJECT_ROOT), (
        f"Control directory {control_dir} resolves inside checkout {PROJECT_ROOT}"
    )
    assert not tenant_control_dir.is_relative_to(PROJECT_ROOT), (
        f"Tenant control directory {tenant_control_dir} resolves inside checkout {PROJECT_ROOT}"
    )
    assert not host_config.is_relative_to(PROJECT_ROOT), (
        f"Daemon host config {host_config} resolves inside checkout {PROJECT_ROOT}"
    )


def test_suite_run_does_not_create_control_dir_in_cwd(tmp_path):
    """Running pytest from a checkout directory must not create a .insetu/ control directory in cwd."""
    fake_checkout = tmp_path / "checkout"
    sentinel_home = tmp_path / "home"
    fake_checkout.mkdir()
    sentinel_home.mkdir()

    result = _run_probe("probe_control_dir_write", cwd=fake_checkout, home=sentinel_home)
    assert result.returncode == 0, f"Probe failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    assert not (fake_checkout / ".insetu").exists(), (
        f"Test run created a .insetu/ control directory inside cwd ({fake_checkout / '.insetu'})"
    )


def test_a_test_file_that_boots_the_app_writes_in_neither_place(tmp_path):
    """A real test file, not a probe: the boot happens during collection, before any fixture could step in."""
    fake_checkout = tmp_path / "checkout"
    sentinel_home = tmp_path / "home"
    fake_checkout.mkdir()
    sentinel_home.mkdir()

    assert "\nimport insetu.app" in TEST_FILE_THAT_BOOTS_THE_APP.read_text(encoding="utf-8")
    result = _run_pytest(str(TEST_FILE_THAT_BOOTS_THE_APP), cwd=fake_checkout, home=sentinel_home)
    assert result.returncode == 0, f"Run failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    assert not (fake_checkout / ".insetu").exists()
    assert not (sentinel_home / ".insetu").exists()


def test_suite_run_does_not_write_install_key_to_real_home(tmp_path):
    """Running pytest with a sentinel HOME must never create ~/.insetu/install.key in that home directory."""
    fake_checkout = tmp_path / "checkout"
    sentinel_home = tmp_path / "real_home"
    fake_checkout.mkdir()
    sentinel_home.mkdir()

    result = _run_probe("probe_install_key_write", cwd=fake_checkout, home=sentinel_home)
    assert result.returncode == 0, f"Probe failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    assert not (sentinel_home / ".insetu" / INSTALL_KEY_FILENAME).exists(), (
        f"Test run wrote {INSTALL_KEY_FILENAME} into real home ({sentinel_home / '.insetu' / INSTALL_KEY_FILENAME})"
    )
    assert not (sentinel_home / ".insetu").exists(), (
        f"Test run created .insetu/ directory inside real home ({sentinel_home / '.insetu'})"
    )
