import ast
import io
import re
import json
import tokenize
import unicodedata
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from insetu.core.utils_core import InSetuURI, get_sister_repos, slugify
from .parser import scope_matcher
from insetu.core.languages import (
    MarkdownLanguageProvider,
    PythonLanguageProvider,
    first_sentence as _first_sentence,
    get_language_provider,
    normalize_symbol_query,
)
from insetu.core.topology.engine_topology import get_omniscient_workspace_files


def _format_new_module_docstring(target_uri: str, comment: Optional[str]) -> str:
    """Formats a one-sentence module docstring from a RELOCATE block's COMMENT when creating a new file."""
    summary = _first_sentence(str(comment or "").strip())
    if not summary:
        return ""
    ext = Path(InSetuURI(target_uri).path or target_uri).suffix.lower()
    if ext == ".py":
        safe = summary.replace('"""', "'''")
        return f'"""{safe}"""\n\n\n'
    if ext in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
        safe = summary.replace("*/", "* /")
        return f"/**\n * {safe}\n */\n\n"
    if ext == ".rs":
        return f"//! {summary}\n\n"
    return ""


def _markdown_sections(uri: str, content: str) -> Optional[List[Dict[str, Any]]]:
    """A Markdown file's sections, None for any other file."""
    provider = get_language_provider(uri)
    return provider.parse_heading_sections(content) if isinstance(provider, MarkdownLanguageProvider) else None


def _heading(text: str) -> str:
    """A heading as it is compared: case and the two ways to write an accented letter don't count, accents do."""
    return unicodedata.normalize("NFC", text.strip()).lower()


def _symbol_slice(
    uri: str,
    content: str,
    symbol: str,
    heading_only: bool = False,
    exact_code_only: bool = False,
) -> Optional[Dict[str, Any]]:
    """The symbol's own source. For code, RELOCATE takes an exact full-name match or a unique bare-name match, refusing
    with full names and lines when several fit; in targets (`heading_only` or `exact_code_only`) only an exact full-name
    match counts. Markdown keeps its own stricter heading lookup."""
    sections = _markdown_sections(uri, content)
    if sections is None:
        if not content or not symbol:
            return None
        provider = get_language_provider(uri)
        if not provider:
            return None
        matches = provider.extract_symbol_slices(uri, content, symbol)
        if not matches:
            return None
        wanted = normalize_symbol_query(symbol)
        exact = [m for m in matches if m.get("symbol") == wanted]
        if heading_only or exact_code_only:
            return exact[0] if len(exact) == 1 else None
        if len(exact) == 1:
            return exact[0]
        candidates = exact if len(exact) > 1 else matches
        if len(candidates) == 1:
            return candidates[0]
        listed = ", ".join(f"{m['symbol']} (lines {m['start_line']}-{m['end_line']})" for m in candidates)
        raise ValueError(f"Symbol '{symbol}' matches {len(candidates)} parts in '{uri}'; specify the full name: {listed}")
    bare = re.sub(r'^#{1,6}\s+', '', symbol.strip())
    if not bare:
        return None
    task = f"[{_heading(bare.strip('[]'))}]"
    tests = (lambda s: _heading(s["name"]) == _heading(symbol), lambda s: _heading(s["name"]) == _heading(bare),
             lambda s: s["slug"] == bare == slugify(bare), lambda s: _heading(s["name"]).startswith(task))
    section = next((s for test in tests[:1 if heading_only else 4] for s in sections if test(s)), None)
    if section is None:
        return None
    start, end = section["start_line"], section["end_line"]
    return {"heading": section["name"], "start_line": start, "end_line": end,
            "source": "\n".join(content.replace("\r\n", "\n").splitlines()[start - 1:end])}


def _close_headings(uri: str, content: str, symbol: str) -> List[str]:
    """Headings the symbol may have meant: they contain it, or share its slug."""
    wanted = _heading(symbol.strip().lstrip("#"))
    return [s["name"] for s in _markdown_sections(uri, content) or []
            if wanted and (wanted in _heading(s["name"]) or s["slug"] == slugify(wanted))][:3]


class WouldDeleteText(Exception):
    """A RELOCATE that would delete what an earlier one of its patch moved in, or a section to put code there or the reverse."""


def _squeeze(text: str) -> str:
    return re.sub(r'\n{3,}', '\n\n', text)


def _holds(text: str, part: str) -> bool:
    """Whether the text has the part on whole lines, so `return 1` isn't found in `return 10`. Runs of blank lines don't
    count: a move out of a file squeezes them."""
    return re.search(rf"^[ \t]*{re.escape(_squeeze(part))}[ \t]*$", _squeeze(text), re.M) is not None


def _refuse_lost_moves(target_uri: str, before: str, after: str, symbol: str, moved_in: List[str]) -> None:
    """What an earlier move of the same patch put in the target is still there after this one."""
    lost = next((text for text in moved_in if _holds(before, text) and not _holds(after, text)), None)
    if lost is not None:
        raise WouldDeleteText(
            f"Moving '{symbol}' into '{target_uri}' would delete text of '{lost.splitlines()[0].strip()}', which an earlier move in this "
            f"patch put there. Move '{symbol}' first, or give one of the two another name.")


def apply_ast_relocate_in_memory(
    source_content: str,
    target_content: Optional[str],
    source_uri: str,
    target_uri: str,
    symbol: str,
    comment: Optional[str] = None,
    moved_in: Optional[List[str]] = None,
) -> Tuple[bool, str, str, str]:
    """
    Moves a symbol, or a comma-separated list of them, whole or not at all: see `_relocate`. Raises WouldDeleteText for a
    move that would delete other text. `moved_in` holds the texts the patch's earlier moves put in this target; this
    one's are added when it succeeds.
    """
    texts = list(moved_in or [])
    result = _relocate(source_content, target_content, source_uri, target_uri, symbol, comment, texts)
    if result[0] and moved_in is not None:
        moved_in[:] = texts
    return result


def _relocate(
    source_content: Optional[str],
    target_content: Optional[str],
    source_uri: str,
    target_uri: str,
    symbol: str,
    comment: Optional[str],
    moved_in: List[str],
) -> Tuple[bool, str, str, str]:
    """
    Byte-exact AST symbol cut-and-paste from source_content into target_content.
    If target_content is None or empty, creates the new destination module content and
    seeds its module docstring from the first sentence of `comment`.
    Returns (ok, updated_source_content, updated_target_content, status_or_error).
    """
    if not symbol or not source_uri or not target_uri:
        return False, source_content or "", target_content or "", "RELOCATE requires SYMBOL, FROM, and TO fields."

    if source_content is None:
        return False, "", target_content or "", f"Source file '{source_uri}' not found."

    # Support comma-separated multi-symbol relocation (e.g., SYMBOL: fn_a, fn_b, fn_c) atomically, unless the commas
    # are a Markdown heading's own
    if "," in symbol and not (_markdown_sections(source_uri, source_content) and _symbol_slice(source_uri, source_content, symbol)):
        symbols_list = [s.strip() for s in symbol.split(",") if s.strip()]
        cur_src = source_content
        cur_dst = target_content
        statuses = []
        for single_sym in symbols_list:
            ok_s, cur_src, cur_dst, st_s = _relocate(cur_src, cur_dst, source_uri, target_uri, single_sym, comment, moved_in)
            if not ok_s:
                if (_markdown_sections(source_uri, source_content) is not None and _markdown_sections(target_uri, target_content or "")
                        and _symbol_slice(target_uri, target_content, symbol, heading_only=True)
                        and not any(_symbol_slice(source_uri, source_content, s) for s in symbols_list)):
                    return True, source_content, target_content, "idempotent"  # one heading with commas, already moved
                return False, source_content, target_content or "", st_s
            statuses.append(st_s)
        final_status = "idempotent" if all(s == "idempotent" for s in statuses) else "success"
        return True, cur_src, cur_dst or "", final_status

    target_base = target_content or ""

    try:
        span = _symbol_slice(source_uri, source_content, symbol)
    except ValueError as e:
        return False, source_content, target_base, str(e)

    if not span:
        # Idempotency check: if symbol is already in target_content and absent from source_content
        try:
            already_in_target = _symbol_slice(target_uri, target_base, symbol, exact_code_only=True) if target_base else None
        except ValueError:
            already_in_target = None
        if already_in_target:
            return True, source_content, target_base, "idempotent"
        close = _close_headings(source_uri, source_content, symbol)
        hint = f" Did you mean {' or '.join(repr(name) for name in close)}?" if close else ""
        return False, source_content, target_base, f"Symbol '{symbol}' not found in source file '{source_uri}'.{hint}"

    slice_text = span["source"]
    start_line = span["start_line"]
    end_line = span["end_line"]

    src_lines = source_content.splitlines()
    remaining_lines = src_lines[:start_line - 1] + src_lines[end_line:]
    new_source = _squeeze("\n".join(remaining_lines)).strip()
    if new_source:
        new_source += "\n"

    # Guard against duplicating the symbol if target already has it
    try:
        existing_in_target = _symbol_slice(target_uri, target_base, span.get("heading") or symbol, heading_only=True) if target_base else None
    except ValueError:
        existing_in_target = None

    if existing_in_target:
        if ("heading" in span) != ("heading" in existing_in_target):
            raise WouldDeleteText(
                f"'{target_uri}' already has '{symbol}', but of another kind: one is a Markdown section and the other is code, "
                f"and moving it would replace what is there. Give one of the two another name first.")
        t_lines = target_base.splitlines()
        t_start = existing_in_target["start_line"]
        t_end = existing_in_target["end_line"]
        updated_t_lines = t_lines[:t_start - 1] + slice_text.splitlines() + t_lines[t_end:]
        new_target = "\n".join(updated_t_lines).rstrip() + "\n"
        _refuse_lost_moves(target_uri, target_base, new_target, symbol, moved_in)
    else:
        if target_base.strip():
            insert_before_line = None
            if Path(InSetuURI(target_uri).path or target_uri).suffix.lower() == ".py":
                insert_before_line = PythonLanguageProvider.find_first_import_time_reference_line(target_base, symbol)
            if insert_before_line is not None and insert_before_line > 1:
                t_lines = target_base.splitlines()
                before_chunk = "\n".join(t_lines[:insert_before_line - 1]).rstrip()
                after_chunk = "\n".join(t_lines[insert_before_line - 1:]).lstrip("\n")
                new_target = f"{before_chunk}\n\n\n{slice_text.strip()}\n\n\n{after_chunk}\n"
            else:
                new_target = target_base.rstrip() + "\n\n\n" + slice_text.strip() + "\n"
        else:
            header_doc = _format_new_module_docstring(target_uri, comment)
            new_target = header_doc + slice_text.strip() + "\n"

    moved_in.append("\n".join(slice_text.splitlines()).strip())
    return True, new_source, new_target, "success"


def _rename_tokens_in_python(content: str, target_symbol: str, new_symbol: str) -> str:
    """Replaces identifier / dotted identifier sequences in Python source while skipping strings and comments."""
    if target_symbol not in content:
        return content
    target_parts = [p.strip() for p in target_symbol.split(".") if p.strip()]
    if not target_parts:
        return content

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(content).readline))
    except tokenize.TokenError:
        return content

    # Collect (start_row, start_col, end_row, end_col) spans in reverse order
    sig_indices = [
        idx for idx, tok in enumerate(tokens)
        if tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT, tokenize.ENCODING)
    ]

    pattern_seq: List[Tuple[int, str]] = []
    for i, part in enumerate(target_parts):
        if i > 0:
            pattern_seq.append((tokenize.OP, "."))
        pattern_seq.append((tokenize.NAME, part))

    pat_len = len(pattern_seq)
    spans_to_replace: List[Tuple[Tuple[int, int], Tuple[int, int]]] = []
    i = 0
    while i <= len(sig_indices) - pat_len:
        matched = True
        for offset, (exp_type, exp_str) in enumerate(pattern_seq):
            tok = tokens[sig_indices[i + offset]]
            if tok.type != exp_type or tok.string != exp_str:
                matched = False
                break
        if matched:
            # Ensure it's not preceded by a dot if target_symbol is a bare identifier
            if len(target_parts) == 1 and i > 0:
                prev_tok = tokens[sig_indices[i - 1]]
                if prev_tok.type == tokenize.OP and prev_tok.string == ".":
                    i += 1
                    continue
            first_tok = tokens[sig_indices[i]]
            last_tok = tokens[sig_indices[i + pat_len - 1]]
            spans_to_replace.append((first_tok.start, last_tok.end))
            i += pat_len
        else:
            i += 1

    if not spans_to_replace:
        return content

    lines = content.splitlines(keepends=True)
    line_offsets = [0]
    for l in lines:
        line_offsets.append(line_offsets[-1] + len(l))

    def to_abs_offset(pos: Tuple[int, int]) -> int:
        row, col = pos
        return line_offsets[row - 1] + col

    out = content
    for start_pos, end_pos in reversed(spans_to_replace):
        s_idx = to_abs_offset(start_pos)
        e_idx = to_abs_offset(end_pos)
        out = out[:s_idx] + new_symbol + out[e_idx:]
    return out


_JS_TOKEN_OR_SKIP_RE = re.compile(
    r'(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)'
    r'|(?P<string>"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`)'
)


def _rename_tokens_in_code(content: str, target_symbol: str, new_symbol: str) -> str:
    """Replaces target_symbol in JS/TS/other code while ignoring string literals and comments."""
    if target_symbol not in content:
        return content
    escaped_target = r'\s*\.\s*'.join(re.escape(p.strip()) for p in target_symbol.split(".") if p.strip())
    prefix_guard = r'(?<![A-Za-z0-9_$\.])' if "." not in target_symbol else r'(?<![A-Za-z0-9_$])'
    sym_re = re.compile(prefix_guard + f"({escaped_target})" + r'(?![A-Za-z0-9_$])')

    out_parts = []
    last_idx = 0
    for m in _JS_TOKEN_OR_SKIP_RE.finditer(content):
        code_segment = content[last_idx:m.start()]
        if code_segment:
            out_parts.append(sym_re.sub(new_symbol, code_segment))
        out_parts.append(m.group(0))
        last_idx = m.end()
    tail = content[last_idx:]
    if tail:
        out_parts.append(sym_re.sub(new_symbol, tail))
    return "".join(out_parts)


def apply_ast_rename_to_content(filepath: str, content: str, target_symbol: str, new_symbol: str) -> str:
    """Token-aware symbol renamer for a single file buffer."""
    if not content or not target_symbol or not new_symbol or target_symbol == new_symbol:
        return content
    ext = Path(filepath).suffix.lower()
    if ext == ".py":
        return _rename_tokens_in_python(content, target_symbol, new_symbol)
    return _rename_tokens_in_code(content, target_symbol, new_symbol)


def resolve_scope_files(workspace_id: str, scope_prefix: str, allowed_repos: Optional[List[str]] = None) -> List[str]:
    """Resolves a URI prefix or glob pattern (e.g. vfs://insetu/insetu/core/**/*.js) into canonical VFS URIs."""
    repos = allowed_repos or get_sister_repos(workspace_id)
    omniscient = get_omniscient_workspace_files(workspace_id, repos)
    covers = scope_matcher(scope_prefix)  # the read-only gate checks a RENAME with the same test
    return [fp for _, fp in omniscient if covers(fp)]


def generate_commit_message_from_ledger(ctx, repo: Optional[str] = None, transaction_id: Optional[str] = None, limit: int = 10) -> Dict[str, Any]:
    """
    Synthesizes a Conventional Commit message and Transaction-ID trailers directly from
    recent bridge_ledger intent comments (<<<<<<< COMMENT).
    """
    if transaction_id:
        rows = ctx.db.execute(
            "SELECT transaction_id, repo, filepath, chunks_json, timestamp FROM bridge_ledger WHERE transaction_id = ? ORDER BY timestamp ASC",
            (transaction_id,)
        ).fetchall()
    elif repo:
        rows = ctx.db.execute(
            "SELECT transaction_id, repo, filepath, chunks_json, timestamp FROM bridge_ledger WHERE repo = ? ORDER BY timestamp DESC LIMIT ?",
            (repo, limit)
        ).fetchall()
    else:
        rows = ctx.db.execute(
            "SELECT transaction_id, repo, filepath, chunks_json, timestamp FROM bridge_ledger ORDER BY timestamp DESC LIMIT ?",
            (limit,)
        ).fetchall()

    if not rows:
        return {"subject": "chore: update workspace files", "body": "", "commit_message": "chore: update workspace files", "transactions": []}

    tx_ids = []
    repos_touched = []
    comments: List[str] = []
    files_touched: List[str] = []

    for r in rows:
        tx_id = r["transaction_id"]
        if tx_id and tx_id not in tx_ids:
            tx_ids.append(tx_id)
        r_name = r["repo"]
        if r_name and r_name not in repos_touched:
            repos_touched.append(r_name)
        fp = r["filepath"]
        if fp and fp not in files_touched:
            files_touched.append(fp)
        if r["chunks_json"]:
            try:
                chunks = json.loads(r["chunks_json"])
                for ch in chunks:
                    c_text = (ch.get("comment") or "").strip()
                    if c_text and c_text not in comments:
                        comments.append(c_text)
            except Exception:
                pass

    scope = repos_touched[0] if len(repos_touched) == 1 else ("workspace" if len(repos_touched) > 1 else "core")
    if comments:
        primary = comments[0].splitlines()[0].strip().rstrip(".")
        lower_p = primary.lower()
        commit_type = "fix" if any(w in lower_p for w in ("fix", "bug", "heal", "repair", "resolve")) else (
            "refactor" if any(w in lower_p for w in ("refactor", "relocate", "rename", "extract", "clean")) else "feat"
        )
        subject = f"{commit_type}({scope}): {primary[:72]}"
    else:
        basenames = ", ".join(InSetuURI(f).basename for f in files_touched[:3])
        subject = f"chore({scope}): update {basenames}"

    body_lines = [f"- {c}" for c in comments[:8]]
    trailer_lines = [f"Transaction-ID: {tid}" for tid in tx_ids[:5]]
    parts = [subject]
    if body_lines:
        parts.append("\n".join(body_lines))
    if trailer_lines:
        parts.append("\n".join(trailer_lines))
    full_msg = "\n\n".join(parts)

    return {
        "subject": subject,
        "body": "\n".join(body_lines),
        "trailers": trailer_lines,
        "commit_message": full_msg,
        "transactions": tx_ids,
        "files": files_touched,
    }