"""The ``wake:`` section of sac's ``config.yaml``."""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from .._listen._agent_name import is_agent_name

#: The least value of each limit. A part has to hold its own number and an ID of
#: 80 signs besides the text.
_LEAST = {"part_bytes": 200, "text_bytes": 1, "tries": 1, "settle_seconds": 0}


class WakeConfigError(ValueError):
    """The ``wake:`` section cannot be used; the text says why."""


@dataclass(frozen=True)
class Settings:
    """Folders and limits; every one may be left out of the file."""

    folders: tuple[Path, ...] = ()
    #: Most bytes that are typed in one go. A longer text comes in parts.
    part_bytes: int = 1400
    #: Most bytes of one text. A longer one is refused.
    text_bytes: int = 20_000
    #: Runs in which a window may refuse a text before it has failed.
    tries: int = 30
    #: A file younger than this may still be written.
    settle_seconds: int = 2
    #: Agent that is told, through the same folder, when a text has failed.
    report_to: str = ""

    @classmethod
    def load(cls) -> Settings:
        """Read the file; raises :class:`WakeConfigError` for anything unclear."""
        import yaml

        from .._state.host_config import _default_config_path

        path = _default_config_path()
        if not path.is_file():
            return cls()
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise WakeConfigError(
                f"{path} cannot be read: {type(exc).__name__}"
            ) from exc
        section = document.get("wake") if isinstance(document, dict) else None
        try:
            return cls.of({} if section is None else section)
        except WakeConfigError as exc:
            raise WakeConfigError(f"{path}: {exc}") from exc

    @classmethod
    def of(cls, section: Any) -> Settings:
        if not isinstance(section, dict):
            raise WakeConfigError("wake: must be a mapping")
        unknown = set(section) - {field.name for field in fields(cls)}
        if unknown:
            names = ", ".join(sorted(map(str, unknown)))
            raise WakeConfigError(f"wake: does not know {names}")
        for name, least in _LEAST.items():
            value = section.get(name, getattr(cls, name))
            if type(value) is not int or value < least:
                raise WakeConfigError(f"wake.{name} must be a whole number >= {least}")
        report_to = section.get("report_to", "")
        if report_to != "" and not is_agent_name(report_to):
            raise WakeConfigError("wake.report_to must be the name of an agent")
        return cls(**{**section, "folders": _folders(section.get("folders"))})


def _folders(value: Any) -> tuple[Path, ...]:
    names = [] if value is None else value
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        raise WakeConfigError("wake.folders must be a list of folders")
    folders = tuple(Path(name).expanduser() for name in names)
    if not all(folder.is_absolute() for folder in folders):
        raise WakeConfigError("wake.folders must be absolute paths")
    return folders


__all__ = ["Settings", "WakeConfigError"]
