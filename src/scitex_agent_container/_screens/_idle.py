"""An agent that has finished and waits for nobody gets told to go on.

It stands at its empty prompt, and neither it nor one of its subagents has written
an entry into the transcript for :attr:`Idle.after` minutes. Status files do not
count: a timer may renew them while the agent itself does nothing.

Text that somebody typed and has not sent is never touched. The suggestion that
Claude Code prints in grey into an empty box is not such a text.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from ..runtimes._pane_acceptance import is_accepting
from ..runtimes._tui_queue import input_box, queue_turn_in_pane
from ._life import IDLE_SUFFIX, Life
from ._memory import Record
from ._tmux import Screens, ScreenUnreadable

#: Told to go on so often, each time within ``AGAIN_S`` of the last: it has no work.
NO_WORK_AFTER = 3
AGAIN_S = 3600.0

_STYLE = re.compile(r"\x1b\[([0-9;:]*)m")
_OTHER_ESCAPES = re.compile(
    r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9;:?]*[A-Za-z]|.)"
)


def without_grey(styled: str) -> str:
    """The plain text of ``capture-pane -e`` without what is printed faint."""
    kept, faint, at = [], False, 0
    for style in _STYLE.finditer(styled):
        if not faint:
            kept.append(styled[at : style.start()])
        else:
            kept.append("\n" * styled.count("\n", at, style.start()))
        at = style.end()
        codes = (style.group(1) or "0").split(";")
        if codes[0] in ("38", "48", "58"):  # a colour; its numbers are no styles
            continue
        for code in codes:
            if code in ("", "0", "22"):
                faint = False
            elif code == "2":
                faint = True
            elif code in ("38", "48", "58"):
                break
    kept.append("" if faint else styled[at:])
    return _OTHER_ESCAPES.sub("", "".join(kept))


@dataclass(frozen=True)
class _Pane:
    """One pane in the words of :func:`queue_turn_in_pane`."""

    screens: Screens
    pane: str

    def capture_content(self, name: str) -> str:
        return without_grey(self.screens.styled(self.pane))

    def send_text_literal(self, name: str, text: str) -> None:
        self.screens.paste(self.pane, text)

    def send_keys(self, name: str, *keys: str) -> None:
        for key in keys:
            self.screens.press_in(self.pane, key)


@dataclass(frozen=True)
class Idle:
    """Whom to tell to go on, after how many minutes, and with which words."""

    after: float
    message: str
    life: Life
    left_out: Sequence[str] = ()
    sleep: Callable[[float], None] = time.sleep

    def go_on(
        self,
        screens: Screens,
        name: str,
        pid: int | None,
        record: Record,
        now: float,
        apply: bool,
    ) -> str:
        """Tell an idle agent to go on. Returns what was done, "" for nothing."""
        if name.endswith(IDLE_SUFFIX) or name in self.left_out:
            return ""
        try:
            screen = screens.read(name)
            if screen.scrolled or not self._waits(screens, screen.pane):
                return ""
            last = self.life.signs(name, pid).transcript
            if last is None:
                return "at its prompt, how long is not known"
            minutes = int((now - max(last, record.over_at, record.nudged_at)) // 60)
            if minutes < self.after:
                return ""
            if not apply:
                return f"idle for {minutes} min, would tell it to go on"
            pane = _Pane(screens, screen.pane)
            sent = queue_turn_in_pane(pane, name, self.message, sleep_fn=self.sleep)
        except ScreenUnreadable as exc:
            record.note = f"could not be told to go on: {exc}"
            return record.note
        soon = now - record.nudged_at < AGAIN_S
        record.nudges = record.nudges + 1 if soon else 1
        record.nudged_at = now
        if sent is None:
            record.note = f"idle for {minutes} min, the message to go on was not taken"
            return record.note
        if record.nudges >= NO_WORK_AFTER:
            record.note = (
                f"idle again after {record.nudges} messages, it needs new work"
            )
        return f"idle for {minutes} min, sac told it to go on"

    def _waits(self, screens: Screens, pane: str) -> bool:
        text = without_grey(screens.styled(pane))
        return is_accepting(text) and input_box(text) == ""


__all__ = ["AGAIN_S", "NO_WORK_AFTER", "Idle", "without_grey"]
