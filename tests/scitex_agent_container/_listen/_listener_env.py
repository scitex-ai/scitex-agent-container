"""A listener on throw-away folders, with real agent tokens and a fake ``sac``.

Used through the ``listener_env`` fixture. Requests go through the real app and
its real auth middleware; only the ``sac`` program is a shell script that writes
down its arguments.
"""

from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from scitex_agent_container._listen.agent_tokens import (
    AGENT_TOKEN_HEADER,
    commit_agent_token,
    stage_agent_token,
)
from scitex_agent_container._listen.operator_token import (
    OPERATOR_TOKEN_HEADER,
    ensure_operator_token,
    read_operator_token,
)
from scitex_agent_container._listen.server import create_app

HOST_BEARER = "listener-env-bearer"


class ListenerEnv:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.runtime = root / "runtime"
        self.bin = root / "bin"
        self.agents = self.home / ".scitex" / "agent-container" / "agents"
        for folder in (self.runtime, self.bin, self.agents):
            folder.mkdir(parents=True)
        self.sac_calls = root / "sac.calls"
        self.sac_calls.write_text("")
        sac = self.bin / "sac"
        sac.write_text(f'#!/bin/sh\necho "$@" >> {self.sac_calls}\nexit 0\n')
        sac.chmod(0o755)

    def client(self) -> TestClient:
        return TestClient(create_app(token=HOST_BEARER))

    def host_headers(self) -> dict[str, str]:
        """The host-wide key alone: the operator's command line."""
        return {"authorization": f"Bearer {HOST_BEARER}"}

    def agent_headers(self, name: str) -> dict[str, str]:
        """The host-wide key plus a token minted for agent ``name``."""
        state_dir = self.runtime / name
        value = stage_agent_token(state_dir)
        commit_agent_token(name, state_dir=state_dir)
        return {**self.host_headers(), AGENT_TOKEN_HEADER: value}

    def operator_headers(self) -> dict[str, str]:
        """The host-wide key plus the operator token of this listener."""
        value = read_operator_token(ensure_operator_token())
        return {**self.host_headers(), OPERATOR_TOKEN_HEADER: value}

    def unknown_agent_headers(self) -> dict[str, str]:
        """The host-wide key plus a token nobody was given."""
        return {**self.host_headers(), AGENT_TOKEN_HEADER: "not-a-minted-value"}
