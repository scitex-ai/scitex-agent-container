"""Does this screen of Claude Code wait for a person? Pure: text in, answer out.

A menu counts only while it is open: its footer ("Esc to cancel") must be the
end of the screen. Below a conversation that merely quotes a menu stands the
input box, so quoted words never count.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from .._ratelimit._banner import LIMIT_RE
from .._runners._tmux.auth_status import _strip_markers
from ..runtimes._pane_acceptance import is_busy
from ..runtimes.prompts import detect

LIMIT = "limit-menu"
PERMISSION = "permission-question"
RESUME = "resume-question"
OTHER = "other-question"
#: The limit message stands on the screen, but no menu is open.
STOPPED = "limit-message"

_FOOTER = re.compile(r"esc to\s+(?:cancel\b|c?a?n?c?e?…)", re.I)
_OPTION = re.compile(r"^\s*(❯)?\s*(\d)\.\s+(.*\S)")
_TOP_RULE = ("───", "▔▔▔")
#: Rows Claude Code draws below an open menu: the title of the session, which
#: ends in a rule, and the list of its agents.
_BELOW = re.compile(r"─\s*$|^\s*[●◯○] ")
_MENU_ROWS = 30
#: From the last option to the footer: "↑ 73 more lines", a wrapped row.
_HINT_ROWS = 4
_MARK_ROWS = 15
_LAST_ROWS = 12


@dataclass(frozen=True)
class Question:
    """What a session waits for. ``mark`` tells one question from the next."""

    kind: str
    mark: str = ""
    #: The number in front of "No"; only for a permission question.
    no_key: str = ""


def _footer_row(rows: list[str]) -> int | None:
    """The row of the footer when nothing but known decoration follows it."""
    index = len(rows) - 1
    while index > 0 and not _FOOTER.search(rows[index]):
        # A narrow terminal wraps the footer: "... · Esc to" / "cancel".
        pair = f"{rows[index - 1]} {rows[index].strip()}"
        found = _FOOTER.search(pair)
        if found and found.end() > len(rows[index - 1]) + 1:
            return index
        if not _BELOW.search(rows[index]):
            return None
        index -= 1
    return index if index > 0 else None


def _last(rows: list[str], text: str) -> int | None:
    found = [i for i, row in enumerate(rows) if row.strip() == text]
    return found[-1] if found else None


def _options(rows: list[str]) -> dict[str, str]:
    """``{"1": "Yes", "2": "No"}`` for a menu that fills ``rows``, else empty.

    ``rows`` lie between the question and the footer. The options must begin at
    once and reach down to the footer: a quoted menu above another dialog does
    not. One row carries the cursor.
    """
    found = {i: match for i, row in enumerate(rows) if (match := _OPTION.match(row))}
    if 0 not in found or len(rows) - max(found) > _HINT_ROWS:
        return {}
    if any(row.lstrip().startswith(_TOP_RULE) for row in rows):
        return {}
    numbers = [match.group(2) for match in found.values()]
    in_order = numbers == [str(n) for n in range(1, len(numbers) + 1)]
    if not in_order or sum(bool(match.group(1)) for match in found.values()) != 1:
        return {}
    return {match.group(2): match.group(3) for match in found.values()}


def _mark(rows: list[str], asked: int) -> str:
    """A fingerprint of the question: from the top of its box, or some rows above.

    Not the text itself: a command may hold a secret, and this is kept in a file.
    """
    rules = [i for i in range(asked) if rows[i].lstrip().startswith(_TOP_RULE)]
    start = rules[-1] if rules else max(0, asked - _MARK_ROWS)
    text = "\n".join(row.strip() for row in rows[start:])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _open_menu(rows: list[str], text: str) -> Question | None:
    footer = _footer_row(rows)
    if footer is None:
        return None
    menu = rows[max(0, footer - _MENU_ROWS) : footer + 1]

    asked = _last(menu, "What do you want to do?")
    if asked is not None:
        options = _options(menu[asked + 1 : -1]).values()
        if any(o.startswith("Stop and wait for limit to reset") for o in options):
            return Question(LIMIT)

    asked = _last(menu, "Do you want to proceed?")
    if asked is not None:
        options = _options(menu[asked + 1 : -1])
        no = [key for key, option in options.items() if re.match(r"No\b", option)]
        if len(no) == 1 and options["1"].startswith("Yes"):
            return Question(PERMISSION, _mark(menu, asked), no[0])

    if detect(text) == "resume-session":
        for index in range(len(menu)):
            options = _options(menu[index:-1])
            if options.get("2", "").startswith("Resume full session as-is"):
                return Question(RESUME)
    return Question(OTHER, _mark(menu, len(menu) - 1))


def read_screen(text: str) -> Question | None:
    """What the session on this screen waits for; ``None`` when for nothing."""
    rows = [row.rstrip() for row in text.replace("\xa0", " ").splitlines()]
    rows = [row for row in rows if row]
    question = _open_menu(rows, text)
    if question or is_busy(text):
        return question
    if any(LIMIT_RE.match(_strip_markers(row)) for row in rows[-_LAST_ROWS:]):
        return Question(STOPPED)
    return None


__all__ = [
    "LIMIT",
    "OTHER",
    "PERMISSION",
    "RESUME",
    "STOPPED",
    "Question",
    "read_screen",
]
