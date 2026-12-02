"""Failure context for the full-suite-only VFS flakes (preexisting issue #47).

Two tests have failed only in full-suite runs, each as if its vfs:// URI resolved
somewhere other than the test's own temporary root. When a wrapped block fails,
this adds where the URI resolves, where its volume is mounted, whether either
path holds the file, and which threads were alive, so the next CI failure says
whether the mount was stale.
"""
import threading
from contextlib import contextmanager
from pathlib import Path

from akasa.vfs import resolve_physical_path


def _volume_uri(uri):
    scheme, _, rest = str(uri).partition("://")
    return f"{scheme}://{rest.split('/', 1)[0]}"


def _file_state(path, expected_text):
    if not path:
        return "unresolved"
    p = Path(path)
    if not p.exists():
        return "missing"
    if expected_text is None:
        return "exists"
    try:
        held = p.read_text(encoding="utf-8")
    except OSError as exc:
        return f"exists, unreadable ({exc})"
    return "holds the expected text" if held == expected_text else "exists, other text"


def describe_vfs_resolution(uri, expected_path, workspace_id="default", expected_text=None):
    """One block of text: where `uri` resolves now, against where the test put the file."""
    expected = Path(expected_path).resolve().as_posix()
    try:
        resolved = resolve_physical_path(str(uri), workspace_id)
        volume_root = resolve_physical_path(_volume_uri(uri), workspace_id)
    except Exception as exc:  # the description must never hide the original failure
        return f"[vfs diagnostics] resolution raised {exc!r}"
    lines = [
        f"[vfs diagnostics] {uri} (workspace {workspace_id})",
        f"  resolves to: {resolved}",
        f"  expected:    {expected}",
        f"  match:       {resolved == expected}",
        f"  volume {_volume_uri(uri)} mounted at: {volume_root}",
        f"  resolved path: {_file_state(resolved, expected_text)}",
        f"  expected path: {_file_state(expected, expected_text)}",
        "  threads: " + ", ".join(sorted(t.name for t in threading.enumerate())),
    ]
    return "\n".join(lines)


@contextmanager
def vfs_resolution_on_failure(uri, expected_path, workspace_id="default", expected_text=None):
    """Run the block; if it fails, re-raise as an AssertionError carrying the resolution before and at failure."""
    before = describe_vfs_resolution(uri, expected_path, workspace_id, expected_text)
    try:
        yield
    except Exception as exc:
        after = describe_vfs_resolution(uri, expected_path, workspace_id, expected_text)
        raise AssertionError(f"{exc}\n-- before the block --\n{before}\n-- at failure --\n{after}") from exc
