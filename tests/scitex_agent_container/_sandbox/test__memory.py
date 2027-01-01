"""``run.in_memory``: the sign-in goes to a noswap tmpfs or nowhere.

Folders, links and mount numbers are real; the list of mounts is invented text
in the kernel's form, because only root can mount a tmpfs with ``noswap``.

Here: the writer itself and the definitions that are refused. The places that
call it are in ``test__memory_callers.py``, the run folder is in
``test__memory_run_folder.py``, dry runs are in ``test__memory_shown.py``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scitex_agent_container._sandbox import _memory
from scitex_agent_container._sandbox._memory import (
    SandboxRunError,
    memory_fault,
    write_secret,
)
from tests.scitex_agent_container._helpers.in_memory_run import (
    VALUE,
    good_mounts,
    holders,
    in_memory_config,
    mount_line,
    mount_number,
    refuse,
)


@pytest.fixture
def written(shm) -> Path:
    path = shm / "secret-env" / "apptainer.env"
    write_secret(path, VALUE, mountinfo=good_mounts(shm))
    return path


def test_the_sign_in_is_written_on_a_noswap_tmpfs(written):
    # Arrange
    path = written
    # Act
    text = path.read_text()
    # Assert
    assert text == VALUE


def test_the_written_sign_in_is_for_its_owner_only(written):
    # Arrange
    path = written
    # Act
    mode = path.stat().st_mode & 0o777
    # Assert
    assert mode == 0o600


def test_writing_the_sign_in_leaves_no_other_file(written):
    # Arrange
    folder = written.parent
    # Act
    names = [p.name for p in folder.iterdir()]
    # Assert
    assert names == ["apptainer.env"]


SEPARATE_MOUNTS = pytest.mark.parametrize(
    "kind,options,word",
    [("ext4", "rw,noswap", "not in memory"), ("tmpfs", "rw", "without noswap")],
)


def _with_a_separate_mount(shm, kind, options) -> str:
    """The folder above is listed as good, the destination's own is not."""
    mounts = mount_line("999999", str(shm))
    return mounts + mount_line(mount_number(shm), f"{shm}/secret-env", kind, options)


@SEPARATE_MOUNTS
def test_a_separate_mount_at_the_destination_is_refused(shm, kind, options, word):
    # Arrange
    mounts = _with_a_separate_mount(shm, kind, options)
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match=word):
        write_secret(shm / "secret-env" / "apptainer.env", VALUE, mountinfo=mounts)


@SEPARATE_MOUNTS
def test_a_refused_separate_mount_holds_no_sign_in(shm, kind, options, word):
    # Arrange
    mounts = _with_a_separate_mount(shm, kind, options)
    path = shm / "secret-env" / "apptainer.env"
    # Act
    refuse(word, write_secret, path, VALUE, mountinfo=mounts)
    # Assert
    assert holders(shm) == []


@SEPARATE_MOUNTS
def test_a_refused_separate_mount_stays_empty(shm, kind, options, word):
    # Arrange
    mounts = _with_a_separate_mount(shm, kind, options)
    path = shm / "secret-env" / "apptainer.env"
    # Act
    refuse(word, write_secret, path, VALUE, mountinfo=mounts)
    # Assert
    assert list(path.parent.iterdir()) == []


def test_a_mount_hidden_under_another_with_the_same_path_does_not_count(shm):
    # Arrange: same path twice; the folder is on the one without noswap
    hidden = mount_line("999999", str(shm))
    seen = mount_line(mount_number(shm), str(shm), options="rw")
    # Act
    faults = [memory_fault(shm, text) for text in (hidden + seen, seen + hidden)]
    # Assert
    assert all(fault and "without noswap" in fault for fault in faults)


def test_a_mount_that_is_not_listed_is_refused(shm):
    # Arrange
    mounts = mount_line("999999", str(shm))
    # Act
    fault = memory_fault(shm, mounts)
    # Assert
    assert fault is not None and "does not list" in fault


def test_a_link_as_the_destination_folder_is_refused(shm, tmp_path):
    # Arrange
    (shm / "secret-env").symlink_to(tmp_path)
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="no folder of its own"):
        write_secret(shm / "secret-env" / "a.env", VALUE, mountinfo=good_mounts(shm))


def test_nothing_is_written_behind_a_link_as_the_destination_folder(shm, tmp_path):
    # Arrange
    (shm / "secret-env").symlink_to(tmp_path)
    path, mounts = shm / "secret-env" / "a.env", good_mounts(shm)
    # Act
    refuse("no folder of its own", write_secret, path, VALUE, mountinfo=mounts)
    # Assert
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def behind_a_link(shm, tmp_path) -> Path:
    """The last folder is real, but it is on the disk behind the link."""
    (tmp_path / "secret-env").mkdir()
    (shm / "state").symlink_to(tmp_path)
    return shm / "state" / "secret-env" / "a.env"


def test_a_link_further_up_leads_to_the_mount_it_leads_to(shm, behind_a_link):
    # Arrange
    mounts = good_mounts(shm)
    # Act
    # Assert
    with pytest.raises(SandboxRunError, match="does not list"):
        write_secret(behind_a_link, VALUE, mountinfo=mounts)


def test_no_sign_in_is_written_behind_a_link_further_up(shm, tmp_path, behind_a_link):
    # Arrange
    mounts = good_mounts(shm)
    # Act
    refuse("does not list", write_secret, behind_a_link, VALUE, mountinfo=mounts)
    # Assert
    assert holders(tmp_path) == []


def test_a_link_as_the_file_is_replaced_and_not_followed(shm, tmp_path):
    # Arrange
    outside = tmp_path / "outside"
    outside.write_text("before")
    (shm / "a.env").symlink_to(outside)
    # Act
    write_secret(shm / "a.env", VALUE, mountinfo=good_mounts(shm))
    # Assert
    assert outside.read_text() == "before" and not (shm / "a.env").is_symlink()


_REAL_MOUNTS = """
import os, subprocess, sys
from pathlib import Path
from scitex_agent_container._sandbox._memory import *
top, case = Path(sys.argv[1]), sys.argv[2]
def mount(*args): subprocess.run(["mount", *args], check=True)
here = top / "here"; here.mkdir()
mount("-t", "tmpfs", "tmpfs", str(here))
if case == "file":
    (top / "disk").write_text("before"); (here / "a.env").write_text("")
    mount("--bind", str(top / "disk"), str(here / "a.env"))
fd = os.open(here, os.O_RDONLY); first = mount_id(fd)
if case == "hidden":
    mount("-t", "tmpfs", "tmpfs", str(here))
text = f"{first} 30 0:77 / {here} rw - tmpfs tmpfs rw,noswap\\n"
try:
    write_secret(here / "a.env", "invented", mountinfo=text)
    print("written")
except SandboxRunError as error:
    print("refused", sorted(os.listdir(here)), "|", error)
if case == "file": print((top / "disk").read_text())
"""


def _with_real_mounts(top: Path, case: str) -> str:
    command = ["unshare", "--user", "--map-root-user", "--mount"]
    if subprocess.run([*command, "true"], capture_output=True).returncode:
        pytest.skip("no private mounts for this user here")
    source = str(Path(_memory.__file__).parents[2])
    done = subprocess.run(
        [*command, sys.executable, "-c", _REAL_MOUNTS, str(top), case],
        env={**os.environ, "PYTHONPATH": source},
        capture_output=True,
        text=True,
    )
    return done.stdout + done.stderr


def test_a_disk_file_really_mounted_on_the_destination_stays_as_it_is(shm):
    # Arrange
    case = "file"
    # Act
    said = _with_real_mounts(shm, case)
    # Assert
    assert said.startswith("refused ['a.env'] |") and said.endswith("before\n")


def test_a_second_tmpfs_really_mounted_over_the_checked_one_is_refused(shm):
    # Arrange
    case = "hidden"
    # Act
    said = _with_real_mounts(shm, case)
    # Assert
    assert said.startswith("refused [] |") and "does not list" in said


@pytest.mark.parametrize(
    "changes,word",
    [
        ({"harness": "hermes"}, "harness hermes"),
        ({"harness": "codex"}, "harness codex"),
        ({"token_file": ""}, "token_file is not set"),
        ({"credentials_file": "/x/.credentials.json"}, "credentials_file is set"),
        ({"credentials_files": ["/x"]}, "credentials_files is set"),
        ({"account": "a"}, "account is set"),
        ({"to_home_layers": None}, "to_home_layers is not"),
        ({"to_home_layers": ["user-shared"]}, "to_home_layers is not"),
        ({"mcp_servers": {"a": {"command": "a"}}}, "mcp_servers is set"),
    ],
)
def test_a_definition_with_another_way_to_a_disk_is_refused(
    tmp_path, shm, changes, word
):
    # Arrange
    config = in_memory_config(tmp_path, shm / "runs", **changes)
    # Act
    # Assert
    with pytest.raises(ValueError, match=word):
        _memory.validate_in_memory(config)
