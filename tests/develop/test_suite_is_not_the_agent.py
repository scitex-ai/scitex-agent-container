"""The suite must not act as the sac agent in whose container it runs."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "name",
    ["SAC_LISTEN_BASE_URL", "SAC_LISTEN_BEARER", "SCITEX_AGENT_CONTAINER_YAML_DIRS"],
)
def test_conftest_drops_what_reaches_live_agents(name):
    # Arrange
    code = f"import os, tests.conftest; print('left:', os.environ.get({name!r}))"
    env = {**os.environ, name: "live", "PYTHONPATH": f"{_ROOT}/src:{_ROOT}"}
    # Act
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    # Assert
    assert "left: None" in run.stdout, run.stdout + run.stderr
