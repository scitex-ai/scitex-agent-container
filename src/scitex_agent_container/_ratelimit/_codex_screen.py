"""Is a Codex agent idle, with nothing in its input box?

An empty box of Codex shows a hint, for example "Ask Codex to do anything", so
the words alone do not tell a hint from text that somebody has not sent. The
style does: Codex draws the hint dim and typed text normally (measured on Codex
0.180.0). So the screen is read together with its escape sequences.
"""

from __future__ import annotations

import re
import subprocess

_ESCAPE = re.compile(r"\x1b\[([0-9;:]*)([A-Za-z])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_MARKERS = ("›", "»")
_BACKGROUND = re.compile(r"\bbackground (?:terminal|task|agent)", re.I)
_LAST_ROWS = 15


def _rows(screen: str) -> list[list[tuple[str, bool]]]:
    """Each row as (character, is it dim). A style goes on over a line end."""
    dim, at = False, 0
    rows: list[list[tuple[str, bool]]] = [[]]
    while at < len(screen):
        code = _ESCAPE.match(screen, at)
        if code is not None:
            at = code.end()
            if code.group(2) == "m":
                dim = _dim_after(code.group(1), dim)
            continue
        if screen[at] == "\n":
            rows.append([])
        else:
            rows[-1].append((screen[at], dim))
        at += 1
    return rows


def _dim_after(numbers: str, dim: bool) -> bool:
    values = [part or "0" for part in numbers.split(";")]
    while values:
        value = values.pop(0)
        if value in ("38", "48", "58"):  # a colour: its own numbers follow
            del values[: 2 if values[:1] == ["5"] else 4]
        elif value == "2":
            dim = True
        elif value in ("0", "22"):
            dim = False
    return dim


def why_codex_not_quiet(screen: str | None) -> str | None:
    """Why a restart would disturb the agent on this styled screen, or None."""
    from ..runtimes._pane_acceptance import refusal_reason

    if not screen:
        return "its screen could not be read"
    rows = _rows(screen)
    texts = ["".join(char for char, _ in row) for row in rows]
    reason = refusal_reason("\n".join(texts))
    if reason:
        return reason
    if any(map(_BACKGROUND.search, [t for t in texts if t.strip()][-_LAST_ROWS:])):
        return "it has background work running"
    boxes = [i for i, text in enumerate(texts) if text.lstrip().startswith(_MARKERS)]
    if not boxes:
        return "no input box of Codex is visible"
    box = [cell for cell in rows[boxes[-1]] if not cell[0].isspace()][1:]
    if not box or not all(dim for _, dim in box):
        return "the input box may hold text that somebody has not sent"
    return None


def styled_screen(name: str) -> str | None:
    """The screen of agent ``name`` with its escape sequences."""
    from .._runners._tmux._target import exact_target
    from ..cli_pkg._auth_status import _agent_of, _list_tui_sessions

    sessions = [s for s in _list_tui_sessions() if _agent_of(s) == name]
    if not sessions:
        return None
    # stx-allow: fallback (reason: the session can vanish between list and capture. None means "could not be read"; the caller then leaves the agent alone and reports that.)
    try:
        out = subprocess.run(
            ["tmux", "capture-pane", "-t", exact_target(sessions[0]), "-p", "-J", "-e"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


__all__ = ["styled_screen", "why_codex_not_quiet"]
