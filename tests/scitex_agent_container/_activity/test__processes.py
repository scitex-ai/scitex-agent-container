"""Agents are found by their process."""

from __future__ import annotations

import pytest

from scitex_agent_container._activity._processes import Processes


def tree(proc, *processes) -> Processes:
    """``processes`` are (number, parent, comm, command line, state)."""
    for pid, parent, comm, line, state in processes:
        folder = proc / str(pid)
        folder.mkdir(parents=True)
        (folder / "stat").write_text(f"{pid} (a (b) c) {state} {parent} 0 0")
        (folder / "comm").write_text(comm + "\n")
        (folder / "cmdline").write_bytes("\0".join([*line.split(), ""]).encode())
    return Processes(proc)


SHELL = (7, 1, "bash", "-bash", "S")


@pytest.mark.parametrize(
    ("below", "found"),
    [
        pytest.param([(8, 7, "claude", "claude --resume", "S")], [8], id="claude"),
        pytest.param([(8, 7, "codex", "/opt/codex/codex", "S")], [8], id="codex"),
        pytest.param([(8, 7, "vim", "vim claude", "S")], [], id="an editor"),
        pytest.param([(8, 7, "claude", "claude mcp serve", "S")], [], id="a server"),
        pytest.param(
            [
                (8, 7, "claude", "/bin/bash /home/me/bin/claude", "S"),
                (9, 8, "claude", "claude", "S"),
            ],
            [9],
            id="below a wrapper script",
        ),
        pytest.param(
            [(8, 7, "claude", "claude", "S"), (9, 8, "claude", "claude -p hi", "S")],
            [8],
            id="not what an agent started itself",
        ),
    ],
)
def test_only_the_agents_below_a_pane_are_found(tmp_path, below, found):
    # Arrange
    processes = tree(tmp_path / "proc", SHELL, *below)
    # Act
    agents = processes.agents_below(7)
    # Assert
    assert [agent.pid for agent in agents] == found


def test_an_agent_put_aside_with_ctrl_z_is_suspended(tmp_path):
    # Arrange
    processes = tree(tmp_path / "proc", SHELL, (8, 7, "claude", "claude", "T"))
    # Act
    agents = processes.agents_below(7)
    # Assert
    assert agents[0].suspended
