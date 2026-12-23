"""Claude Code's notice about its new autocompact default.

Measured 2026-12-23 with Claude Code 2.1.316, after the start of an agent::

    Autocompact now defaults to 400k tokens
    ...
    ❯ Apply (all models)
      Apply (Haiku 5.5 only)
      Keep 1M
    enter to confirm · esc to close

Enter would change a setting for all models. Escape closes the notice and
changes nothing.
"""

from __future__ import annotations

import re

__all__ = ["autocompact_notice"]

_TITLE = re.compile(r"^\s*Autocompact now defaults to\b", re.M)
_CHOICE = re.compile(r"^\s*[❯›>]?\s*Apply \(all models\)\s*$", re.M)
_FOOTER = re.compile(r"^\s*enter to confirm\b.*\besc to close\b", re.I | re.M)


def autocompact_notice(content: str) -> bool:
    """The notice is open and waits for an answer."""
    return all(p.search(content) for p in (_TITLE, _CHOICE, _FOOTER))
