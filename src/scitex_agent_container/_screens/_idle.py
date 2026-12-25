"""An agent that has finished and waits for nobody gets told to go on.

It stands at its empty prompt, and neither it nor one of its subagents has written
an entry into the transcript for :attr:`Idle.after` minutes. Status files do not
count: a timer may renew them while the agent itself does nothing.

Text that somebody typed and has not sent is never touched. The suggestion that
Claude Code prints in grey into an empty box is not such a text.

It gets at most :data:`ENOUGH` messages. When it is idle again after the last one, it
has no work: a person hears so once, and it gets no message until it has worked
for :data:`WORK_S` in one go, or :attr:`Idle.rest` minutes have passed. A short answer
to the message, or a timer that wakes it for a moment, is no work.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from functools import partial
from typing import Callable, Iterable, Sequence

from .._runners._tmux._unscrolled import NotTyped
from ..runtimes._pane_acceptance import is_accepting
from ..runtimes._tui_queue import holds_only, input_box, queue_turn_in_pane
from ._life import IDLE_SUFFIX, Life
from ._memory import Record
from ._tmux import Screens, ScreenUnreadable

#: Messages to an agent that does not work in between.
ENOUGH = 3
#: Seconds of work in one go that are more than an answer to the message.
WORK_S = 300.0
#: Minutes without a message after a person was told that it needs new work.
REST_MIN = 360.0

_STYLE = re.compile(r"\x1b\[([0-9;:]*)m")
_OTHER_ESCAPES = re.compile(
    r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9;:?]*[A-Za-z]|.)"
)


#: What switches a style on or off: faint, and the reverse video of a cursor.
_FAINT = {"2": True, "22": False, "": False}
_REVERSE = {"7": True, "27": False, "": False}


def _styles(codes: str) -> list[str]:
    """The styles in one sequence, "" for the end of all; colours are left out."""
    found, left = [], iter(codes.split(";"))
    for code in left:
        if code in ("38", "48", "58"):  # a colour; its numbers are no styles
            for _ in range({"5": 1, "2": 3}.get(next(left, ""), 0)):
                next(left, "")
        else:
            found.append(code.lstrip("0"))
    return found


def without_grey(styled: str) -> str:
    """The plain text of ``capture-pane -e`` without what is printed faint.

    Claude Code draws its cursor on the first sign of a grey text: that sign is in
    reverse video and not faint (measured with 2.1.358). It belongs to the grey text.
    """
    parts: list[tuple[str, bool, bool]] = []
    faint = reverse = False
    at = 0
    for style in [*_STYLE.finditer(styled), None]:
        text = _OTHER_ESCAPES.sub("", styled[at : style.start() if style else None])
        if text:
            parts.append((text, faint, reverse))
        if style:
            at = style.end()
            for code in _styles(style.group(1)):
                faint = _FAINT.get(code, faint)
                reverse = _REVERSE.get(code, reverse)
    kept = []
    for (text, grey, cursor), (_, grey_next, _) in zip(
        parts, [*parts[1:], ("", False, False)]
    ):
        on_grey = cursor and len(text) == 1 and grey_next
        kept.append("\n" * text.count("\n") if grey or on_grey else text)
    return "".join(kept)


@dataclass
class _Pane:
    """One pane in the words of :func:`queue_turn_in_pane`."""

    screens: Screens
    pane: str
    in_front: Callable[[], bool]
    pasted: bool = False
    entered: bool = False

    def capture_content(self, name: str) -> str:
        return without_grey(self.screens.styled(self.pane))

    def _only_claude(self) -> None:
        if not self.in_front():
            raise NotTyped("Claude Code is not the running program in this pane")

    def paste_unless_scrolled(self, name: str, text: str) -> None:
        self._only_claude()
        self.screens.paste_unless_scrolled(self.pane, text)
        self.pasted = True

    def press_unless_scrolled(self, name: str, key: str) -> None:
        self._only_claude()
        self.screens.press_unless_scrolled(self.pane, key)
        self.entered = True


@dataclass(frozen=True)
class Idle:
    """Whom to tell to go on, after how many minutes, and with which words."""

    after: float
    message: str
    life: Life
    left_out: Sequence[str] = ()
    #: Minutes without a message once it is known that the agent has no work.
    rest: float = REST_MIN
    sleep: Callable[[float], None] = time.sleep

    def may_be_idle(self, name: str) -> bool:
        return name.endswith(IDLE_SUFFIX) or name in self.left_out

    def go_on(
        self,
        screens: Screens,
        name: str,
        place: str,
        record: Record,
        now: float,
        apply: bool,
    ) -> str:
        """Tell an idle agent to go on. Returns what was done, "" for nothing.

        ``place`` is the pane in which it was seen, see :attr:`._tmux.Screen.place`.
        """
        pane = None
        try:
            screen = screens.read(name)
            pane = _Pane(
                screens, screen.pane, partial(self.life.in_front, name, screen.pid)
            )
            text = pane.capture_content(name)
            waits = is_accepting(text) and input_box(text) == ""
            if screen.scrolled or screen.place != place or not waits:
                return ""
            last = self.life.signs(name, screen.pid).transcript
            if last is None:
                return "at its prompt, how long is not known"
            minutes = int((now - max(last, record.over_at, record.nudged_at)) // 60)
            if minutes < self.after:
                return ""
            if not pane.in_front():
                return "Claude Code is not the running program there, nothing was typed"
            self._begin_anew(name, screen.pid, record, now)
            if record.nudges >= ENOUGH:
                if not record.gave_up_at:
                    record.gave_up_at = now
                    record.note = (
                        f"idle again after {ENOUGH} messages, it needs new work"
                    )
                return f"idle for {minutes} min, it needs new work"
            if not apply:
                return f"idle for {minutes} min, would tell it to go on"
            sent = queue_turn_in_pane(pane, name, self.message, sleep_fn=self.sleep)
            if not pane.pasted:
                return f"idle for {minutes} min, nothing could be typed now"
            record.nudged_at = now
            # Enter was pressed and the message is no longer in the box: Claude Code
            # took it, also when a question then hid the box.
            if sent or (
                pane.entered
                and not holds_only(pane.capture_content(name), self.message)
            ):
                record.nudges += 1
        except ScreenUnreadable as exc:
            if pane and pane.pasted:
                record.nudged_at = now
                record.nudges += pane.entered
            record.note = f"could not be told to go on: {exc}"
            return record.note
        if sent is None:
            record.note = f"idle for {minutes} min, the message to go on was not taken"
            return record.note
        return f"idle for {minutes} min, sac told it to go on"

    def _begin_anew(
        self, name: str, pid: int | None, record: Record, now: float
    ) -> None:
        """Forget the messages so far when the agent worked or sac waited long."""
        if not record.nudges:
            return
        rested = record.gave_up_at and now - record.gave_up_at >= self.rest * 60
        if rested or self.life.worked_since(name, pid, record.nudged_at) >= WORK_S:
            record.nudges, record.gave_up_at = 0, 0.0


class IdleRound:
    """One run over all sessions. Two of them may show the same pane (grouped
    sessions of tmux): it gets one message, and both remember it."""

    def __init__(self, idle: Idle, seen: Iterable[tuple[str, Record]]):
        self.idle = idle
        self.records: dict[str, list[Record]] = {}
        self.done: set[str] = set()
        for place, record in seen:
            self.records.setdefault(place, []).append(record)
        for records in self.records.values():
            self._share(
                max(records, key=lambda r: (r.nudged_at, r.gave_up_at)), records
            )

    @staticmethod
    def _share(known: Record, records: list[Record]) -> None:
        for record in records:
            record.nudged_at, record.nudges = known.nudged_at, known.nudges
            record.gave_up_at = known.gave_up_at

    def go_on(
        self,
        screens: Screens,
        name: str,
        place: str,
        record: Record,
        now: float,
        apply: bool,
    ) -> str:
        if self.idle.may_be_idle(name):
            return ""
        if place in self.done:
            return "shows the same pane as another session"
        self.done.add(place)
        did = self.idle.go_on(screens, name, place, record, now, apply)
        self._share(record, self.records.get(place, []))
        return did


__all__ = ["ENOUGH", "REST_MIN", "WORK_S", "Idle", "IdleRound", "without_grey"]
