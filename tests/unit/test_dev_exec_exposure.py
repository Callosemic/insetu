"""dev.exec runs real shell commands now, so it stays a person's tool: hidden from MCP and banned in routines (until S5)."""
import unittest
from unittest.mock import patch

from insetu.core.mcp import engine_mcp
from insetu.core.sdk import get_registered_capabilities, is_machine_callable, is_routine_banned_capability
import insetu.extensions.dev.engine_dev  # noqa: F401  (registers dev.exec)

CAPABILITY = "dev.exec"


class TestDevExecExposure(unittest.TestCase):
    """MCP neither lists nor calls dev.exec, and routines cannot use it."""

    def test_hidden_from_mcp(self):
        spec = get_registered_capabilities().get(CAPABILITY)
        self.assertIsNotNone(spec, f"{CAPABILITY} is not registered")
        self.assertFalse(is_machine_callable(CAPABILITY))
        ctx = type("Ctx", (), {"workspace_id": "default"})()
        with patch.object(engine_mcp, "list_available_routines", return_value=[]):
            names = {t["name"] for t in engine_mcp._build_mcp_tools_list(ctx)}
        self.assertNotIn(CAPABILITY, names)
        reply = engine_mcp.handle_mcp_jsonrpc(ctx, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": CAPABILITY, "arguments": {"command": "id"}},
        })
        self.assertEqual(reply["error"]["code"], -32601)

    def test_banned_in_routines(self):
        self.assertTrue(is_routine_banned_capability(CAPABILITY))


if __name__ == "__main__":
    unittest.main()
