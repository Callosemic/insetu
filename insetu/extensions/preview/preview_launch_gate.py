"""Who may start which preview: the #148 stopgap (owner's call, 2026-12-17).

Every preview mode except static runs the repository's own code: a Vite or Storybook config, a Flask, Django or
Uvicorn app, a Streamlit, Gradio or Marimo script, MkDocs hooks, Hugo templates, a custom command. A machine can write
that code, so a machine starting such a server would run code nobody approved. Until the full preview design, a
machine may start a static preview only; a mode that runs repository code waits for a person. The host's own upkeep
(auto-start) runs one only when a person saved that mode, and a lease expiring relaunches only the mode that was
running. Static runs insetu's own interpreter (-I -S), never the repository's. A missing origin counts as a machine.
"""
from typing import Optional

from insetu.core.sdk import get_current_origin, origin_class

# The one mode that runs no repository code: insetu's own file server, on insetu's own python with -I -S.
MACHINE_STARTABLE_MODES = frozenset({"static"})


class PreviewApprovalRequired(Exception):
    """Raised when a repository's custom launch command has not been approved by a person."""

    def __init__(self, repo: str, command: str):
        super().__init__(f"Custom command for '{repo}' needs approval before it can run: {command}")
        self.repo = repo
        self.command = command


class PreviewPersonRequired(PreviewApprovalRequired):
    """Raised when a machine tries to start a preview mode that runs the repository's own code."""
    status = "needs_person"

    def __init__(self, repo: str, mode: str):
        super().__init__(repo, f"{mode} preview")
        self.mode = mode
        self.reason = (
            f"A '{mode}' preview runs the repository's own code, so a person must start it (Preview tab). "
            "A machine may start a static preview only, until the full preview design (#148). "
            "Auto-start runs it only when its Server Mode is saved in the Preview settings."
        )

    def __str__(self) -> str:
        return self.reason

    def __reduce__(self):  # copies and pickles rebuild from (repo, mode), not from the message
        return (type(self), (self.repo, self.mode))


def require_person_for_repo_code(repo: str, mode: str, configured_mode: str = "auto", only_mode: Optional[str] = None) -> None:
    """Raises PreviewPersonRequired unless this start may run `mode`.

    - A machine (or no known origin) may start static only.
    - The host's upkeep (auto-start at boot) may start static, or a mode a person saved; not one detected from files a
      machine can write (a machine adding vite.config.js must not change what boot runs).
    - A relaunch of a running server (a LAN lease expiring) runs only the mode it was running, whoever started it.
    """
    who = origin_class(get_current_origin())
    if only_mode is not None and mode != only_mode:
        raise PreviewPersonRequired(repo, mode)
    if mode in MACHINE_STARTABLE_MODES:
        return
    if who == "machine" or (who == "system" and configured_mode == "auto"):
        raise PreviewPersonRequired(repo, mode)
