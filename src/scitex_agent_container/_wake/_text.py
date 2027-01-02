"""Names and texts of the files in a wake folder. No text is ever in an error."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from .._listen._agent_name import is_agent_name

_NAME = re.compile(r"(?P<agent>.+?)--(?P<id>[A-Za-z0-9._-]{1,80})\.txt")
#: A terminal would take these as keys: Esc, Ctrl-C, the end of a paste.
_KEYS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_LONGEST_NUMBER = ", part 99999 of 99999, read all parts first"


class Refused(ValueError):
    """This file can never be delivered; the text says why."""


def named(file: str) -> tuple[str, str]:
    """Agent and ID of ``NAME--ID.txt``."""
    found = _NAME.fullmatch(file)
    if found is None or not is_agent_name(found["agent"]):
        raise Refused("the name is not NAME--ID.txt")
    return found["agent"], found["id"]


def refuse_unless_plain(info: os.stat_result) -> None:
    if stat.S_ISLNK(info.st_mode):
        raise Refused("it is a link")
    if not stat.S_ISREG(info.st_mode):
        raise Refused("it is not a plain file")


def text_in(path: Path, most: int) -> str:
    """The text of ``path``, without following a link that came there meanwhile."""
    try:
        file = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise Refused(f"it cannot be read ({type(exc).__name__})") from exc
    with os.fdopen(file, "rb") as opened:
        refuse_unless_plain(os.fstat(file))
        data = opened.read(most + 1)
    if len(data) > most:
        raise Refused(f"it is longer than {most} bytes")
    try:
        text = data.decode("utf-8").replace("\r\n", "\n").rstrip("\n")
    except UnicodeDecodeError:
        raise Refused("it is not UTF-8 text") from None
    if not text.strip():
        raise Refused("it is empty")
    if _KEYS.search(text):
        raise Refused("it holds control characters")
    return text


def _head(id_: str, number: int = 1, count: int = 1) -> str:
    if count == 1:
        return f"(wake {id_}) "
    first = ", read all parts first" if number == 1 else ""
    return f"(wake {id_}, part {number} of {count}{first}) "


def parts_of(text: str, id_: str, most: int) -> list[str]:
    """``text`` in pieces of at most ``most`` bytes, each with its ID and number.

    The pieces without their heads are together exactly ``text``. The head also keeps
    a text that begins with "/" or "!" from being taken as a command of the program.
    """
    whole = _head(id_) + text
    if len(whole.encode()) <= most:
        return [whole]
    room = most - len(_head(id_)) - len(_LONGEST_NUMBER)
    pieces, start, size = [], 0, 0
    for at, sign in enumerate(text):
        width = len(sign.encode())
        if size + width > room:
            pieces.append(text[start:at])
            start, size = at, 0
        size += width
    pieces.append(text[start:])
    count = len(pieces)
    return [_head(id_, n, count) + piece for n, piece in enumerate(pieces, 1)]


def printable(name: str) -> str:
    """A file name that is safe on a screen and in a log."""
    return "".join(sign if sign.isprintable() else "?" for sign in name)


__all__ = [
    "Refused",
    "named",
    "parts_of",
    "printable",
    "refuse_unless_plain",
    "text_in",
]
