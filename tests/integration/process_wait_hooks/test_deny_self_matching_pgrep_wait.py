"""Regression coverage for self-matching background process waiters."""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
HOOK = (
    REPO_ROOT
    / "src"
    / "scitex_agent_container"
    / "_baseline_assets"
    / "process_wait_hooks"
    / "deny_self_matching_pgrep_wait.sh"
)


def _run_hook(command: str) -> subprocess.CompletedProcess[str]:
    payload = json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": command}}
    )
    return subprocess.run(
        ["bash", str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_pgrep_full_regex_really_matches_its_waiting_shell() -> None:
    # Arrange
    # A unique literal exists only in this shell's `bash -c` argv.
    marker = f"sac-pgrep-self-match-{uuid.uuid4().hex}"
    # The trailing no-op keeps Bash from replacing itself with the final pgrep.
    command = f'pgrep -f "{marker}"; :'
    # Act
    process = subprocess.Popen(
        ["bash", "-c", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout, stderr = process.communicate(timeout=5)
    matched_pids = {int(line) for line in stdout.splitlines()}
    observed = (process.returncode, process.pid in matched_pids)
    # Assert
    # pgrep excludes itself, but not its parent waiting shell.
    assert observed == (0, True), stderr


def test_refuses_observed_until_waiter_before_it_can_hang() -> None:
    # Arrange
    command = 'until ! pgrep -f "cards-publish-worker"; do sleep 5; done'
    # Act
    result = _run_hook(command)
    observed = (
        result.returncode,
        "matches the waiter's own command line" in result.stderr,
        'wait "$pid"' in result.stderr,
    )
    # Assert
    assert observed == (2, True, True)


def test_refuses_while_waiter_with_combined_pgrep_flags() -> None:
    # Arrange
    command = "while pgrep -af cards-publish-worker; do sleep 1; done"
    # Act
    result = _run_hook(command)
    # Assert
    assert result.returncode == 2


def test_refuses_long_full_option_spelling() -> None:
    # Arrange
    command = "until ! pgrep --full cards-publish-worker; do sleep 1; done"
    # Act
    result = _run_hook(command)
    # Assert
    assert result.returncode == 2


def test_allows_self_excluding_bracket_pattern() -> None:
    # Arrange
    command = "while pgrep -f '[c]ards-publish-worker'; do sleep 1; done"
    # Act
    result = _run_hook(command)
    # Assert
    assert result.returncode == 0


def test_allows_one_shot_pgrep_full_probe() -> None:
    # Arrange
    command = "pgrep -af cards-publish-worker"
    # Act
    result = _run_hook(command)
    # Assert
    assert result.returncode == 0


def test_allows_pgrep_exact_name_loop() -> None:
    # Arrange
    command = "while pgrep -x cards-worker; do sleep 1; done"
    # Act
    result = _run_hook(command)
    # Assert
    assert result.returncode == 0


def test_allows_full_pattern_anchored_away_from_shell_command() -> None:
    # Arrange
    command = "until ! pgrep --full '^/usr/bin/cards-worker$'; do sleep 1; done"
    # Act
    result = _run_hook(command)
    # Assert
    assert result.returncode == 0


def test_non_bash_tool_is_untouched() -> None:
    # Arrange
    payload = json.dumps(
        {"tool_name": "Read", "tool_input": {"command": "pgrep -f worker"}}
    )
    # Act
    result = subprocess.run(
        ["bash", str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # Assert
    assert result.returncode == 0


@pytest.fixture
def python_is_asked(tmp_path):
    """Run the hook with a ``python3`` on PATH that only notes its input."""
    seen = tmp_path / "seen"
    program = tmp_path / "python3"
    program.write_text(f"#!/bin/bash\ncat >'{seen}'\n")
    program.chmod(0o755)

    def _run(payload: str) -> str | None:
        subprocess.run(
            ["bash", str(HOOK)],
            input=payload.encode(),
            env={"PATH": f"{tmp_path}:{os.environ['PATH']}"},
            check=True,
        )
        return seen.read_bytes().decode() if seen.exists() else None

    return _run


LOOP = "until ! pgrep -f worker; do sleep 1; done"


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("ls -la", id="plain"),
        pytest.param("pgrep -f worker", id="no loop"),
        pytest.param("while true; do sleep 1; done", id="no pgrep"),
        pytest.param("echo 'x' " * 20_000, id="180 KB"),
    ],
)
def test_python_does_not_start_for_an_ordinary_command(python_is_asked, command):
    # Arrange
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    # Act
    seen = python_is_asked(payload)
    # Assert
    assert seen is None


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(json.dumps({"tool_input": {"command": LOOP}}), id="loop"),
        pytest.param('{"command": "\\u0070grep"}', id="escaped letters"),
        pytest.param('{"command": "ls"', id="cut off"),
        pytest.param("no json", id="no object"),
        pytest.param("", id="empty"),
        pytest.param('{"command": "' + "x" * 1_200_000 + '"}', id="above 1 MiB"),
    ],
)
def test_python_gets_the_whole_input_in_any_doubt(python_is_asked, payload):
    # Arrange
    expected = payload
    # Act
    seen = python_is_asked(payload)
    # Assert
    assert seen == expected


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(LOOP.replace("pgrep", 'p"g"rep'), id="quotes in pgrep"),
        pytest.param(LOOP.replace("pgrep", "p\\gr''ep"), id="backslash in pgrep"),
        pytest.param(LOOP.replace("pgrep", "/usr/bin/pgrep"), id="path"),
        pytest.param(LOOP.replace("until", "un\\til"), id="backslash in until"),
        pytest.param(LOOP.replace("until !", "'while'"), id="quoted while"),
        pytest.param(LOOP.replace(" ", "\n"), id="lines"),
        pytest.param("x" * 140_000 + "; " + LOOP, id="after 140 KB"),
        pytest.param("echo x; " * 140_000 + LOOP, id="after 1 MiB"),
    ],
)
def test_refuses_the_loop_however_it_is_written(command):
    # Arrange
    payload = command
    # Act
    result = _run_hook(payload)
    # Assert
    assert result.returncode == 2


def test_hook_asset_is_executable() -> None:
    # Arrange
    path = HOOK
    # Act
    executable = os.access(path, os.X_OK)
    # Assert
    assert executable
