"""What the tests of ``run.in_memory`` share: a sign-in, mounts and a definition.

Folders, links and mount numbers are real; the list of mounts is invented text
in the kernel's form, because only root can mount a tmpfs with ``noswap``.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scitex_agent_container._sandbox._memory import SandboxRunError, mount_id
from scitex_agent_container._sandbox._spec import parse_sandbox
from scitex_agent_container.config import AgentConfig

VALUE = "invented-sign-in-4711"
KEY = "CLAUDE_CODE_OAUTH_TOKEN"


def mount_number(folder) -> str:
    fd = os.open(folder, os.O_RDONLY)
    try:
        return mount_id(fd)
    finally:
        os.close(fd)


def mount_line(number, point="/dev/shm/x", kind="tmpfs", options="rw,size=4g,noswap"):
    return f"{number} 30 0:77 / {point} rw shared:9 - {kind} {kind} {options}\n"


def good_mounts(folder) -> str:
    """A list of mounts that says ``folder`` is on a noswap tmpfs."""
    return mount_line(mount_number(folder))


def holders(*roots) -> list[str]:
    """The files below ``roots`` that hold the sign-in."""
    return [
        str(path)
        for root in roots
        for path in Path(root).rglob("*")
        if path.is_file() and VALUE in path.read_text(errors="replace")
    ]


def refuse(word, act, *args, **kwargs) -> None:
    """Run ``act``, which has to refuse with ``word``; then look at what it left."""
    with pytest.raises(SandboxRunError, match=word):
        act(*args, **kwargs)


def in_memory_config(tmp_path, root, **changes) -> AgentConfig:
    token = tmp_path / "token"
    token.write_text(VALUE + "\n")
    token.chmod(0o600)
    sandbox = parse_sandbox(
        {
            "sandbox": {
                "egress": {"allow": ["api.anthropic.com:443"]},
                "env": {"allow": [], "model_key": KEY},
                "run": {
                    "root": str(root),
                    "size": "1M",
                    "after": "remove",
                    "in_memory": True,
                },
                "tools": ["Read"],
            }
        }
    )
    config = AgentConfig(
        name="u", runtime="tui", workdir=str(tmp_path / "work"), sandbox=sandbox
    )
    config.to_home_layers = []
    config.claude.token_file = str(token)
    for name, value in changes.items():
        owner = config if hasattr(config, name) else config.claude
        setattr(owner, name, value)
    return config
