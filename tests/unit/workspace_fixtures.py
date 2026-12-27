"""Shared workspace, LLM profile, chat session, and fake provider stream builders for unit tests."""

import contextlib
import http.client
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
    a job, so the last ones of a test would otherwise start it in the next test's workspace. A run already under way is
    waited for: it would go on while the next test sets its workspace up, and leave that test an empty configuration."""
    queued, events = engine_topology._TOPOLOGY_RAM_QUEUE, []

    def _put(item):
        events.append(item[-1])
        queued.put(item)
    try:
        with patch.object(queued, "put_nowait", _put):
            yield
    finally:
        with engine_topology._TOPOLOGY_RUN_LOCK:
            for event in events:
                event.clear()


class FakeSSEResponse:
    """Minimal context-manager HTTP response yielding SSE byte lines, optionally raising after partial chunks."""

    def __init__(self, lines: List[bytes], *, raise_after: Optional[BaseException] = None):
        self._lines = list(lines)
        self._raise_after = raise_after
        self.lines_yielded = 0
        self.total_lines = sum(len(chunk.splitlines(keepends=True)) for chunk in self._lines)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def __iter__(self):
        for chunk in self._lines:
            for ln in chunk.splitlines(keepends=True):
                self.lines_yielded += 1
                yield ln
        if self._raise_after is not None:
            raise self._raise_after


_FALSY_ERROR_VALUES = {
    "finished_error_null": None,
    "finished_error_empty_str": "",
    "finished_error_false": False,
    "finished_error_empty_list": [],
}


def make_sse_response(driver: str, scenario: str, text: str = "partial answer") -> FakeSSEResponse:
    """Builds a FakeSSEResponse for the requested provider driver and ending scenario."""
    def _sse_line(payload: Dict[str, Any], prefix: str = "") -> bytes:
        return f"{prefix}data: {json.dumps(payload)}\n".encode("utf-8")

    def _sse_json(payload: Dict[str, Any], prefix: str = "") -> bytes:
        return _sse_line(payload, prefix=prefix) + b"\n"

    p1, p2, p3 = text[:5], text[5:10], text[10:]

    if driver == "anthropic":
        def _a_delta(chunk_text: str) -> Dict[str, Any]:
            return {"type": "content_block_delta", "delta": {"type": "text_delta", "text": chunk_text}}

        text_chunk = b"event: content_block_delta\n" + _sse_json(_a_delta(text))
        stop_reasons = {
            "finished": "end_turn",
            "finished_stop_sequence": "stop_sequence",
            "cut_off": "max_tokens",
            "cut_off_context_window": "model_context_window_exceeded",
            "refused": "refusal",
            "unknown": "future_stop_reason",
        }
        if scenario in stop_reasons:
            return FakeSSEResponse([
                text_chunk,
                b"event: message_delta\n",
                _sse_json({"type": "message_delta", "delta": {"stop_reason": stop_reasons[scenario], "stop_sequence": None}}),
                b"event: message_stop\n",
                b'data: {"type": "message_stop"}\n\n',
            ])
        if scenario in ("finished_no_blank_between_chunks", "finished_no_blank_lines"):
            e1 = b"event: content_block_delta\n" + _sse_line(_a_delta(p1))
            e2 = b"event: content_block_delta\n" + _sse_line(_a_delta(p2))
            e3 = b"event: content_block_delta\n" + _sse_line(_a_delta(p3))
            md = b'event: message_delta\ndata: {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": null}}\n'
            ms = b'event: message_stop\ndata: {"type": "message_stop"}\n'
            if scenario == "finished_no_blank_between_chunks":
                return FakeSSEResponse([e1, e2, b"\n", e3, b"\n", md, b"\n", ms, b"\n"])
            return FakeSSEResponse([e1, e2, e3, md, ms])
        if scenario == "dropped_eof":
            return FakeSSEResponse([text_chunk])
        if scenario == "dropped_incomplete_read":
            return FakeSSEResponse([text_chunk], raise_after=http.client.IncompleteRead(b"cut"))
        if scenario == "dropped_incomplete_read_no_blank_lines":
            e1 = b"event: content_block_delta\n" + _sse_line(_a_delta(text[:7]))
            e2 = b"event: content_block_delta\n" + _sse_line(_a_delta(text[7:]))
            return FakeSSEResponse([e1, e2], raise_after=http.client.IncompleteRead(b"cut"))
        if scenario == "stream_error":
            return FakeSSEResponse([
                text_chunk,
                b"event: error\n",
                b'data: {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}\n\n',
            ])
        if scenario == "stream_error_event_then_end_turn_no_blank":
            return FakeSSEResponse([
                text_chunk,
                b'event: error\ndata: {"message": "overloaded"}\n'
                b'event: message_delta\ndata: {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": null}}\n\n',
            ])
        if scenario == "stream_error_after_text_no_blank":
            return FakeSSEResponse([
                b"event: content_block_delta\n" + _sse_line(_a_delta(text)),
                b'event: error\ndata: {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}\n\n',
            ])
    elif driver == "gemini":
        def _g_cand(chunk_text: str, finish_reason: Optional[str] = None) -> Dict[str, Any]:
            cand: Dict[str, Any] = {"content": {"parts": [{"text": chunk_text}]}}
            if finish_reason is not None:
                cand["finishReason"] = finish_reason
            return {"candidates": [cand]}

        text_only = _sse_json(_g_cand(text))
        finish_reasons = {
            "finished": "STOP",
            "cut_off": "MAX_TOKENS",
            "cut_off_continuation": "CONTINUATION",
            "refused": "SAFETY",
            "unknown": "OTHER",
        }
        if scenario in finish_reasons:
            return FakeSSEResponse([_sse_json(_g_cand(text, finish_reasons[scenario]))])
        if scenario == "finished_no_trailing_blank":
            return FakeSSEResponse([_sse_line(_g_cand(text, "STOP"))])
        if scenario in ("finished_no_blank_between_chunks", "finished_no_blank_lines"):
            c1, c2, c3 = _sse_line(_g_cand(p1)), _sse_line(_g_cand(p2)), _sse_line(_g_cand(p3, "STOP"))
            if scenario == "finished_no_blank_between_chunks":
                return FakeSSEResponse([c1, c2, b"\n", c3, b"\n"])
            return FakeSSEResponse([c1, c2, c3])
        if scenario in _FALSY_ERROR_VALUES:
            return FakeSSEResponse([_sse_json({"error": _FALSY_ERROR_VALUES[scenario], **_g_cand(text, "STOP")})])
        if scenario == "refused_prompt_block":
            return FakeSSEResponse([_sse_json({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})])
        if scenario == "dropped_eof":
            return FakeSSEResponse([text_only])
        if scenario == "dropped_incomplete_read":
            return FakeSSEResponse([text_only], raise_after=http.client.IncompleteRead(b"cut"))
        if scenario == "dropped_incomplete_read_no_blank_lines":
            return FakeSSEResponse(
                [_sse_line(_g_cand(text[:7])), _sse_line(_g_cand(text[7:]))],
                raise_after=http.client.IncompleteRead(b"cut"),
            )
        if scenario == "stream_error":
            return FakeSSEResponse([text_only, _sse_json({"error": {"code": 500, "message": "Internal Gemini stream error"}})])
        if scenario == "stream_error_empty_obj":
            return FakeSSEResponse([text_only, _sse_json({"error": {}})])
        if scenario == "stream_error_empty_obj_with_finish":
            return FakeSSEResponse([_sse_json({"error": {}, **_g_cand(text, "STOP")})])
    elif driver == "openai_compatible":
        def _o_choice(content: Optional[str] = None, finish_reason: Optional[str] = None) -> Dict[str, Any]:
            delta = {"content": content} if content is not None else {}
            return {"choices": [{"delta": delta, "finish_reason": finish_reason}]}

        text_only = _sse_json(_o_choice(text))
        finish_reasons = {"finished": "stop", "cut_off": "length", "refused": "content_filter", "unknown": "tool_calls"}
        if scenario in finish_reasons:
            return FakeSSEResponse([text_only, _sse_json(_o_choice(finish_reason=finish_reasons[scenario])), b"data: [DONE]\n\n"])
        if scenario in ("finished_no_blank_between_chunks", "finished_no_blank_lines"):
            c1, c2, c3 = _sse_line(_o_choice(p1)), _sse_line(_o_choice(p2)), _sse_line(_o_choice(p3, "stop"))
            if scenario == "finished_no_blank_between_chunks":
                return FakeSSEResponse([c1, c2, b"\n", c3, b"\n", b"data: [DONE]\n\n"])
            return FakeSSEResponse([c1, c2, c3, b"data: [DONE]\n"])
        if scenario == "finished_space_blank_line":
            return FakeSSEResponse([_sse_line(_o_choice(text)), b" \n", _sse_line(_o_choice(finish_reason="stop")), b" \n", b"data: [DONE]\n", b" \n"])
        if scenario == "finished_indented_data_lines":
            return FakeSSEResponse([_sse_json(_o_choice(text), "  "), _sse_json(_o_choice(finish_reason="stop"), "  "), b"  data: [DONE]\n\n"])
        if scenario == "finished_done_no_blank_open_conn":
            return FakeSSEResponse(
                [text_only, _sse_json(_o_choice(finish_reason="stop")), b"data: [DONE]\n"],
                raise_after=RuntimeError("server kept connection open after [DONE]"),
            )
        if scenario in _FALSY_ERROR_VALUES:
            return FakeSSEResponse([_sse_json({"error": _FALSY_ERROR_VALUES[scenario], **_o_choice(text, "stop")}), b"data: [DONE]\n\n"])
        if scenario == "dropped_eof":
            return FakeSSEResponse([text_only])
        if scenario == "dropped_incomplete_read":
            return FakeSSEResponse([text_only], raise_after=http.client.IncompleteRead(b"cut"))
        if scenario == "dropped_incomplete_read_no_blank_lines":
            return FakeSSEResponse(
                [_sse_line(_o_choice(text[:7])), _sse_line(_o_choice(text[7:]))],
                raise_after=http.client.IncompleteRead(b"cut"),
            )
        if scenario == "unstated":
            return FakeSSEResponse([
                b": OPENROUTER PROCESSING\n\n",
                text_only,
                _sse_json({"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}),
                b"data: [DONE]\n\n",
            ])
        stream_errors = {
            "stream_error": [
                _sse_json({
                    "error": {"code": "server_error", "message": "Provider disconnected unexpectedly"},
                    "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}],
                }),
                b"data: [DONE]\n\n",
            ],
            "stream_error_no_reason": [_sse_json({"error": {"code": "server_error", "message": "Upstream stream aborted"}}), b"data: [DONE]\n\n"],
            "stream_error_event_only_done": [b'event: error\ndata: {"message": "overloaded"}\n\n', b"data: [DONE]\n\n"],
            "stream_error_event_only_eof": [b'event: error\ndata: {"message": "overloaded"}\n\n'],
            "stream_error_empty_obj": [_sse_json({"error": {}}), b"data: [DONE]\n\n"],
            "stream_error_event_plain_text": [b"event: error\ndata: upstream timed out\n\n", b"data: [DONE]\n\n"],
            "stream_error_event_json_string": [b'event: error\ndata: "overloaded"\n\n', b"data: [DONE]\n\n"],
            "stream_error_event_multiline_json": [b'event: error\ndata: {"message":\ndata: "overloaded"}\n\n', b"data: [DONE]\n\n"],
            "stream_error_data_before_event": [b'data: {"message": "overloaded"}\nevent: error\n\n', b"data: [DONE]\n\n"],
            "stream_error_event_code_only": [b'event: error\ndata: {"code": 500}\n\n', b"data: [DONE]\n\n"],
            "stream_error_adjacent_done": [b'data: {"error": {"message": "overloaded"}}\ndata: [DONE]\n\n'],
            "stream_error_event_no_data": [b"event: error\n\n", b"data: [DONE]\n\n"],
            "stream_error_string_val": [_sse_json({"error": "model crashed"}), b"data: [DONE]\n\n"],
            "stream_error_event_then_done_no_blank": [b'event: error\ndata: {"message": "overloaded"}\nevent: done\ndata: [DONE]\n\n'],
            "stream_error_event_plain_then_done_no_blank": [b"event: error\ndata: upstream timed out\nevent: done\ndata: [DONE]\n\n"],
            "stream_error_event_nodata_then_done_no_blank": [b"event: error\nevent: done\ndata: [DONE]\n\n"],
            "stream_error_event_then_finish_stop_no_blank": [
                b'event: error\ndata: {"message": "overloaded"}\nevent: message\n'
                + _sse_line(_o_choice(finish_reason="stop"))
                + b"data: [DONE]\n\n"
            ],
            "stream_error_event_then_finish_length_no_blank": [
                b'event: error\ndata: {"message": "overloaded"}\nevent: message\n'
                + _sse_line(_o_choice(finish_reason="length"))
                + b"data: [DONE]\n\n"
            ],
        }
        if scenario in stream_errors:
            return FakeSSEResponse([text_only, *stream_errors[scenario]])
        if scenario == "stream_error_after_text_no_blank":
            return FakeSSEResponse([
                _sse_line(_o_choice(text)),
                b'event: error\ndata: {"message": "overloaded"}\n\n',
            ])
        if scenario == "stream_error_event_adjacent_done_open_conn":
            return FakeSSEResponse(
                [text_only, b'event: error\ndata: {"message": "overloaded"}\ndata: [DONE]\n'],
                raise_after=RuntimeError("server kept connection open after [DONE]"),
            )
        if scenario == "stream_error_empty_obj_with_finish":
            return FakeSSEResponse([_sse_json({"error": {}, **_o_choice(text, "stop")}), b"data: [DONE]\n\n"])
    raise ValueError(f"Unsupported fake SSE stream: driver={driver!r}, scenario={scenario!r}")


def seed_api_llm_profile_for_workspace(
    workspace_id: str = "default",
    *,
    driver: str = "anthropic",
    base_url: str = "",
):
    """Configures an API-backed compute pool with distinct models per canonical tier."""
    llm_ctx = llm_bp.get_context(workspace_id)
    ep_id = "anthropic_main" if driver == "anthropic" else f"{driver}_main"
    endpoint: Dict[str, Any] = {
        "id": ep_id,
        "label": f"{driver} API",
        "driver": driver,
        "api_key": "sk-test-key",
        "max_parallel": 4,
    }
    if driver == "openai_compatible":
        endpoint["base_url"] = base_url or "http://127.0.0.1:11434/v1"
    elif driver == "decisions":
        endpoint["base_url"] = base_url or "https://openrouter.ai/api"
    elif base_url:
        endpoint["base_url"] = base_url
    llm_ctx.settings.update({
        "compute_endpoints": [endpoint],
        "llm_profiles": [{
            "id": "default",
            "title": "Default Configuration",
            "tiers": {
                "decision": {"endpoint": ep_id, "model": "model-decision"},
                "fast": {"endpoint": ep_id, "model": "model-fast"},
                "standard": {"endpoint": ep_id, "model": "model-standard"},
                "thinking": {"endpoint": ep_id, "model": "model-thinking"},
                "frontier": {"endpoint": ep_id, "model": "model-frontier"},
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
