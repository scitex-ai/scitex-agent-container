"""Claude Code folder-trust picker without option numbers.

Measured 2026-12-22 on the first launch in an untrusted folder::

    ❯ No, exit
      Yes, I trust this folder
    Enter to confirm · Esc to cancel

The cursor starts on "No, exit", so the older ``1`` + Enter answer quits
Claude. It is answered in two frames, each decided from what is on screen:
Down while the cursor is on "No", Enter only once it is seen on "Yes". A
dropped Down is then repeated instead of confirming the exit.
"""

from __future__ import annotations

import re

__all__ = ["trust_cursor_on_no", "trust_cursor_on_yes"]

_CURSOR = "[❯›>]"
_NO_SELECTED = re.compile(
    rf"^\s*{_CURSOR}\s*No, exit\s*\n\s+Yes, I trust this folder\s*$", re.M
)
_YES_SELECTED = re.compile(
    rf"^\s*No, exit\s*\n\s*{_CURSOR}\s*Yes, I trust this folder\s*$", re.M
)


def trust_cursor_on_no(content: str) -> bool:
    """The picker is open with "No, exit" selected."""
    return "Enter to confirm" in content and bool(_NO_SELECTED.search(content))


def trust_cursor_on_yes(content: str) -> bool:
    """The picker is open with "Yes, I trust this folder" selected."""
    return "Enter to confirm" in content and bool(_YES_SELECTED.search(content))
