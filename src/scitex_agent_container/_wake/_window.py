"""Type one part into the window of an agent, Claude Code or Codex."""

from __future__ import annotations

import time
from typing import Callable, Iterable

from .._screens import Screens, ScreenUnreadable
from .._screens._idle import _Pane
from ..runtimes._codex_box import CODEX
from ..runtimes._tui_queue import (
    CLAUDE,
    InputBox,
    queue_turn_in_pane,
    why_not_queueable,
)
from ..runtimes._tui_session_names import candidate_session_names

_UNREADABLE = "the window could not be read"


def _look(screens: Screens, session: str) -> tuple[_Pane, InputBox, str | None]:
    """The pane, the box of the program in it, and why nothing can be typed now."""
    screen = screens.read(session)
    # Whatever runs there: Enter is pressed only once a box shows our own text.
    pane = _Pane(screens, screen.pane, lambda: True)
    shown = pane.capture_content(session)
    codex = CLAUDE.read(shown) is None and CODEX.read(shown) is not None
    box = CODEX if codex else CLAUDE
    if screen.scrolled:
        return pane, box, "somebody scrolls in the window"
    return pane, box, why_not_queueable(shown, box)


def window_of(agent: str, sessions: Iterable[str]) -> str | None:
    live = set(sessions)
    return next((n for n in candidate_session_names(agent) if n in live), None)


def why_not_now(screens: Screens, session: str) -> str | None:
    """Why a text would not be typed now, or None. Only looks."""
    try:
        return _look(screens, session)[2]
    except ScreenUnreadable:
        return _UNREADABLE


def type_part(
    screens: Screens,
    session: str,
    part: str,
    sleep: Callable[[float], None] = time.sleep,
) -> str | None:
    """None once the program has taken ``part``, else why it has not."""
    try:
        pane, box, why = _look(screens, session)
        if why:
            return why
        if queue_turn_in_pane(pane, session, part, sleep_fn=sleep, box_of=box):
            return None
    except ScreenUnreadable:
        return _UNREADABLE
    if pane.pasted:
        return "it was typed but not taken, and may still stand in the input box"
    return "nothing could be typed"


__all__ = ["type_part", "why_not_now", "window_of"]
