"""Strips Yomama patch and pasted directive blocks from chat text while preserving surrounding prose."""

import re

_YOMAMA_BLOCK_STRIP_RE = re.compile(
    r'(?:```(?:text|python|javascript|js|json|yaml|markdown|md)?[ \t]*\n)?'
    r'(?:[ \t]*(?:<[ \t]*){3,}FILE:[^\n]*\n)?'
    r'(?:[ \t]*(?:<[ \t]*){3,}ID:[^\n]*\n)?'
    r'(?:[ \t]*(?:<[ \t]*){3,}COMMENT\n[\s\S]*?\n)?'
    r'^[ \t]*(?:<[ \t]*){3,}(?:SEARCH(?:\s+REGEX)?|TEXTEDIT|JSON_PATCH|RELOCATE|RENAME|MOVE_FILE|ARCHIVE_FILE|DELETE_FILE|TASK_?MANAGE|QUERY_CONTEXT|CALL_CAPABILITY)\b[\s\S]*?'
    r'^[ \t]*(?:>[ \t]*){1,}(?:REPLACE|EXECUTE)[ \t]*(?:\n[ \t]*(?:>[ \t]*)+$)*'
    r'(?:\n```)?',
    re.MULTILINE,
)


_FENCED_REGION_RE = re.compile(r'^[ \t]*(`{3,}|~{3,})[^\n]*\n([\s\S]*?)^[ \t]*\1[ \t]*$', re.MULTILINE)


_FENCE_OPEN_LINE_RE = re.compile(r'^[ \t\xa0]*(?:(`{3,})[^`\r\n]*|(~{3,})[^\r\n]*)\r?\n?$')


def strip_blocks_from_text(text: str, strip_fn) -> str:
    """Cuts blocks matched by `strip_fn` out of `text`, dropping any code fence that held nothing else and preserving all other characters."""
    lines, out, buf, i = text.splitlines(keepends=True), [], [], 0
    while i < len(lines):
        m = _FENCE_OPEN_LINE_RE.match(lines[i])
        mk = (m.group(1) or m.group(2)) if m else ""
        j = next((k for k in range(i + 1, len(lines)) if re.match(rf'^[ \t\xa0]*{re.escape(mk[0])}{{{len(mk)},}}[ \t\xa0]*\r?\n?$', lines[k])), -1) if mk else -1
        if j != -1:
            if buf:
                out.append(strip_fn("".join(buf))); buf.clear()
            body = "".join(lines[i + 1:j])
            stripped = strip_fn(body)
            out.extend(lines[i:j + 1] if stripped == body else ((lines[i], stripped, lines[j]) if stripped.strip() else ()))
            i = j + 1
            continue
        buf.append(lines[i]); i += 1
    return "".join(out) + (strip_fn("".join(buf)) if buf else "")


def _strip_fenced_patch_regions(text: str) -> str:
    """A code fence whose content is only patch blocks goes whole, fence lines included, whatever its language or fence length."""
    def _one(match: "re.Match") -> str:
        inner = match.group(2)
        if "<<<<<<<" not in inner:
            return match.group(0)
        remaining = _YOMAMA_BLOCK_STRIP_RE.sub("\n", inner)
        remaining = re.sub(r'^[ \t]*<<<<<<< FILE:[^\n]*$', '', remaining, flags=re.MULTILINE)
        return "" if not remaining.strip() else match.group(0)
    return _FENCED_REGION_RE.sub(_one, text)


def strip_yomama_blocks_keep_prose(raw_text: str) -> str:
    """Strips raw Yomama patch/probe blocks and empty code fences while preserving surrounding conversational prose."""
    if not raw_text or "<<<<<<<" not in raw_text:
        return (raw_text or "").strip()
    cleaned = _strip_fenced_patch_regions(raw_text)
    cleaned = _YOMAMA_BLOCK_STRIP_RE.sub("\n", cleaned)
    cleaned = re.sub(r'^[ \t]*<<<<<<< FILE:[^\n]*$', '', cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r'```(?:text|python|javascript|js|json|yaml|markdown|md)?\s*```', '', cleaned)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()
