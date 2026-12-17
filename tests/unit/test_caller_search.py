"""Tests for Item 7: deterministic read-only exact caller search (gather.caller_search) and Round 1 hardening."""

import ast
import json
from pathlib import Path
from unittest.mock import patch

from flask import Flask
import pytest

from insetu.core.fs.engine_fs import fs_bp
from insetu.core.gather import caller_search as caller_search_mod
from insetu.core.gather.engine_gather import gather_bp
from insetu.core.sdk import execution_frame, is_read_only_safe_capability, is_routine_banned_capability
from insetu.core.topology.engine_topology import force_topology_scan, get_topology_files_for_repo
from tests.unit.person_entry import as_person
from tests.unit.workspace_fixtures import build_test_workspace


def _build_vendor_excluded_workspace(tmp_path):
    return build_test_workspace(
        tmp_path,
        target_repos=[
            {
                "repo_dir": "alpha",
                "title": "Alpha",
                "exts": [".py", ".md", ".js", ".yaml"],
                "repo_ignore_patterns": ["vendor/", "/static/vendor/"],
            },
            {
                "repo_dir": "beta",
                "title": "Beta",
                "exts": [".py", ".md"],
            },
        ],
    )


# --- Guards (split from 1b test per I-23) ---

def test_caller_search_separators_repos_and_vendored_ordering(tmp_path):
    """Guard: separator normalization, repo scoping, non-vendored-before-vendored ordering, 0-hit term, and read-only safety."""
    ws, teardown = _build_vendor_excluded_workspace(tmp_path)
    try:
        with execution_frame(workspace_id="default", origin="cli"):
            alpha = ws["repos"]["alpha"]
            beta = ws["repos"]["beta"]
            (alpha / "src").mkdir(parents=True, exist_ok=True)
            (alpha / "static" / "vendor" / "pkg").mkdir(parents=True, exist_ok=True)

            (alpha / "src" / "a_caller.py").write_text(
                'ctx.call("bridge.test", x=1)\n'
                'route = "bridge/test"\n'
                'from mod import bridge_test\n'
                'secret_line = "bridge.test sk-topsecret-999"\n',
                encoding="utf-8",
            )
            (alpha / "src" / "routine.yaml").write_text("capability: bridge.test\n", encoding="utf-8")
            (alpha / "static" / "vendor" / "pkg" / "vendored.js").write_text('const url = "bridge/test";\n', encoding="utf-8")
            (beta / "b_caller.py").write_text('x = "bridge_test"\n', encoding="utf-8")

            force_topology_scan("default")
            assert not any("/vendor/" in u for u in get_topology_files_for_repo("default", "alpha"))
            assert is_read_only_safe_capability("gather.caller_search") is True
            assert is_routine_banned_capability("gather.caller_search") is False

            ctx = gather_bp.get_context("default")
            with patch("insetu.core.system.security_io.collect_workspace_secrets", return_value=["sk-topsecret-999"]):
                res = ctx.call("gather.caller_search", terms=["bridge.test", "no_such_symbol_zzz"], repos=["alpha"])

            by_term = {r["term"]: r for r in res["results"]}
            bt = by_term["bridge.test"]
            assert (bt["total_count"], bt["returned_count"], bt["remaining_count"], bt["truncated"]) == (6, 6, 0, False)
            assert [h["vendored"] for h in bt["hits"]] == [False, False, False, False, False, True]
            assert bt["hits"][-1]["path"] == "vfs://alpha/static/vendor/pkg/vendored.js"
            assert not any("vfs://beta/" in h["path"] for h in bt["hits"])
            assert not any("sk-topsecret-999" in h["text"] for h in bt["hits"])

            zero = by_term["no_such_symbol_zzz"]
            assert (zero["total_count"], zero["returned_count"], zero["remaining_count"], zero["hits"]) == (0, 0, 0, [])
    finally:
        teardown()


def test_caller_search_token_budget_trimming_and_offset_paging(agent_workspace):
    """Guard: over-budget calls trim largest terms while keeping small terms whole, and offset paging returns the rest."""
    alpha = agent_workspace["repo"]
    noisy_lines = "\n".join(f"call_noisy_handle_{i:03d} = noisy_handle({i}) # padding text to consume tokens" for i in range(60))
    (alpha / "noisy.py").write_text(noisy_lines + "\n", encoding="utf-8")
    (alpha / "rare.py").write_text("rare_handle_xyz = 1\n", encoding="utf-8")
    force_topology_scan("default")

    ctx = gather_bp.get_context("default")
    res_trimmed = ctx.call("gather.caller_search", terms=["noisy_handle", "rare_handle_xyz"], repos=["alpha"], token_budget=250)
    by_term = {r["term"]: r for r in res_trimmed["results"]}
    assert by_term["rare_handle_xyz"]["returned_count"] == 1
    assert by_term["rare_handle_xyz"]["remaining_count"] == 0
    noisy_r = by_term["noisy_handle"]
    assert noisy_r["total_count"] == 60
    assert 0 < noisy_r["returned_count"] < 60
    assert noisy_r["remaining_count"] == 60 - noisy_r["returned_count"]
    assert noisy_r["truncated"] is True

    first_lines = [h["line"] for h in noisy_r["hits"]]
    res_page2 = ctx.call(
        "gather.caller_search",
        terms=["noisy_handle"],
        repos=["alpha"],
        token_budget=5000,
        offsets={"noisy_handle": noisy_r["returned_count"]},
    )
    page2 = res_page2["results"][0]
    second_lines = [h["line"] for h in page2["hits"]]
    assert len(first_lines) + len(second_lines) == 60
    assert set(first_lines).isdisjoint(set(second_lines))
    assert page2["remaining_count"] == 0


def test_caller_search_default_budget_uses_catalog_and_200k_fallback(agent_workspace, seed_api_llm_profile):
    """Guard (I-23 / I-20): default token_budget uses 5% of context_length returned by llm.resolve_target (backed by model_catalog.json), falling back to 10,000 (5% of 200,000)."""
    (agent_workspace["repo"] / "a.py").write_text("foo_target = 1\n", encoding="utf-8")
    force_topology_scan("default")
    ctx = gather_bp.get_context("default")

    res_default = ctx.call("gather.caller_search", terms=["foo_target"], repos=["alpha"])
    assert res_default["token_budget"] == 10000

    # 1. Verify llm.resolve_target itself exposes context_length from model_catalog.json
    seed_api_llm_profile()
    resolved_default = ctx.call("llm.resolve_target", tier="thinking")
    assert resolved_default.get("context_length") == 200000
    cat_dir = agent_workspace["control"] / "cache" / "llm"
    cat_dir.mkdir(parents=True, exist_ok=True)
    (cat_dir / "model_catalog.json").write_text(
        json.dumps({"models": [{"id": resolved_default["model"], "context_length": 400000}]}),
        encoding="utf-8",
    )
    resolved_big = ctx.call("llm.resolve_target", tier="thinking")
    assert resolved_big.get("context_length") == 400000

    # 2. Verify caller_search uses context_length from llm.resolve_target (5% of 400,000 = 20,000)
    with patch.object(
        type(ctx),
        "call",
        side_effect=lambda cap, **kw: {"model": "custom-big-model", "context_length": 400000} if cap == "llm.resolve_target" else None,
    ):
        res_cat = caller_search_mod.execute_caller_search(ctx, terms=["foo_target"], repos=["alpha"])
    assert res_cat["token_budget"] == 20000


def test_fs_search_unchanged(agent_workspace):
    """Guard (I-23): Existing fs.search (fuzzy, .md only) finds doc.md and excludes code.py."""
    (agent_workspace["repo"] / "doc.md").write_text("Alpha needle phrase here.\n", encoding="utf-8")
    (agent_workspace["repo"] / "code.py").write_text("needle = 1\n", encoding="utf-8")
    force_topology_scan("default")
    g_ctx = gather_bp.get_context("default")
    g_ctx.save_manifest(
        {"ctx://contexts/alpha_context.txt": {"files": ["vfs://alpha/doc.md", "vfs://alpha/code.py"], "meta": {"domain": "vfs"}}},
        is_full_compile=False,
    )
    ctx = fs_bp.get_context("default")
    res = ctx.call("fs.search", q="needle", wait=True)
    paths = [r["path"] for r in res["results"]]
    assert "vfs://alpha/doc.md" in paths
    assert "vfs://alpha/code.py" not in paths


# --- Round 1 Fail-First Tests (I-11, I-10, I-13, I-9, I-34, I-12) ---

def test_caller_search_reads_vendored_through_vfs_and_no_raw_fallback(tmp_path):
    """I-11: Vendored files are read through ctx.vfs.read (seeing VFS overlay content), and when ctx.vfs.read returns None there is no raw disk fallback."""
    ws, teardown = _build_vendor_excluded_workspace(tmp_path)
    try:
        with execution_frame(workspace_id="default", origin="cli"):
            alpha = ws["repos"]["alpha"]
            (alpha / "src").mkdir(parents=True, exist_ok=True)
            (alpha / "static" / "vendor" / "pkg").mkdir(parents=True, exist_ok=True)
            (alpha / "src" / "app.py").write_text("tracked_needle = 1\n", encoding="utf-8")
            (alpha / "static" / "vendor" / "pkg" / "lib.js").write_text("const disk_only = 1;\n", encoding="utf-8")
            force_topology_scan("default")

            ctx = gather_bp.get_context("default")
            assert "disk_only" in (ctx.vfs.read("vfs://alpha/static/vendor/pkg/lib.js") or "")

            orig_read = ctx.vfs.read

            def _overlay_read(uri, *a, **kw):
                if uri == "vfs://alpha/static/vendor/pkg/lib.js":
                    return "const overlay_vendor_token = 1;\n"
                return orig_read(uri, *a, **kw)

            with patch.object(ctx.vfs, "read", side_effect=_overlay_read):
                res_ov = caller_search_mod.execute_caller_search(ctx, terms=["overlay_vendor_token"], repos=["alpha"])
            assert res_ov["results"][0]["total_count"] == 1
            assert res_ov["results"][0]["hits"][0]["vendored"] is True

            with patch.object(ctx.vfs, "read", return_value=None):
                res_none = caller_search_mod.execute_caller_search(ctx, terms=["tracked_needle", "disk_only"], repos=["alpha"])
            assert all(r["total_count"] == 0 for r in res_none["results"]), f"Must not fall back to raw disk when vfs.read returns None: {res_none}"
    finally:
        teardown()


def test_caller_search_caps_tracked_vendored_file_size_before_vfs_read(agent_workspace):
    """I-11: Oversized vendored files tracked in topology_ledger are skipped by stat size check before calling ctx.vfs.read."""
    alpha = agent_workspace["repo"]
    (alpha / "vendor" / "big").mkdir(parents=True, exist_ok=True)
    big_file = alpha / "vendor" / "big" / "huge.py"
    big_file.write_text("huge_vendor_needle = 1\n" + ("x" * 2048), encoding="utf-8")
    force_topology_scan("default")

    tracked = get_topology_files_for_repo("default", "alpha")
    assert "vfs://alpha/vendor/big/huge.py" in tracked, f"Test setup error: vendor/big/huge.py must be tracked in topology_ledger: {tracked}"

    ctx = gather_bp.get_context("default")
    read_uris = []
    orig_read = ctx.vfs.read

    def _spy_read(uri, *a, **kw):
        read_uris.append(uri)
        return orig_read(uri, *a, **kw)

    with patch.object(caller_search_mod, "_MAX_VENDOR_FILE_BYTES", 512), \
            patch.object(ctx.vfs, "read", side_effect=_spy_read):
        res = caller_search_mod.execute_caller_search(ctx, terms=["huge_vendor_needle"], repos=["alpha"])
    assert res["results"][0]["total_count"] == 0
    assert "vfs://alpha/vendor/big/huge.py" not in read_uris, "Oversized tracked vendored file must be skipped before calling ctx.vfs.read"


def test_caller_search_vendor_walk_respects_gitignore_while_keeping_non_ignored_vendored(tmp_path):
    """I-10: Vendor walk applies .gitignore rules (skipping gitignored files inside vendor/) while still finding non-gitignored vendored files excluded by topology."""
    ws, teardown = _build_vendor_excluded_workspace(tmp_path)
    try:
        with execution_frame(workspace_id="default", origin="cli"):
            alpha = ws["repos"]["alpha"]
            (alpha / ".gitignore").write_text("*.min.js\nstatic/vendor/ignored_dir/\n", encoding="utf-8")
            (alpha / "static" / "vendor" / "pkg").mkdir(parents=True, exist_ok=True)
            (alpha / "static" / "vendor" / "ignored_dir").mkdir(parents=True, exist_ok=True)

            (alpha / "static" / "vendor" / "pkg" / "vendored.js").write_text("const target_sym = 1;\n", encoding="utf-8")
            (alpha / "static" / "vendor" / "pkg" / "bundle.min.js").write_text("const target_sym = 2;\n", encoding="utf-8")
            (alpha / "static" / "vendor" / "ignored_dir" / "gen.js").write_text("const target_sym = 3;\n", encoding="utf-8")
            force_topology_scan("default")

            ctx = gather_bp.get_context("default")
            res = ctx.call("gather.caller_search", terms=["target_sym"], repos=["alpha"])
            hits = res["results"][0]["hits"]
            paths = [h["path"] for h in hits]
            assert paths == ["vfs://alpha/static/vendor/pkg/vendored.js"], f"Expected only non-gitignored vendored file, got {paths}"
            assert hits[0]["vendored"] is True
    finally:
        teardown()


def test_caller_search_applies_git_info_exclude_for_machine_callers_too(tmp_path):
    """#145 (Opus, check 1): the vendor walk read .git/info/exclude through the VFS as the caller, so once machines
    can't read .git/ the exclude rules silently dropped for every machine caller. It reads them as the host's own
    upkeep: only the patterns are used, never returned."""
    ws, teardown = _build_vendor_excluded_workspace(tmp_path)
    try:
        alpha = ws["repos"]["alpha"]
        (alpha / ".git" / "info").mkdir(parents=True, exist_ok=True)
        (alpha / ".git" / "info" / "exclude").write_text("static/vendor/private/\n", encoding="utf-8")
        (alpha / "static" / "vendor" / "pkg").mkdir(parents=True, exist_ok=True)
        (alpha / "static" / "vendor" / "private").mkdir(parents=True, exist_ok=True)
        (alpha / "static" / "vendor" / "pkg" / "vendored.js").write_text("const target_sym = 1;\n", encoding="utf-8")
        (alpha / "static" / "vendor" / "private" / "secret.js").write_text("const target_sym = 2;\n", encoding="utf-8")
        with execution_frame(workspace_id="default", origin="cli"):
            force_topology_scan("default")
        for origin in ("cli", "agent", "mcp", "routine"):
            with execution_frame(workspace_id="default", origin=origin):
                res = gather_bp.get_context("default").call("gather.caller_search", terms=["target_sym"], repos=["alpha"])
            paths = [h["path"] for h in res["results"][0]["hits"]]
            assert paths == ["vfs://alpha/static/vendor/pkg/vendored.js"], f"{origin}: {paths}"
    finally:
        teardown()


def test_caller_search_marks_mixed_case_vendor_dir_consistently(agent_workspace):
    """I-13: Vendored detection is case-consistent across walk and tracked files (e.g. Vendor/pkg/lib.py is marked vendored=True)."""
    alpha = agent_workspace["repo"]
    (alpha / "Vendor" / "pkg").mkdir(parents=True, exist_ok=True)
    (alpha / "Vendor" / "pkg" / "lib.py").write_text("mixed_case_vendor_sym = 1\n", encoding="utf-8")
    force_topology_scan("default")

    ctx = gather_bp.get_context("default")
    res = ctx.call("gather.caller_search", terms=["mixed_case_vendor_sym"], repos=["alpha"])
    hits = res["results"][0]["hits"]
    assert len(hits) == 1
    assert hits[0]["vendored"] is True, f"Mixed-case Vendor/ path must be marked vendored=True: {hits[0]}"


def test_caller_search_scrubs_secret_crossing_preview_boundary(agent_workspace):
    """I-9: Secrets crossing column 240 are scrubbed from the full line before preview truncation so no prefix leaks."""
    alpha = agent_workspace["repo"]
    secret_val = "sk-crossboundary-secret-9999"
    long_line = f"needle_here = {'a' * 215} {secret_val} tail"
    (alpha / "sec.py").write_text(long_line + "\n", encoding="utf-8")
    force_topology_scan("default")

    ctx = gather_bp.get_context("default")
    with patch("insetu.core.system.security_io.collect_workspace_secrets", return_value=[secret_val]):
        res = ctx.call("gather.caller_search", terms=["needle_here"], repos=["alpha"])
    hit_text = res["results"][0]["hits"][0]["text"]
    assert "sk-cr" not in hit_text, f"Secret prefix leaked across 240-char truncation boundary: {hit_text}"


def test_caller_search_preview_window_includes_match_past_col_240(agent_workspace):
    """I-34: On a long/minified line where the match is past column 240, the 240-char preview window centers on the match."""
    alpha = agent_workspace["repo"]
    minified = ("x" * 400) + ' bridge_test("ok") ' + ("y" * 200)
    (alpha / "mini.py").write_text(minified + "\n", encoding="utf-8")
    force_topology_scan("default")

    ctx = gather_bp.get_context("default")
    res = ctx.call("gather.caller_search", terms=["bridge.test"], repos=["alpha"])
    hit_text = res["results"][0]["hits"][0]["text"]
    assert "bridge_test" in hit_text, f"Match past column 240 was omitted from preview: {hit_text}"
    assert len(hit_text) <= 240


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"terms": ""},
        {"terms": ["a"], "repos": "alpha"},
        {"terms": ["a"], "repos": []},
        {"terms": ["a"], "repos": [""]},
        {"terms": ["a"], "repos": ["no_such_repo_xyz"]},
        {"terms": ["a"], "offset": "abc"},
        {"terms": ["a"], "offsets": "bad"},
        {"terms": ["a"], "offsets": {"a": "abc"}},
        {"terms": ["a"], "token_budget": "abc"},
        {"terms": ["a"], "token_budget": 0},
        {"terms": ["a"], "token_budget": -5},
        {"terms": [f"term_{i}" for i in range(60)]},
    ],
)
def test_caller_search_input_validation_returns_400(agent_workspace, bad_payload):
    """I-12: Invalid terms, repos, offset, offsets, token_budget, or over-cap term count return HTTP 400 (never 500 or silent fallback)."""
    app = as_person(Flask(__name__))
    app.register_blueprint(gather_bp.bp)
    client = app.test_client()
    resp = client.post("/api/default/gather/caller_search", json=bad_payload)
    assert resp.status_code == 400, f"Expected 400 for {bad_payload}, got {resp.status_code}: {resp.get_json()}"


def test_caller_search_budget_below_one_hit_still_advances_paging(agent_workspace):
    """I-12: A token_budget smaller than a single hit still returns 1 hit so offset paging always advances."""
    alpha = agent_workspace["repo"]
    (alpha / "two.py").write_text(
        "single_hit_sym = 'first line with enough characters to exceed one token'\n"
        "single_hit_sym = 'second line with enough characters to exceed one token'\n",
        encoding="utf-8",
    )
    force_topology_scan("default")

    ctx = gather_bp.get_context("default")
    res = ctx.call("gather.caller_search", terms=["single_hit_sym"], repos=["alpha"], token_budget=1)
    r0 = res["results"][0]
    assert r0["total_count"] == 2
    assert r0["returned_count"] == 1, f"Budget below one hit must still return 1 hit to advance paging: {r0}"
    assert r0["remaining_count"] == 1
    assert r0["truncated"] is True


def test_caller_search_has_no_llm_module_imports():
    """I-20 dependency fix: gather does not declare llm in __depends__, so caller_search.py must not import insetu.core.llm.* or read llm's model_catalog.json."""
    src = Path(caller_search_mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    llm_imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("insetu.core.llm"):
            llm_imports.append(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("insetu.core.llm"):
                    llm_imports.append(alias.name)
    assert llm_imports == [], f"caller_search.py must not import insetu.core.llm.*: {llm_imports}"
    assert "model_catalog.json" not in src, "caller_search.py must read context_length from llm.resolve_target, not llm's cache file"


def test_caller_search_does_not_act_as_secret_oracle(agent_workspace):
    """Item 4: A line counts only if it still matches after secret scrubbing so searching for a secret confirms nothing."""
    secret_val = "sk-oracle-secret-99999"
    (agent_workspace["repo"] / "cfg.py").write_text(f'API_KEY_MARKER = "{secret_val}"\n', encoding="utf-8")
    force_topology_scan("default")

    ctx = gather_bp.get_context("default")
    with patch("insetu.core.system.security_io.collect_workspace_secrets", return_value=[secret_val]):
        res = ctx.call("gather.caller_search", terms=[secret_val, "API_KEY_MARKER"], repos=["alpha"])
    by_term = {r["term"]: r for r in res["results"]}
    assert by_term[secret_val]["total_count"] == 0 and by_term[secret_val]["hits"] == [], (
        f"Searching for a workspace secret must return 0 hits, got {by_term[secret_val]}"
    )
    assert by_term["API_KEY_MARKER"]["total_count"] == 1
    assert secret_val not in by_term["API_KEY_MARKER"]["hits"][0]["text"]
