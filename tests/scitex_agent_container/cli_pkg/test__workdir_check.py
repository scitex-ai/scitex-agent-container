"""A freshly created agent must start, and ``check`` must say so honestly.

Regression, 2026-12-22: ``sac agents create`` wrote a spec whose workdir was
not mounted, ``sac agents check`` called it "Ready to deploy", and the
container died at launch.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg._create import create
from scitex_agent_container.cli_pkg._workdir_check import check_workdir
from scitex_agent_container.cli_pkg.agent_group import agent_group as agents
from scitex_agent_container.cli_pkg.build_cmds import check
from scitex_agent_container.config import load_config


@pytest.fixture
def home(tmp_path: Path):
    """A private home directory, restored afterwards."""
    names = ("HOME", "SCITEX_DIR")
    saved = {name: os.environ.get(name) for name in names}
    os.environ["HOME"] = str(tmp_path)
    os.environ["SCITEX_DIR"] = str(tmp_path / ".scitex")
    yield tmp_path
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _create(home: Path) -> Path:
    base = home / "specs"
    result = CliRunner().invoke(create, ["demo", "--base-dir", str(base), "--yes"])
    assert result.exit_code == 0, result.output
    return base / "demo" / "spec.yaml"


def _repository(directory: Path) -> None:
    """A git repository with one commit, as a cloned project has."""
    directory.mkdir(parents=True)
    git = ["git", "-C", str(directory), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q", "-b", "develop"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)


def _state(spec: Path) -> str:
    return check_workdir(load_config(spec)).state


def test_a_created_spec_is_ready_once_its_directory_exists(home: Path) -> None:
    # Arrange
    spec = _create(home)
    _repository(home / "proj" / "demo")
    # Act
    state = _state(spec)
    # Assert
    assert state == "ok"


def test_a_directory_that_is_not_a_repository_fails_with_the_remedy(
    home: Path,
) -> None:
    # Arrange
    spec = _create(home)
    (home / "proj" / "demo").mkdir(parents=True)
    # Act
    verdict = check_workdir(load_config(spec))
    # Assert
    assert verdict.state == "fail" and "git init" in verdict.message


def test_start_refuses_such_a_directory_without_a_traceback(home: Path) -> None:
    # Arrange
    spec = _create(home)
    (home / "proj" / "demo").mkdir(parents=True)
    # Act
    result = CliRunner().invoke(agents, ["start", str(spec), "--yes"])
    # Assert
    assert (result.exit_code, "Traceback" in result.output) == (1, False)


def test_a_missing_directory_fails(home: Path) -> None:
    # Arrange
    spec = _create(home)
    # Act
    state = _state(spec)
    # Assert
    assert state == "fail"


def test_a_workdir_without_a_bind_fails(home: Path) -> None:
    # Arrange
    spec = _create(home)
    workdir = home / "proj" / "demo"
    workdir.mkdir(parents=True)
    text = spec.read_text()
    spec.write_text(text.replace(f"binds:\n      - {workdir}:{workdir}:rw", "binds: []"))
    # Act
    state = _state(spec)
    # Assert
    assert state == "fail"


def test_a_bind_of_a_parent_directory_is_enough(home: Path) -> None:
    # Arrange
    spec = _create(home)
    workdir = home / "proj" / "demo"
    _repository(workdir)
    text = spec.read_text()
    spec.write_text(text.replace(f"- {workdir}:{workdir}:rw", f"- {home}:{home}:rw"))
    # Act
    state = _state(spec)
    # Assert
    assert state == "ok"


def test_a_workdir_inside_the_image_is_only_a_warning(home: Path) -> None:
    # Arrange
    spec = _create(home)
    workdir = home / "proj" / "demo"
    text = spec.read_text().replace(f"workdir: {workdir}", "workdir: /opt/in-image")
    spec.write_text(text)
    # Act
    state = _state(spec)
    # Assert
    assert state == "warn"


def test_check_command_reports_the_missing_directory(home: Path) -> None:
    # Arrange
    spec = _create(home)
    # Act
    result = CliRunner().invoke(check, [str(spec)])
    # Assert
    words = [w for w in result.output.split() if w != "INFO|"]
    assert "does not exist on this machine" in " ".join(words)


def test_created_spec_lists_accounts_from_the_real_store(home: Path) -> None:
    # Arrange
    account = home / ".scitex/agent-container/accounts/someone/.credentials.json"
    account.parent.mkdir(parents=True)
    account.write_text("{}")
    # Act
    pool = load_config(_create(home)).claude.credentials_files
    # Assert
    assert [str(path) for path in pool] == [str(account)]
