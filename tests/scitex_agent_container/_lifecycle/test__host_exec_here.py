"""A command for the host runs directly when sac is already on the host."""

from __future__ import annotations

import sys

import pytest

from scitex_agent_container._lifecycle._host_exec_client import HostExecRequestError
from scitex_agent_container._lifecycle._host_exec_here import host_exec


@pytest.fixture
def on_host(env_save_restore):
    for name in ("SAC_LISTEN_BASE_URL", "APPTAINER_CONTAINER", "SINGULARITY_CONTAINER"):
        env_save_restore.delete(name)


def test_runs_directly_on_the_host(on_host):
    # Arrange
    argv = [sys.executable, "-c", "print('hi'); raise SystemExit(3)"]
    # Act
    body = host_exec(argv)
    # Assert
    assert (body["exit_code"], body["stdout"]) == (3, "hi\n")


def test_reports_a_timeout(on_host):
    # Arrange
    argv = [sys.executable, "-c", "import time; time.sleep(30)"]
    # Act
    body = host_exec(argv, timeout_s=0.5)
    # Assert
    assert body["timed_out"] is True


def test_a_declared_host_service_is_not_bypassed(on_host, env_save_restore):
    # Arrange
    env_save_restore.set("SAC_LISTEN_BASE_URL", "http://127.0.0.1:9")
    # Act
    refused = pytest.raises(HostExecRequestError)
    # Assert
    with refused:
        host_exec(["true"], timeout_s=1)
