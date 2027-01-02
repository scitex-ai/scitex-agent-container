"""``run.in_memory``: a dry run and ``sac agents explain`` write no secret."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest

from scitex_agent_container.cli_pkg._explain import _argv_for
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_runtime import ApptainerContainerRuntime
from scitex_agent_container.runtimes._tui_session_support import state_dir_for_config
from scitex_agent_container.runtimes.tui_session import TuiSessionRuntime
from tests.scitex_agent_container._helpers.in_memory_run import VALUE, holders


def _render(way, config):
    """Show ``config`` the way ``--dry-run`` or ``sac agents explain`` does."""
    if way == "dry run":
        printed = io.StringIO()
        with contextlib.redirect_stderr(printed):
            assert TuiSessionRuntime().start(config, dry_run=True) is True
        record = state_dir_for_config(config) / "apptainer_run.argv.txt"
        return record.read_text() if config.sandbox is None else printed.getvalue()
    return "\n".join(_argv_for(config))


def _sealed_or_not(config, sealed: bool) -> AgentConfig:
    config.sandbox = config.sandbox if sealed else None
    return config


def test_a_tui_dry_run_shows_where_the_sign_in_would_go(dry):
    # Arrange
    config = dry
    # Act
    shown = _render("dry run", config)
    # Assert
    assert "secret-env/apptainer.env" in shown


def test_a_tui_dry_run_never_writes_the_sign_in(dry, tmp_path, shm):
    # Arrange
    state = state_dir_for_config(dry)
    # Act
    _render("dry run", dry)
    # Assert
    assert holders(tmp_path, shm, state) == [str(tmp_path / "token")]


def test_a_tui_dry_run_makes_no_state_folder(dry):
    # Arrange
    state = state_dir_for_config(dry)
    # Act
    _render("dry run", dry)
    # Assert
    assert not state.exists()


@pytest.mark.parametrize("sealed", [True, False])
@pytest.mark.parametrize("way", ["dry run", "explain"])
def test_showing_a_tui_agent_shows_where_its_secrets_would_go(
    dry, listener, way, sealed
):
    # Arrange
    config = _sealed_or_not(dry, sealed)
    # Act
    shown = _render(way, config)
    # Assert
    assert "secret-env/apptainer.env" in shown


@pytest.mark.parametrize("sealed", [True, False])
@pytest.mark.parametrize("way", ["dry run", "explain"])
def test_showing_a_tui_agent_makes_no_token(dry, listener, way, sealed):
    # Arrange
    config = _sealed_or_not(dry, sealed)
    # Act
    shown = _render(way, config)
    # Assert
    assert "AGENT_TOKEN" not in shown


@pytest.mark.parametrize("sealed", [True, False])
@pytest.mark.parametrize("way", ["dry run", "explain"])
def test_showing_a_tui_agent_writes_the_sign_in_nowhere(
    dry, tmp_path, shm, listener, way, sealed
):
    # Arrange
    config = _sealed_or_not(dry, sealed)
    state = state_dir_for_config(config)
    # Act
    _render(way, config)
    # Assert
    assert holders(tmp_path, shm, state) == [str(tmp_path / "token")]


@pytest.mark.parametrize("sealed", [True, False])
@pytest.mark.parametrize("way", ["dry run", "explain"])
def test_showing_a_tui_agent_makes_no_folder_for_secrets(dry, listener, way, sealed):
    # Arrange
    config = _sealed_or_not(dry, sealed)
    state = state_dir_for_config(config)
    # Act
    _render(way, config)
    # Assert
    assert not (state / "secret-env").exists()


@pytest.mark.parametrize("way", ["dry run", "explain"])
def test_showing_a_running_tui_agent_leaves_its_files(dry, listener, way):
    # Arrange
    folder = state_dir_for_config(dry) / "secret-env"
    folder.mkdir(parents=True)
    for name in ("apptainer.env", "agent.token.pending"):
        (folder / name).write_text("in use\n")
    # Act
    _render(way, dry)
    # Assert
    assert {p.name: p.read_text() for p in folder.iterdir()} == {
        "apptainer.env": "in use\n",
        "agent.token.pending": "in use\n",
    }


@pytest.fixture
def dry_argv(dry, tmp_path) -> tuple[list[str], Path]:
    """The argv of a dry run, and the env file that a running agent uses."""
    state = tmp_path / "state"
    (state / "secret-env").mkdir(parents=True)
    used = state / "secret-env" / "apptainer.env"
    used.write_text("in use\n")
    argv = ApptainerContainerRuntime().build_run_argv(
        dry, state_dir=state, sif_path=tmp_path / "ready.sif", write_secrets=False
    )
    return argv, used


def test_a_dry_run_names_the_same_env_file_as_a_start(dry_argv):
    # Arrange
    argv, used = dry_argv
    # Act
    named = argv[argv.index("--env-file") + 1]
    # Assert
    assert named == str(used)


def test_a_dry_run_leaves_a_running_agents_file(dry_argv):
    # Arrange
    _argv, used = dry_argv
    # Act
    text = used.read_text()
    # Assert
    assert text == "in use\n"


def test_the_argv_of_a_dry_run_does_not_hold_the_sign_in(dry_argv):
    # Arrange
    argv, _used = dry_argv
    # Act
    line = " ".join(argv)
    # Assert
    assert VALUE not in line
