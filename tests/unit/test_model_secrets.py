"""No stored key goes to a model, by a call, a context, a web chat or MCP, and the marker a model sees in its place is never written over the key."""

import io
import json
import time
from unittest.mock import patch
import urllib.error

from flask import Flask
import pytest

from insetu.core.agent import handoff_contract
from insetu.core.agent.engine_agent import _execute_agent_turn, agent_bp
from insetu.core.bridge.engine_bridge import bridge_bp
from insetu.core.fs.engine_fs import fs_bp
from insetu.core.gather.engine_gather import gather_bp
from insetu.core.llm.engine_llm import llm_bp
from insetu.core.mcp.engine_mcp import handle_mcp_jsonrpc, mcp_bp
from insetu.core.sdk import SettingsManager, execution_frame, sync_vfs_barrier
from insetu.core.system import security_io
from insetu.core.testing.run_ledger import insert_run_record
from insetu.core.topology.engine_topology import force_topology_scan
from tests.unit.bridge_harness import MARK, directive, file_patch
from tests.unit.bridge_screen import node
from tests.unit.person_entry import as_person
from tests.unit.test_offline_refused_moves_js import _page
from tests.unit.test_scrub_before_cut import _SECRET_SCHEMA, _testing_ctx, SECRET, piece_in, workspace  # noqa: F401 (the fixture)
from tests.unit.workspace_fixtures import make_sse_response, seed_chat_session

MARKER = "[REDACTED_WORKSPACE_SECRET]"
FILE = "vfs://alpha/conf.py"
KEYED = f'''HOST = "a.example"
RETRIES = 3


def connect(timeout=30):
    """Opens the connection to the configured server and signs in."""
    session = open_session(HOST, port=PORT, retries=RETRIES, timeout=timeout)
    session.sign_in(user="service-account", key="{SECRET}")
    session.check(expect="ready", within=timeout)
    return session


PORT = 1
'''
DRIVERS = ["anthropic", "gemini", "openai_compatible", "decisions"]


class _Provider:
    """Stands in for the network: keeps every body sent, and answers in the driver's own form or fails with `error`."""

    def __init__(self, driver: str, replies=("ok",), error: str = ""):
        self.driver, self.replies, self.error, self.sent = driver, list(replies), error, []

    def _next(self, data):
        self.sent.append(data.decode("utf-8"))
        if self.error:
            raise OSError(self.error)
        return self.replies[min(len(self.sent), len(self.replies)) - 1]

    def stream(self, url, *, headers, data, timeout):
        return make_sse_response(self.driver, "finished", text=self._next(data))

    def fetch(self, url, *, data, **_kw):
        reply = self._next(data)
        answer = {"answers": {"a": {"noul": 0.9}}, "candidates": [{"content": {"parts": [{"text": reply}]}}]}
        return type("Reply", (), {"json": lambda self: answer})()

    def __enter__(self):
        self._patches = [patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=self.stream),
                         patch("insetu.core.llm.llm_drivers.fetch_url", side_effect=self.fetch)]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *_exc):
        for p in self._patches:
            p.stop()


@pytest.fixture
def conf(workspace):  # noqa: F811
    """alpha/conf.py, holding the stored key."""
    path = workspace["repo"] / "conf.py"
    path.write_text(KEYED, encoding="utf-8")
    force_topology_scan("default")
    return path


def _llm(capability: str, **payload):
    """(answer, all it says) of an LLM capability, a failure included."""
    try:
        answer = llm_bp.get_context("default").call(capability, wait=True, **payload)
    except Exception as exc:
        return None, str(exc)
    return answer, json.dumps(answer, default=str)


_ASKED = {
    "messages": [{"role": "user", "content": f"First {SECRET}."}, {"role": "assistant", "content": f"Then {SECRET}."},
                 {"role": "user", "content": "Last words"}],
    "system": f"Rules {SECRET}.",
}


def _post(extension, path: str, payload, origin: str = "ui"):
    """(status, body) of a POST to one of insetu's routes."""
    app = Flask(__name__)
    as_person(app, origin)
    app.register_blueprint(extension.bp)
    response = app.test_client().post(f"/api/default/{path}", json=payload)
    body = response.get_data(as_text=True)
    sync_vfs_barrier("default")
    return response.status_code, body


# --- What goes out ---

@pytest.mark.parametrize("driver", DRIVERS)
def test_a_call_sends_no_stored_key(workspace, seed_api_llm_profile, driver):  # noqa: F811
    seed_api_llm_profile("default", driver=driver)
    tier = "decision" if driver == "decisions" else "standard"
    with _Provider(driver) as provider:
        _llm("llm.complete", tier=tier, caller_tag="test.secrets", decision_questions={"a": f"Is it {SECRET}?", SECRET: "Or this?"}, **_ASKED)
    assert "Last words" in provider.sent[0] and MARKER in provider.sent[0]
    assert piece_in(provider.sent) == ""


def test_a_second_try_sends_no_stored_key(workspace, seed_api_llm_profile):  # noqa: F811
    """A reply that doesn't fit its schema goes back to the model with what was wrong."""
    seed_api_llm_profile("default", driver="anthropic")
    with _Provider("anthropic", replies=[f"I say {SECRET}"]) as provider, \
            patch("insetu.core.llm.engine_llm.validate_output_schema", lambda text, _schema: (False, None, f"not JSON: {text}")):
        status, said = _post(llm_bp, "llm/complete", {"output_schema": "json", "caller_tag": "test.secrets", "max_retries": 2, **_ASKED})
    assert f"not JSON: I say {MARKER}" in provider.sent[1]
    assert status == 422 and "failed after 2 attempts" in said and '"text"' in said
    assert piece_in([*provider.sent, said]) == ""


@pytest.mark.parametrize("driver", DRIVERS)
def test_a_streamed_chat_sends_no_stored_key(workspace, seed_api_llm_profile, driver):  # noqa: F811
    seed_api_llm_profile("default", driver=driver)
    with _Provider(driver) as provider:
        status, _ = _post(llm_bp, "llm/chat/completions", {"tier": "decision" if driver == "decisions" else "fast", "caller_tag": "test.secrets", **_ASKED})
    assert status == 200 and "Last words" in provider.sent[0] and MARKER in provider.sent[0]
    assert piece_in(provider.sent) == ""


def test_the_words_beside_a_recording_hold_no_stored_key(workspace, seed_api_llm_profile):  # noqa: F811
    seed_api_llm_profile("default", driver="gemini")
    with _Provider("gemini") as provider:
        answer, _ = _llm("llm.transcribe", audio_base64="AAAA", mime_type=f"audio/{SECRET}", prompt=f"Write down {SECRET}.")
    assert answer["text"] == "ok" and "Write down" in provider.sent[0]
    assert piece_in(provider.sent) == ""


def test_parts_of_a_message_are_scrubbed_too(workspace, seed_api_llm_profile):  # noqa: F811
    """A message's content can be a list of parts; numbers and nothing at all go as they are."""
    seed_api_llm_profile("default", driver="anthropic")
    parts = ({"type": "text", "text": f"See {SECRET}", "cache": True, "n": 3, "none": None},)
    with _Provider("anthropic") as provider:
        _llm("llm.complete", messages=[{"role": "user", "content": parts}], caller_tag="test.secrets")
    assert json.loads(provider.sent[0])["messages"][0]["content"] == [{**parts[0], "text": f"See {MARKER}"}]


@pytest.mark.parametrize("text, scrubbed", [
    (f"GET /a?key={SECRET}&token=abc123", f"GET /a?key={MARKER}&token=abc123"),
    ('url = f"{base}/models?key={api_key}&access_token=sample"', 'url = f"{base}/models?key={api_key}&access_token=sample"'),
    (f"{SECRET}, v1:{'a' * 40}", f"{MARKER}, [REDACTED_FERNET_CIPHERTEXT]"),
])
def test_only_insetus_own_secrets_are_scrubbed(text, scrubbed):
    """Nothing is guessed from where it stands; and a text a caller has scrubbed already isn't changed on its way to the model."""
    once = security_io.scrub_outbound_secrets(text, [SECRET])
    assert (once, security_io.scrub_outbound_secrets(once, [SECRET])) == (scrubbed, scrubbed)


# --- What a web chat gets ---

_HANDOFF_ROUTINE = """---
id: handoff_probe
transport: manual
nodes:
  - id: reply
    type: llm
    tier: thinking
    output_schema: %s
    prompt: "{{ user_prompt }}"
---
"""
_BAD_REPLY = f"{MARK} TASK_MANAGE\nADD: T2 | kind: %s | targets: %s | Next\n{'>' * 7} EXECUTE"


def _handoff(schema: str, reply: str = "", own_prompts=None, prompt: str = "Do it", failure: str = "") -> dict:
    """The branch a web-chat step hands over, as the turn answers it: at its first pause, or after `reply` was pasted
    and refused. `own_prompts` are the person's own copies of built-in prompts, `failure` is a test run's message."""
    ctx = agent_bp.get_context("default")
    for name, text in (own_prompts or {}).items():
        ctx.vfs.save(f"ctx://prompts/.templates/user/{name}", text)
    ctx.vfs.save("ctx://routines/handoff_probe.md", _HANDOFF_ROUTINE % schema)
    sync_vfs_barrier("default")
    seed_chat_session(ctx, "ses_web")
    turn = {"session_id": "ses_web", "user_prompt": prompt, "routine_id": "handoff_probe"}
    if reply:
        _execute_agent_turn(ctx, **turn)
        turn["extra_inputs"] = {"is_handoff_resume": True, "handoff_responses": {"reply": reply}}
    if failure:
        result = {"status": "failed", "failed_count": 1, "failures": [{"test_id": "t::one", "message": failure}]}
        insert_run_record(_testing_ctx(), {"run_id": "r_1", "repo": "alpha", "session_id": "ses_web", "status": "failed",
                                           "result_json": json.dumps(result), "finished_at": time.time()})
    paused = _execute_agent_turn(ctx, **turn)["artifact"]
    assert paused["status"] == "paused_for_user", paused
    return paused["pending_handoff"]


@pytest.mark.parametrize("says, asked", [
    ("My own rules", {"schema": "yomama_patch", "own_prompts": {"yomama_patch_protocol.md": f"## Yomama Patch Protocol\nMy own rules {SECRET}."}}),
    ("My own words", {"schema": "plan", "own_prompts": {"step_kinds.md": f"My own words {SECRET}."}}),
    ("INVALID TASK KIND FEEDBACK", {"schema": "freeform", "own_prompts": {"step_kinds.md": f"My own words {SECRET}."}, "reply": _BAD_REPLY % ("bogus", "vfs://alpha/a.py")}),
    ("INVALID TASK URI FEEDBACK", {"schema": "freeform", "reply": _BAD_REPLY % ("edit", f"vfs://alpha/../{SECRET}.py")}),
    ("t::one", {"schema": "freeform", "failure": f"Key {SECRET} was refused"}),
    ("I ask", {"schema": "freeform", "prompt": f"I ask {SECRET}."}),
], ids=["own_patch_protocol", "own_step_words", "refused_word", "refused_address", "test_run", "the_persons_words"])
def test_a_web_chat_prompt_holds_no_stored_key(workspace, says, asked):  # noqa: F811
    branch = _handoff(**asked)
    assert says in branch["prompt_text"] and MARKER in branch["prompt_text"], branch["prompt_text"]
    assert piece_in(branch) == ""  # in none of its fields


@pytest.mark.parametrize("refused", [False, True], ids=["first_prompt", "after_a_refused_reply"])
@pytest.mark.parametrize("schema", ["conversational_with_patches", "plan"])
def test_nothing_joins_a_web_chat_prompt_after_the_scrub(workspace, schema, refused, monkeypatch):  # noqa: F811
    """With all its parts in it, the prompt that the chat page gets, from the turn and on a reload, is an answer of the
    scrub to the character. A part that is put in after it, whatever it holds, fails here."""
    answers, scrub = [], security_io.scrub_part  # every scrub goes through it
    monkeypatch.setattr(security_io, "scrub_part", lambda *args: answers.append(scrub(*args)) or answers[-1])
    reply = "- [ ] [T1] A step <!-- kind: edit, targets: vfs://alpha/a.py, test_contract: vfs://alpha/test_a.py -->\n" + _BAD_REPLY % ("bogus", "vfs://alpha/a.py")
    branch = _handoff(schema, reply=reply if refused else "", prompt="I ask", failure="Key was refused")
    app = Flask(__name__)
    as_person(app)
    app.register_blueprint(agent_bp.bp)
    reloaded = app.test_client().get("/api/default/agent/messages/ses_web").get_json()["checkpoint"]["pending_handoff"]
    form = "## Yomama Patch Protocol" if schema == "conversational_with_patches" else "Architectural Plan"
    assert all(part in branch["prompt_text"] for part in ("I ask", "t::one", form)), branch["prompt_text"]
    assert ("INVALID TASK KIND FEEDBACK" in branch["prompt_text"]) == refused
    for handed in (branch, *branch["branches"], reloaded, *reloaded["branches"]):
        assert handed["prompt_text"] in answers
        assert handed["compiled_prompt"] == handed["prompt_text"]


def test_a_key_replaced_while_the_turn_runs_stays_out_as_the_new_one_does(workspace, monkeypatch):  # noqa: F811
    new_key = "Hs4NwQe81kZt6RyUb2Xo"

    def protocol(ctx, **_asked):
        with execution_frame(workspace_id="default", origin="cli"):  # the person, meanwhile
            SettingsManager("dev", "default", schema=_SECRET_SCHEMA).set("api_key", new_key)
            sync_vfs_barrier("default")
        return f"## Yomama Patch Protocol\nOld {SECRET}, new {new_key}."

    monkeypatch.setattr(handoff_contract, "resolve_prompt_text", protocol)
    assert f"Old {MARKER}, new {MARKER}." in _handoff("yomama_patch")["prompt_text"]


def test_the_chat_page_hands_over_the_prompt_as_it_got_it():
    """What the page's prompt menu gets, for its Copy, Download and Share, is the branch's own prompt to the character."""
    offered = node("""
const { InSetuAgentHandoffPanel } = await import('/static/extensions/agent/agent_handoff_and_plan.js');
const offered = [], panel = new InSetuAgentHandoffPanel();
Object.defineProperty(panel, 'utils', { value: { getDropdownEntityActions: (type, data) => { if (type === 'text_blob') offered.push(data.textContent); return []; } } });
const branches = ['one', 'two'].map(id => ({ node_id: id, prompt_text: `Prompt ${id}`, compiled_prompt: 'other', system_prompt: 'system', user_message: 'message' }));
Object.assign(panel, { pendingHandoff: { pending_handoff: { ...branches[0], branches } } });
for (const at of [0, 1]) { panel.handoffBranchIdx = at; panel.render(); }
console.log(JSON.stringify(offered));
""")
    assert offered == ["Prompt one", "Prompt two"]


# --- What a person or an outside agent takes to a model ---

def test_a_compiled_context_holds_no_stored_key(conf):
    """Whole blocks are scrubbed, so a key where a large file is split leaves no piece."""
    gather_ctx = gather_bp.get_context("default")
    head = "x" * (1024 - len(SECRET) // 2)
    conf.write_text(KEYED + "\n".join(f"{head[n:]}{SECRET}" for n in range(0, 200, 7)), encoding="utf-8")
    texts = [conf.read_text(encoding="utf-8")]
    packed = gather_ctx.call("gather.pack_selection", items=[{"filepath": FILE}], gather_only=False, wait=True)
    entry = gather_ctx.compile_context("ctx://contexts/split_context.txt", f"Tree {SECRET}\n", texts, [FILE], {"title": "Split"}, max_kb=1)
    sync_vfs_barrier("default")
    chunks = [gather_ctx.vfs.read(uri, is_absolute_artifact=True) for uri in entry["chunks"]]
    assert len(chunks) > 10 and "Tree" in chunks[0]
    pack = gather_ctx.read_compiled_context(packed["base_filename"])
    assert "def connect" in pack and MARKER in pack
    assert piece_in(pack) == "" and [piece_in(chunk) for chunk in chunks] == [""] * len(chunks)


@pytest.mark.parametrize("secret", [SECRET, 'pass"word\\with/quotes'])
@pytest.mark.parametrize("method, params", [
    ("resources/read", {"uri": FILE}),
    ("tools/call", {"name": "fs.fetch", "arguments": {"file": FILE}}),
    ("tools/call", {"name": "fs.git_diff", "arguments": {"file": FILE}}),
])
def test_an_mcp_answer_holds_no_stored_key(conf, method, params, secret):
    SettingsManager("dev", "default", schema=_SECRET_SCHEMA).set("api_key", secret)
    sync_vfs_barrier("default")
    conf.write_text(KEYED.replace(SECRET, secret), encoding="utf-8")
    reply = handle_mcp_jsonrpc(mcp_bp.get_context("default"), {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    said = json.dumps(reply)
    assert "def connect" in said and MARKER in said, said
    assert "with/quotes" not in said and piece_in(said) == ""


# --- What comes back when a call fails ---

@pytest.mark.parametrize("driver, route", [(d, r) for d in ("gemini", "decisions") for r in ("complete", "decide", "chat")] + [("gemini", "transcribe")])
def test_a_failed_call_says_why_without_the_key(workspace, seed_api_llm_profile, driver, route):  # noqa: F811
    seed_api_llm_profile("default", driver=driver)
    tier = "decision" if driver == "decisions" else "standard"
    ask = {"messages": [{"role": "user", "content": "hi"}], "tier": tier, "caller_tag": "test.secrets"}
    with _Provider(driver, error=f"the key {SECRET} was refused"):
        if route == "chat":
            said = _post(llm_bp, "llm/chat/completions", ask)[1]
        elif route == "complete":
            said = _llm("llm.complete", **ask)[1]
        elif route == "decide":
            said = _llm("llm.decide", context="c", questions={"a": "A?"}, caller_tag="test.secrets")[1]
        else:
            said = _llm("llm.transcribe", audio_base64="AAAA")[1]
    assert f"the key {MARKER} was refused" in said
    assert piece_in(said) == ""


def test_a_long_answer_from_the_provider_is_cut_after_it_is_scrubbed(workspace, seed_api_llm_profile):  # noqa: F811
    seed_api_llm_profile("default", driver="gemini")
    page = (f"v1:{'k' * 300} " + "x" * 3600 + f" {SECRET}" + "y" * 9000).encode()  # the first is scrubbed to less, so the rest moves up
    for extra in range(0, 330, 9):  # character 4000 of the answer, and of the scrubbed message, falls before, in and behind the key
        body = b"z" * extra + b" " + page
        with patch("insetu.core.llm.llm_drivers.open_fetch_stream", side_effect=lambda *a, **k: _http_error(body)):
            said = _llm("llm.complete", messages=[{"role": "user", "content": "hi"}], caller_tag="test.secrets")[1]
        assert "xxx" in said and len(said) < 4200
        assert piece_in(said) == ""


def _http_error(body: bytes):
    raise urllib.error.HTTPError("https://gemini.example", 400, "Bad Request", {}, io.BytesIO(body))


# --- The bridge's repairs ---

def _bridge(text: str, origin: str = "ui", **data):
    with execution_frame(workspace_id="default", origin=origin):
        answer = bridge_bp.get_context("default").call("bridge.sync", text=text, wait=True, **{"active_files": [FILE, "vfs://alpha/conf2.py"], "dry_run": False, **data})
    sync_vfs_barrier("default")
    return answer


def test_the_healer_sees_the_marker_and_cannot_write_it_over_the_key(conf, seed_api_llm_profile):
    seed_api_llm_profile("default", driver="anthropic")
    with _Provider("anthropic", replies=[_NEAR]) as provider:
        answer = _bridge(file_patch(FILE, "def sign_in(nowhere):\n    to_be_found()", "X = 1"), repair_mode="ai_assisted", auto_heal=True, max_heal_passes=1)
    assert "def connect" in provider.sent[0] and MARKER in provider.sent[0]
    assert piece_in(provider.sent) == ""
    assert not answer["can_commit"] and MARKER in answer["message"]
    assert conf.read_text(encoding="utf-8") == KEYED


def test_the_copied_repair_prompt_holds_no_stored_key(conf):
    """Copy Repair Prompt goes to a web chat: what it copies passes through insetu's own scrub first, and nothing is copied when that fails."""
    prompt = f"{MARK} FILE: {FILE}\n{KEYED}"
    status, body = _post(bridge_bp, "bridge/scrub_prompt", {"text": prompt})
    assert status == 200 and json.loads(body)["text"] == prompt.replace(SECRET, MARKER)
    copied = node("""
const copied = [], asked = [];
const tel = { patches: [{ cell_id: 'c1', status: 'failed', new_text_helps: true, resolved_file: 'vfs://alpha/a.py', error_message: 'no match' }],
              post_valid_buffers: { 'vfs://alpha/a.py': 'KEY = 1' } };
BridgeStore.setState({ telemetry: tel, cells: [{ id: 'c1', file: 'vfs://alpha/a.py', content: 'old block', active: true }] });
const utils = { copyTextFromPromise: async (make) => { copied.push(await make()); }, copyRawText: async (text) => { copied.push(text); } };
const answers = [{ text: 'scrubbed' }, { error: 'down' }, null];
for (const answer of answers) {
    const api = { postJson: async (path, payload) => { asked.push([path, payload.text]); if (!answer) throw new Error('offline'); return answer; } };
    await BridgeStore.getState().copyWebChatRepairPrompt(api, utils);
}
console.log(JSON.stringify({ copied, asked }));
""")
    assert copied["copied"] == ["scrubbed"]
    assert [path for path, _ in copied["asked"]] == ["bridge/scrub_prompt"] * 3
    assert "KEY = 1" in copied["asked"][0][1] and "old block" in copied["asked"][0][1]


def test_offline_the_repair_prompt_is_not_queued():
    """An answer that comes later is no use, and the text would wait in the browser unscrubbed."""
    out = _page("await assert.rejects(window.inSetu.api.postJson('bridge/scrub_prompt', { text: 'a' }), /offline/i);")
    assert (out["sent"], out["queued"]) == ([], [])


# --- The marker over the key ---

def _keyed(value: str, port: int = 2) -> str:
    return KEYED.replace(SECRET, value).replace("PORT = 1", f"PORT = {port}")


_SEEN = KEYED.replace(SECRET, MARKER)  # the file as a model sees it
_FUNCTION = _SEEN[_SEEN.index("def connect"):_SEEN.index("\n\n\nPORT")]
_KEY_LINE = next(line for line in KEYED.splitlines() if SECRET in line)
_NEAR = file_patch(FILE, _FUNCTION, _FUNCTION.replace("ready", "up"))
_REPLACED = {
    "the whole file": (file_patch(FILE, "", _keyed(MARKER)), {"force": True}),
    "a near match": (_NEAR, {}),
    "an exact match": (file_patch(FILE, "\n".join(KEYED.splitlines()[7:9]), "\n".join(_SEEN.splitlines()[7:9])), {}),
    "an edit of the line": ("\n".join([f"{MARK} FILE: {FILE}", f"{MARK} TEXTEDIT", _KEY_LINE.replace(SECRET, "{{-" + SECRET + "}}{{+" + MARKER + "}}"), ">" * 7 + " REPLACE"]), {}),
    "another file": (directive("DELETE_FILE", FILE=FILE) + "\n\n" + file_patch("vfs://alpha/conf2.py", "", _keyed(MARKER)), {"force": True}),
}


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("how", list(_REPLACED))
def test_a_patch_that_puts_the_marker_over_the_key_is_refused(conf, how, dry_run):
    text, more = _REPLACED[how]
    answer = _bridge(text, dry_run=dry_run, **more)
    assert not answer["can_commit"], answer
    assert conf.read_text(encoding="utf-8") == KEYED and not conf.with_name("conf2.py").exists()
    assert MARKER in answer["message"] and piece_in(answer["message"]) == ""
    assert [p["status"] for p in answer["patches"]] == ["failed"] * len(answer["patches"])


@pytest.mark.parametrize("before, text, after", [
    (KEYED, file_patch(FILE, "PORT = 1", "PORT = 2"), KEYED.replace("PORT = 1", "PORT = 2")),
    (KEYED, file_patch(FILE, "PORT = 1", f'PORT = 1  # "{MARKER}" stands for a key'), KEYED.replace("PORT = 1", f'PORT = 1  # "{MARKER}" stands for a key')),
    (KEYED, file_patch(FILE, _KEY_LINE, _KEY_LINE.replace(f'"{SECRET}"', 'env("KEY")')), KEYED.replace(f'"{SECRET}"', 'env("KEY")')),
    (KEYED, file_patch(FILE, _KEY_LINE, "    session.sign_in()  # [REDACTED_BOOT_TOKEN]"), KEYED.replace(_KEY_LINE, "    session.sign_in()  # [REDACTED_BOOT_TOKEN]")),
    (_keyed(MARKER), file_patch(FILE, "PORT = 2", "PORT = 3"), _keyed(MARKER, 3)),
    (_keyed(MARKER), file_patch(FILE, _KEY_LINE.replace(SECRET, MARKER), _KEY_LINE), _keyed(SECRET)),
])
def test_other_patches_to_such_a_file_go_in(conf, before, text, after):
    """A change beside the key, words about the marker, taking the key out, and putting it back."""
    conf.write_text(before, encoding="utf-8")
    answer = _bridge(text)
    assert answer["can_commit"], answer
    assert conf.read_text(encoding="utf-8") == after


def test_only_the_files_that_take_the_marker_are_named(conf):
    """A marker that only moves along with its file isn't written over anything, and a file changed beside it isn't at fault."""
    noted = conf.with_name("notes.md")
    noted.write_text(f"{MARKER} stands for a key\n", encoding="utf-8")
    force_topology_scan("default")
    notes, moved = "vfs://alpha/notes.md", "vfs://alpha/moved.md"
    more = {"active_files": [FILE, notes, moved, "vfs://alpha/new.py"]}
    refused = _bridge(_NEAR + "\n" + file_patch(notes, f"{MARKER} stands for a key", f"{MARKER} is for a key"), **more)
    assert refused["message"].count("vfs://") == 1 and FILE in refused["message"]
    move = directive("MOVE_FILE", FROM=notes, TO=moved)
    answer = _bridge(move + "\n" + file_patch(FILE, _KEY_LINE, "    session.sign_in()"), **more)
    assert answer["can_commit"], answer
    assert SECRET not in conf.read_text(encoding="utf-8") and MARKER in conf.with_name("moved.md").read_text(encoding="utf-8")


def test_a_refused_patch_to_a_protected_file_waits_for_no_one(conf):
    kept = conf.with_name("conftest.py")
    kept.write_text(KEYED, encoding="utf-8")
    answer = _bridge(_NEAR.replace("conf.py", "conftest.py"), active_files=["vfs://alpha/conftest.py"], dry_run=True)
    assert [p["status"] for p in answer["patches"]] == ["failed"] and MARKER in answer["message"]
    assert "protected_needs_confirmation" not in answer["patches"][0]["flags"]


def test_an_earlier_refusal_keeps_its_own_reason(conf):
    """A machine with no session of a person's hears that, not what the file holds."""
    answer = _bridge(_NEAR, origin="agent")
    assert not answer["can_commit"] and "agent session" in answer["message"] and MARKER not in answer["message"]


def test_one_of_two_copies_of_the_key_is_enough(conf):
    twice = KEYED + f'SPARE = "{SECRET}"\n'
    conf.write_text(twice, encoding="utf-8")
    assert not _bridge(file_patch(FILE, f'SPARE = "{SECRET}"', f'SPARE = "{MARKER}"'))["can_commit"]
    assert conf.read_text(encoding="utf-8") == twice


@pytest.mark.parametrize("before, marker", [
    ("t = 'made-up-boot-token'\n", "[REDACTED_BOOT_TOKEN]"),
    (f"c = 'v1:{'a' * 40}'\n", "[REDACTED_FERNET_CIPHERTEXT]"),
])
def test_the_other_markers_are_held_back_the_same_way(conf, before, marker, monkeypatch):
    """Encrypted values and the session's own token are hidden from a model as stored keys are."""
    monkeypatch.setenv("INSETU_BOOT_TOKEN", "made-up-boot-token")
    conf.write_text(before, encoding="utf-8")
    shown = security_io.scrub_outbound_secrets(before, [SECRET])
    assert marker in shown
    answer = _bridge(file_patch(FILE, "", shown + "x = 1\n"), force=True)
    assert not answer["can_commit"] and marker in answer["message"]
    assert conf.read_text(encoding="utf-8") == before


def _save(content: str, **more):
    status, body = _post(fs_bp, "fs/save", {"filepath": FILE, "content": content, **more})
    return status, body


@pytest.mark.parametrize("based", [True, False])
def test_a_save_that_puts_the_marker_over_the_key_is_refused(conf, based):
    base = {"base_hash": bridge_bp.get_context("default").vfs.compute_sha256(KEYED)} if based else {}
    status, body = _save(_keyed(MARKER), **base)
    assert status == 403 and MARKER in body and piece_in(body) == ""
    assert conf.read_text(encoding="utf-8") == KEYED


def test_a_refused_autosave_is_shown():
    """The editor saves while the person types; without a word they would lose what they type next."""
    out = _page("""
net.up = navigator.onLine = true; App.setState({ isOffline: false });
server = () => [403, { error: 'marker over a key' }];
const shown = [], path = 'vfs://alpha/a.md', Fs = window.inSetu.stores.Fs;
globalThis.alert = window.alert = () => {};
window.inSetu.ui.setGlobalStatus = (text) => shown.push(text);
Fs.setState({ activeBuffers: { [path]: { filename: path, isFS: true, content: 'b', originalContent: 'a', baseHash: 'h', docRevision: 1 } } });
await window.inSetu.ui.saveBufferFile(path, true);
const buffer = Fs.getState().activeBuffers[path];
await window.inSetu.ui.saveBufferFile(path);  // by hand: that one shows its reason itself
toasts.push([shown, buffer.content, buffer.originalContent]);""")
    shown, content, original = out["toasts"][-1]
    assert [text for text in shown if "marker over a key" in text] == [
        "❌ Not saved: marker over a key", "Error: marker over a key"]
    assert (content, original) == ("b", "a"), "what they typed stays, unsaved"


def test_a_merged_save_is_judged_by_what_it_would_write(conf):
    """The file changed meanwhile: the merge would bring in the marker."""
    base = KEYED + "A = 1\nB = 1\nC = 1\n"
    conf.write_text(base.replace("C = 1", "C = 2"), encoding="utf-8")
    ctx = bridge_bp.get_context("default")
    status, body = _save(base.replace(SECRET, MARKER), base_hash=ctx.vfs.compute_sha256(base), base_content=base)
    assert status == 403 and MARKER in body
    assert conf.read_text(encoding="utf-8") == base.replace("C = 1", "C = 2")


def test_a_save_begun_before_the_key_went_in_keeps_the_key(conf):
    """The editor still holds the marker; the key was put in meanwhile, and the merge keeps it."""
    base = _SEEN + "\n\n# end\n"
    conf.write_text(base.replace(MARKER, SECRET), encoding="utf-8")
    ctx = bridge_bp.get_context("default")
    status, body = _save(base.replace("# end", "# the end"), base_hash=ctx.vfs.compute_sha256(base), base_content=base)
    assert status == 200, body
    assert conf.read_text(encoding="utf-8") == base.replace(MARKER, SECRET).replace("# end", "# the end")


@pytest.mark.parametrize("content", [_keyed(SECRET), KEYED + f"# {MARKER}\n", "HOST = 1\n"])
def test_other_saves_of_such_a_file_go_in(conf, content):
    status, body = _save(content)
    assert status == 200, body
    assert conf.read_text(encoding="utf-8") == content
