"""``run.in_memory``: the launcher accepts a noswap tmpfs and nothing else.

The list of mounts is invented text in the kernel's form; folders are real.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._sandbox._memory import memory_fault, mount_of
from scitex_agent_container._sandbox._run import (
    SandboxRunError,
    begin_run,
    prepare_run_dir,
)
from scitex_agent_container._sandbox._spec import parse_sandbox

DISK = "22 1 252:1 / / rw,relatime shared:1 - ext4 /dev/vda1 rw\n"
SHM = "30 22 0:26 / /dev/shm rw,nosuid,nodev shared:5 - tmpfs tmpfs rw,inode64\n"


def _mount(point, kind="tmpfs", options="rw,size=4194304k,mode=700,noswap"):
    return f"99 30 0:77 / {point} rw,relatime shared:9 - {kind} {kind} {options}\n"


@pytest.fixture
def shm():
    folder = Path(tempfile.mkdtemp(prefix="sac-unit-", dir="/dev/shm"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def _config(root):
    sandbox = parse_sandbox(
        {
            "sandbox": {
                "egress": {"allow": ["pypi.org:443"]},
                "env": {"allow": [], "model_key": "K"},
                "run": {
                    "root": str(root),
                    "size": "1M",
                    "after": "remove",
                    "in_memory": True,
                },
            }
        }
    )
    return SimpleNamespace(
        name="u", sandbox=sandbox, apptainer=None, hermes_failover=None
    )


def test_a_run_on_a_noswap_tmpfs_is_prepared(shm):
    # Arrange
    sb = _config(shm / "runs").sandbox
    # Act
    run_dir = prepare_run_dir(sb, "u", mountinfo=DISK + SHM + _mount(shm))
    # Assert
    assert (run_dir / "out" / "outcome.json").is_file()


@pytest.mark.parametrize(
    "mounts,word",
    [
        (DISK + SHM, "without noswap"),
        ("own, options=rw", "without noswap"),
        ("own, kind=ext4", "not in memory"),
        (DISK, "not in memory"),
        ("", "no mount is known"),
    ],
)
def test_any_other_place_is_refused_and_nothing_is_written(shm, mounts, word):
    # Arrange
    sb = _config(shm / "runs").sandbox
    if mounts.startswith("own, "):
        key, value = mounts[5:].split("=")
        mounts = DISK + SHM + _mount(shm, **{key: value})
    # Act
    with pytest.raises(SandboxRunError, match=word):
        prepare_run_dir(sb, "u", mountinfo=mounts)
    # Assert
    assert list(shm.iterdir()) == []


@pytest.mark.parametrize("swapped", ["runs", "runs/u"])
def test_a_link_swapped_in_after_the_definition_was_read_is_refused(
    shm, tmp_path, swapped
):
    # Arrange
    sb = _config(shm / "runs").sandbox
    (shm / swapped).parent.mkdir(exist_ok=True)
    (shm / swapped).symlink_to(tmp_path)
    # Act
    with pytest.raises(SandboxRunError, match="a link was put in its way"):
        prepare_run_dir(sb, "u", mountinfo=DISK + SHM + _mount(shm))
    # Assert
    assert list(tmp_path.iterdir()) == []


def test_the_definition_hands_on_the_path_that_was_checked(shm):
    # Arrange
    (shm / "real").mkdir()
    (shm / "link").symlink_to(shm / "real")
    # Act
    sb = _config(shm / "link" / "runs").sandbox
    # Assert
    assert sb.run_root == str(shm / "real" / "runs")


def test_a_state_folder_on_a_disk_is_refused_before_anything_is_written(shm, tmp_path):
    # Arrange
    cfg = _config(shm / "runs")
    state = tmp_path / "state"
    # Act
    with pytest.raises(SandboxRunError, match="state lies on / "):
        begin_run(cfg, state, mountinfo=DISK + SHM + _mount(shm))
    # Assert
    assert not state.exists() and list(shm.iterdir()) == []


def test_the_longest_mount_counts_whatever_the_order():
    # Arrange
    mounts = _mount("/dev/shm/a") + SHM + DISK
    # Act
    found = mount_of("/dev/shm/a/b", mounts)
    # Assert
    assert found is not None and found[0] == "/dev/shm/a"


def test_a_mount_with_a_similar_name_does_not_count():
    # Arrange
    mounts = DISK + SHM + _mount("/dev/shm/a")
    # Act
    found = mount_of("/dev/shm/ab", mounts)
    # Assert
    assert found is not None and found[0] == "/dev/shm"


def test_a_later_mount_on_the_same_point_covers_the_first(shm):
    # Arrange
    mounts = DISK + _mount(shm) + _mount(shm, options="rw")
    # Act
    fault = memory_fault(shm, mounts)
    # Assert
    assert fault is not None and "without noswap" in fault


def test_a_mount_point_with_a_space_is_read():
    # Arrange
    mounts = DISK + _mount("/dev/shm/a\\040b")
    # Act
    found = mount_of("/dev/shm/a b/c", mounts)
    # Assert
    assert found is not None and found[0] == "/dev/shm/a b"


def test_an_ordinary_dev_shm_is_refused_by_the_kernels_own_list(shm):
    # Arrange
    options = mount_of(str(shm), Path("/proc/self/mountinfo").read_text())
    if options is None or "noswap" in options[2]:
        pytest.skip("this machine mounts /dev/shm with noswap")
    # Act
    fault = memory_fault(shm)
    # Assert
    assert fault is not None
