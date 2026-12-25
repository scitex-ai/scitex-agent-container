"""Renaming the jobs never leaves two units running for one job."""

from __future__ import annotations

import os
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from scitex_agent_container._jobs._migrate import Step
from scitex_agent_container.cli_pkg._dev_jobs_migrate import (
    _run_step,
    register_migrate_command,
)

OLD = "sac.fleet-reconcile.service"


@pytest.fixture
def systemctl(tmp_path, env_save_restore):
    """Put a systemctl first in PATH that fails every stop; the installer does nothing."""

    def _install(state: str) -> None:
        folder = tmp_path / "bin"
        folder.mkdir()
        program = folder / "systemctl"
        program.write_text(
            "#!/bin/sh\n"
            f"[ \"$2\" = is-active ] && echo '{state}' && exit 3\n"
            "[ \"$2\" = stop ] && echo 'Job for the unit timed out' >&2 && exit 1\n"
            "exit 0\n"
        )
        program.chmod(0o755)
        installer = folder / "scitex-dev"
        installer.write_text("#!/bin/sh\nexit 0\n")
        installer.chmod(0o755)
        env_save_restore.set("PATH", f"{folder}:{os.environ['PATH']}")

    return _install


@pytest.fixture
def unit_dir(tmp_path) -> Path:
    folder = tmp_path / "units"
    folder.mkdir()
    (folder / OLD).write_text("[Service]\nExecStart=/bin/true\n")
    return folder


def _stop(unit_dir: Path) -> bool:
    argv = ("systemctl", "--user", "stop", OLD)
    step = Step("stop", OLD, "the job gets another name", argv=argv)
    ok, _detail = _run_step(step, unit_dir=unit_dir, stamp="now")
    return ok


@pytest.mark.parametrize("state", ["active", "deactivating", ""])
def test_a_failed_stop_of_a_unit_that_may_run_is_a_failure(systemctl, unit_dir, state):
    # Arrange
    systemctl(state)
    # Act
    ok = _stop(unit_dir)
    # Assert
    assert ok is False


def test_a_failed_stop_of_a_unit_that_does_not_run_is_fine(systemctl, unit_dir):
    # Arrange
    systemctl("inactive")
    # Act
    ok = _stop(unit_dir)
    # Assert
    assert ok is True


def test_a_unit_that_still_runs_is_not_replaced(systemctl, unit_dir):
    # Arrange
    systemctl("active")
    group = click.Group("dev")
    register_migrate_command(group)
    argv = ["migrate-job-names", "--only", "fleet-reconcile", "--yes"]
    # Act
    CliRunner().invoke(group, [*argv, "--unit-dir", str(unit_dir)])
    # Assert
    assert [path.name for path in unit_dir.iterdir()] == [OLD]
