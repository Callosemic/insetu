"""Pytest fixtures exposed from tests.unit.workspace_fixtures."""

import pytest

from insetu.core import session_writes
from insetu.core.sdk import execution_frame
from insetu.core.topology import engine_topology
from insetu.core.topology.engine_topology import force_topology_scan
from insetu.extensions.preview import engine_preview

from .pasted_blocks import build_shop
from .workspace_fixtures import (
    build_test_workspace,
    own_topology_events,
    seed_api_llm_profile_for_workspace,
)


@pytest.fixture(scope="session", autouse=True)
def app_settle_seconds():
    """Takes away topology's wait after a file change for the whole run; yields the app's own value."""
    in_the_app = engine_topology.SETTLE_SECONDS
    engine_topology.SETTLE_SECONDS = 0
    yield in_the_app
    engine_topology.SETTLE_SECONDS = in_the_app


@pytest.fixture(scope="session", autouse=True)
def app_auto_ports():
    """Lets the system pick each preview server's port, since the app's range is one for the whole machine and two
    workers would race for it; yields the app's own range."""
    in_the_app = engine_preview.AUTO_PORTS
    engine_preview.AUTO_PORTS = ()
    yield in_the_app
    engine_preview.AUTO_PORTS = in_the_app


@pytest.fixture(autouse=True)
def _session_write_gate():
    """Every test starts under the app's write gate, whichever test ran before it. Importing insetu.app installs the
    gate for the whole process and some tests take it out, so without this it depends on the order."""
    session_writes.install()


@pytest.fixture(autouse=True)
def _own_topology_events():
    with own_topology_events():
        yield


@pytest.fixture
def agent_workspace(tmp_path):
    """Isolated single-repo ('alpha') workspace running under human 'cli' origin."""
    ws, teardown = build_test_workspace(tmp_path)
    try:
        with execution_frame(workspace_id="default", origin="cli"):
            yield ws
    finally:
        teardown()


@pytest.fixture
def seed_api_llm_profile():
    """Returns a callable that seeds the API-backed multi-tier LLM profile."""
    return seed_api_llm_profile_for_workspace


@pytest.fixture
def shop(tmp_path):
    """Two small repositories for pasted blocks to ask about; see pasted_blocks.py."""
    ws, teardown = build_shop(tmp_path)
    try:
        with execution_frame(workspace_id="default", origin="cli"):
            force_topology_scan("default")
            yield ws
    finally:
        teardown()
