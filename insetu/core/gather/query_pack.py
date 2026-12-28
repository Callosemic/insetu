"""Standalone web-chat Quickpack compiler for pasted QUERY_CONTEXT slices and TEXT_SEARCH results."""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from insetu.core.agent.schemas import extract_query_context_blocks, extract_text_search_terms
from insetu.core.gather.context_assemble import (
    compile_ephemeral_quickpack,
    new_quickpack_uri,
    project_resource_lens,
    readable_by_query,
)
from insetu.core.gather.text_search import compile_term_regex, execute_text_search
from insetu.core.gather.rag_proximity import clamp_rag_files_to_topology, describe_unresolved_rag_path
from insetu.core.languages import get_language_provider, normalize_symbol_query
from insetu.core.languages.markdown import MarkdownLanguageProvider
from insetu.core.sdk import InSetuURI
from insetu.core.system import security_io
from insetu.core.utils_core import generate_ascii_tree, get_sister_repos

_MAX_QUERY_ENTRIES = 50
_MAX_SEARCH_TERMS = 50
_MAX_MULTI_MATCH_LINES = 300
_WEB_CHAT_WINDOW_TOKENS = 200000
_SEARCH_LINES_TOKEN_BUDGET = int(_WEB_CHAT_WINDOW_TOKENS * 0.05)  # 10,000 tokens
_SEARCH_SOURCE_TOKEN_BUDGET = _SEARCH_LINES_TOKEN_BUDGET * 2      # 20,000 tokens (~80 KB)

_URI_START_RE = re.compile(r'(?:vfs|ctx)://')
_TOP_ASSIGN_RE = re.compile(r'^([A-Za-z_$][A-Za-z0-9_$]*(?:[ \t]*,[ \t]*[A-Za-z_$][A-Za-z0-9_$]*)*)[ \t]*(?::[^=\n]+)?=(?!=)')


def _strip_outer_pair(s: str) -> str:
    """Strips a single matching pair of outer quotes or backticks without trimming unmatched trailing marks."""
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("`", "'", '"'):
        return s[1:-1].strip()
    return s


def _split_line_uri_segments(line: str) -> List[str]:
    """Finds every vfs:///ctx:// URI segment anywhere on a line; wrapped paths end at their closing quote/backtick while preserving paired marks inside `#headings`."""
    segs: List[str] = []
    i, n = 0, len(line)
    while i < n:
        m = _URI_START_RE.search(line, i)
        if not m:
            break
        u_pos = m.start()
        wrapped_by = (
            line[u_pos - 1]
            if (u_pos > 0 and line[u_pos - 1] in ("`", "'", '"') and (u_pos == 1 or line[u_pos - 2].isspace() or line[u_pos - 2] in ",;:("))
            else ""
        )
        start_pos = u_pos - 1 if wrapped_by else u_pos
        j = m.end()
        seen_hash = False
        in_inner = False
        end_pos = n
        while j < n:
            ch = line[j]
            if wrapped_by:
                if ch == "#" and not seen_hash and j > u_pos and not line[j - 1].isspace():
                    seen_hash = True
                elif ch == wrapped_by:
                    if in_inner:
                        in_inner = False
                    elif seen_hash and j + 1 < n and not line[j + 1].isspace() and line[j + 1] not in ",;).":
                        first_close = line.find(wrapped_by, j + 1)
                        if first_close != -1 and line.find(wrapped_by, first_close + 1) != -1:
                            in_inner = True
                        else:
                            end_pos = j + 1
                            break
                    else:
                        end_pos = j + 1
                        break
            else:
                if not in_inner and _URI_START_RE.match(line, j):
                    end_pos = j - 1 if (j > start_pos and line[j - 1] in ("`", "'", '"') and (j == 1 or line[j - 2].isspace() or line[j - 2] in ",;:(")) else j
                    break
                if ch == "#" and not seen_hash and j > u_pos and not line[j - 1].isspace():
                    seen_hash = True
                elif ch == "`" and seen_hash:
                    in_inner = not in_inner
            j += 1
        seg = line[start_pos:end_pos].strip().rstrip(",;").strip()
        if seg:
            segs.append(seg)
        i = end_pos
    if not segs:
        s = line.strip().rstrip(",;").strip()
        return [s] if s else []
    return segs


def _parse_path_and_symbol(segment: str) -> Tuple[str, Optional[str]]:
    """Parses `path#symbol` where `#symbol` sits directly against the path; `path # remark` returns `(path, None)`."""
    s = _strip_outer_pair(segment.strip().rstrip(",;").strip())
    m = re.match(r'^((?:vfs|ctx)://[^\s#,;]+|[^\s#,;]+)(.*)$', s)
    if not m:
        return s, None
    path_part = m.group(1).strip()
    rest = m.group(2)
    if rest.startswith("#") and len(rest) > 1 and not rest[1].isspace():
        return path_part, rest[1:].strip()
    return path_part, None


def _extract_query_lines_from_blocks(raw_blocks: List[str]) -> List[str]:
    """Flattens raw QUERY_CONTEXT blocks into lines, treating a multi-line all-dashed block as a plain bulleted list."""
    out: List[str] = []
    for block in raw_blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        all_dashed = len(lines) >= 2 and all(ln.startswith("-") for ln in lines)
        for ln in lines:
            if all_dashed:
                ln = re.sub(r'^-[ \t]*', '', ln).strip()
            if ln:
                out.append(ln)
    return out


def _resolve_search_repos(ctx, pinned_repos: Optional[List[str]]) -> List[str]:
    all_mounted = list(get_sister_repos(ctx.workspace_id) or [])
    if not pinned_repos or any(str(r).strip().upper() == "ALL" for r in pinned_repos):
        return all_mounted
    req = {str(r).strip() for r in pinned_repos if str(r or "").strip()}
    matched = [r for r in all_mounted if r in req]
    return matched if matched else all_mounted


def _read_whole(ctx, uri: str) -> Optional[str]:
    """The text at `uri`. A context file saved in several parts has none under its plain name, so its parts are read in order."""
    text = ctx.vfs.read(uri)
    if text is None and uri.startswith("ctx://"):
        parts = [ctx.vfs.read(part) for part in ctx.get_manifest_files(target_key=uri) if part != uri]
        text = "\n".join(parts) if parts and None not in parts else None
    return text


def _is_definition_line(term_re: re.Pattern, line_text: str, scope: Optional[Dict[str, Any]], lineno: int) -> bool:
    """True when `lineno` is the scope's `name_line` for `term_re`, or an unindented assignment (`=`, not `==`) to it."""
    if scope is not None:
        name_line = int(scope.get("name_line", scope["start_line"]))
        if lineno == name_line:
            leaf = scope["name"].rsplit(".", 1)[-1]
            if term_re.fullmatch(leaf) or term_re.fullmatch(scope["name"]):
                return True
    if line_text and not line_text[0].isspace():
        m = _TOP_ASSIGN_RE.match(line_text)
        if m:
            for lhs in m.group(1).split(","):
                if term_re.fullmatch(lhs.strip()):
                    return True
    return False


def _markdown_own_end_line(scopes: List[Dict[str, Any]], scope: Dict[str, Any], file_lines: List[str]) -> int:
    """Returns the 1-based end line of a Markdown heading's own text, stopping before the next heading of any level."""
    s_ln = scope["start_line"]
    e_ln = scope["end_line"]
    for other in scopes:
        if other["start_line"] > s_ln:
            e_ln = min(e_ln, other["start_line"] - 1)
            break
    while e_ln > s_ln and e_ln - 1 < len(file_lines) and not file_lines[e_ln - 1].strip():
        e_ln -= 1
    return max(s_ln, e_ln)


def _dedupe_and_prune_contained(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Removes duplicates and any part completely contained inside another part or whole file of the same URI."""
    whole_uris = {it["uri"] for it in items if it["symbol"] is None}
    kept: List[Dict[str, Any]] = []
    seen_exact: Set[Tuple[str, Optional[int], Optional[int]]] = set()
    for idx, it in enumerate(items):
        uri = it["uri"]
        if it["symbol"] is not None and uri in whole_uris:
            continue
        exact_key = (uri, it["start_line"], it["end_line"]) if it["symbol"] is not None else (uri, None, None)
        if exact_key in seen_exact:
            continue
        if it["symbol"] is not None:
            subsumed = False
            for j, other in enumerate(items):
                if j == idx or other["uri"] != uri or other["symbol"] is None:
                    continue
                if other["start_line"] <= it["start_line"] and it["end_line"] <= other["end_line"]:
                    if (other["start_line"], other["end_line"]) != (it["start_line"], it["end_line"]):
                        subsumed = True
                        break
            if subsumed:
                continue
        seen_exact.add(exact_key)
        kept.append(it)
    return kept


def _is_covered_by_items(cand: Dict[str, Any], existing: List[Dict[str, Any]]) -> bool:
    for it in existing:
        if it["uri"] != cand["uri"]:
            continue
        if it["symbol"] is None:
            return True
        if it["start_line"] <= cand["start_line"] and cand["end_line"] <= it["end_line"]:
            return True
    return False


def _run_pasted_text_search(
    ctx,
    terms: List[str],
    target_repos: List[str],
    notes: List[str],
) -> Tuple[str, List[Dict[str, Any]]]:
    """Executes text search for pasted blocks, returning `(formatted_lines_block, candidate_source_items)`."""
    dedup_terms = list(dict.fromkeys(terms))
    if len(dedup_terms) > _MAX_SEARCH_TERMS:
        overflow = dedup_terms[_MAX_SEARCH_TERMS:]
        dedup_terms = dedup_terms[:_MAX_SEARCH_TERMS]
        notes.append(f"- Skipped {len(overflow)} search term(s) past the {_MAX_SEARCH_TERMS}-term limit: {', '.join(overflow)}")

    res = execute_text_search(
        ctx,
        dedup_terms,
        repos=target_repos,
        token_budget=_SEARCH_LINES_TOKEN_BUDGET,
        exclude_basenames={"CODE_INDEX.md"},
    )
    searched_repos = res.get("repos") or target_repos
    repo_label = ", ".join(searched_repos) if searched_repos else "none"

    file_cache: Dict[str, Tuple[List[str], List[Dict[str, Any]], Any]] = {}
    raw_lines_of: Dict[str, List[str]] = {}  # of a document with a secret in it

    def _file_info(uri: str) -> Tuple[List[str], List[Dict[str, Any]], Any]:
        if uri not in file_cache:
            raw_content = ctx.vfs.read(uri) or ""
            prov = get_language_provider(uri)
            # a section of a document can end inside a secret of several lines
            content = ctx.scrub_secrets(raw_content) if isinstance(prov, MarkdownLanguageProvider) else raw_content
            if content != raw_content:
                raw_lines_of[uri] = raw_content.replace("\r\n", "\n").splitlines()
            flines = content.replace("\r\n", "\n").splitlines()
            scopes = prov.scope_boundaries(uri, content) if (prov and content) else []
            file_cache[uri] = (flines, scopes, prov)
        return file_cache[uri]

    source_candidates: List[Dict[str, Any]] = []
    seen_cand_keys: Set[Tuple[str, int, int]] = set()
    sections_out: List[str] = [
        f"TEXT_SEARCH results (repos: {repo_label}). `path#symbol` is the function or heading the lines sit in.",
    ]

    for entry in res.get("results") or []:
        term = entry["term"]
        term_re = compile_term_regex(term)
        hits = entry.get("hits") or []
        total_cnt = int(entry.get("total_count") or 0)
        rem_cnt = int(entry.get("remaining_count") or 0)
        if rem_cnt > 0:
            header = f"\n## {term}: {total_cnt} lines (showing {len(hits)}, {rem_cnt} more)"
        else:
            header = f"\n## {term}: {total_cnt} lines"
        sections_out.append(header)
        if not hits:
            continue

        grouped: Dict[Tuple[str, bool], List[Tuple[int, bool, str]]] = {}
        group_order: List[Tuple[str, bool]] = []

        for h in hits:
            uri = h["path"]
            lineno = int(h["line"])
            preview = h["text"]
            is_vendored = bool(h.get("vendored"))
            if is_vendored:
                g_key = (uri, True)
                is_def = False
            else:
                flines, scopes, prov = _file_info(uri)
                enclosing = [s for s in scopes if s["start_line"] <= lineno <= s["end_line"]]
                scope = min(enclosing, key=lambda s: (s["end_line"] - s["start_line"], s["start_line"])) if enclosing else None
                g_label = f"{uri}#{scope['name']}" if scope else uri
                g_key = (g_label, False)
                raw_ln = flines[lineno - 1] if 1 <= lineno <= len(flines) else preview
                is_def = _is_definition_line(term_re, raw_ln, scope, lineno)
                if scope is not None and scope.get("kind") != "class":
                    s_ln = int(scope["start_line"])
                    e_ln = _markdown_own_end_line(scopes, scope, flines) if isinstance(prov, MarkdownLanguageProvider) else int(scope["end_line"])
                    cand_key = (uri, s_ln, e_ln)
                    if cand_key not in seen_cand_keys:
                        seen_cand_keys.add(cand_key)
                        source_candidates.append({
                            "uri": uri,
                            "symbol": scope["name"],
                            "start_line": s_ln,
                            "end_line": e_ln,
                            "source": "\n".join(flines[s_ln - 1:e_ln]),
                            "scrubbed": uri in raw_lines_of and raw_lines_of[uri][s_ln - 1:e_ln] != flines[s_ln - 1:e_ln],
                            "lens": f"lines {s_ln}-{e_ln}",
                        })

            if g_key not in grouped:
                grouped[g_key] = []
                group_order.append(g_key)
            grouped[g_key].append((lineno, is_def, preview))

        for g_label, is_vend in group_order:
            sections_out.append(f"{g_label} (vendored)" if is_vend else g_label)
            for lineno, is_def, preview in grouped[(g_label, is_vend)]:
                tag = " DEFINED" if is_def else ""
                sections_out.append(f"  {lineno}{tag}: {preview}")

    return "\n".join(sections_out) + "\n", source_candidates


def compile_query_quickpack_from_spec(
    ctx,
    *,
    query_lines: List[str],
    search_terms: List[str],
    pinned_repos: Optional[List[str]] = None,
    base_uri: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Compiles (or heals) a standalone Quickpack from parsed QUERY_CONTEXT lines and TEXT_SEARCH terms."""
    notes: List[str] = []
    asked_entries: List[Dict[str, Any]] = []

    for raw_ln in query_lines:
        s_ln = raw_ln.strip()
        if not s_ln:
            continue
        if s_ln.startswith("-") or s_ln.lower().startswith("drop:"):
            dropped = _strip_outer_pair(re.sub(r'^(?:-|drop:)\s*', '', s_ln, flags=re.IGNORECASE).strip())
            notes.append(f"- Dropped (not sent): {dropped or s_ln}")
            continue
        clean_ln = re.sub(r'^(?:[+*]|add:)\s*', '', s_ln, flags=re.IGNORECASE).strip()
        if not clean_ln:
            continue
        unwrapped = _strip_outer_pair(clean_ln)
        if unwrapped.startswith(("msg://", "msg_", "{")):
            asked_entries.append({"kind": "unsupported", "raw": unwrapped})
            continue
        for seg in _split_line_uri_segments(clean_ln):
            path_part, sym_part = _parse_path_and_symbol(seg)
            if not path_part:
                continue
            raw_label = f"{path_part}#{sym_part}" if sym_part else path_part
            asked_entries.append({"kind": "path", "raw": raw_label, "path": path_part, "symbol": sym_part})

    clean_search_terms = [str(t).strip() for t in (search_terms or []) if str(t or "").strip()]
    if not asked_entries and not clean_search_terms:
        return None

    if len(asked_entries) > _MAX_QUERY_ENTRIES:
        overflow = asked_entries[_MAX_QUERY_ENTRIES:]
        asked_entries = asked_entries[:_MAX_QUERY_ENTRIES]
        notes.append(
            f"- Skipped {len(overflow)} entries past the {_MAX_QUERY_ENTRIES}-entry limit: "
            + ", ".join(e["raw"] for e in overflow)
        )

    query_items: List[Dict[str, Any]] = []
    for entry in asked_entries:
        if entry["kind"] == "unsupported":
            notes.append(f"- Cannot resolve '{entry['raw']}' in a pasted query pack.")
            continue
        raw_path, sym_name, raw_label = entry["path"], entry["symbol"], entry["raw"]
        clamped = clamp_rag_files_to_topology(ctx, [raw_path], max_files=1, allow_genesis=False)
        resolved_fp = clamped[0] if clamped else ""
        if not resolved_fp or not readable_by_query(ctx, resolved_fp):
            notes.append(describe_unresolved_rag_path(ctx, raw_label, prefix_label="Not found"))
            continue
        if raw_path.startswith("vfs://"):
            try:
                if str(InSetuURI(raw_path)) != resolved_fp:
                    notes.append(f"- Path '{raw_path}' was not found; matched closest file '{resolved_fp}'.")
            except Exception:
                notes.append(f"- Path '{raw_path}' was not found; matched closest file '{resolved_fp}'.")

        if InSetuURI(resolved_fp).basename == "CODE_INDEX.md":
            proj = project_resource_lens(ctx, resolved_fp, lens="full")
            body_txt = proj.get("content") or ""
            if not body_txt:
                notes.append(f"- File is empty: {resolved_fp}")
                continue
            if sym_name:
                notes.append(f"- '{raw_label}' cannot be sliced; included CODE_INDEX.md whole.")
            query_items.append({
                "uri": resolved_fp,
                "symbol": None,
                "start_line": 1,
                "end_line": len(body_txt.splitlines()),
                "source": body_txt,
                "lens": (proj.get("served_lens") or "outline").upper(),
            })
            continue

        raw_content = _read_whole(ctx, resolved_fp)
        if raw_content is None:
            notes.append(f"- File not found: {raw_label}")
            continue
        if raw_content == "":
            notes.append(f"- File is empty: {resolved_fp}")
            continue

        total_lines = len(raw_content.splitlines())
        if not sym_name:
            query_items.append({
                "uri": resolved_fp,
                "symbol": None,
                "start_line": 1,
                "end_line": total_lines,
                "source": raw_content,
                "lens": "FULL",
            })
            continue

        provider = get_language_provider(resolved_fp)
        if provider is None:
            notes.append(f"- No language provider can slice '{raw_label}'; included whole file '{resolved_fp}'.")
            query_items.append({
                "uri": resolved_fp,
                "symbol": None,
                "start_line": 1,
                "end_line": total_lines,
                "source": raw_content,
                "lens": "FULL",
            })
            continue

        try:
            slices = security_io.find_in_document(ctx, provider.extract_symbol_slices, resolved_fp, raw_content, sym_name)
        except ValueError as exc:
            notes.append(f"- Could not parse '{raw_label}': {exc}")
            continue

        if not slices:
            named = ctx.scrub_secrets(raw_content) if isinstance(provider, MarkdownLanguageProvider) else raw_content
            avail = list(dict.fromkeys(
                s["name"] for s in (provider.scope_boundaries(resolved_fp, named) or []) if s.get("name")
            ))
            avail_str = ", ".join(avail)
            notes.append(f"- Symbol '{sym_name}' not found in '{resolved_fp}' (requested '{raw_label}'). Available: {avail_str or 'none'}")
            continue

        if len(slices) > 1:
            total_match_lines = sum(int(sl["end_line"]) - int(sl["start_line"]) + 1 for sl in slices)
            if total_match_lines > _MAX_MULTI_MATCH_LINES:
                if isinstance(provider, MarkdownLanguageProvider):
                    wanted_norm = sym_name.strip().lstrip("#").strip().lower()
                    exact = [sl for sl in slices if (sl.get("symbol") or "").lower() == wanted_norm]
                else:
                    wanted_norm = normalize_symbol_query(sym_name)
                    exact = [sl for sl in slices if sl.get("symbol") == wanted_norm]
                listed = ", ".join(
                    f"{sl.get('symbol') or sym_name} (lines {sl['start_line']}-{sl['end_line']})" for sl in slices
                )
                if exact:
                    if len(exact) == len(slices):
                        notes.append(f"- '{raw_label}' matched {len(exact)} parts in '{resolved_fp}'; included all {len(exact)}.")
                    else:
                        notes.append(
                            f"- '{raw_label}' matched {len(slices)} parts totaling {total_match_lines} lines (> {_MAX_MULTI_MATCH_LINES}); "
                            f"included {len(exact)} exact match(es) only. All matches: {listed}"
                        )
                    slices = exact
                else:
                    notes.append(
                        f"- '{raw_label}' matched {len(slices)} parts totaling {total_match_lines} lines (> {_MAX_MULTI_MATCH_LINES}); "
                        f"ask by full name: {listed}"
                    )
                    continue
            else:
                notes.append(f"- '{raw_label}' matched {len(slices)} parts in '{resolved_fp}'; included all {len(slices)}.")

        raw_lines = raw_content.replace("\r\n", "\n").splitlines()
        for sl in slices:
            s_ln = int(sl["start_line"])
            e_ln = int(sl["end_line"])
            query_items.append({
                "uri": resolved_fp,
                "symbol": sl.get("symbol") or sym_name,
                "start_line": s_ln,
                "end_line": e_ln,
                "source": sl["source"],
                "scrubbed": isinstance(provider, MarkdownLanguageProvider) and sl["source"] != "\n".join(raw_lines[s_ln - 1:e_ln]),
                "lens": f"lines {s_ln}-{e_ln}",
            })

    final_items = _dedupe_and_prune_contained(query_items)

    search_block_text = ""
    if clean_search_terms:
        target_repos = _resolve_search_repos(ctx, pinned_repos)
        search_block_text, raw_search_cands = _run_pasted_text_search(ctx, clean_search_terms, target_repos, notes)
        pruned_cands = _dedupe_and_prune_contained(raw_search_cands)
        remaining_cands = [c for c in pruned_cands if not _is_covered_by_items(c, final_items)]
        remaining_cands.sort(key=lambda c: (len(c["source"]), c["uri"], c["start_line"]))
        used_tokens = 0
        included_search_names: List[str] = []
        omitted_search_count = 0
        for cand in remaining_cands:
            est_tok = max(1, len(cand["source"]) // 4)
            if used_tokens + est_tok <= _SEARCH_SOURCE_TOKEN_BUDGET:
                used_tokens += est_tok
                final_items.append(cand)
                included_search_names.append(f"{cand['uri']}#{cand['symbol']}")
            else:
                omitted_search_count += 1
        final_items = _dedupe_and_prune_contained(final_items)
        if remaining_cands:
            if omitted_search_count > 0:
                search_block_text += (
                    f"\nIncluded full source for {len(included_search_names)} of {len(remaining_cands)} parts "
                    f"({omitted_search_count} left out over the {_SEARCH_SOURCE_TOKEN_BUDGET:,}-token budget): "
                    f"{', '.join(included_search_names)}\n"
                )
            else:
                search_block_text += f"\nIncluded full source for {len(included_search_names)} part(s): {', '.join(included_search_names)}\n"

    secrets_list = security_io.collect_workspace_secrets(ctx)
    scrubbed_labels: List[str] = []
    text_blocks: List[str] = []

    if search_block_text:
        scrubbed_search = security_io.scrub_outbound_secrets(search_block_text, secrets_list)
        if scrubbed_search != search_block_text or any(c.get("scrubbed") and "[REDACTED_" in c["symbol"] for c in raw_search_cands):
            scrubbed_labels.append("TEXT_SEARCH")
        text_blocks.append(f"{'=' * 60}\n{scrubbed_search}\n")

    for it in final_items:
        label = f"{it['uri']}#{it['symbol']}" if it["symbol"] else it["uri"]
        safe_label = security_io.scrub_outbound_secrets(label, secrets_list)
        raw_body = it["source"]
        scrubbed_body = security_io.scrub_outbound_secrets(raw_body, secrets_list)
        if scrubbed_body != raw_body or it.get("scrubbed"):
            scrubbed_labels.append(safe_label)
        header_tag = f"{safe_label} | {it['lens']}" if it["symbol"] else f"{safe_label} | Lens: {it['lens']}"
        text_blocks.append(f"{'=' * 60}\n>>>NEW FILE :: {header_tag}\n{'=' * 60}\n\n{scrubbed_body}\n\n")

    if scrubbed_labels:
        notes.append(f"- Scrubbed secrets from: {', '.join(scrubbed_labels)} (lines no longer match the file verbatim).")

    pack_files = list(dict.fromkeys(it["uri"] for it in final_items))
    clean_tree = [
        f"{InSetuURI(f).volume}/{InSetuURI(f).path}".strip("/") if InSetuURI(f).volume else InSetuURI(f).path
        for f in pack_files
    ]
    header_parts = [
        "============================================================\n"
        "INSETU AD-HOC CONTEXT PAYLOAD (Selection)\n"
        "============================================================\n",
    ]
    if clean_tree:
        header_parts.append("\n" + generate_ascii_tree(clean_tree) + "\n")
    if notes:
        header_parts.append("\nNOTES:\n" + "\n".join(notes) + "\n")
    header_parts.append("\n")
    header_block = security_io.scrub_outbound_secrets("".join(header_parts), secrets_list)

    if not text_blocks:
        text_blocks = [""]

    target_base_uri = base_uri or new_quickpack_uri()
    compiled_entry = compile_ephemeral_quickpack(
        ctx,
        target_base_uri,
        header_block,
        text_blocks,
        pack_files,
        "Query Quickpack",
        "Epistemic QUERY_CONTEXT / TEXT_SEARCH export.",
        extra_meta={
            "query_pack": {
                "query_lines": list(query_lines),
                "search_terms": clean_search_terms,
                "pinned_repos": list(pinned_repos) if pinned_repos is not None else None,
            }
        },
    )
    return {
        "base_filename": target_base_uri,
        "chunks": compiled_entry.get("chunks") or [target_base_uri],
        "files": pack_files,
        "file_count": max(1, len([b for b in text_blocks if b])),
    }


def compile_query_quickpack(
    ctx,
    raw_text: str,
    *,
    pinned_repos: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Compiles a standalone Quickpack from any QUERY_CONTEXT and/or TEXT_SEARCH blocks in `raw_text`.
    Raises ValueError when `pinned_repos` is anything but a list of names."""
    if pinned_repos is not None and not (isinstance(pinned_repos, list) and all(isinstance(r, str) for r in pinned_repos)):
        raise ValueError("pinned_repos must be a list of repository names.")
    raw_blocks = extract_query_context_blocks(raw_text)
    query_lines = _extract_query_lines_from_blocks(raw_blocks)
    search_terms = extract_text_search_terms(raw_text)
    if not query_lines and not search_terms:
        return None
    return compile_query_quickpack_from_spec(
        ctx,
        query_lines=query_lines,
        search_terms=search_terms,
        pinned_repos=pinned_repos,
    )
