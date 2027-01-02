"""The a2a package loads the A2A SDK only for those who use it.

One turn bridge runs beside every agent and serves the agent's card. Loading
the SDK for that held about 30 MB more in each of them.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from scitex_agent_container import a2a

_HEAVY = ("a2a", "uvicorn", "pydantic", "watchfiles", "google.protobuf", "fastapi")


def _heavy_after(code: str) -> list[str]:
    """The heavy modules a fresh interpreter holds after ``code``."""
    code += f"\nimport json, sys; print(json.dumps([m for m in {_HEAVY} if m in sys.modules]))"
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.parametrize(
    "code",
    [
        "import scitex_agent_container.a2a._inbox_bus",
        "import scitex_agent_container._mcp.channel",
        "import scitex_agent_container.runtimes._channel_inbox_dispatcher",
        "import scitex_agent_container.runtimes._tui_turn_bridge\n"
        "import scitex_agent_container.runtimes.tui_session\n"
        "from scitex_agent_container.a2a._card import project_card\n"
        "project_card('zz', {'spec': {}}, 'http://127.0.0.1:1')",
    ],
    ids=["inbox-bus", "mcp-channel", "inbox-dispatcher", "turn-bridge-with-card"],
)
def test_small_helpers_do_not_load_the_a2a_sdk(code):
    # Arrange
    nothing: list[str] = []
    # Act
    loaded = _heavy_after(code)
    # Assert
    assert loaded == nothing


@pytest.mark.parametrize("name", a2a.__all__)
def test_every_public_name_still_resolves(name):
    # Arrange
    package = a2a
    # Act
    value = getattr(package, name, None)
    # Assert
    assert value is not None


def test_an_unknown_name_is_an_attribute_error():
    # Arrange
    name = "no_such_name"
    # Act
    found = hasattr(a2a, name)
    # Assert
    assert not found
