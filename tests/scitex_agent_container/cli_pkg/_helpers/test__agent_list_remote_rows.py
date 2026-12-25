"""A listing of this host asks no other host, also not about agents started there.

Real store, real configuration and a real program named ``ssh`` first in ``PATH``
that writes down each call.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

import pytest

from scitex_agent_container._activity._look import rows_of_sac
from scitex_agent_container._state.registry import Registry
from scitex_agent_container._state.state_store import record_instance_start
from scitex_agent_container.cli_pkg._helpers._agent_list_fleet import collect_fleet
from scitex_agent_container.cli_pkg._helpers._agent_list_fleet_model import HostTarget
from scitex_agent_container.cli_pkg._helpers._agent_list_remote_rows import not_asked

HERE = [HostTarget(name="here", ssh="", local=True)]


@pytest.fixture
def ssh_calls(tmp_path: Path, pg_schema: str) -> Iterator[Path]:
    """One agent recorded as running on ``spartan``; the file lists the ssh calls."""
    calls, programs = tmp_path / "ssh-calls", tmp_path / "bin"
    programs.mkdir()
    ssh = programs / "ssh"
    ssh.write_text(f"#!/bin/sh\necho call >> '{calls}'\nexit 0\n")
    ssh.chmod(0o755)
    config = tmp_path / "sac-config.yaml"
    config.write_text("peers:\n  spartan: { ssh: user@spartan-login }\n")
    agents = tmp_path / "agents"
    agents.mkdir()
    wanted = {
        "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
        "SCITEX_AGENT_CONTAINER_CONFIG": str(config),
        "SCITEX_AGENT_CONTAINER_YAML_DIRS": str(agents),
        "SAC_SSH_CONTROL_MASTER": "0",
        "SAC_AGENTS_LIST_NO_FANOUT": "0",
    }
    saved = {key: os.environ.get(key) for key in wanted}
    os.environ.update(wanted)
    try:
        record_instance_start("far-agent", host="spartan", remote=True)
        yield calls
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _of_far_agent(rows: list[dict]) -> list[tuple[str, str]]:
    return [(r["host"], r["status"]) for r in rows if r["name"] == "far-agent"]


def test_a_listing_without_fanout_signs_in_nowhere(ssh_calls):
    # Arrange
    listing = collect_fleet(Registry(ssh_calls.parent), targets=HERE, no_fanout=True)
    # Act
    rows = _of_far_agent(listing.agents)
    # Assert
    assert (rows, ssh_calls.exists()) == ([("spartan", "unknown")], False)


def test_a_listing_with_fanout_still_asks_that_host(ssh_calls):
    # Arrange
    listing = collect_fleet(Registry(ssh_calls.parent), targets=HERE)
    # Act
    rows = _of_far_agent(listing.agents)
    # Assert
    assert (rows, ssh_calls.exists()) == ([("spartan", "running")], True)


def test_the_activity_of_this_host_signs_in_nowhere(ssh_calls):
    # Arrange
    rows = rows_of_sac()
    # Act
    far = _of_far_agent(rows)
    # Assert
    assert (far, ssh_calls.exists()) == ([("spartan", "unknown")], False)


def test_not_asked_never_claims_that_an_agent_runs():
    # Arrange
    name, host = "far-agent", "spartan"
    # Act
    status = not_asked(name, host)
    # Assert
    assert status == "unknown"
