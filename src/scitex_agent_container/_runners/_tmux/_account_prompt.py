"""Claude Code's menu for a session that was started under another account.

    This session belongs to another account
    Started as    ...
    Logged in as  ...
    > Exit Claude Code
      Change login
      Copy to ... and continue

No answer is safe to automate: the preselected one quits, and the last one
hands the conversation to a different account. Only a person may choose.
"""

from __future__ import annotations

import re

__all__ = ["OTHER_ACCOUNT", "OTHER_ACCOUNT_HELP", "is_menu", "session_of_other_account"]

OTHER_ACCOUNT = "session-other-account"

OTHER_ACCOUNT_HELP = (
    "%s: the session it should continue was started under another Claude account "
    "than the one this agent is logged in with. No keys were sent. Select the "
    "account that owns the session (spec.claude.account or credentials_file) "
    "and start again."
)


def session_of_other_account(content: str) -> bool:
    return "This session belongs to another account" in content


def is_menu(content: str) -> bool:
    """A menu marks its selected row like the input line marks typed text."""
    return re.search(r"enter to confirm", content, re.IGNORECASE) is not None
