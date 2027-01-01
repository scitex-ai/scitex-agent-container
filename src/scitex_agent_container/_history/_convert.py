"""Turn a Claude Code session into a Codex one, or the reverse.

The formats are translated by ``txcript`` (https://github.com/skillsynchq/txcript,
Apache-2.0), which keeps the session id. It is not bundled. One release is
pinned by checksum, and it runs in an empty home, so it only ever sees the
shortened copy made here. The source session is never changed.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from .._runners._session_candidates import encode_claude_project
from ._cut import cut_claude, cut_codex
from ._replayable import keep_replayable

CONVERTER_VERSION = "0.14.4"
CONVERTER_SHA256 = "df08b6212f89e379a6fb47af0e3ed6fdbca8bad194ad3ac73ce964bf4664a123"
CONVERTER_URL = (
    "https://github.com/skillsynchq/txcript/releases (x86_64-unknown-linux-gnu)"
)
_HARNESS = {"claude": "claude_code", "codex": "codex"}


class HistoryError(RuntimeError):
    """The conversation could not be converted; nothing was written."""


@dataclass(frozen=True)
class Converted:
    """One converted session."""

    path: Path
    session_id: str
    source: str
    summary: str


def default_converter() -> Path:
    return Path.home() / ".scitex" / "agent-container" / "bin" / "txcript"


def check_converter(path: Path, sha256: str = CONVERTER_SHA256) -> Path:
    """Return ``path`` when it is the pinned release, else raise."""
    if not path.is_file():
        raise HistoryError(
            f"no converter at {path}. `sac agents install-converter --yes` puts "
            f"txcript {CONVERTER_VERSION} there, from {CONVERTER_URL}"
        )
    found = hashlib.sha256(path.read_bytes()).hexdigest()
    if found != sha256:
        raise HistoryError(
            f"{path} is not txcript {CONVERTER_VERSION}: its sha256 is {found}, "
            f"expected {sha256}"
        )
    return path


def _read(session: Path) -> list[str]:
    """Complete lines only: a live session may be writing its last one."""
    text = session.read_bytes()
    complete = text[: text.rfind(b"\n") + 1].decode("utf-8")
    # Not splitlines(): a text in a record may hold another line separator.
    return [line for line in complete.split("\n") if line.strip()]


@dataclass(frozen=True)
class Shortened:
    """What would be converted; nothing is written yet."""

    lines: list[str]
    session_id: str
    source: str
    summary: str


def shorten_history(session: Path) -> Shortened:
    """Read ``session`` and shorten it in memory."""
    lines = _read(session)
    if not lines:
        raise HistoryError(f"{session} is empty")
    first = json.loads(lines[0])
    if first.get("type") == "session_meta":
        kept, report = cut_codex(lines)
        return Shortened(kept, str(first["payload"]["id"]), "codex", str(report))
    kept = cut_claude(lines)
    summary = f"kept {len(kept)} of {len(lines)} records"
    return Shortened(kept, session.stem, "claude", summary)


def _place(short: Shortened, name: str, home: Path) -> None:
    """Write the shortened copy where the converter looks for sessions."""
    if short.source == "codex":
        folder = home / ".codex" / "sessions" / "2000" / "01" / "01"
    else:
        folder = home / ".claude" / "projects" / "session"
    folder.mkdir(parents=True)
    # The file name carries the id; the converter looks sessions up by it.
    (folder / name).write_text("\n".join(short.lines) + "\n", encoding="utf-8")


def _id_taken(out: Path, session_id: str) -> bool:
    """Whether ``out`` holds this session, in whatever folder."""
    return any(session_id in path.name for path in out.rglob("*.jsonl"))


def convert_history(
    session: Path,
    target: str,
    out: Path,
    *,
    workdir: Path | None = None,
    converter: Path | None = None,
    sha256: str = CONVERTER_SHA256,
    new_id_if_taken: bool = False,
) -> Converted:
    """Write ``session`` as a ``target`` session under ``out``.

    ``out`` is the folder the target harness reads: ``~/.claude/projects`` for
    Claude Code, ``$CODEX_HOME/sessions`` for Codex. An existing file is not
    replaced: the conversion fails, or with ``new_id_if_taken`` the copy gets a
    new session id.

    Claude Code finds a session only from the folder it was held in. Give
    ``workdir`` when the new agent works in another folder than the old one.

    Raises ``ValueError`` when the converted session holds a kind of record that
    the new harness could not send to its service again (:mod:`._replayable`).
    """
    program = check_converter(converter or default_converter(), sha256)
    short = shorten_history(session)
    if short.source == target:
        raise HistoryError(f"{session} is already a {target} session")
    with tempfile.TemporaryDirectory(prefix="sac-history-") as tmp:
        home, made = Path(tmp) / "home", Path(tmp) / "out"
        home.mkdir()
        made.mkdir()
        _place(short, session.name, home)
        run = subprocess.run(
            [
                str(program.resolve()),
                "continue",
                short.session_id,
                "--from",
                _HARNESS[short.source],
                "--with",
                _HARNESS[target],
                "--out",
                str(made),
            ],
            cwd=tmp,
            env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        files = [path for path in made.rglob("*.jsonl") if path.is_file()]
        if run.returncode != 0 or len(files) != 1:
            raise HistoryError(
                f"txcript wrote {len(files)} files (exit {run.returncode}): "
                f"{(run.stderr or run.stdout).strip()[-500:]}"
            )
        destination = out.expanduser() / files[0].relative_to(made)
        if workdir is not None and target == "claude":
            folder = encode_claude_project(str(workdir.expanduser().resolve()))
            destination = out.expanduser() / folder / files[0].name
        session_id = short.session_id
        content = keep_replayable(files[0].read_bytes(), target)
        if new_id_if_taken and _id_taken(out.expanduser(), session_id):
            session_id = str(uuid.uuid4())
            content = content.replace(short.session_id.encode(), session_id.encode())
            name = destination.name.replace(short.session_id, session_id)
            destination = destination.with_name(name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise HistoryError(
                f"{destination} exists already and is not replaced"
            ) from exc
        with os.fdopen(handle, "wb") as stream:
            stream.write(content)
    return Converted(destination, session_id, short.source, short.summary)
