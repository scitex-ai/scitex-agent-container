"""What the last looks saw: a small JSON file in the runtime folder of sac.

``{"last_run": {...}, "sessions": {NAME: Record}}``. ``last_run`` lets another
watcher see that this one lives.
"""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator

import scitex_logging as slogging

logger = slogging.getLogger(__name__)


@dataclass
class Record:
    """One session. Times are seconds since 1970, 0 means never."""

    kind: str = ""
    mark: str = ""
    #: Where the question stands: tmux pane and the process in it.
    pane: str = ""
    since: float = 0.0
    #: It stood still until ``over_at``, at a question of the kind ``was``.
    was: str = ""
    over_at: float = 0.0
    #: When sac answered No to a permission question, or tried to, and has not seen
    #: the session without such a question since.
    no_at: float = 0.0
    #: When it asked for a permission, in the last hour.
    asked_at: list[float] = field(default_factory=list)
    #: The last alarm that it stands still. ``open`` is the kind that was told,
    #: until its end is told too.
    told_at: float = 0.0
    open: str = ""
    #: Something sac did there and has not told yet.
    note: str = ""
    note_told_at: float = 0.0
    #: When it was last told to go on, and how often since it last worked.
    nudged_at: float = 0.0
    nudges: int = 0
    #: When sac stopped telling it, because it needs new work.
    gave_up_at: float = 0.0


def memory_path(socket_name: str | None = None) -> Path:
    from .._state.state_paths import runtime_root

    server = f"-{Path(socket_name).name}" if socket_name else ""
    return runtime_root() / f"check-screens{server}.json"


def _record(raw: dict) -> Record:
    default = asdict(Record())
    # Another version of sac may keep more about a session in the same file.
    raw = {key: value for key, value in raw.items() if key in default}
    for key, value in raw.items():
        wanted = (int, float) if isinstance(default[key], float) else type(default[key])
        if not isinstance(value, wanted) or value != value:
            raise ValueError(f"{key} is a {type(value).__name__}")
    if not all(isinstance(at, (int, float)) for at in raw.get("asked_at", ())):
        raise ValueError("asked_at holds something else than times")
    return Record(**raw)


def load(path: Path) -> dict[str, Record]:
    """The records; a missing, old or damaged file means a new start."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {str(name): _record(entry) for name, entry in raw["sessions"].items()}
    except FileNotFoundError:
        return {}
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
    ) as exc:
        logger.warning("%s is old or damaged, starting again without it: %r", path, exc)
        return {}


def save(path: Path, records: dict[str, Record], last_run: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}-{os.getpid()}")
    sessions = {name: asdict(record) for name, record in records.items()}
    content = {"last_run": last_run, "sessions": sessions}
    text = json.dumps(content, ensure_ascii=False)
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


@contextmanager
def only_one(path: Path) -> Iterator[bool]:
    """Yield whether this is the only run now; two must not press keys at once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


__all__ = ["Record", "load", "memory_path", "only_one", "save"]
