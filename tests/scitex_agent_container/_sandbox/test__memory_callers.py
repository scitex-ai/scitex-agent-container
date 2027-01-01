"""``run.in_memory``: every place that writes a secret of a sealed run.

Each goes through the one writer, which refuses anything but a noswap tmpfs.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scitex_agent_container._listen.agent_tokens import (
    pending_token_path,
    stage_agent_token,
)
from scitex_agent_container._sandbox import supervised_argv
from scitex_agent_container._sandbox._memory import SandboxRunError
from scitex_agent_container._sandbox._supervisor import seal_env_flags
from scitex_agent_container.runtimes._apptainer_runtime import ApptainerContainerRuntime
from scitex_agent_container.runtimes._apptainer_secret_env import (
    redact_secret_env_to_file,
)
from tests.scitex_agent_container._helpers.in_memory_run import (
    KEY,
    VALUE,
    good_mounts,
    holders,
    in_memory_config,
    mount_line,
    mount_number,
    refuse,
)

# ---- the env file for apptainer


@pytest.fixture
def swapping_shm(shm) -> Path:
    """This machine's real /dev/shm, which is mounted without noswap."""
    if "noswap" in Path("/proc/self/mountinfo").read_text():
        pytest.skip("this machine has a noswap tmpfs")
    return shm


def test_the_env_file_for_apptainer_goes_through_the_writer(swapping_shm):
    # Arrange
    flags = ["--env", f"{KEY}={VALUE}"]
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="without noswap"):
        redact_secret_env_to_file(flags, state_dir=swapping_shm, in_memory=True)


def test_a_refused_env_file_for_apptainer_leaves_no_sign_in(swapping_shm):
    # Arrange
    flags = ["--env", f"{KEY}={VALUE}"]
    act = redact_secret_env_to_file
    # Act
    refuse("without noswap", act, flags, state_dir=swapping_shm, in_memory=True)
    # Assert
    assert holders(swapping_shm) == []


# ---- the env seal


@pytest.fixture
def env_file(tmp_path) -> Path:
    source = tmp_path / "state" / "a.env"
    source.parent.mkdir()
    source.write_text(f"{KEY}={VALUE}\n")
    return source


def _seal(source: Path, readable: bool) -> None:
    seal_env_flags(
        ["--env-file", str(source)],
        frozenset({KEY}),
        source.parents[1] / "secrets",
        scrub_roots=(source.parent,) if readable else (),
        in_memory=True,
    )


@pytest.mark.parametrize("readable", [True, False])
def test_both_files_of_the_env_seal_go_through_the_writer(env_file, readable):
    # Arrange
    source = env_file
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="the sign-in was not written"):
        _seal(source, readable)


@pytest.mark.parametrize("readable", [True, False])
def test_a_refused_env_seal_does_not_replace_its_source(env_file, readable):
    # Arrange
    before = env_file.stat().st_ino
    # Act
    refuse("the sign-in was not written", _seal, env_file, readable)
    # Assert
    assert env_file.stat().st_ino == before


@pytest.mark.parametrize("readable", [True, False])
def test_a_refused_env_seal_leaves_the_sign_in_in_its_source_only(
    env_file, tmp_path, readable
):
    # Arrange
    source = env_file
    # Act
    refuse("the sign-in was not written", _seal, source, readable)
    # Assert
    assert holders(tmp_path) == [str(source)]


@pytest.mark.parametrize("in_memory", [True, False])
def test_the_supervisor_is_told_that_the_run_is_in_memory(tmp_path, shm, in_memory):
    # Arrange
    config = in_memory_config(tmp_path, shm / "runs")
    object.__setattr__(config.sandbox, "run_in_memory", in_memory)
    # Act
    argv = supervised_argv(config, ["apptainer"], state_dir=shm, image="x.sif")
    # Assert
    assert ("--in-memory" in argv[: argv.index("--")]) == in_memory


# ---- the agent's token for ``sac listen``


@pytest.fixture
def staged(shm, mounts) -> tuple[str, str, Path]:
    """The token, the token when it is asked for again, and where it waits."""
    mounts.write_text(good_mounts(shm))
    first = stage_agent_token(shm, in_memory=True)
    again = stage_agent_token(shm, in_memory=True)
    return first, again, pending_token_path(shm)


def test_the_pending_token_is_written_on_a_noswap_tmpfs(staged):
    # Arrange
    token, _again, pending = staged
    # Act
    text = pending.read_text()
    # Assert
    assert text == token


def test_the_pending_token_stays_the_same_when_asked_for_again(staged):
    # Arrange
    token, again, _pending = staged
    # Act
    same = again == token
    # Assert
    assert same


def test_the_pending_token_is_for_its_owner_only(staged):
    # Arrange
    _token, _again, pending = staged
    # Act
    mode = pending.stat().st_mode & 0o777
    # Assert
    assert mode == 0o600


def test_staging_the_pending_token_leaves_no_other_file(staged):
    # Arrange
    _token, _again, pending = staged
    # Act
    names = os.listdir(pending.parent)
    # Assert
    assert names == [pending.name]


def _pending_on_a_swapping_tmpfs(shm, mounts, already: str) -> Path:
    """Where the token goes; with ``already``, one waits there."""
    mounts.write_text(mount_line(mount_number(shm), options="rw"))
    pending = pending_token_path(shm)
    pending.parent.mkdir()
    if already:
        pending.write_text(already)
    return pending


@pytest.mark.parametrize("already", ["", "invented-pending-token"])
def test_the_pending_token_is_refused_anywhere_else(shm, mounts, already):
    # Arrange: a token that waits already does not go round the check
    _pending_on_a_swapping_tmpfs(shm, mounts, already)
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="without noswap"):
        stage_agent_token(shm, in_memory=True)


@pytest.mark.parametrize("already", ["", "invented-pending-token"])
def test_a_refused_pending_token_adds_and_removes_no_file(shm, mounts, already):
    # Arrange
    pending = _pending_on_a_swapping_tmpfs(shm, mounts, already)
    before = [pending.name] if already else []
    # Act
    refuse("without noswap", stage_agent_token, shm, in_memory=True)
    # Assert
    assert os.listdir(pending.parent) == before


@pytest.fixture
def start_on_a_disk(dry, tmp_path, mounts, listener):
    """A start whose state folder is on a disk, and that folder."""
    state = tmp_path / "state"
    mounts.write_text(mount_line(mount_number(tmp_path), "/", "ext4", "rw"))

    def start() -> None:
        ApptainerContainerRuntime().build_run_argv(
            dry, state_dir=state, sif_path=tmp_path / "ready.sif"
        )

    return start, state


def test_a_start_in_memory_gives_the_pending_token_to_the_writer(start_on_a_disk):
    # Arrange
    start, _state = start_on_a_disk
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="not in memory"):
        start()


def test_a_start_in_memory_refused_on_a_disk_leaves_no_secret_file(start_on_a_disk):
    # Arrange
    start, state = start_on_a_disk
    # Act
    refuse("not in memory", start)
    # Assert
    assert os.listdir(state / "secret-env") == []


def test_a_start_in_memory_writes_both_files_there(
    dry, shm, tmp_path, mounts, listener
):
    # Arrange
    mounts.write_text(good_mounts(shm))
    # Act
    ApptainerContainerRuntime().build_run_argv(
        dry, state_dir=shm / "state", sif_path=tmp_path / "ready.sif"
    )
    # Assert
    token = pending_token_path(shm / "state").read_text()
    assert token in (shm / "state" / "secret-env" / "apptainer.env").read_text()
