"""Claude Code's screens for a session that was started under another account.

Measured 2026-12-23 with Claude Code 2.1.355 and a browser login::

    This session belongs to another account
    Started as    ...
    Logged in as  ...
    > Exit Claude Code
      Change login
      Copy to ... and continue

    Copy this session to ...?
    Continuing this conversation in a new account shares its history, ...
      Continue
    > Go Back

When Claude knows both accounts, the first screen has a fourth row: "Continue,
and don't ask again for ...".

sac chose the login of the agent from its spec, so the conversation goes with
it: the answers are "Copy to ... and continue" and "Continue". Both screens
preselect the row that gives up. So every answer is decided from the row that
is seen selected: move while it is another one, Enter only on the right one.

The copy is a new session with a new id; the next start finds it with
:mod:`..._lifecycle._carried_session`. An agent that logs in with a one-year
token never sees these screens: its session just continues.
"""

from __future__ import annotations

import re

__all__ = [
    "OTHER_ACCOUNT",
    "OTHER_ACCOUNT_HELP",
    "is_menu",
    "session_of_other_account",
    "wants_confirm",
    "wants_row_above",
    "wants_row_below",
]

OTHER_ACCOUNT = "session-other-account"

OTHER_ACCOUNT_HELP = (
    "%s: the session it should continue was started under another Claude account, "
    "and sac does not know the screen that asks what to do. No keys were sent. "
    "Attach to the terminal and answer it, or select the account that owns the "
    "session (spec.claude.account or credentials_file) and start again."
)

_OWNER_TITLE = "This session belongs to another account"
_COPY_TITLE = re.compile(r"^\s*Copy this session to .+\?\s*$", re.M)
_SELECTED = re.compile(r"^\s*[❯›>][ \t\xa0]*(\S.*?)\s*$", re.M)

#: Selected row -> key, for each of the two screens.
_OWNER_ROWS = (
    (re.compile(r"Exit Claude Code|Change login"), "Down"),
    (re.compile(r"Copy to .+ and continue"), "Enter"),
    (re.compile(r"Continue, and don['’]t ask again\b.*"), "Up"),
)
_COPY_ROWS = (
    (re.compile(r"Go Back"), "Up"),
    (re.compile(r"Continue"), "Enter"),
)


def session_of_other_account(content: str) -> bool:
    return _OWNER_TITLE in content or _COPY_TITLE.search(content) is not None


def is_menu(content: str) -> bool:
    """A menu marks its selected row like the input line marks typed text."""
    return re.search(r"enter to confirm", content, re.IGNORECASE) is not None


def _key(content: str) -> str | None:
    """The next key, or None: not one of the screens, or an unknown row."""
    if not is_menu(content):
        return None
    copy = _COPY_TITLE.search(content)
    if copy is not None:
        rows, screen = _COPY_ROWS, content[copy.end() :]
    elif _OWNER_TITLE in content:
        rows, screen = _OWNER_ROWS, content.rpartition(_OWNER_TITLE)[2]
    else:
        return None
    selected = _SELECTED.findall(screen)
    if len(selected) != 1:
        return None
    return next((key for row, key in rows if row.fullmatch(selected[0])), None)


def wants_row_below(content: str) -> bool:
    return _key(content) == "Down"


def wants_row_above(content: str) -> bool:
    return _key(content) == "Up"


def wants_confirm(content: str) -> bool:
    return _key(content) == "Enter"
