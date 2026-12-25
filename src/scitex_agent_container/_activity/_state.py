"""What an agent does, from the text of its pane. Pure: text in, answer out."""

from __future__ import annotations

from .._screens._read import LIMIT, PERMISSION, RESUME, STOPPED, read_screen
from ..runtimes._pane_acceptance import has_queued_input, is_accepting, is_busy
from ..runtimes._tui_queue import input_box
from ..runtimes.prompts import detect
from ._processes import CLAUDE

WORKING, IDLE, QUESTION = "working", "idle", "question"
STOPPED_STATE, UNKNOWN = "stopped", "unknown"
#: In the order in which a person wants to see them.
STATES = (QUESTION, IDLE, UNKNOWN, WORKING, STOPPED_STATE)
USED_UP = "usage limit"

_NOTES = {LIMIT: USED_UP, PERMISSION: "permission", RESUME: "how to resume"}
_CODEX_LIMITS = ("codex-usage-limit", "codex-rate-limit")


def read_state(text: str, program: str) -> tuple[str, str]:
    """The state, and in a few words why."""
    question = read_screen(text)
    if question and question.kind == STOPPED:
        return IDLE, USED_UP
    if question:
        return QUESTION, _NOTES.get(question.kind, "")
    if is_busy(text):
        return WORKING, ""
    if has_queued_input(text):
        return UNKNOWN, "queued input"
    if is_accepting(text) or (program == CLAUDE and input_box(text) is not None):
        return IDLE, ""
    asked = detect(text)
    if asked in _CODEX_LIMITS:
        return IDLE, USED_UP
    if asked:
        return QUESTION, asked.removeprefix("codex-").replace("-", " ")
    return UNKNOWN, ""


__all__ = [
    *("IDLE", "QUESTION", "STATES", "STOPPED_STATE", "UNKNOWN", "WORKING"),
    "read_state",
]
