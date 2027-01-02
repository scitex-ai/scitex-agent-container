"""A dry run leaves no secret behind, and a live agent's files untouched.

Real dry runs through ``agent_start`` with recognisable fake values in the
secrets pool, then a search through every file the run wrote.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._lifecycle._dry_run_secrets import (
    secret_files,
    secrets_put_back,
)
from scitex_agent_container._lifecycle._start import agent_start
from scitex_agent_container._runners._session_state import state_dir_for
from scitex_agent_container._state.registry import Registry
from scitex_agent_container.runtimes._hermes_sac_runtime import HermesSacRuntimeError
from tests.scitex_agent_container._helpers.explicit_spec import explicitize_yaml
from tests.scitex_agent_container._helpers.spec_authority import (
    establish_test_spec_authority,
)

MARK = "fakevalue-dry-run-only"

HARNESS = {
    "claude": "  runtime: tui\n  harness: anthropic\n",
    "claude-headless": "  runtime: headless\n  harness: anthropic\n",
    "codex": (
        "  runtime: tui\n  harness: codex\n"
        "  engines:\n    sub:\n      harness: codex\n      model: test-model\n"
        "      subscription:\n        provider: openai\n"
        "        account: openai:new\n"
        "  engine: sub\n"
    ),
    "hermes": (
        "  runtime: tui\n  harness: hermes\n"
        "  available_engines:\n    test-engine:\n      model: test-model\n"
        "      provider:\n        base_url: http://synthetic.invalid/v1\n"
        "        auth_token_env: SAC_TEST_DRY_ENGINE\n"
        "  engine: test-engine\n"
    ),
}


@pytest.fixture(autouse=True)
def _no_state_left_from_an_earlier_run(tmp_path):
    """The state folder outlives the test session, and names repeat."""
    names = [_agent_name(tmp_path, harness) for harness in HARNESS] + [tmp_path.name]
    for name in names:
        shutil.rmtree(state_dir_for(name), ignore_errors=True)
    yield
    for name in names:
        shutil.rmtree(state_dir_for(name), ignore_errors=True)


def _agent_name(tmp_path: Path, harness: str) -> str:
    return f"{tmp_path.name.replace('_', '-')}-{harness}"


def _dry_run(tmp_path: Path, env, harness: str) -> list[Path]:
    """Dry-run one agent under a fake HOME; return the folders it wrote to."""
    home = tmp_path / "home"
    pool = home / ".bash.d" / "secrets" / "010_scitex"
    pool.mkdir(parents=True, exist_ok=True)
    (pool / "00_test.src").write_text(
        f"export GITHUB_TOKEN={MARK}-github\nexport SAC_TEST_DRY_ENGINE={MARK}-engine\n"
    )
    env.set("HOME", str(home))
    tokens = home / ".scitex" / "agent-container" / "tokens"
    tokens.mkdir(parents=True, exist_ok=True)
    (tokens / f"listen-{socket.gethostname()}.token").write_text(f"{MARK}-listen")
    env.set("SAC_ANTHROPIC_API_KEY", f"{MARK}-api")
    env.set("SAC_TEST_DRY_ENGINE", f"{MARK}-engine")
    for account in ("old", "new"):
        login = home / ".scitex/agent-container/accounts/openai" / account / "auth.json"
        login.parent.mkdir(parents=True, exist_ok=True)
        login.write_text('{"auth_mode": "chatgpt"}')
    for name in ("CODEX_HOME", "SAC_SECRETS_ENVRC", "GITHUB_TOKEN", "GH_TOKEN", "SAC_NAME"):
        env.delete(name)
    logins = home / ".pgpass"
    logins.write_text(f"*:*:*:dry_run_role:{MARK}-database\n")
    logins.chmod(0o600)
    env.set("PGPASSFILE", str(logins))
    image = tmp_path / "ready.sif"
    image.write_bytes(b"\x00")
    work = tmp_path / "work"
    if not work.is_dir():
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "init", "-q", "-b", "develop", str(work)], check=True)
        subprocess.run(
            [*git, "-C", str(work), "commit", "-q", "--allow-empty", "-m", "start"],
            check=True,
        )
    root = tmp_path / _agent_name(tmp_path, harness)
    root.mkdir(exist_ok=True)
    spec = root / "spec.yaml"
    if not spec.is_file():
        spec.write_text(
            explicitize_yaml(
                "apiVersion: scitex-agent-container/v3\nkind: Agent\nspec:\n"
                + HARNESS[harness]
                + "  host: ${HOSTNAME}\n"
                + f"  workdir: {work}\n"
                + "  a2a:\n    port: null\n"
                + f"  apptainer:\n    image: {image}\n"
                + f"    overlay: {tmp_path}/overlay\n"
                + "    env:\n      PGUSER: dry_run_role\n"
            )
        )
        establish_test_spec_authority(spec)
        # sac fills in ``.env`` only for an agent that ships home files.
        (root / "to_home").mkdir()
        (root / "to_home" / "AGENTS.md").write_text("A test agent.\n")
        repo = ["git", "-C", str(root), "-c", "user.name=t"]
        repo += ["-c", "user.email=t@example.com"]
        subprocess.run([*repo, "add", "-A"], check=True)
        subprocess.run([*repo, "commit", "-q", "-m", "home files"], check=True)
        subprocess.run([*repo, "push", "-q"], check=False, capture_output=True)
    # Hermes prepares everything, then refuses where sac itself is not mounted
    # into the container: a dry run that stops halfway.
    with contextlib.suppress(HermesSacRuntimeError):
        agent_start(
            str(spec),
            registry=Registry(registry_dir=tmp_path / "registry"),
            dry_run=True,
        )
    return [state_dir_for(root.name), tmp_path / "overlay"]


def _files(folders: list[Path]) -> list[Path]:
    return sorted(
        Path(base) / name
        for folder in folders
        for base, _dirs, names in os.walk(folder)
        for name in names
        if (Path(base) / name).is_file()
    )


@pytest.mark.parametrize("harness", sorted(HARNESS))
def test_dry_run_leaves_no_secret_on_disk(tmp_path, env_save_restore, harness):
    # Arrange
    folders = _dry_run(tmp_path, env_save_restore, harness)
    # Act
    left = [str(p) for p in _files(folders) if MARK.encode() in p.read_bytes()]
    # Assert
    assert left == []


def test_dry_run_leaves_the_env_of_an_existing_agent_alone(tmp_path, env_save_restore):
    # Arrange
    state, _overlay = _dry_run(tmp_path, env_save_restore, "claude")
    env_file = state / "home" / ".env"
    env_file.write_text("GITHUB_TOKEN=from-the-real-start\n")
    # Act
    _dry_run(tmp_path, env_save_restore, "claude")
    # Assert
    assert env_file.read_text() == "GITHUB_TOKEN=from-the-real-start\n"


def test_dry_run_leaves_a_running_codex_agent_on_its_login(tmp_path, env_save_restore):
    # Arrange
    state, _overlay = _dry_run(tmp_path, env_save_restore, "codex")
    running_on = tmp_path / "home/.scitex/agent-container/accounts/openai/old"
    login = state / "codex-home" / "auth.json"
    login.unlink(missing_ok=True)
    login.symlink_to(running_on / "auth.json")
    # Act
    _dry_run(tmp_path, env_save_restore, "codex")
    # Assert
    assert os.readlink(login) == str(running_on / "auth.json")


@pytest.mark.parametrize(
    "name",
    [
        "home/.mcp.json",
        "home/.hermes/config.yaml",
        "home/.config/opencode/opencode.json",
    ],
)
def test_these_files_are_put_back_too(tmp_path, name):
    # Arrange
    overlay = SimpleNamespace(overlay="", raw_args=[])
    config = SimpleNamespace(name=tmp_path.name, apptainer=overlay, user=None)
    path = state_dir_for(tmp_path.name) / name
    # Act
    with secrets_put_back(config):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MARK)
    # Assert
    assert not path.exists()


@pytest.mark.parametrize("name", ["agent.token.pending", "apptainer.env"])
def test_a_start_during_the_dry_run_keeps_its_files(tmp_path, name):
    # Arrange
    overlay = SimpleNamespace(overlay="", raw_args=[])
    config = SimpleNamespace(name=tmp_path.name, apptainer=overlay, user=None)
    path = state_dir_for(tmp_path.name) / "secret-env" / name
    # Act
    with secrets_put_back(config):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MARK)  # by the other process
    # Assert
    assert path.read_text() == MARK


def test_a_preparation_that_fails_halfway_leaves_nothing(tmp_path):
    # Arrange
    overlay = SimpleNamespace(overlay=str(tmp_path / "overlay"), raw_args=[])
    config = SimpleNamespace(name=tmp_path.name, apptainer=overlay, user=None)
    env_file = secret_files(config)[0]

    def prepare_and_fail():
        with secrets_put_back(config):
            env_file.parent.mkdir(parents=True, exist_ok=True)
            env_file.write_text(MARK)
            raise RuntimeError("stopped halfway")

    # Act
    with contextlib.suppress(RuntimeError):
        prepare_and_fail()
    # Assert
    assert not env_file.exists()


@pytest.mark.parametrize("harness", ["claude", "claude-headless"])
def test_dry_run_still_writes_the_command(tmp_path, env_save_restore, harness):
    # Arrange
    folders = _dry_run(tmp_path, env_save_restore, harness)
    # Act
    names = {p.name for p in _files(folders)}
    # Assert
    assert "apptainer_run.argv.txt" in names


@pytest.mark.parametrize("harness", ["claude", "claude-headless"])
def test_dry_run_writes_the_command_where_apptainer_is_not_installed(
    tmp_path, env_save_restore, harness
):
    # Arrange
    tools = tmp_path / "bin"
    tools.mkdir()
    for folder in reversed(os.get_exec_path()):
        for program in Path(folder).glob("*"):
            if program.name != "apptainer":
                (tools / program.name).unlink(missing_ok=True)
                (tools / program.name).symlink_to(program)
    env_save_restore.set("PATH", str(tools))
    folders = _dry_run(tmp_path, env_save_restore, harness)
    # Act
    names = {p.name for p in _files(folders)}
    # Assert
    assert "apptainer_run.argv.txt" in names
