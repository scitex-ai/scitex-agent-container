"""``run.in_memory``: the sign-in goes to a noswap tmpfs or nowhere.

Folders, links and mount numbers are real; the list of mounts is invented text
in the kernel's form, because only root can mount a tmpfs with ``noswap``.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from scitex_agent_container._listen.agent_tokens import (
    pending_token_path,
    stage_agent_token,
)
from scitex_agent_container._listen.tokens import default_token_path
from scitex_agent_container._sandbox import _memory, supervised_argv
from scitex_agent_container._sandbox._memory import (
    SandboxRunError,
    memory_fault,
    mount_id,
    write_secret,
)
from scitex_agent_container._sandbox._run import begin_run, prepare_run_dir
from scitex_agent_container._sandbox._spec import parse_sandbox
from scitex_agent_container._sandbox._supervisor import seal_env_flags
from scitex_agent_container.cli_pkg._explain import _argv_for
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_runtime import ApptainerContainerRuntime
from scitex_agent_container.runtimes._apptainer_secret_env import (
    redact_secret_env_to_file,
)
from scitex_agent_container.runtimes._tui_session_support import state_dir_for_config
from scitex_agent_container.runtimes.tui_session import TuiSessionRuntime

VALUE = "invented-sign-in-4711"
KEY = "CLAUDE_CODE_OAUTH_TOKEN"


@pytest.fixture
def shm():
    folder = Path(tempfile.mkdtemp(prefix="sac-unit-", dir="/dev/shm"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def _number(folder) -> str:
    fd = os.open(folder, os.O_RDONLY)
    try:
        return mount_id(fd)
    finally:
        os.close(fd)


def _mount(number, point="/dev/shm/x", kind="tmpfs", options="rw,size=4g,noswap"):
    return f"{number} 30 0:77 / {point} rw shared:9 - {kind} {kind} {options}\n"


def _good(folder) -> str:
    return _mount(_number(folder))


def _holders(*roots) -> list[str]:
    return [
        str(path)
        for root in roots
        for path in Path(root).rglob("*")
        if path.is_file() and VALUE in path.read_text(errors="replace")
    ]


def _config(tmp_path, root, **changes) -> AgentConfig:
    token = tmp_path / "token"
    token.write_text(VALUE + "\n")
    token.chmod(0o600)
    sandbox = parse_sandbox(
        {
            "sandbox": {
                "egress": {"allow": ["api.anthropic.com:443"]},
                "env": {"allow": [], "model_key": KEY},
                "run": {
                    "root": str(root),
                    "size": "1M",
                    "after": "remove",
                    "in_memory": True,
                },
                "tools": ["Read"],
            }
        }
    )
    config = AgentConfig(
        name="u", runtime="tui", workdir=str(tmp_path / "work"), sandbox=sandbox
    )
    config.to_home_layers = []
    config.claude.token_file = str(token)
    for name, value in changes.items():
        owner = config if hasattr(config, name) else config.claude
        setattr(owner, name, value)
    return config


# ---- the writer


def test_the_sign_in_is_written_on_a_noswap_tmpfs(shm):
    # Arrange
    path = shm / "secret-env" / "apptainer.env"
    # Act
    write_secret(path, VALUE, mountinfo=_good(shm))
    # Assert
    assert path.read_text() == VALUE and path.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in path.parent.iterdir()] == ["apptainer.env"]


@pytest.mark.parametrize(
    "kind,options,word",
    [("ext4", "rw,noswap", "not in memory"), ("tmpfs", "rw", "without noswap")],
)
def test_a_separate_mount_at_the_destination_is_refused(shm, kind, options, word):
    # Arrange: the folder above is listed as good, the destination's own is not
    mounts = _mount("999999", str(shm))
    mounts += _mount(_number(shm), f"{shm}/secret-env", kind, options)
    # Act
    with pytest.raises(SandboxRunError, match=word):
        write_secret(shm / "secret-env" / "apptainer.env", VALUE, mountinfo=mounts)
    # Assert
    assert _holders(shm) == [] and list((shm / "secret-env").iterdir()) == []


def test_a_mount_hidden_under_another_with_the_same_path_does_not_count(shm):
    # Arrange: same path twice; the folder is on the one without noswap
    hidden = _mount("999999", str(shm))
    seen = _mount(_number(shm), str(shm), options="rw")
    # Act
    faults = [memory_fault(shm, text) for text in (hidden + seen, seen + hidden)]
    # Assert
    assert all(fault and "without noswap" in fault for fault in faults)


def test_a_mount_that_is_not_listed_is_refused(shm):
    # Arrange
    mounts = _mount("999999", str(shm))
    # Act
    fault = memory_fault(shm, mounts)
    # Assert
    assert fault is not None and "does not list" in fault


def test_a_link_as_the_destination_folder_is_refused(shm, tmp_path):
    # Arrange
    (shm / "secret-env").symlink_to(tmp_path)
    # Act
    with pytest.raises(SandboxRunError, match="no folder of its own"):
        write_secret(shm / "secret-env" / "a.env", VALUE, mountinfo=_good(shm))
    # Assert
    assert list(tmp_path.iterdir()) == []


def test_a_link_further_up_leads_to_the_mount_it_leads_to(shm, tmp_path):
    # Arrange: the last folder is real, but it is on the disk behind the link
    (tmp_path / "secret-env").mkdir()
    (shm / "state").symlink_to(tmp_path)
    # Act
    with pytest.raises(SandboxRunError, match="does not list"):
        write_secret(
            shm / "state" / "secret-env" / "a.env", VALUE, mountinfo=_good(shm)
        )
    # Assert
    assert _holders(tmp_path) == []


def test_a_link_as_the_file_is_replaced_and_not_followed(shm, tmp_path):
    # Arrange
    outside = tmp_path / "outside"
    outside.write_text("before")
    (shm / "a.env").symlink_to(outside)
    # Act
    write_secret(shm / "a.env", VALUE, mountinfo=_good(shm))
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


# ---- every place that writes the sign-in of a sealed run


def test_the_env_file_for_apptainer_goes_through_the_writer(shm):
    # Arrange: this machine's real /dev/shm, which is mounted without noswap
    if "noswap" in Path("/proc/self/mountinfo").read_text():
        pytest.skip("this machine has a noswap tmpfs")
    # Act
    with pytest.raises(SandboxRunError, match="without noswap"):
        redact_secret_env_to_file(
            ["--env", f"{KEY}={VALUE}"], state_dir=shm, in_memory=True
        )
    # Assert
    assert _holders(shm) == []


@pytest.mark.parametrize("readable", [True, False])
def test_both_files_of_the_env_seal_go_through_the_writer(shm, tmp_path, readable):
    # Arrange
    source = tmp_path / "state" / "a.env"
    source.parent.mkdir()
    source.write_text(f"{KEY}={VALUE}\n")
    before = source.stat().st_ino
    # Act
    with pytest.raises(SandboxRunError, match="the sign-in was not written"):
        seal_env_flags(
            ["--env-file", str(source)],
            frozenset({KEY}),
            tmp_path / "secrets",
            scrub_roots=(source.parent,) if readable else (),
            in_memory=True,
        )
    # Assert
    assert source.stat().st_ino == before and _holders(tmp_path) == [str(source)]


@pytest.mark.parametrize("in_memory", [True, False])
def test_the_supervisor_is_told_that_the_run_is_in_memory(tmp_path, shm, in_memory):
    # Arrange
    config = _config(tmp_path, shm / "runs")
    if not in_memory:
        object.__setattr__(config.sandbox, "run_in_memory", False)
    # Act
    argv = supervised_argv(config, ["apptainer"], state_dir=shm, image="x.sif")
    # Assert
    assert ("--in-memory" in argv[: argv.index("--")]) == in_memory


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
    config = _config(tmp_path, shm / "runs", **changes)
    # Act
    # Assert
    with pytest.raises(ValueError, match=word):
        _memory.validate_in_memory(config)


# ---- the agent's token for ``sac listen``


@pytest.fixture
def mounts(tmp_path):
    """An invented list of mounts in the place of the kernel's."""
    kernel, _memory.MOUNTINFO = _memory.MOUNTINFO, tmp_path / "mountinfo"
    _memory.MOUNTINFO.write_text("")
    yield _memory.MOUNTINFO
    _memory.MOUNTINFO = kernel


def test_the_pending_token_is_written_on_a_noswap_tmpfs(shm, mounts):
    # Arrange
    mounts.write_text(_good(shm))
    # Act
    token = stage_agent_token(shm, in_memory=True)
    # Assert
    pending = pending_token_path(shm)
    assert pending.read_text() == token == stage_agent_token(shm, in_memory=True)
    assert pending.stat().st_mode & 0o777 == 0o600
    assert os.listdir(pending.parent) == [pending.name]


@pytest.mark.parametrize("already", ["", "invented-pending-token"])
def test_the_pending_token_is_refused_anywhere_else(shm, mounts, already):
    # Arrange: a token that waits already does not go round the check
    mounts.write_text(_mount(_number(shm), options="rw"))
    pending = pending_token_path(shm)
    pending.parent.mkdir()
    if already:
        pending.write_text(already)
    # Act
    with pytest.raises(SandboxRunError, match="without noswap"):
        stage_agent_token(shm, in_memory=True)
    # Assert
    assert os.listdir(pending.parent) == ([pending.name] if already else [])


def test_a_start_in_memory_gives_the_pending_token_to_the_writer(
    dry, shm, tmp_path, mounts, listener
):
    # Arrange: the state folder is on a disk
    state = tmp_path / "state"
    mounts.write_text(_mount(_number(tmp_path), "/", "ext4", "rw"))
    # Act
    with pytest.raises(SandboxRunError, match="not in memory"):
        ApptainerContainerRuntime().build_run_argv(
            dry, state_dir=state, sif_path=tmp_path / "ready.sif"
        )
    # Assert
    assert os.listdir(state / "secret-env") == []


def test_a_start_in_memory_writes_both_files_there(
    dry, shm, tmp_path, mounts, listener
):
    # Arrange
    mounts.write_text(_good(shm))
    # Act
    ApptainerContainerRuntime().build_run_argv(
        dry, state_dir=shm / "state", sif_path=tmp_path / "ready.sif"
    )
    # Assert
    token = pending_token_path(shm / "state").read_text()
    assert token in (shm / "state" / "secret-env" / "apptainer.env").read_text()


# ---- a dry run and ``sac agents explain``


@pytest.fixture
def listener(tmp_path, env_save_restore):
    """This host runs ``sac listen``: a start makes a token for the agent."""
    env_save_restore.set("HOME", str(tmp_path / "home"))
    key = default_token_path()
    key.parent.mkdir(parents=True)
    key.write_text("invented-listener-key")
    return key


@pytest.fixture
def dry(tmp_path, shm):
    config = _config(tmp_path, shm / "runs")
    config.name = f"unit-in-memory-{os.getpid()}"
    image = tmp_path / "ready.sif"
    image.write_bytes(b"\0")
    config.image = str(image)
    config.apptainer.image = str(image)
    shutil.rmtree(state_dir_for_config(config), ignore_errors=True)
    yield config
    shutil.rmtree(state_dir_for_config(config), ignore_errors=True)


def test_a_tui_dry_run_never_writes_the_sign_in(dry, tmp_path, shm):
    # Arrange
    state = state_dir_for_config(dry)
    # Act
    shown = _render("dry run", dry)
    # Assert
    assert "secret-env/apptainer.env" in shown
    assert _holders(tmp_path, shm, state) == [str(tmp_path / "token")]
    assert not state.exists()


def _render(way, config):
    """Show ``config`` the way ``--dry-run`` or ``sac agents explain`` does."""
    if way == "dry run":
        printed = io.StringIO()
        with contextlib.redirect_stderr(printed):
            assert TuiSessionRuntime().start(config, dry_run=True) is True
        record = state_dir_for_config(config) / "apptainer_run.argv.txt"
        return record.read_text() if config.sandbox is None else printed.getvalue()
    return "\n".join(_argv_for(config))


@pytest.mark.parametrize("sealed", [True, False])
@pytest.mark.parametrize("way", ["dry run", "explain"])
def test_showing_a_tui_agent_makes_and_writes_no_token(
    dry, tmp_path, shm, listener, way, sealed
):
    # Arrange
    if not sealed:
        dry.sandbox = None
    state = state_dir_for_config(dry)
    # Act
    shown = _render(way, dry)
    # Assert
    assert "secret-env/apptainer.env" in shown and "AGENT_TOKEN" not in shown
    assert _holders(tmp_path, shm, state) == [str(tmp_path / "token")]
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


def test_a_dry_run_shows_the_same_argv_and_leaves_a_running_agents_file(dry, tmp_path):
    # Arrange
    state = tmp_path / "state"
    (state / "secret-env").mkdir(parents=True)
    used = state / "secret-env" / "apptainer.env"
    used.write_text("in use\n")
    # Act
    argv = ApptainerContainerRuntime().build_run_argv(
        dry, state_dir=state, sif_path=tmp_path / "ready.sif", write_secrets=False
    )
    # Assert
    assert argv[argv.index("--env-file") + 1] == str(used)
    assert used.read_text() == "in use\n" and VALUE not in " ".join(argv)


# ---- the run folder


def test_a_run_on_a_noswap_tmpfs_is_prepared(tmp_path, shm):
    # Arrange
    sb = _config(tmp_path, shm / "runs").sandbox
    # Act
    run_dir = prepare_run_dir(sb, "u", mountinfo=_good(shm))
    # Assert
    assert (run_dir / "out" / "outcome.json").is_file()


@pytest.mark.parametrize(
    "kind,options,word",
    [("tmpfs", "rw", "without noswap"), ("ext4", "rw", "not in memory")],
)
def test_any_other_place_is_refused_and_nothing_is_written(
    tmp_path, shm, kind, options, word
):
    # Arrange
    sb = _config(tmp_path, shm / "runs").sandbox
    mounts = _mount(_number(shm), str(shm), kind, options)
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
    sb = _config(tmp_path, shm / "runs").sandbox
    outside = tmp_path / "outside"
    outside.mkdir()
    (shm / swapped).parent.mkdir(exist_ok=True)
    (shm / swapped).symlink_to(outside)
    # Act
    with pytest.raises(SandboxRunError, match="a link was put in its way"):
        prepare_run_dir(sb, "u", mountinfo=_good(shm))
    # Assert
    assert list(outside.iterdir()) == []


def test_the_definition_hands_on_the_path_that_was_checked(tmp_path, shm):
    # Arrange
    (shm / "real").mkdir()
    (shm / "link").symlink_to(shm / "real")
    # Act
    sb = _config(tmp_path, shm / "link" / "runs").sandbox
    # Assert
    assert sb.run_root == str(shm / "real" / "runs")


def test_a_state_folder_on_a_disk_is_refused_before_anything_is_written(shm, tmp_path):
    # Arrange
    config = _config(tmp_path, shm / "runs")
    state = tmp_path / "state"
    # Act
    with pytest.raises(SandboxRunError, match="does not list"):
        begin_run(config, state, mountinfo=_good(shm))
    # Assert
    assert not state.exists() and list(shm.iterdir()) == []
