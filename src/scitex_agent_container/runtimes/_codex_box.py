"""The input box of Codex, in the words of :mod:`._tui_queue`.

The box is the last row that begins with "›", with the rows below it up to a rule, or
up to the footer behind an empty row. An empty box shows a hint in grey, so the
screen must come without its grey text (:func:`.._screens._idle.without_grey`).

The footer is no sign that Enter is safe: it may change while the box holds text. A
question takes the place of the box; then the last "›" stands before an answer, which
is not our message, so Enter is not pressed.
"""

from __future__ import annotations

import re

from ._tui_queue import InputBox, _flat

_MARKERS = ("›", "»")
_RULE = "───"
#: What Codex shows in place of a long paste, without spaces.
_HIDDEN = re.compile(r"\[PastedContent\d+chars\]")


def _texts(pane: str) -> list[str]:
    """What the box may hold, the likely text first; [] when there is no box.

    Without a rule the last block of rows is the footer, unless that was grey.
    """
    rows = [row.strip() for row in (pane or "").splitlines()]
    at = [i for i, row in enumerate(rows) if row.startswith(_MARKERS)]
    if not at:
        return []
    rows = [rows[at[-1]][1:], *rows[at[-1] + 1 :]]
    rule = next((i for i, row in enumerate(rows) if row.startswith(_RULE)), None)
    whole = "\n".join(rows[:rule]).rstrip()
    if rule is not None:
        return [whole]
    above, parted, _ = whole.rpartition("\n\n")
    return [above, whole] if parted else [whole]


def codex_input_box(pane: str) -> str | None:
    """Text in the input box, "" when it is empty, None when not visible."""
    texts = _texts(pane)
    return " ".join(texts[0].split()) if texts else None


def codex_holds_only(pane: str, message: str) -> bool:
    """True when the box shows the message, or its end when it is taller than the box."""
    wanted = _flat(message)
    for text in filter(None, map(_flat, _texts(pane))):
        parts = [re.escape(part) for part in _HIDDEN.split(text)]
        # One message is one paste; a second one is from somebody else.
        if len(parts) <= 2 and re.fullmatch(
            ".*" + ".*".join(parts), wanted, re.DOTALL
        ):
            return True
    return False


CODEX = InputBox("Codex", codex_input_box, codex_holds_only, lambda pane: True)

__all__ = ["CODEX", "codex_holds_only", "codex_input_box"]
