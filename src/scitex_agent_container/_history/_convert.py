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
from dataclasses import dataclass
from pathlib import Path

from ._cut import cut_claude, cut_codex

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
            f"no converter at {path}. Put txcript {CONVERTER_VERSION} there: "
            f"{CONVERTER_URL}"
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
    return text[: text.rfind(b"\n") + 1].decode("utf-8").splitlines()


def _prepare(session: Path, home: Path) -> tuple[str, str, str]:
    """Write the shortened copy into ``home``; return (harness, id, summary)."""
    lines = _read(session)
    if not lines:
        raise HistoryError(f"{session} is empty")
    first = json.loads(lines[0])
    if first.get("type") == "session_meta":
        kept, report = cut_codex(lines)
        source, session_id = "codex", str(first["payload"]["id"])
        folder = home / ".codex" / "sessions" / "2000" / "01" / "01"
        summary = str(report)
    else:
        kept = cut_claude(lines)
        source, session_id = "claude", session.stem
        folder = home / ".claude" / "projects" / "session"
        summary = f"kept {len(kept)} of {len(lines)} records"
    folder.mkdir(parents=True)
    # The names carry the id; the converter looks sessions up by it.
    (folder / session.name).write_text("\n".join(kept) + "\n", encoding="utf-8")
    return source, session_id, summary


def convert_history(
    session: Path,
    target: str,
    out: Path,
    *,
    converter: Path | None = None,
    sha256: str = CONVERTER_SHA256,
) -> Converted:
    """Write ``session`` as a ``target`` session under ``out``.

    ``out`` is the folder the target harness reads: ``~/.claude/projects`` for
    Claude Code, a ``CODEX_HOME`` for Codex. An existing file is not replaced.
    """
    program = check_converter(converter or default_converter(), sha256)
    with tempfile.TemporaryDirectory(prefix="sac-history-") as tmp:
        home, made = Path(tmp) / "home", Path(tmp) / "out"
        home.mkdir()
        made.mkdir()
        source, session_id, summary = _prepare(session, home)
        if source == target:
            raise HistoryError(f"{session} is already a {target} session")
        run = subprocess.run(
            [
                str(program.resolve()),
                "continue",
                session_id,
                "--from",
                _HARNESS[source],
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
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise HistoryError(
                f"{destination} exists already and is not replaced"
            ) from exc
        with os.fdopen(handle, "wb") as stream:
            stream.write(files[0].read_bytes())
    return Converted(destination, session_id, source, summary)
