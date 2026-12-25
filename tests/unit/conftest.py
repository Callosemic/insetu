"""Pytest fixtures exposed from tests.unit.workspace_fixtures."""

import pytest

from insetu.core.sdk import execution_frame
from insetu.core.topology.engine_topology import force_topology_scan

from .pasted_blocks import build_shop
from .workspace_fixtures import (
    build_test_workspace,
    seed_api_llm_profile_for_workspace,
)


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
