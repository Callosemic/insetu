"""The claude CLI driver is disabled (decided 2026-12-14 06:45) until a driver runs it as a sandboxed LLM call.

`claude -p` was meant as a "local" LLM in place of an API provider, but as written it is an agent acting with the
person's Claude Code tools, outside insetu's approvals. Until a driver pins it to no tools, no MCP servers and no
project context, it starts nothing, and no setup offers it.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

import insetu.core.llm.llm_drivers as llm_drivers
from insetu.core.llm.engine_llm import LLM_SETTINGS_SCHEMA

REPO_ROOT = Path(__file__).resolve().parents[2]


def _options(schema):
    for node in schema if isinstance(schema, list) else [schema]:
        if isinstance(node, dict):
            for opt in node.get("options", []) or []:
                yield opt.get("value") if isinstance(opt, dict) else opt
            for value in node.values():
                if isinstance(value, (list, dict)):
                    yield from _options(value)


class TestClaudeCliDriverIsDisabled(unittest.TestCase):

    def test_the_driver_starts_nothing_and_says_why(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("started a process")) as run:
            events = list(llm_drivers.stream_claude_cli("claude-sonnet", [{"role": "user", "content": "hi"}], "sys"))
        run.assert_not_called()
        self.assertEqual(len(events), 1)
        payload = json.loads(events[0].removeprefix("data: ").strip())
        self.assertIn("disabled", payload["error"])
        self.assertIn("another provider", payload["error"])

    def test_settings_no_longer_offer_it(self):
        self.assertNotIn("claude_cli", set(_options(LLM_SETTINGS_SCHEMA)))

    def test_insetu_init_no_longer_offers_it(self):
        source = (REPO_ROOT / "insetu" / "core" / "system" / "cli_commands.py").read_text(encoding="utf-8")
        self.assertNotIn("claude_cli", source)


if __name__ == "__main__":
    unittest.main()
