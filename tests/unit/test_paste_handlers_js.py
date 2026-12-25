"""The Bridge tab and the agent chat know a pasted QUERY_CONTEXT or TEXT_SEARCH block and send it with the pinned repositories."""

import json
import shutil
from pathlib import Path

import pytest

from insetu.core.utils_core import execute_binary
from tests.unit.pasted_blocks import CLOSE, OPEN

LOADER = (Path(__file__).resolve().parent / "js_loader.mjs").resolve()

PASTE_SCRIPT = """
import assert from 'node:assert/strict';
await import('/static/extensions/system/insetu_sdk.js');
await import('/static/extensions/system/store.js');
const calls = [];
const fake = (proto) => {
    const el = Object.create(proto);
    el.requestUpdate = () => {}; el.setStatus = () => {}; el._clearComposerDomValue = () => {};
    el._ensureActiveSession = async () => 'ses_A';
    const own = (k, value) => Object.defineProperty(el, k, { value, configurable: true });
    own('api', { postJson: async (url, body) => { calls.push([url, body.raw_text, body.pinned_repos]); return {}; } });
    own('ecosystem', { pinnedRepos: new Set(['alpha']) });
    return el;
};
const pastes = {
    bridge: async (text) => {
        const bridge = await import('/static/extensions/bridge/bridge.js');
        const El = Object.values(bridge).find(v => typeof v === 'function' && v.prototype?._ingestBridgeText) || customElements.get('insetu-ext-bridge');
        const el = fake(El.prototype);
        assert.equal(el._hasBridgeDirective(text), true, 'the Bridge tab must know the block');
        await el._ingestBridgeText(text);
    },
    agent: async (text) => {
        const { InSetuCoreAgent } = await import('/static/extensions/agent/agent.js');
        const { hasYomamaPatchBlocks } = await import('/static/extensions/agent/agent_staged_stacks.js');
        assert.equal(hasYomamaPatchBlocks(text), true, 'the agent chat must know the block');
        await fake(InSetuCoreAgent.prototype)._ingestPastedPatchesAndProse(text);
    },
};
const [where, text, url] = CASE;
await pastes[where](text);
assert.deepEqual(calls, [[url, text, ['alpha']]]);
console.log('PASTE_OK');
"""


@pytest.mark.parametrize("opened", [f"{OPEN} TEXT_SEARCH", "<\u00a0" * 7 + "TEXT_SEARCH\u00a0", "<\u00a0" * 7 + "QUERY_CONTEXT\u00a0"],
                         ids=["search", "search with hard spaces", "query with hard spaces"])
@pytest.mark.parametrize("where, url", [("bridge", "gather/context/query"), ("agent", "agent/ingest_reply")])
def test_a_pasted_block_is_sent_with_the_pinned_repositories(where, url, opened):
    if not shutil.which("node"):
        pytest.skip("Node.js binary is not installed in PATH")
    script = PASTE_SCRIPT.replace("CASE", json.dumps([where, f"{opened}\nshared_key\n{CLOSE}", url]))
    res = execute_binary(["node", "--import", LOADER.as_posix(), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60.0)
    assert "PASTE_OK" in (res.stdout or ""), (res.stderr or "")[-1500:]
