"""The real Bridge screen code in Node.js, for tests of what it shows."""
import json
import shutil
import unittest
from pathlib import Path

from insetu.core.utils_core import execute_binary

LOADER_PATH = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()

# The buttons a screen shows for a telemetry, by data-action: true when enabled.
BUTTONS_JS = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/fs/fs.js');
const { BridgeStore, touchedFiles, BRIDGE_FLAG_UI_MAP } = await import('/static/extensions/bridge/bridge_store.js');
await import('/static/extensions/bridge/bridge.js');
const Screen = customElements.get('insetu-ext-bridge');
const buttons = (telemetry) => {
    const found = {};
    const walk = (node) => {
        if (Array.isArray(node)) return node.forEach(walk);
        if (!node || !Array.isArray(node.strings)) return;
        const html = node.strings.reduce((all, s, i) => all + s + (i < node.values.length ? `@${i}@` : ''), '');
        for (const [tag] of html.matchAll(/<sutram-btn[\\s\\S]*?<\\/sutram-btn>/g)) {
            const action = tag.match(/data-action="([a-z-]+)"/)?.[1];
            const off = tag.match(/\\?disabled=@(\\d+)@/)?.[1];
            if (action) found[action] = found[action] || off === undefined || !node.values[off];
        }
        node.values.forEach(walk);
    };
    walk(Screen.prototype._renderTelemetry.call({ telemetry: telemetry, cells: [], consoleOutput: '', fastTierStatus: { canAutoHeal: true }, getEventPath: () => [] }));
    return found;
};
"""


def node(script):
    """The JSON the script prints last."""
    if not shutil.which("node"):
        raise unittest.SkipTest("Node.js binary is not installed in PATH")
    res = execute_binary(["node", "--import", LOADER_PATH.as_posix(), "--input-type=module", "-e", BUTTONS_JS + script],
                         capture_output=True, text=True, timeout=30.0)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])
