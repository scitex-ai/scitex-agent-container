"""Claude Code folder-trust picker without option numbers.

Measured 2026-12-22 on the first launch in an untrusted folder::

    ❯ No, exit
      Yes, I trust this folder
    Enter to confirm · Esc to cancel

The cursor starts on "No, exit", so the older ``1`` + Enter answer quits
Claude. It is answered in two frames, each decided from what is on screen:
Down while the cursor is on "No", Enter only once it is seen on "Yes". A
dropped Down is then repeated instead of confirming the exit.

Measured 2026-12-23 in a folder that is a git repository: the same picker says
"Yes, I trust this repository" and writes "enter to confirm" in lower case.
"""

from __future__ import annotations

import re

__all__ = ["trust_cursor_on_no", "trust_cursor_on_yes"]

_CURSOR = "[❯›>]"
_YES = r"Yes, I trust this (?:folder|repository)"
_FOOTER = re.compile(r"^\s*enter to confirm\b", re.I | re.M)
_NO_SELECTED = re.compile(
    rf"^\s*{_CURSOR}\s*No, exit\s*\n\s+{_YES}\s*$", re.M
)
_YES_SELECTED = re.compile(
    rf"^\s*No, exit\s*\n\s*{_CURSOR}\s*{_YES}\s*$", re.M
)


def trust_cursor_on_no(content: str) -> bool:
    """The picker is open with "No, exit" selected."""
    return bool(_FOOTER.search(content) and _NO_SELECTED.search(content))


def trust_cursor_on_yes(content: str) -> bool:
    """The picker is open with "Yes, I trust this ..." selected."""
    return bool(_FOOTER.search(content) and _YES_SELECTED.search(content))
