"""Let Codex read the role and the helper agents from the agent's home.

``to_home/.codex/`` arrives in the container as ``~/.codex/``, but Codex reads
``$CODEX_HOME``, a folder sac keeps per agent for the login and the sessions.
So an agent's own ``AGENTS.md`` and ``agents/`` were delivered and never read.

The links are made on the host and point to a path in the container. They
resolve there whichever folder backs the home, and lead nowhere, which Codex
takes as "none", when the agent has no such file.

``config.toml`` is left out: sac passes models, tools and hooks itself.
"""

from __future__ import annotations

import os
from pathlib import Path

from .._logging import get_logger

__all__ = ["LINKED_NAMES", "link_codex_definition"]

LINKED_NAMES = ("AGENTS.md", "agents")

_log = get_logger(__name__)


def link_codex_definition(codex_home: Path, container_home: Path) -> None:
    """Link each of :data:`LINKED_NAMES` to ``<container_home>/.codex/<name>``.

    A real file or folder in the way belongs to the agent and is kept.
    """
    for name in LINKED_NAMES:
        link = codex_home / name
        target = str(container_home / ".codex" / name)
        if link.is_symlink():
            if os.readlink(link) == target:
                continue
            link.unlink()
        elif link.exists():
            _log.warning("%s exists; ~/.codex/%s of the agent is not used", link, name)
            continue
        link.symlink_to(target)
