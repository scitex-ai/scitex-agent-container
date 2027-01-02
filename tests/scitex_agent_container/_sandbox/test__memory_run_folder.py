"""``run.in_memory``: the run folder and the state folder are in memory or nowhere."""

from __future__ import annotations

import pytest

from scitex_agent_container._sandbox._memory import SandboxRunError
from scitex_agent_container._sandbox._run import begin_run, prepare_run_dir
from tests.scitex_agent_container._helpers.in_memory_run import (
    good_mounts,
    in_memory_config,
    mount_line,
    mount_number,
    refuse,
)

OTHER_PLACES = pytest.mark.parametrize(
    "kind,options,word",
    [("tmpfs", "rw", "without noswap"), ("ext4", "rw", "not in memory")],
)


def test_a_run_on_a_noswap_tmpfs_is_prepared(tmp_path, shm):
    # Arrange
    sb = in_memory_config(tmp_path, shm / "runs").sandbox
    # Act
    run_dir = prepare_run_dir(sb, "u", mountinfo=good_mounts(shm))
    # Assert
    assert (run_dir / "out" / "outcome.json").is_file()


@OTHER_PLACES
def test_a_run_in_any_other_place_is_refused(tmp_path, shm, kind, options, word):
    # Arrange
    sb = in_memory_config(tmp_path, shm / "runs").sandbox
    mounts = mount_line(mount_number(shm), str(shm), kind, options)
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match=word):
        prepare_run_dir(sb, "u", mountinfo=mounts)


@OTHER_PLACES
def test_a_run_refused_for_its_place_writes_nothing(tmp_path, shm, kind, options, word):
    # Arrange
    sb = in_memory_config(tmp_path, shm / "runs").sandbox
    mounts = mount_line(mount_number(shm), str(shm), kind, options)
    # Act
    refuse(word, prepare_run_dir, sb, "u", mountinfo=mounts)
    # Assert
    assert list(shm.iterdir()) == []


def _swap_in_a_link(shm, tmp_path, swapped: str):
    """A definition that was read before the link, and what the link leads to."""
    sb = in_memory_config(tmp_path, shm / "runs").sandbox
    outside = tmp_path / "outside"
    outside.mkdir()
    (shm / swapped).parent.mkdir(exist_ok=True)
    (shm / swapped).symlink_to(outside)
    return sb, outside


@pytest.mark.parametrize("swapped", ["runs", "runs/u"])
def test_a_link_swapped_in_after_the_definition_was_read_is_refused(
    shm, tmp_path, swapped
):
    # Arrange
    sb, _outside = _swap_in_a_link(shm, tmp_path, swapped)
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="a link was put in its way"):
        prepare_run_dir(sb, "u", mountinfo=good_mounts(shm))


@pytest.mark.parametrize("swapped", ["runs", "runs/u"])
def test_nothing_is_written_behind_a_link_that_was_swapped_in(shm, tmp_path, swapped):
    # Arrange
    sb, outside = _swap_in_a_link(shm, tmp_path, swapped)
    mounts = good_mounts(shm)
    # Act
    refuse("a link was put in its way", prepare_run_dir, sb, "u", mountinfo=mounts)
    # Assert
    assert list(outside.iterdir()) == []


def test_the_definition_hands_on_the_path_that_was_checked(tmp_path, shm):
    # Arrange
    (shm / "real").mkdir()
    (shm / "link").symlink_to(shm / "real")
    # Act
    sb = in_memory_config(tmp_path, shm / "link" / "runs").sandbox
    # Assert
    assert sb.run_root == str(shm / "real" / "runs")


def test_a_state_folder_on_a_disk_is_refused(shm, tmp_path):
    # Arrange
    config = in_memory_config(tmp_path, shm / "runs")
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="does not list"):
        begin_run(config, tmp_path / "state", mountinfo=good_mounts(shm))


def test_a_state_folder_on_a_disk_is_refused_before_it_is_made(shm, tmp_path):
    # Arrange
    config = in_memory_config(tmp_path, shm / "runs")
    state = tmp_path / "state"
    # Act
    refuse("does not list", begin_run, config, state, mountinfo=good_mounts(shm))
    # Assert
    assert not state.exists()


def test_a_state_folder_on_a_disk_is_refused_before_the_run_folder_is_made(
    shm, tmp_path
):
    # Arrange
    config = in_memory_config(tmp_path, shm / "runs")
    state = tmp_path / "state"
    # Act
    refuse("does not list", begin_run, config, state, mountinfo=good_mounts(shm))
    # Assert
    assert list(shm.iterdir()) == []
