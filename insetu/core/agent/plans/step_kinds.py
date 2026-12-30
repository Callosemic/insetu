"""The words a plan's step may take, with each word's kind, side and mode."""

from dataclasses import dataclass
import functools
from importlib import resources
from typing import Any, Dict, Optional, Tuple

EPISTEMIC_MODES: Tuple[str, ...] = ("explore", "plan", "edit", "verify", "audit", "explain")
STEP_KINDS_PROMPT_URI: str = "ctx://prompts/.templates/agent/step_kinds.md"


@dataclass(frozen=True)
class StepKindInfo:
    """Resolved metadata for a single plan step word."""
    word: str
    kind: str
    side: str
    mode: str
    is_talk: bool


_STEP_KIND_ROWS: Tuple[StepKindInfo, ...] = (
    StepKindInfo("inquire", "inquire", "open", "explore", False),
    StepKindInfo("lookup", "inquire", "fixed", "explore", False),
    StepKindInfo("reframe", "reframe", "open", "plan", False),
    StepKindInfo("plan", "reframe", "fixed", "plan", False),
    StepKindInfo("experiment", "experiment", "open", "edit", False),
    StepKindInfo("edit", "experiment", "fixed", "edit", False),
    StepKindInfo("interpret", "interpret", "open", "explain", False),
    StepKindInfo("explain", "interpret", "fixed", "explain", False),
    StepKindInfo("challenge", "challenge", "open", "audit", False),
    StepKindInfo("check", "challenge", "fixed", "audit", False),
    StepKindInfo("imagine", "imagine", "open", "explain", True),
    StepKindInfo("propose", "imagine", "fixed", "explain", True),
    StepKindInfo("weigh", "weigh", "open", "explain", True),
    StepKindInfo("grade", "weigh", "fixed", "explain", True),
    StepKindInfo("reflect", "reflect", "open", "explain", True),
    StepKindInfo("improve", "reflect", "fixed", "explain", True),
    StepKindInfo("ping", "ping", "open", "explain", True),
    StepKindInfo("acknowledge", "ping", "fixed", "explain", True),
)

STEP_KIND_WORDS: Tuple[str, ...] = tuple(row.word for row in _STEP_KIND_ROWS)
_STEP_KIND_BY_WORD: Dict[str, StepKindInfo] = {row.word: row for row in _STEP_KIND_ROWS}


def resolve_step_kind(word: Any) -> Optional[StepKindInfo]:
    """Returns the row of the table for a step's word (`kind`, `side`, `mode`, `is_talk`), or None for any other word."""
    if not isinstance(word, str):
        return None
    return _STEP_KIND_BY_WORD.get(word.strip().lower())


def resolve_step_mode(word: Any) -> str:
    """Resolves a step word to its epistemic mode; omitted (`None`) defaults to `'edit'`, while unknown or dropped words fall back safely to `'explain'`."""
    if word is None:
        return "edit"
    info = resolve_step_kind(word)
    return info.mode if info is not None else "explain"


def format_invalid_step_kind_error(task_id: str, bad_kind: Any) -> str:
    """Formats the canonical ValueError/parse error for an invalid plan step kind."""
    return f"Task '{task_id}' declared invalid kind {bad_kind!r}. Valid kinds: {', '.join(STEP_KIND_WORDS)}."


@functools.lru_cache(maxsize=1)
def step_kinds_prompt_text() -> str:
    """Returns the canonical 18-word step-kinds guide from prompts/step_kinds.md."""
    return (
        resources.files("insetu.core.agent")
        .joinpath("prompts")
        .joinpath("step_kinds.md")
        .read_text(encoding="utf-8")
        .strip()
    )
