"""QUERY_CONTEXT and TEXT_SEARCH on the agent's side: a pasted block is answered and never saved as a message, and runs keep their own reading."""

from pathlib import Path

import pytest

from insetu.core.agent.envelope import RoutineEnvelope
from insetu.core.gather.context_assemble import resolve_envelope_query_directives, resolve_query_context
from insetu.core.gather.engine_gather import gather_bp
from tests.unit.pasted_blocks import paste_in_agent_chat, search, text_of


@pytest.mark.parametrize("kind, line", [("QUERY_CONTEXT", "vfs://alpha/shop.py#first"), ("TEXT_SEARCH", "BODY_FIRST")])
@pytest.mark.parametrize("opened, closed, line_end", [
    ("<" * 7, ">" * 7, "\n"),
    ("< " * 7, "> > >", "\n"),
    ("<" * 7, ">" * 7, "\r\n"),
    ("{{ymm:<x7}}", "{{ymm:>x7}}", "\n"),
], ids=["clean", "spaced", "Windows line ends", "escaped"])
def test_a_pasted_block_is_answered_and_not_saved_as_a_message(shop, kind, line, opened, closed, line_end):
    """Whatever form the reader accepts is also taken out of the prose. A saved message would clear the turn that waits."""
    raw = line_end.join(["```text", f"{opened} {kind}\u00a0", line, f"{closed} EXECUTE", "```", ""])
    out, still_waits = paste_in_agent_chat(raw)
    assert out.get("content") == "" and not out.get("message_id"), out
    assert still_waits and "BODY_FIRST" in text_of(out["quickpack"])


def test_a_block_with_a_code_fence_inside_it_is_not_saved_either(shop):
    out, still_waits = paste_in_agent_chat("<<<<<<< QUERY_CONTEXT\n```\nvfs://alpha/shop.py#first\n```\n>>>>>>> EXECUTE")
    assert still_waits and out.get("content") == "" and "BODY_FIRST" in text_of(out["quickpack"]), out


def test_a_search_pasted_in_the_agent_chat_keeps_to_the_pinned_repositories(shop):
    out, _ = paste_in_agent_chat(search("shared_key"), pinned_repos=["alpha"])
    assert "BODY_TILL_CLOSE" in text_of(out["quickpack"]) and "BODY_FAR" not in text_of(out["quickpack"])


def test_an_agent_run_still_mounts_the_whole_file_and_reads_the_exact_part(shop):
    """A run keeps the named file whole in its working set, and an API run also gets the part."""
    ctx = gather_bp.get_context("default")
    env = RoutineEnvelope(user_prompt="x")
    added, dropped, _ = resolve_envelope_query_directives(ctx, env, ["vfs://alpha/shop.py#first"])
    assert (added, dropped) == (["vfs://alpha/shop.py"], set())
    assert env.query_context_requested_uris == ["vfs://alpha/shop.py"]
    source = resolve_query_context(ctx, "vfs://alpha/shop.py#first")["result"]["source"]
    assert "BODY_FIRST" in source and "BODY_INNER" not in source


CORE = Path(__file__).resolve().parents[2] / "insetu" / "core"


@pytest.mark.parametrize("prompt, taught", [
    (CORE / "agent/prompts/start_session_protocol.md", True),
    (CORE / "bridge/prompts/yomama_patch_protocol.md", False),
    *((routine, False) for routine in sorted((CORE / "agent/routines").glob("*.md"))),
], ids=lambda value: value.name if isinstance(value, Path) else "")
def test_only_the_session_start_prompt_teaches_the_search(prompt, taught):
    """An agent run gets the patch protocol and has no way to answer a search."""
    assert ("TEXT_SEARCH" in prompt.read_text(encoding="utf-8")) == taught
