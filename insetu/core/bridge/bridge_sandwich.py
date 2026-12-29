"""
insetu.core.bridge.bridge_sandwich
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Tier 2 Deterministic Sandwich-Weighted Anchor Healer (`find_sandwich_fuzzy_anchor`)
and 3-Way Overlapping Chunk Rebaser (`rebase_overlapping_block_in_memory`).
"""

import difflib
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from insetu.core.utils_core import three_way_merge_text

SANDWICH_MIN_SIMILARITY = 0.85  # the healer's own floor for a match; a heal stays the author's only within it (12-22)
_EXACT_SCORE_LIMIT = 100_000  # what's left between the alike front and back is scored exactly up to len(a) x len(b) (odd, repetitive text took ~15 s at 1,000,000 and takes under a second here)

_TRIVIAL_BOUNDARY_LINES = frozenset({
    "{", "}", "};", ");", "});", "]);", "]", ")", "else:", "try:", "finally:", "pass", "break", "continue", "return",
})


def _is_nontrivial_anchor_line(stripped_line: str) -> bool:
    clean = stripped_line.strip()
    if not clean or clean in _TRIVIAL_BOUNDARY_LINES:
        return False
    return len(clean) >= 8 or any(tok in clean for tok in ("def ", "class ", "function ", "export ", "return ", "="))


def find_sandwich_fuzzy_anchor(file_lines: List[str], block_lines: List[str]) -> Optional[Dict[str, Any]]:
    """
    Tier 2 Deterministic Sandwich-Weighted Anchor Healer:
    Locates candidate windows in `file_lines` where the top k_top and bottom k_bot lines of `block_lines`
    match verbatim (the 'sandwich bread') and the interior lines have minor whitespace/comment/token drift.
    """
    s_non_empty = [
        (idx, l.strip())
        for idx, l in enumerate(block_lines)
        if l.strip() and l.strip().upper() != "{{UNTIL}}"
    ]
    if len(s_non_empty) < 2 or any(l.strip().upper() == "{{UNTIL}}" for l in block_lines):
        return None

    f_non_empty = [(idx, l.strip()) for idx, l in enumerate(file_lines) if l.strip()]
    if len(f_non_empty) < len(s_non_empty):
        return None

    m_len = len(s_non_empty)
    s_texts = [t for _, t in s_non_empty]
    s_joined = "\n".join(s_texts)
    first_s_text = s_texts[0]
    last_s_text = s_texts[-1]
    max_span_delta = max(3, int(round(m_len * 0.25)))
    min_w_len = max(2, m_len - max_span_delta)
    max_w_len = m_len + max_span_delta

    top_positions = [pos for pos, (_, txt) in enumerate(f_non_empty) if txt == first_s_text]
    bot_positions = [pos for pos, (_, txt) in enumerate(f_non_empty) if txt == last_s_text]

    candidate_windows: List[Tuple[int, int]] = []
    seen_win = set()
    for t_pos in top_positions:
        for b_pos in bot_positions:
            w_len = b_pos - t_pos + 1
            if min_w_len <= w_len <= max_w_len and (t_pos, b_pos) not in seen_win:
                seen_win.add((t_pos, b_pos))
                candidate_windows.append((t_pos, b_pos))

    if m_len >= 3:
        for t_pos in top_positions:
            if t_pos + 1 < len(f_non_empty) and f_non_empty[t_pos + 1][1] == s_texts[1]:
                b_est = min(len(f_non_empty) - 1, t_pos + m_len - 1)
                if (t_pos, b_est) not in seen_win and (b_est - t_pos + 1) >= min_w_len:
                    seen_win.add((t_pos, b_est))
                    candidate_windows.append((t_pos, b_est))
        for b_pos in bot_positions:
            if b_pos - 1 >= 0 and f_non_empty[b_pos - 1][1] == s_texts[-2]:
                t_est = max(0, b_pos - m_len + 1)
                if (t_est, b_pos) not in seen_win and (b_pos - t_est + 1) >= min_w_len:
                    seen_win.add((t_est, b_pos))
                    candidate_windows.append((t_est, b_pos))

    if not candidate_windows or len(candidate_windows) > 60:
        return None

    scored_candidates: List[Dict[str, Any]] = []
    for t_pos, b_pos in candidate_windows:
        w_slice = f_non_empty[t_pos : b_pos + 1]
        w_texts = [t for _, t in w_slice]
        w_len = len(w_texts)

        k_top = 0
        while k_top < min(w_len, m_len) and w_texts[k_top] == s_texts[k_top]:
            k_top += 1

        k_bot = 0
        while k_bot < min(w_len - k_top, m_len - k_top) and w_texts[w_len - 1 - k_bot] == s_texts[m_len - 1 - k_bot]:
            k_bot += 1

        both_ends = (k_top >= 1 and k_bot >= 1)
        one_strong_end = (k_top >= 2 or k_bot >= 2)
        if not both_ends and not one_strong_end:
            continue

        matched_boundary_lines = s_texts[:k_top] + (s_texts[m_len - k_bot :] if k_bot > 0 else [])
        if not any(_is_nontrivial_anchor_line(l) for l in matched_boundary_lines):
            continue

        boundary_score = min(
            1.0,
            (0.35 if both_ends else 0.15)
            + 0.15 * min(k_top, 3)
            + 0.15 * min(k_bot, 3),
        )
        line_ratio = difflib.SequenceMatcher(None, s_texts, w_texts).ratio()
        char_ratio = difflib.SequenceMatcher(None, s_joined, "\n".join(w_texts)).ratio()
        interior_score = 0.5 * line_ratio + 0.5 * char_ratio
        composite_score = 0.45 * boundary_score + 0.55 * interior_score

        if char_ratio < SANDWICH_MIN_SIMILARITY:
            continue
        if both_ends and composite_score < 0.90:
            continue
        if not both_ends and (composite_score < 0.93 or char_ratio < 0.92):
            continue

        start_f_idx = w_slice[0][0]
        end_f_idx = w_slice[-1][0]
        scored_candidates.append({
            "match_idx": start_f_idx,
            "actual_span": (end_f_idx - start_f_idx) + 1,
            "matched_baseline_f_idx": start_f_idx,
            "matched_last_content_f_idx": end_f_idx,
            "baseline_s_idx": s_non_empty[0][0],
            "last_content_s_idx": s_non_empty[-1][0],
            "unmatched_first_prefix": "",
            "unmatched_last_suffix": "",
            "tier": 2,
            "sandwich_score": round(composite_score, 4),
            "k_top": k_top,
            "k_bot": k_bot,
        })

    if not scored_candidates:
        return None

    scored_candidates.sort(key=lambda c: (c["sandwich_score"], c["k_top"] + c["k_bot"]), reverse=True)
    best = scored_candidates[0]
    best_start = best["match_idx"]
    best_end = best_start + best["actual_span"]

    for other in scored_candidates[1:]:
        o_start = other["match_idx"]
        o_end = o_start + other["actual_span"]
        overlaps = not (o_end <= best_start or o_start >= best_end)
        if not overlaps and (best["sandwich_score"] - other["sandwich_score"]) < 0.15:
            return None

    return best


def rebase_overlapping_block(
    original_content: Optional[str],
    current_content: str,
    block: Dict[str, Any],
    *,
    apply_block_fn: Callable[..., Tuple[bool, str, str]],
    normalize_payload_fn: Callable[..., str],
    find_anchors_fn: Callable[..., List[Dict[str, Any]]],
    silent: bool = True,
) -> Tuple[bool, str, str]:
    """
    Tier 2 Deterministic Overlap Rebaser:
    1. Context-Edge Shrinking: Trims unchanged top/bottom sandwich padding lines (search == replace)
       if the core mutated hunk + surviving context still anchors uniquely in `current_content`.
    2. In-Memory 3-Way Rebase (O -> A vs. O -> B): Applies the block to `original_content` (O) to produce (B),
       and runs `three_way_merge_text(O, A, B)`.
    """
    if not original_content or original_content == current_content:
        return False, current_content, "error"

    orig_norm = original_content.replace("\r\n", "\n").replace("\xa0", " ")
    curr_norm = current_content.replace("\r\n", "\n").replace("\xa0", " ")

    ok_orig, target_b_content, orig_status = apply_block_fn(orig_norm, dict(block), silent=True)
    if not ok_orig or orig_status in ("genesis", "error") or str(orig_status).startswith("ambiguous:"):
        return False, current_content, "error"
    if orig_status in ("no_op", "idempotent"):
        return True, current_content, orig_status

    search_str = normalize_payload_fn(block.get("search", ""), reference_content=orig_norm)
    replace_str = normalize_payload_fn(block.get("replace", ""), reference_content=orig_norm)
    s_lines = search_str.split("\n")
    r_lines = replace_str.split("\n")

    prefix_len = 0
    while (
        prefix_len < len(s_lines)
        and prefix_len < len(r_lines)
        and s_lines[prefix_len].strip() == r_lines[prefix_len].strip()
    ):
        prefix_len += 1

    suffix_len = 0
    while (
        suffix_len < (len(s_lines) - prefix_len)
        and suffix_len < (len(r_lines) - prefix_len)
        and s_lines[len(s_lines) - 1 - suffix_len].strip() == r_lines[len(r_lines) - 1 - suffix_len].strip()
    ):
        suffix_len += 1

    if prefix_len > 0 or suffix_len > 0:
        curr_lines = curr_norm.split("\n")
        for trim_top in range(0, prefix_len + 1):
            for trim_bot in range(0, suffix_len + 1):
                if trim_top == 0 and trim_bot == 0:
                    continue
                s_end = len(s_lines) - trim_bot if trim_bot > 0 else len(s_lines)
                r_end = len(r_lines) - trim_bot if trim_bot > 0 else len(r_lines)
                shrunk_s = s_lines[trim_top:s_end]
                shrunk_r = r_lines[trim_top:r_end]
                non_empty_s = [l for l in shrunk_s if l.strip()]
                if len(non_empty_s) < 2 and sum(len(l.strip()) for l in non_empty_s) < 18:
                    continue
                matches = find_anchors_fn(curr_lines, shrunk_s, allow_boundary_partial=False)
                if len(matches) == 1:
                    shrunk_block = {
                        **block,
                        "search": "\n".join(shrunk_s),
                        "replace": "\n".join(shrunk_r),
                        "_pre_normalized": True,
                    }
                    ok_shrunk, shrunk_out, shrunk_stat = apply_block_fn(curr_norm, shrunk_block, silent=True)
                    if ok_shrunk and shrunk_stat == "success":
                        if not silent:
                            print("  └─ 🛡️  Overlap Rebase: Trimmed overlapped sandwich padding and anchored cleanly.")
                        return True, shrunk_out, "overlap_rebased"

    merge_res = three_way_merge_text(orig_norm, curr_norm, target_b_content)
    if isinstance(merge_res, tuple):
        merged_ok, merged_text = merge_res
    elif isinstance(merge_res, dict):
        merged_ok = bool(merge_res.get("clean"))
        merged_text = str(merge_res.get("merged") or "")
    else:
        merged_ok, merged_text = False, ""
    if merged_ok and merged_text != curr_norm:
        if not silent:
            print("  └─ 🛡️  Overlap Rebase: Merged concurrent patch hunks via 3-way buffer rebase.")
        return True, merged_text, "overlap_rebased"

    return False, current_content, "overlapping_conflict"


def heal_keeps_sandwich(original: Dict[str, Any], healed: List[Tuple[str, Dict[str, Any]]], filepath: str) -> bool:
    """Authorship §3 (round 4): a heal is a match fix, and stays the content's author's, only when it is one exact block
    in the file the block named, with its replacement unchanged, and its SEARCH keeps the original's first and last
    lines exactly while the lines between them keep their count and stay at least SANDWICH_MIN_SIMILARITY alike (the
    owner's call 12-22, amending the dictated rule). Anything else (changed edges, a middle that grew, shrank or was
    rewritten, new replacement content, another file, an extra block) is content the healer wrote. The middle is
    scored by `middle_likeness`."""
    if len(healed) != 1:
        return False
    target, block = healed[0]
    if str(target) != str(filepath) or original.get("type", "exact") != "exact" or block.get("type", "exact") != "exact":
        return False
    if (block.get("replace") or "") != (original.get("replace") or ""):
        return False
    old, new = (original.get("search") or "").splitlines(), (block.get("search") or "").splitlines()
    if not (len(old) >= 2 and len(old) == len(new) and old[0] == new[0] and old[-1] == new[-1]):
        return False
    return middle_likeness(old[1:-1], new[1:-1]) >= SANDWICH_MIN_SIMILARITY


def middle_likeness(old: List[str], new: List[str]) -> float:
    """How alike two middles are (the owner's design, 12-22): each line trimmed of whitespace at both ends; the
    characters alike from the front and from the back count first, and at SANDWICH_MIN_SIMILARITY or more that floor
    decides; otherwise only what's left between them is scored exactly (difflib, no junk heuristic) when it is small,
    and when it isn't, the lines are paired by position, each differing pair scored exactly within one shared budget
    (past it a pair counts as unlike, so a very long or very odd middle goes to the person). The total is
    (front + back + what's left alike) over the middles' length, like difflib's ratio. The trim is for this score
    only: the edges, the replacement and the text that is matched and written are compared untrimmed."""
    a, b = "\n".join(line.strip() for line in old), "\n".join(line.strip() for line in new)
    total = len(a) + len(b)
    if a == b:
        return 1.0
    front = len(os.path.commonprefix([a, b]))
    back = len(os.path.commonprefix([a[front:][::-1], b[front:][::-1]]))
    alike = front + back
    if 2 * alike / total >= SANDWICH_MIN_SIMILARITY:
        return 2 * alike / total
    rest_a, rest_b = a[front:len(a) - back], b[front:len(b) - back]
    if len(rest_a) * len(rest_b) <= _EXACT_SCORE_LIMIT:
        alike += sum(m.size for m in difflib.SequenceMatcher(None, rest_a, rest_b, autojunk=False).get_matching_blocks())
        return 2 * alike / total
    # Too big to score whole: pair the trimmed lines by position (the middles have the same line count), each identical
    # pair whole and each differing pair exactly while the budget lasts (then as unlike), with the line breaks.
    lines_a, lines_b = a.split("\n"), b.split("\n")
    alike, budget = min(len(lines_a), len(lines_b)) - 1, 3 * _EXACT_SCORE_LIMIT
    for x, y in zip(lines_a, lines_b):
        if x == y:
            alike += len(x)
        elif len(x) * len(y) <= min(budget, _EXACT_SCORE_LIMIT):  # one pair never takes the whole budget
            budget -= len(x) * len(y)
            alike += sum(m.size for m in difflib.SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks())
    return 2 * max(alike, 0) / total


def machine_written(original: Dict[str, Any], healed: List[Tuple[str, Dict[str, Any]]], filepath: str) -> set:
    """The ids of the healed blocks the healer wrote (empty when the heal keeps the sandwich)."""
    return set() if heal_keeps_sandwich(original, healed, filepath) else {str(b.get("id")) for _fp, b in healed if b.get("id")}


def deletes_or_replaces(telemetry: Dict[str, Any]) -> bool:
    """Whether the patch waits for a person because it deletes a file or puts a new one over it."""
    return any((p.get("gate") or {}).get("code") in ("DESTRUCTIVE_DELETE", "OVERWRITE_EXISTING") for p in telemetry.get("patches") or [])


def hold_machine_heals(sync_data: Dict[str, Any], machine_cells: set, persons_live_call: bool) -> None:
    """The step-down rule (the owner, 12-22): a person's live call whose heal wrote blocks beyond a match fix was
    evaluated, not written, whole. It says so with its own status, `held_for_review` (never `dry_run_evaluated`, which
    is a dry run the person asked for), the reason and the blocks waiting on them, ahead of anything else that also
    stops it; only the person's new apply of those blocks writes them."""
    if persons_live_call and machine_cells:
        other = sync_data.get("message") if sync_data.get("status") in ("action_required", "failed") else None
        sync_data.update(status="held_for_review", held_for_review=sorted(machine_cells), message=(
            f"You asked to apply, but the repair rewrote {len(machine_cells)} block(s) beyond a match fix (changed edges, a middle "
            "that changed by more than a little, replacement or file), so nothing was written: review the repaired blocks, then apply."
            + (f" Also: {other}" if other else "")))
