"""TEXTEDIT: an edit marked inside the text itself, found by its words whatever the spaces, wraps and indentation."""
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .bridge_fuzzy import apply_block_in_memory, normalize_patch_payload, word_changes


# A word with the spaces and line ends before it; at the end of a text, spaces alone.
_SPACED_WORD_RE = re.compile(r'[ \t\n]*[^ \t\n]+|[ \t\n]+')


def _split_spaces(unit: str) -> Tuple[str, str]:
    word = unit.lstrip(" \t\n")
    return unit[:len(unit) - len(word)], word


def _find_spans(content: str, needle: str) -> List[Tuple[int, int]]:
    """Every place `needle` stands in `content` as written, else word for word, with any spaces or one line end between two
    words matching any other. Part of a longer line counts only when no whole line fits."""
    if not needle.strip():
        return []
    spans = [m.span() for m in re.finditer(re.escape(needle), content)]
    if not spans:
        pattern = ""
        for before, word in map(_split_spaces, _SPACED_WORD_RE.findall(needle.strip())):
            ends = before.count("\n")  # an empty line stays one
            pattern += (rf"(?:[ \t]*\n){{{ends}}}[ \t]*" if ends > 1 else r"(?:[ \t]*\n[ \t]*|[ \t]+)" if before else "") + re.escape(word)
        spans = [m.span() for m in re.finditer(pattern, content)]

    def is_whole_line(span: Tuple[int, int]) -> bool:
        return not (content[:span[0]].rpartition("\n")[2] + content[span[1]:].partition("\n")[0]).strip()

    return [span for span in spans if is_whole_line(span)] or spans


def _rewrite_keeping_spaces(found: str, search: str, replace: str, unseen: bool) -> Optional[str]:
    """`found` is `search` as the file spaces, wraps and indents it. The same text changed into `replace`: what the two
    have in common stays the file's, and a changed word or line keeps the file's spaces before it. None when the patch's
    lines aren't indented as the file's and a new line's place can't be told from them: never guessed, a wrong
    indentation can be valid Python or YAML. `unseen`: the text begins inside an indented line."""
    def indent(unit: str) -> str:
        return _split_spaces(unit)[0].rpartition("\n")[2]

    old, new, have = (_SPACED_WORD_RE.findall(text) for text in (search, replace, found))
    places: Dict[str, Set[str]] = {}  # an indentation in the patch -> the file's, for the lines they share
    for o, h in zip(old, have):
        if "\n" in o and "\n" in h and _split_spaces(o)[1]:
            places.setdefault(indent(o), set()).add(indent(h))
    as_the_file = all(there == {here} for here, there in places.items()) and (places or not unseen)
    mixed = any(here and there == {here} for here, there in places.items())  # some lines as the file has them, some not
    out: List[str] = []
    for tag, i1, i2, j1, j2 in word_changes(old, new):
        if tag == "equal":
            out += have[i1:i2]
            continue
        pairs = list(zip(old[i1:i2], have[i1:i2]))
        lines = [(o, h) for o, h in pairs if "\n" in o]
        line_for_line = len(lines) == sum("\n" in unit for unit in new[j1:j2])
        for unit in new[j1:j2]:
            before, word = _split_spaces(unit)
            changed = [lines.pop(0)] if line_for_line and "\n" in before else pairs if "\n" not in before else []
            theirs = next((_split_spaces(h)[0] for o, h in changed if _split_spaces(o)[0] == before), None)
            if theirs is None and "\n" in before and word and not as_the_file:
                there = places.get(indent(unit), set())
                if unseen or mixed and there != {indent(unit)} or len(there) != 1 or before.count("\n") > 1:  # below an empty line it may also stand at the margin
                    return None
                theirs = before[:before.rindex("\n") + 1] + next(iter(there))
            out.append((before if theirs is None else theirs) + word)
    return "".join(out)


def apply_textedit_in_memory(content: str, block: Dict[str, Any], silent: bool = False) -> Tuple[bool, str, str]:
    """Applies a <<<<<<< TEXTEDIT block ({{-delete}} / {{+insert}}), given as the text before and after it (`search`,
    `replace`). Text that stands in several places is `ambiguous:LINES`, a new line whose place the patch's indentation
    doesn't tell is `unclear_indentation`."""
    content_norm = (content or "").replace('\r\n', '\n')
    search_str = normalize_patch_payload(block.get("search", ""), reference_content=content_norm)
    replace_str = normalize_patch_payload(block.get("replace", ""), reference_content=content_norm)

    if not search_str.strip():
        return True, replace_str, "genesis"
    if search_str == replace_str:
        return True, content_norm, "no_op"

    old, new, lead, tail = search_str, replace_str, "", ""
    if old not in content_norm:  # the spaces around it say nothing about the file's
        old = search_str.strip()
        lead, tail = search_str.split(old, 1)
    spans = _find_spans(content_norm, old) if new.endswith(tail) else []
    if len(spans) > 1:
        return False, content, "ambiguous:" + ", ".join(str(content_norm.count("\n", 0, start) + 1) for start, _end in spans[:5])
    if spans:
        start, end = spans[0]
        new = new[:len(new) - len(tail)]
        line_start = content_norm.rfind("\n", 0, start) + 1
        if not content_norm[line_start:start].strip():  # from the start of its line, so its indentation counts too
            start, old, new = line_start, f"\n{lead}{old}", f"\n{new}"
            written = _rewrite_keeping_spaces("\n" + content_norm[start:end], old, new, unseen=False)
        else:
            written = _rewrite_keeping_spaces(content_norm[start:end], old, new.removeprefix(lead), unseen=content_norm[line_start] in " \t")
        if written is None:
            return False, content, "unclear_indentation"
        updated = content_norm[:start] + (written.removeprefix("\n") if old[:1] == "\n" else written) + content_norm[end:]
        if updated == content_norm:
            return True, content_norm, "idempotent"
        return True, updated, "success"

    # Idempotency check: if replace_str already exists contiguously
    if replace_str.strip() and _find_spans(content_norm, replace_str):
        return True, content_norm, "idempotent"

    # Fallback to line-based apply_block_in_memory (marked _pre_normalized so macros are not expanded twice)
    return apply_block_in_memory(
        content_norm,
        {"search": search_str, "replace": replace_str, "_pre_normalized": True},
        silent=silent,
    )
