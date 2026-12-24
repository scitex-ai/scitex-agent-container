"""Small helpers: vendor times, and files that are replaced in one step."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ..provider_usage_projection import timestamp


def epoch(value) -> float | None:
    """Seconds since 1970 of an ISO text or a number of seconds, else ``None``."""
    text = timestamp(value)
    return datetime.fromisoformat(text).timestamp() if text else None


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def write_file(path: Path, text: str) -> None:
    """Replace ``path`` in one step, so that nobody reads half a file."""
    new = path.with_name(f".{path.name}.new")
    try:
        new.write_text(text, encoding="utf-8")
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)


__all__ = ["epoch", "iso", "write_file"]
