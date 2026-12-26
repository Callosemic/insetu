"""Lifts Yomama patch and pasted directive blocks out of chat text and leaves everything around them as written.

`find_blocks` reads the blocks line by line with the parser's own markers. A caller puts CUT_MARK, on a line of its own,
where each block stood, and `close_cuts` takes the marks out: a code fence goes only together with the block it held.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from .parser import (
    _MARKER_CLOSE_RE,
    _MARKER_FILE_RE,
    _MARKER_ID_RE,
    _MARKER_OPEN_RE,
    _MARKER_SEP_RE,
    _clean_marker_candidate,
    _parse_kv_directive_lines,
)

CUT_MARK = "\x00insetu:cut\x00"

_BODY_KINDS = ("SEARCH", "SEARCH REGEX", "TEXTEDIT", "JSON_PATCH")
# Blocks the patch parser doesn't know. Inside an edit's body they are its text.
_ASIDE_OPEN_RE = re.compile(
    r'^[ \t]*(?:<[ \t]*){3,}(?:(TASK_?MANAGE)[ \t]*|(QUERY_CONTEXT|TEXT_SEARCH|CALL_CAPABILITY)\b.*)$', re.IGNORECASE)
_ASIDE_CLOSE_RE = re.compile(rf'{_MARKER_CLOSE_RE.pattern}|^[ \t]*>{{7}}[ \t]*(?:REPLACE|EXECUTE)\b', re.IGNORECASE)
_LOOSE_CHEVRONS_RE = re.compile(r'^[ \t]*(?:>[ \t]*)+$')
_FILE_LINE_RE = re.compile(r'^[ \t]*(?:<[ \t]*){3,}FILE[ \t]*:[^\r\n]*\r?$', re.MULTILINE)
_FENCE_LINE_RE = re.compile(r'^[ \t\xa0]*(?:(`{3,})([^`\r\n]*)|(~{3,})([^\r\n]*))\r?\n?$')


def _split_lines(text: str) -> List[str]:
    """Lines as the parser counts them (only at a newline), line ends kept."""
    return re.findall(r'[^\n]*\n|[^\n]+', text)


def _marks(text: str) -> List[str]:
    """Each line as the parser tests it for a marker, "" for a line that can't be one."""
    cleaned = (_clean_marker_candidate(line.rstrip("\r\n").replace("\xa0", " ")) for line in _split_lines(text))
    return [line if line.lstrip()[:1] in ("<", "=", ">") else "" for line in cleaned]


def _block_end(marks: List[str], start: int, kind: str) -> Tuple[bool, int]:
    """(True, the line that closes the block opened on line `start`), or (False, the line of the next block, or the
    text's end, that comes first)."""
    close = _ASIDE_CLOSE_RE if kind == "ASIDE" else _MARKER_CLOSE_RE
    for i in range(start + 1, len(marks)):
        if "<" in marks[i] and (_MARKER_FILE_RE.match(marks[i]) or _MARKER_OPEN_RE.match(marks[i])
                                or kind not in _BODY_KINDS and _ASIDE_OPEN_RE.match(marks[i])):
            return False, i
        m = close.match(marks[i]) if ">" in marks[i] else None
        if m and not (kind.startswith("SEARCH") and m.group(1) == "EXECUTE"):
            return True, i
    return False, len(marks)


def find_blocks(text: str) -> List[Dict[str, Any]]:
    """Every closed block in the text, in order. A marker counts only on a line of its own, as the parser reads it. Each has
    its `kind`, the lines of its `body`, and as line numbers its `start` (its own FILE, ID and COMMENT lines included) and
    `end`. `file` is what the FILE line it stands under names and `header` that line; "" and None for a directive that
    names its files itself, and for a task or query block with no FILE line of its own."""
    lines = _split_lines(text)
    marks = _marks(text)
    blocks: List[Dict[str, Any]] = []
    header: Optional[int] = None
    head: Optional[int] = None
    in_comment, i, unclosed = False, 0, 0  # no edit opened before line `unclosed` is closed
    while i < len(lines):
        mark = marks[i]
        if not mark:
            if lines[i].strip() and not in_comment:
                head = None
            i += 1
            continue
        if _MARKER_FILE_RE.match(mark):
            header = head = i
            in_comment = False
            i += 1
            continue
        aside, opened = _ASIDE_OPEN_RE.match(mark), _MARKER_OPEN_RE.match(mark)
        if _MARKER_ID_RE.match(mark) or opened and opened.group(1) == "COMMENT":
            head = i if head is None else head
            in_comment = bool(opened)
            i += 1
            continue
        kind = ""
        if aside:
            kind = "ASIDE"
        elif opened:
            kind = " ".join(opened.group(1).split())
        elif header is not None and i >= unclosed and _MARKER_SEP_RE.match(mark):  # read as a SEARCH that lost its marker
            kind = "SEARCH"
        closed, end = _block_end(marks, i, kind) if kind else (False, 0)
        if kind in _BODY_KINDS and not closed:
            unclosed = end
        if closed:
            body = lines[i + 1:end]
            while end + 1 < len(lines) and _LOOSE_CHEVRONS_RE.match(marks[end + 1]):
                end += 1
            named = {} if aside or kind in _BODY_KINDS else _parse_kv_directive_lines(body)
            own = head is not None and header is not None and head <= header
            under = None if aside and not own or named.get("FROM") or named.get("FILE") or named.get("SCOPE") else header
            blocks.append({"kind": (aside.group(1) or aside.group(2)).upper() if aside else kind, "body": body, "header": under,
                           "file": _MARKER_FILE_RE.match(marks[under]).group(1).strip() if under is not None else "",
                           "start": i if head is None else head, "end": end})
            i = end
        if kind or not in_comment:
            head, in_comment = None, False
        i += 1
    return blocks


def mark_blocks(text: str, blocks: List[Dict[str, Any]], cut: List[Dict[str, Any]]) -> str:
    """`text` with a CUT_MARK in place of each `cut` one of its `blocks`. A FILE line stays while another block stands
    under it."""
    lines = _split_lines(text)
    gone = {id(b) for b in cut}
    needed = {b["header"] for b in blocks if id(b) not in gone}
    for block in cut:
        for i in {block["header"], *range(block["start"], block["end"] + 1)} - needed - {None}:
            lines[i] = ""
        lines[block["end"]] = CUT_MARK + "\n"
    return "".join(lines)


def close_cuts(text: str) -> str:
    """Takes the marks out of `text`, each with the code fence that held nothing else. One blank line stays where a block
    was; every other character is kept as written, and a line inside a block still in the text is never read as a fence."""
    if CUT_MARK not in text:
        return text
    lines = _split_lines(text)
    in_block = {i for b in find_blocks(text) for i in range(b["start"], b["end"] + 1)}
    fences = {i: m for i, m in ((i, _FENCE_LINE_RE.match(line)) for i, line in enumerate(lines) if i not in in_block) if m}
    closers = [(i, m.group(1) or m.group(3)) for i, m in fences.items() if not (m.group(2) or m.group(4) or "").strip(" \t\xa0")]
    reached: Dict[str, int] = {}  # per fence, how far `closers` has been searched for one that closes it
    kept: List[str] = []
    i = 0
    while i < len(lines):
        stop = i + 1
        if i in fences:
            fence = fences[i].group(1) or fences[i].group(3)
            k = next((k for k in range(reached.get(fence, 0), len(closers)) if closers[k][0] > i and closers[k][1].startswith(fence)), len(closers))
            reached[fence] = k
            end = closers[k][0] if k < len(closers) else len(lines)
            other = next((n for n in range(stop, end) if lines[n].strip() not in ("", CUT_MARK)), end)
            if other == end and any(lines[n].strip() for n in range(stop, end)):
                kept.append(CUT_MARK + "\n")
                i = end + 1
                continue
            stop = end + 1 if end < len(lines) else stop
        kept.extend(lines[i:stop])
        i = stop
    out: List[str] = []
    after_cut = False
    for line in kept:
        if line.strip() == CUT_MARK:
            while out and not out[-1].strip():
                out.pop()
            if out:
                out.append("\r\n" if out[-1].endswith("\r\n") else "\n")
            after_cut = True
        elif line.strip() or not after_cut:
            out.append(line)
            after_cut = False
    return "".join(out)


def strip_yomama_blocks_keep_prose(raw_text: str) -> str:
    """The prose around a reply's patch and probe blocks, with the code samples in it as written."""
    raw_text = raw_text or ""
    blocks = find_blocks(raw_text)
    return close_cuts(_FILE_LINE_RE.sub(CUT_MARK, mark_blocks(raw_text, blocks, blocks))).strip()
