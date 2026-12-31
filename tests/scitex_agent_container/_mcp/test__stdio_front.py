"""``sac mcp start`` greets without FastMCP and hands over at the first call.

Every test talks to a real process over its real stdin and stdout.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastmcp")

_HEAVY = ("fastmcp", "mcp", "pydantic", "uvicorn", "starlette")
_FRONT = "from scitex_agent_container._mcp.server import run_server; run_server()"
_FULL = (
    "from scitex_agent_container._mcp.server import run_full_stdio; run_full_stdio()"
)
_OFFER = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "0"},
}
#: What Claude Code 2.1.354 sends at the start of a session, in its order,
#: and the two other requests that have no parameters.
_GREETING = [
    {
        "id": "probe",
        "method": "server/discover",
        "params": {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": _OFFER["clientInfo"],
            }
        },
    },
    {"id": 1, "method": "initialize", "params": _OFFER},
    {"method": "notifications/initialized"},
    {"id": 2, "method": "tools/list"},
    {"id": 3, "method": "prompts/list"},
    {"id": 4, "method": "resources/list"},
    {"id": 5, "method": "resources/templates/list"},
    {"id": 6, "method": "ping"},
]
_CALL = {
    "id": 7,
    "method": "tools/call",
    "params": {"name": "skills_list", "arguments": {}},
}


def _talk(code: str, messages: list[dict], root: Path) -> tuple[list[dict], list[str]]:
    """The replies in order, and the heavy modules loaded at the end."""
    code += f"\nimport sys; sys.stderr.write('\\nHEAVY ' + ' '.join(m for m in {_HEAVY} if m in sys.modules) + '\\n')"
    server = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "SCITEX_DIR": str(root)},
    )
    replies = []
    for message in messages:
        server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        server.stdin.flush()
        if "id" in message:
            replies.append(json.loads(server.stdout.readline()))
    rest, errors = server.communicate(timeout=60)
    replies += [json.loads(line) for line in rest.splitlines()]
    heavy = [li for li in errors.splitlines() if li.startswith("HEAVY")][-1]
    return replies, heavy.split()[1:]


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """What the real server answers."""
    root = tmp_path_factory.mktemp("full")
    return _talk(_FULL, [*_GREETING, _CALL], root)[0]


@pytest.fixture(scope="module")
def front(tmp_path_factory):
    """A folder for the kept greeting, and what the first greeting gave."""
    root = tmp_path_factory.mktemp("front")
    return root, _talk(_FRONT, _GREETING, root)


def _kept(root: Path) -> list[Path]:
    return list((root / "agent-container" / "runtime" / "mcp-greeting").iterdir())


def test_the_greeting_loads_no_heavy_library(front):
    # Arrange
    _root, (_replies, heavy) = front
    # Act
    loaded = heavy
    # Assert
    assert loaded == []


def test_the_greeting_is_the_real_servers_own(front, full):
    # Arrange
    _root, (replies, _heavy) = front
    # Act
    expected = full[: len(replies)]
    # Assert
    assert replies == expected


def test_a_tool_call_after_the_greeting_answers_like_the_real_server(front, full):
    # Arrange
    root, _first = front
    # Act
    replies, _heavy = _talk(_FRONT, [*_GREETING, _CALL], root)
    # Assert
    assert replies == full


def test_requests_after_the_handover_are_answered_too(front, full):
    # Arrange
    root, _first = front
    again = {"id": 8, "method": "tools/list"}
    # Act
    replies, _heavy = _talk(_FRONT, [*_GREETING, _CALL, again], root)
    # Assert
    assert replies[-1]["result"] == full[2]["result"]


def test_a_second_start_repeats_the_kept_greeting(front, tmp_path):
    # Arrange
    root, _first = front
    kept = next(p for p in _kept(root) if "instructions" in p.read_text())
    answers = json.loads(kept.read_text(encoding="utf-8"))
    answers["initialize"]["result"]["instructions"] = "read from the kept file"
    folder = tmp_path / kept.parent.relative_to(root)
    folder.mkdir(parents=True)
    (folder / kept.name).write_text(json.dumps(answers), encoding="utf-8")
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING[1:2], tmp_path)
    # Assert
    assert replies[0]["result"]["instructions"] == "read from the kept file"


def test_a_broken_kept_file_is_recorded_again(front, full, tmp_path):
    # Arrange
    root, _first = front
    kept = next(p for p in _kept(root) if "instructions" in p.read_text())
    folder = tmp_path / kept.parent.relative_to(root)
    folder.mkdir(parents=True)
    (folder / kept.name).write_text("{half a fi", encoding="utf-8")
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING[1:2], tmp_path)
    # Assert
    assert replies == full[1:2]


def test_without_a_place_to_keep_it_the_greeting_still_comes(full, tmp_path):
    # Arrange
    (tmp_path / "agent-container").mkdir()
    (tmp_path / "agent-container" / "runtime").write_text("", encoding="utf-8")
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING, tmp_path)
    # Assert
    assert replies == full[: len(replies)]


def test_when_the_greeting_cannot_be_recorded_the_real_server_answers(full, tmp_path):
    # Arrange
    code = (
        "from scitex_agent_container._mcp._stdio_front import serve_stdio\n"
        "from scitex_agent_container._mcp.server import run_full_stdio\n"
        "serve_stdio(run_full_stdio, greeting=lambda method, params: None)"
    )
    # Act
    replies, _heavy = _talk(code, [*_GREETING, _CALL], tmp_path)
    # Assert
    assert replies == full


def test_a_new_client_version_uses_the_same_kept_greeting(front):
    # Arrange
    root, _first = front
    before = len(_kept(root))
    offer = {**_OFFER, "clientInfo": {"name": "test", "version": "1"}}
    # Act
    _talk(_FRONT, [{**_GREETING[1], "params": offer}], root)
    # Assert
    assert len(_kept(root)) == before


def test_a_call_without_any_greeting_reaches_the_real_server(tmp_path):
    # Arrange
    expected = _talk(_FULL, [_CALL], tmp_path)[0]
    # Act
    replies, _heavy = _talk(_FRONT, [_CALL], tmp_path)
    # Assert
    assert replies == expected
