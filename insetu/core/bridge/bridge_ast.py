import ast
import io
import re
import json
import textwrap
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


class AlreadyThere(Exception):
    """A RELOCATE whose target already has what it would bring. A move only adds: which of the two stays is for whoever
    wrote the patch to say, by deleting or renaming one of them first."""


# Characters that str.splitlines() takes for a line end and Python's parser and an editor don't.
_NOT_LINE_ENDS_RE = re.compile(r"[\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")


def _lines_of(content: str) -> List[str]:
    """The file's lines, whatever its line ends (a doubled `\\r\\r\\n` is one)."""
    return re.sub(r"\r+\n|\r", "\n", content).split("\n")


def _countable(lines: List[str]) -> str:
    """The text the language providers read, in which every way to count lines gives the same line numbers."""
    return _NOT_LINE_ENDS_RE.sub("", "\n".join(lines))


def _find_sections(sections: List[Dict[str, Any]], symbol: str) -> Tuple[List[Dict[str, Any]], bool]:
    """The sections the symbol names, and whether it is by [ID]: the first of whole heading (with or without its #s),
    slug and [ID] that finds any. Of several, the #s choose when they were written."""
    bare = re.sub(r'^#{1,6}\s+', '', symbol.strip())
    if not bare:
        return [], False
    task = f"[{_heading(bare.strip('[]'))}]"
    tests = (lambda s: _heading(s["name"]) == _heading(symbol), lambda s: _heading(s["name"]) == _heading(bare),
             lambda s: s["slug"] == bare == slugify(bare), lambda s: _heading(s["name"]).startswith(task))
    for number, test in enumerate(tests):
        found = [s for s in sections if test(s)]
        if found:
            same_level = [s for s in found if symbol.strip().startswith("#" * s["level"] + " ")]
            return (same_level if len(found) > 1 and same_level else found), number == 3
    return [], False


def _source_part(uri: str, content: str, symbol: str) -> Optional[Dict[str, Any]]:
    """The one part of the source the symbol names, as {names, start_line, end_line, by_id}, None when there is none.
    `names` are the names it brings along: a heading, or for code its own name (a method's with and without its class)
    and every other name its statement binds. Raises ValueError when several parts fit: which one is never guessed."""
    sections = _markdown_sections(uri, content)
    if sections is not None:
        found, by_id = _find_sections(sections, symbol)
        if len(found) > 1:
            listed = ", ".join(f"'{s['signature']}' (lines {s['start_line']}-{s['end_line']})" for s in found)
            by_level = " or write the #s of the one you mean" if len({s["level"] for s in found}) > 1 else ""
            raise ValueError(f"'{symbol}' fits {len(found)} sections of '{uri}': {listed}. Give one of them another heading first{by_level}.")
        return {**found[0], "names": [found[0]["name"]], "by_id": by_id} if found else None
    provider = get_language_provider(uri)
    matches = provider.extract_symbol_slices(uri, content, symbol) if provider and content else []
    exact = [m for m in matches if m.get("symbol") == normalize_symbol_query(symbol)]
    candidates = exact or matches
    if len(candidates) > 1:
        listed = ", ".join(f"{m['symbol']} (lines {m['start_line']}-{m['end_line']})" for m in candidates)
        raise ValueError(f"Symbol '{symbol}' matches {len(candidates)} parts in '{uri}'; specify the full name: {listed}")
    if not candidates:
        return None
    part, name = candidates[0], candidates[0]["symbol"]
    return {**part, "names": list(dict.fromkeys([name, name.rpartition(".")[2], *_bound_names(uri, part["source"])])), "by_id": False}


def _bound_names(uri: str, source: str) -> List[str]:
    """The names a Python statement binds: moving `LOW` out of `LOW, HIGH = 1, 2` takes `HIGH` too."""
    if Path(InSetuURI(uri).path or uri).suffix.lower() != ".py":
        return []
    try:
        body = ast.parse(textwrap.dedent(source)).body
    except SyntaxError:
        return []
    targets = [t for stmt in body for t in getattr(stmt, "targets", None) or [getattr(stmt, "target", None)] if t]
    return [n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]


def _has(uri: str, content: str, name: str) -> bool:
    """Whether the file has a part of exactly this name: a section with this whole heading, or a definition. A method
    counts under its class's name only (Rust's lookup doesn't know the owner, so there its bare name counts)."""
    sections = _markdown_sections(uri, content)
    if sections is not None:
        return any(_heading(s["name"]) == _heading(name) for s in sections)
    provider = get_language_provider(uri)
    try:
        return bool(provider and content) and any(m.get("symbol") == name for m in provider.extract_symbol_slices(uri, content, name))
    except ValueError:  # a target that doesn't parse: the syntax check speaks for it
        return False


def _there_already(uri: str, content: str, part: Dict[str, Any]) -> str:
    """The name under which the target already has what the part brings, "" when it doesn't."""
    if part["by_id"]:  # moved by its [ID]: that ID under another title is the same section
        own_id = _heading(part["names"][0]).partition("]")[0] + "]"
        twin = next((s["name"] for s in _markdown_sections(uri, content) or [] if _heading(s["name"]).startswith(own_id)), "")
        if twin:
            return twin
    return next((name for name in part["names"] if _has(uri, content, name)), "")


def _close_headings(uri: str, content: str, symbol: str) -> List[str]:
    """Headings the symbol may have meant: they contain it, or share its slug."""
    wanted = _heading(symbol.strip().lstrip("#"))
    return [s["name"] for s in _markdown_sections(uri, content) or []
            if wanted and (wanted in _heading(s["name"]) or s["slug"] == slugify(wanted))][:3]


def _cut(lines: List[str], start_line: int, end_line: int) -> str:
    """The file without those lines. Only the blank lines where they stood are joined; every other line stays as it is."""
    before, after = lines[:start_line - 1], lines[end_line:]
    gap = [0, 0]
    for side, (part, end) in enumerate(((before, -1), (after, 0))):
        while part and not part[end].strip():
            part.pop(end)
            gap[side] += 1
    if not (before and after):
        return "\n".join(before + [""] if before else after)
    return "\n".join(before + [""] * max(gap) + after)


def apply_ast_relocate_in_memory(
    source_content: Optional[str],
    target_content: Optional[str],
    source_uri: str,
    target_uri: str,
    symbol: str,
    comment: Optional[str] = None,
) -> Tuple[bool, str, str, str]:
    """
    Moves a symbol, for code also a comma-separated list of them, whole or not at all. In Markdown one move takes one
    heading, commas included. A move only adds: raises AlreadyThere when the target has a part of that name.
    Returns (ok, updated_source_content, updated_target_content, status_or_error); the status is `idempotent`, `success`,
    or `success (with NAMES)` when a statement took other names along.
    """
    unchanged = (source_content or "", target_content or "")
    if not symbol or not source_uri or not target_uri:
        return False, *unchanged, "RELOCATE requires SYMBOL, FROM, and TO fields."
    if source_content is None:
        return False, *unchanged, f"Source file '{source_uri}' not found."
    is_markdown = _markdown_sections(source_uri, "") is not None
    wanted = [symbol] if is_markdown else [s.strip() for s in symbol.split(",") if s.strip()]
    source, target, moved, brought = source_content, target_content or "", 0, []
    for one in wanted:
        try:
            result = _relocate_one(source, target, source_uri, target_uri, one, comment)
        except ValueError as why:
            return False, *unchanged, str(why)
        if result:
            source, target, names = result
            moved += 1
            brought += names
    if not moved:
        return True, *unchanged, "idempotent"
    asked = {normalize_symbol_query(s).rpartition(".")[2] for s in wanted}
    others = [name for name in brought if name not in asked and "." not in name] if not is_markdown else []
    return True, source, target, f"success (with {', '.join(others)})" if others else "success"


def _relocate_one(source_content: str, target_content: str, source_uri: str, target_uri: str, symbol: str,
                  comment: Optional[str]) -> Optional[Tuple[str, str, List[str]]]:
    """(source, target, the names moved) after the byte-exact cut and paste of one part, None when it was moved already.
    An empty target gets a module docstring from the first sentence of `comment`."""
    lines = _lines_of(source_content)
    readable, target = _countable(lines), "\n".join(_lines_of(target_content))
    readable_target = _countable(target.split("\n"))
    part = _source_part(source_uri, readable, symbol)
    if part is None:
        is_markdown = _markdown_sections(source_uri, "") is not None
        same_kind = is_markdown == (_markdown_sections(target_uri, "") is not None)
        whole = re.sub(r'^#{1,6}\s+', '', symbol.strip()) if is_markdown else normalize_symbol_query(symbol)
        if whole and same_kind and (_has(target_uri, readable_target, whole) or _has(target_uri, readable_target, symbol)):
            return None
        close = _close_headings(source_uri, readable, symbol)
        hint = f" Did you mean {' or '.join(repr(name) for name in close)}?" if close else ""
        moved = _find_sections(_markdown_sections(target_uri, readable_target) or [], symbol)[0] if is_markdown else []
        if moved:  # by its [ID] or slug, which may be another section's: said, not taken for done
            hint += f" '{target_uri}' has '{moved[0]['name']}': if that is the one, it was moved already."
        if is_markdown and "," in symbol:
            hint += " In Markdown one move takes one heading, commas included: send one RELOCATE for each."
        raise ValueError(f"Symbol '{symbol}' not found in source file '{source_uri}'.{hint}")
    twin = _there_already(target_uri, readable_target, part)
    if twin:
        raise AlreadyThere(f"'{target_uri}' already has '{twin}', and a move only adds, it never replaces. "
                           "Delete the one there first, in a block above this one, or give one of the two another name.")
    text = "\n".join(lines[part["start_line"] - 1:part["end_line"]]).strip()
    if not target.strip():
        new_target = _format_new_module_docstring(target_uri, comment) + text + "\n"
    else:
        t_lines = target.split("\n")
        at = _first_use(target_uri, readable_target, part["names"], t_lines)
        above, below = t_lines[:at], "\n".join(t_lines[at:]).strip("\n")
        while above and not above[-1].strip():
            above.pop()
        new_target = "\n\n\n".join(chunk for chunk in ("\n".join(above), text, below) if chunk) + "\n"
    return _cut(lines, part["start_line"], part["end_line"]), new_target, part["names"]


def _first_use(uri: str, readable: str, names: List[str], lines: List[str]) -> int:
    """How many of the target's lines go above what is moved in: all of them, but in Python only those above the first
    statement that uses one of its names at import time, and above that statement's own comment."""
    if Path(InSetuURI(uri).path or uri).suffix.lower() != ".py":
        return len(lines)
    uses = [PythonLanguageProvider.find_first_import_time_reference_line(readable, name) for name in names]
    first = min((line - 1 for line in uses if line), default=len(lines))
    if first == len(lines):
        return first
    margin = len(lines[first]) - len(lines[first].lstrip())
    comments = {tok.start[0] for tok in tokenize.generate_tokens(io.StringIO(readable).readline) if tok.type == tokenize.COMMENT
                and tok.start[1] == margin and tok.line.lstrip().startswith("#")}
    top = first
    while top in comments:  # line numbers count from 1, so `top` is the line right above
        top -= 1
    return top or first  # a comment that opens the file is the file's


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