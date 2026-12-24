"""Refuse a start when a hook script named in the settings is not there.

Claude Code treats a hook whose script is missing as a harmless error and goes
on. The agent then runs without that rule, and nothing tells it from an agent
that has it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ._to_home_errors import MissingHookFiles

#: A path below the agent's own ``.claude`` in the command of a hook.
_OWN_FILE = re.compile(r"(?:\$HOME|\$\{HOME\}|~)/(\.claude/[^\s\"';|&<>()]+)")


def missing_hook_files(home: Path) -> list[str]:
    """Hook files that ``home``'s settings name and that do not exist there."""
    settings = home / ".claude" / "settings.json"
    if not settings.is_file():
        return []
    hooks = json.loads(settings.read_text(encoding="utf-8")).get("hooks") or {}
    named = {
        name
        for groups in hooks.values()
        for group in groups
        for hook in group.get("hooks", [])
        for name in _OWN_FILE.findall(hook.get("command", ""))
    }
    return sorted(name for name in named if not (home / name).is_file())


def require_hook_files(home: Path, agent: str) -> None:
    """Raise :class:`MissingHookFiles` unless every named hook file exists."""
    missing = missing_hook_files(home)
    if missing:
        raise MissingHookFiles(
            f"{agent}: the settings name hook scripts that are not in the agent's "
            f"home: {', '.join(missing)}. It would run without these rules. Add "
            "the files to the agent's to_home/, or remove the hooks from its "
            "settings.json."
        )
