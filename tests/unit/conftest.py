"""Pytest fixtures exposed from tests.unit.workspace_fixtures."""

import pytest

from insetu.core.sdk import execution_frame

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
