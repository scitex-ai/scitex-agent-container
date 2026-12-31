"""Hand a message to a Claude Code pane that is in the middle of a turn.

Claude Code takes text typed during a turn, shows it as "Queued" and reads it
at the next step of that turn (measured 2026-12-23 on Claude Code with Opus
5.6: two messages, one of them long, were both read about 3 s later).

This is a separate, explicit route and not the default. In August 2026 queued
messages were not reliably read, which is why :mod:`._pane_acceptance` refuses
a busy pane; one good measurement does not change that for every sender.

THE PROOF IS THE INPUT BOX, NOT THE TEXT. A long message shows only its
beginning once queued and only its end while typed, so searching for the text
fails exactly there. The box is seen empty, then holding something, then empty
again after Enter. Anything else is reported as not delivered.

ENTER ONLY FOR OUR OWN TEXT. Somebody else may type into the same box between any
two looks. Enter is pressed only while the box holds the message and nothing else.
Claude Code shows a paste of several lines, or a long one, as "[Pasted text #1 +3
lines]" (measured with 2.1.358), and only the end of a text that is taller than the
box. What it hides cannot be compared.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable

import scitex_logging as slogging

from .._runners._tmux._unscrolled import NotTyped
from . import _pane_acceptance
from .prompts import is_ready

logger = slogging.getLogger(__name__)

_RULE = "───"
_PROMPT = "❯"
#: What the box shows while earlier messages wait: it holds no text of its own.
_WAITING = "Press up to edit queued messages"
#: What the box shows in place of a paste, or of the middle of a very long one.
#: Without spaces, see :func:`_flat`.
_HIDDEN = re.compile(
    r"\[(?:Pastedtext#\d+(?:\+\d+lines?)?|\.{3}Truncatedtext#\d+\+\d+lines?\.{3}|"
    r"Image#\d+)\]"
)


@dataclass(frozen=True)
class QueuedReceipt:
    """A message Claude Code holds until the next step of the current turn."""

    status: str = "queued"
    delivery_mode: str = "queue"
    message: str = (
        "the agent is mid-turn; Claude Code queued the message and reads it at "
        "the next step of this turn"
    )


def input_box(pane: str) -> str | None:
    """Text in Claude's input box, "" when it is empty, None when not visible."""
    return _box(pane)[0]


def _box(pane: str) -> tuple[str | None, bool]:
    """The text in the input box, and whether its beginning is out of sight.

    The box is what stands between the last two horizontal rules. Its top rule
    may carry a counter ("─── ↑ 3 more ───") when the text is longer than it.
    """
    rows = (pane or "").splitlines()
    rules = [i for i, row in enumerate(rows) if row.lstrip().startswith(_RULE)]
    if len(rules) < 2:
        return None, False
    top, bottom = rules[-2], rules[-1]
    body = " ".join(" ".join(rows[top + 1 : bottom]).split())
    scrolled = "more" in rows[top]
    if not body.startswith(_PROMPT) and not scrolled:
        return None, False
    text = body.removeprefix(_PROMPT).strip()
    return "" if text == _WAITING else text, scrolled


def _flat(text: str) -> str:
    """``text`` without what a terminal changes: spaces, line ends, joined signs."""
    return "".join(unicodedata.normalize("NFC", text).split())


def holds_only(pane: str, message: str) -> bool:
    """True when the input box holds ``message`` and nothing that is not from it."""
    box, scrolled = _box(pane)
    if not box:
        return False
    parts = [re.escape(part) for part in _HIDDEN.split(_flat(box))]
    # One message is one paste; a second one is from somebody else.
    if len(parts) > 2:
        return False
    pattern = (".*" if scrolled else "") + ".*".join(parts)
    return re.fullmatch(pattern, _flat(message), re.DOTALL) is not None


def _left_the_box(box: str | None, typed: str) -> bool:
    """True when ``typed`` was taken: the box is empty or holds something new.

    A box that begins like ``typed`` may be the same text with a change by a
    person, so it proves nothing.
    """
    if not box:
        return box == ""
    return box[0] != typed[0] and _flat(typed) not in _flat(box)


@dataclass(frozen=True)
class InputBox:
    """How a terminal program shows the text that is typed and not yet sent."""

    program: str
    #: The text in the box, "" when it is empty, None when no box is visible.
    read: Callable[[str], str | None]
    #: True when the box holds this message and nothing that is not from it.
    holds_only: Callable[[str, str], bool]
    #: False while Enter may answer a question instead of sending the message.
    takes_enter: Callable[[str], bool]


CLAUDE = InputBox("Claude Code", input_box, holds_only, is_ready)


def why_not_queueable(pane: str, box_of: InputBox = CLAUDE) -> str | None:
    """Why a message cannot be typed into this pane now, or None."""
    if not is_ready(pane):
        return "a modal is blocking the input (not at the main prompt)"
    box = box_of.read(pane)
    if box is None:
        return (
            f"no {box_of.program} input box is visible, so queueing cannot be proven"
        )
    if box:
        return "the input box already holds text that somebody has not sent"
    return None


def queue_turn_in_pane(
    mux: Any,
    name: str,
    text: str,
    *,
    poll_s: float = 0.2,
    step_timeout_s: float = 3.0,
    paste_timeout_s: float = 15.0,
    max_enters: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
    box_of: InputBox = CLAUDE,
) -> QueuedReceipt | None:
    """Queue ``text`` behind the current turn; None when that is not proven."""
    #: What the box showed when Enter was pressed for the first time.
    typed: str | None = None

    def wait_for(wanted: Callable[[str], bool], timeout_s: float) -> str | None:
        """The screen, once it is as wanted in two looks in a row."""
        hits = 0
        for _ in range(max(2, round(timeout_s / poll_s))):
            sleep_fn(poll_s)
            pane = mux.capture_content(name)
            hits = hits + 1 if wanted(pane) else 0
            if hits == 2:
                return pane
        return None

    def can_submit(pane: str) -> bool:
        # The footer is gone while Claude Code takes in a large paste, and also
        # while it asks a question. Enter is safe only once it is back.
        same = typed is None or box_of.read(pane) == typed
        return box_of.takes_enter(pane) and same and box_of.holds_only(pane, text)

    reason = why_not_queueable(mux.capture_content(name), box_of)
    if reason is not None:
        logger.warning("message NOT queued for %s: %s", name, reason)
        return None

    try:
        mux.paste_unless_scrolled(name, text)
    except NotTyped as exc:
        logger.warning("message NOT queued for %s: %s", name, exc)
        return None
    why = "the input box did not take it, or holds other text too"
    for _ in range(max_enters):
        # Before every key: Enter into a question that popped up meanwhile
        # would answer it.
        pane = wait_for(can_submit, paste_timeout_s)
        if pane is None:
            break
        typed = box_of.read(pane) or ""
        try:
            mux.press_unless_scrolled(name, "Enter")
        except NotTyped as exc:
            why = str(exc)
            break
        if wait_for(
            lambda pane: _left_the_box(box_of.read(pane), typed), step_timeout_s
        ):
            return QueuedReceipt()
    logger.error(
        "message NOT queued for %s: it was typed but not taken (%s), and may still "
        "stand in the input box. Look with: tmux attach -t %s",
        name,
        why,
        name,
    )
    return None


def is_mid_turn(pane: str) -> bool:
    """True when the pane would refuse an ordinary turn only because it is busy."""
    return _pane_acceptance.is_busy(pane) or _pane_acceptance.has_queued_input(pane)


__all__ = [
    "CLAUDE",
    "InputBox",
    "QueuedReceipt",
    "holds_only",
    "input_box",
    "is_mid_turn",
    "queue_turn_in_pane",
    "why_not_queueable",
]
