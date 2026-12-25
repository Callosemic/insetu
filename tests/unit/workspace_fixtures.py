"""Shared workspace, LLM profile, and chat session builders for unit tests."""

import contextlib
import json
import os
import time
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import akasa.utils as akasa_utils
from akasa.db import apply_declarative_schema, provision_workspace_schemas
from akasa.utils import load_config

from insetu.core.agent.engine_agent import AGENT_SCHEMA
from insetu.core.bridge.engine_bridge import BRIDGE_SCHEMA
from insetu.core.cartographer.cartographer import CARTOGRAPHER_SCHEMA
from insetu.core.gather.engine_gather import VFS_INDEX_SCHEMA
from insetu.core.llm.engine_llm import LLM_SCHEMA, llm_bp
from insetu.core.sdk import reset_kernel_state
from insetu.core.topology import engine_topology
from insetu.core.topology.engine_topology import TOPOLOGY_SCHEMA, mount_topology_volumes_dynamically


def build_test_workspace(tmp_path, target_repos: Optional[List[Dict[str, Any]]] = None):
    """Creates an isolated workspace with the given target_repos and returns (workspace_dict, teardown_fn)."""
    root_path = tmp_path.resolve()
    control_dir = root_path / ".insetu"
    (control_dir / "cache" / "db").mkdir(parents=True, exist_ok=True)
    repos_cfg = target_repos or [{"repo_dir": "alpha", "title": "Alpha", "exts": [".py", ".md"]}]
    repo_dirs = {}
    for rc in repos_cfg:
        rdir = root_path / rc["repo_dir"]
        rdir.mkdir(parents=True, exist_ok=True)
        repo_dirs[rc["repo_dir"]] = rdir

    orig_cwd = akasa_utils.get_daemon_cwd()
    orig_ctrl = os.environ.get("AKASA_CONTROL_DIR")
    reset_kernel_state(cwd=root_path.as_posix(), control_dir=".insetu")

    (control_dir / "host.json").write_text(json.dumps({"port": 5005}), encoding="utf-8")
    (control_dir / "workspaces.json").write_text(
        json.dumps({"workspaces": {"default": {"config_path": "config.json"}}, "active_workspace": "default"}),
        encoding="utf-8",
    )
    (control_dir / "config.json").write_text(
        json.dumps({
            "workspace_root": root_path.as_posix(),
            "extensions": ["config"],
            "target_repos": repos_cfg,
        }),
        encoding="utf-8",
    )
    provision_workspace_schemas("default")
    apply_declarative_schema("topology", TOPOLOGY_SCHEMA, "default")
    apply_declarative_schema("cartographer", CARTOGRAPHER_SCHEMA, "default")
    apply_declarative_schema("vfs_index", VFS_INDEX_SCHEMA, "default")
    apply_declarative_schema("bridge", BRIDGE_SCHEMA, "default")
    apply_declarative_schema("agent", AGENT_SCHEMA, "default")
    apply_declarative_schema("llm", LLM_SCHEMA, "default")
    mount_topology_volumes_dynamically(load_config("default"), workspace_id="default")

    def _teardown():
        reset_kernel_state(cwd=orig_cwd, control_dir=orig_ctrl or ".insetu")

    return {"root": root_path, "repo": repo_dirs.get("alpha"), "repos": repo_dirs, "control": control_dir}, _teardown


@contextlib.contextmanager
def own_topology_events():
    """Empties the file changes made inside it when it ends. Topology gathers changes for half a second before it starts
    a job, so the last ones of a test would otherwise start it in the next test's workspace."""
    queued, events = engine_topology._TOPOLOGY_RAM_QUEUE, []

    def _put(item):
        events.append(item[-1])
        queued.put(item)
    with patch.object(queued, "put_nowait", _put):
        yield
    for event in events:
        event.clear()


def seed_api_llm_profile_for_workspace(workspace_id: str = "default"):
    """Configures an API-backed compute pool with distinct models per canonical tier."""
    llm_ctx = llm_bp.get_context(workspace_id)
    llm_ctx.settings.update({
        "compute_endpoints": [{
            "id": "anthropic_main",
            "label": "Anthropic Claude API",
            "driver": "anthropic",
            "api_key": "sk-test-key",
            "max_parallel": 4,
        }],
        "llm_profiles": [{
            "id": "default",
            "title": "Default Configuration",
            "tiers": {
                "decision": {"endpoint": "anthropic_main", "model": "model-decision"},
                "fast": {"endpoint": "anthropic_main", "model": "model-fast"},
                "standard": {"endpoint": "anthropic_main", "model": "model-standard"},
                "thinking": {"endpoint": "anthropic_main", "model": "model-thinking"},
                "frontier": {"endpoint": "anthropic_main", "model": "model-frontier"},
            },
        }],
    })
    return llm_ctx


def seed_chat_session(agent_ctx, sid: str, **extra) -> None:
    """Inserts a chat_sessions row for settlement tests and commits."""
    row = {
        "session_id": sid,
        "title": "Test Session",
        "updated_at": time.time(),
        "seq_counter": 0,
        "active_plan_json": "{}",
        "working_set_json": "[]",
        "checkpoint_json": "null",
        "token_ledger_json": "{}",
        "web_chat_state_json": "{}",
        "last_transaction_id": None,
        **extra,
    }
    cols = ", ".join(row.keys())
    ph = ", ".join(["?"] * len(row))
    agent_ctx.db.execute(f"INSERT INTO chat_sessions ({cols}) VALUES ({ph})", tuple(row.values()))
    agent_ctx.db.commit()
