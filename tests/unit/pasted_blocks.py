"""Shared by the tests of pasted blocks: a workspace to ask about, the blocks, and the pack that comes back."""

import json
import re

from flask import Flask

from insetu.core.agent.engine_agent import agent_bp
from insetu.core.agent.session_ledger import get_session_row
from insetu.core.cartographer import cartographer as _cartographer  # noqa: F401  registers cartographer.extract
from insetu.core.gather.engine_gather import gather_bp
from insetu.core.topology.engine_topology import force_topology_scan
from .person_entry import as_person
from .workspace_fixtures import build_test_workspace, seed_chat_session

OPEN, CLOSE = "<" * 7, ">" * 7 + " EXECUTE"

SHOP = '''"""Shop."""

# Highest price we accept.
LIMIT = {
    "max_price": 10,
}


def first(x):
    return "BODY_FIRST"


@staticmethod
def second(x):
    def inner():
        return "BODY_INNER shared_key"
    return inner()


class Till:
    drawer = "CLASS_BODY shared_key"

    def open(self):
        return "BODY_TILL_OPEN"

    def close(self):
        return "BODY_TILL_CLOSE shared_key"
'''

GUIDE = """# Guide

Intro text about shared_key.

## 1. House rules first

TEXT_HOUSE

## Rules

TEXT_RULES

### 9.4 Files and the Recovery Path

TEXT_NINE_FOUR shared_key

## Last

TEXT_LAST
"""


def build_shop(tmp_path):
    """Two repositories, alpha and beta. Returns (workspace, teardown)."""
    ws, teardown = build_test_workspace(tmp_path, target_repos=[
        {"repo_dir": "alpha", "title": "Alpha", "exts": [".py", ".md", ".js", ".yaml", ".rs"]},
        {"repo_dir": "beta", "title": "Beta", "exts": [".py", ".md"]},
    ])
    for path, text in {
        "shop.py": SHOP,
        "docs/guide.md": GUIDE,
        "prices.yaml": "apple: 1\npear: 2\n",
        "CODE_INDEX.md": "alpha/\n├── shop.py # INDEX_LINE shared_key\n",
    }.items():
        write(ws, path, text)
    write(ws, "other.py", 'def far():\n    return "BODY_FAR shared_key"\n', repo="beta")
    return ws, teardown


def write(ws, path, text, repo="alpha"):
    target = ws["repos"][repo] / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def add(ws, files):
    """Writes files into alpha and lets the workspace see them."""
    for path, text in files.items():
        write(ws, path, text)
    force_topology_scan("default")


def client():
    app = as_person(Flask(__name__))
    app.register_blueprint(gather_bp.bp)
    app.register_blueprint(agent_bp.bp)
    return app.test_client()


def block(kind, *lines):
    return f"{OPEN} {kind}\n" + "\n".join(lines) + f"\n{CLOSE}\n"


def query(*lines):
    return block("QUERY_CONTEXT", *lines)


def search(*terms):
    return block("TEXT_SEARCH", *terms)


def text_of(quickpack):
    ctx = gather_bp.get_context("default")
    ctx.sync_vfs_barrier()
    return "".join(ctx.vfs.read(c) or "" for c in quickpack["chunks"])


def ask(text, **extra):
    return client().post("/api/default/gather/context/query", json={"raw_text": text, "compile_quickpack": True, **extra})


def pack(text, **extra):
    """What the Bridge tab's paste gets back: the pack's record and its text."""
    resp = ask(text, **extra)
    body = resp.get_json()
    assert resp.status_code == 200 and body.get("quickpack"), f"no pack came back: {resp.status_code} {body}"
    return body["quickpack"], text_of(body["quickpack"])


def notes(text):
    """The lines above the first part, without the tree of files sent."""
    return [ln for ln in text.split(">>>NEW FILE", 1)[0].splitlines() if "── " not in ln]


def sent(text):
    """The parts a pack holds, as `path#name`, without the repository."""
    return re.findall(r">>>NEW FILE :: vfs://alpha/(.+?) \| ", text)


def hits(text):
    """path or path#name -> the numbered lines under it."""
    out, key = {}, None
    for ln in text.splitlines():
        m = re.match(r"(vfs://\S+?\.(?:py|md|js|yaml|rs)(?:#.+?)?)(?: \([^()]*\))*$", ln)
        if m:
            key = m.group(1)
        elif key and re.match(r"  \d+( DEFINED)?: ", ln):
            out.setdefault(key, []).append(ln.strip())
        elif not ln.startswith("  "):
            key = None
    return out


def paste_in_agent_chat(raw_text, **extra):
    """Pastes a reply while a turn waits for its answer. Returns (the answer, whether the turn still waits)."""
    ctx = agent_bp.get_context("default")
    seed_chat_session(ctx, "ses_paste", checkpoint_json=json.dumps({"status": "paused_for_user"}))
    out = client().post("/api/default/agent/ingest_reply", json={
        "session_id": "ses_paste", "role": "assistant", "raw_text": raw_text, **extra}).get_json()
    return out, "paused_for_user" in (get_session_row(ctx, "ses_paste")["checkpoint_json"] or "")
