"""Native Codex subscription auth is explicit, private, and fail-loud."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_codex_env import (
    _codex_sdk_routing_flags,
    codex_env_flags,
    preflight_subscription,
    prepare_codex_home,
)
from scitex_agent_container.runtimes._apptainer_provider import ProviderEnvError


def test_selected_subscription_account_is_linked_into_codex_home(
    tmp_path: Path, env_save_restore
) -> None:
    # Arrange
    env_save_restore.set("HOME", str(tmp_path))
    source = (
        tmp_path
        / ".scitex"
        / "agent-container"
        / "accounts"
        / "openai"
        / "account-one"
        / "auth.json"
    )
    source.parent.mkdir(parents=True)
    source.write_bytes(b'{"auth_mode":"chatgpt"}')
    config = AgentConfig(name="native", harness="codex")
    config.subscription_provider = "openai"
    config.subscription_account = "openai:account-one"
    destination_home = tmp_path / "agent-codex-home"
    env_save_restore.set("CODEX_HOME", str(destination_home))
    # Act
    prepare_codex_home(config, tmp_path / "state")
    # Assert
    assert (destination_home / "auth.json").resolve() == source.resolve()


def test_headless_subscription_preserves_model_provider_and_reasoning_effort() -> None:
    # Arrange
    config = AgentConfig(name="native", harness="codex", runtime="headless")
    config.model = "gpt-6.1-sol"
    config.claude.model = "gpt-6.1-sol"
    config.subscription_provider = "openai"
    config.subscription_account = "openai:account-one"
    config.reasoning_effort = "xhigh"
    # Act
    flags = _codex_sdk_routing_flags(config)
    env = dict(value.split("=", 1) for value in flags[1::2])
    overrides = json.loads(base64.b64decode(env["SAC_CODEX_CONFIG_OVERRIDES_B64"]))
    # Assert
    assert (
        env["SAC_CODEX_MODEL"],
        env["SAC_CODEX_MODEL_PROVIDER"],
        'model_provider="openai"' in overrides,
        'model="gpt-6.1-sol"' in overrides,
        'model_reasoning_effort="xhigh"' in overrides,
    ) == ("gpt-6.1-sol", "openai", True, True, True)


def test_preflight_executes_the_exact_declared_model_with_selected_auth(
    tmp_path: Path, env_save_restore
) -> None:
    # Arrange
    env_save_restore.set("HOME", str(tmp_path))
    env_save_restore.set("CODEX_HOME", str(tmp_path / "state" / "codex-home"))
    source = (
        tmp_path
        / ".scitex"
        / "agent-container"
        / "accounts"
        / "openai"
        / "account-one"
        / "auth.json"
    )
    source.parent.mkdir(parents=True)
    source.write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
    config = AgentConfig(name="native", harness="codex", workdir=str(tmp_path))
    config.claude.model = "gpt-5.6-sol"
    config.subscription_provider = "openai"
    config.subscription_account = "openai:account-one"
    config.reasoning_effort = "ultra"
    config.service_tier = "fast"
    config.max_context_tokens = 196000
    seen: list[tuple[list[str], bytes]] = []

    def run(argv, **kwargs):
        login = Path(kwargs["env"]["CODEX_HOME"]) / "auth.json"
        seen.append((argv, login.read_bytes()))
        return SimpleNamespace(returncode=0, stdout="OK\n", stderr="")

    # Act
    preflight_subscription(
        config,
        tmp_path / "state",
        which=lambda name: "/usr/bin/codex",
        run=run,
    )
    argv = seen[0][0]
    overrides = [argv[index + 1] for index, value in enumerate(argv[:-1]) if value == "-c"]
    # Assert
    assert (
        argv[argv.index("-m") + 1], seen[0][1], overrides,
        argv[argv.index("-s") + 1],
    ) == (
        "gpt-5.6-sol",
        source.read_bytes(),
        [
            'model_provider="openai"', 'service_tier="fast"',
            'model_context_window=196000', 'model_reasoning_effort="ultra"',
        ],
        "read-only",
    )


def test_preflight_fixture_preserves_an_inherited_external_auth_file(
    tmp_path: Path,
) -> None:
    # Arrange — a synthetic inherited profile stands in for the agent's own.
    external_home = tmp_path / "external-codex-home"
    external_home.mkdir()
    external_auth = external_home / "auth.json"
    sentinel = b'{"external_fixture":"preserve"}'
    external_auth.write_bytes(sentinel)
    child_env = dict(os.environ)
    child_env["CODEX_HOME"] = str(external_home)
    target = (
        f"{Path(__file__).resolve()}::"
        "test_preflight_executes_the_exact_declared_model_with_selected_auth"
    )
    # Act — exercise the real fixture in a child, never the current profile.
    # Generous wall clock: a cold nested pytest under 32-way xdist load
    # exceeds 5s on CI runners.
    subprocess.run(
        [sys.executable, "-m", "pytest", target, "-q", "--no-header"],
        env=child_env, capture_output=True, check=True, timeout=120,
    )
    # Assert
    assert external_auth.read_bytes() == sentinel


def _subscription_agent(home: Path) -> AgentConfig:
    """An agent on a collected subscription login below ``home``."""
    source = home / ".scitex/agent-container/accounts/openai/account-one/auth.json"
    source.parent.mkdir(parents=True)
    source.write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
    config = AgentConfig(name="native", harness="codex", workdir=str(home))
    config.model = config.claude.model = "gpt-6.1-sol"
    config.subscription_provider = "openai"
    config.subscription_account = "openai:account-one"
    return config


def test_a_subscription_agent_never_receives_the_hosts_api_key(
    tmp_path: Path, env_save_restore
) -> None:
    # Arrange
    env_save_restore.set("HOME", str(tmp_path))
    env_save_restore.set("OPENAI_API_KEY", "made-up")
    config = _subscription_agent(tmp_path)
    # Act
    flags = codex_env_flags(config, tmp_path / "state")
    # Assert
    assert [flag for flag in flags if "API_KEY" in flag or "made-up" in flag] == []


def test_the_subscription_preflight_runs_without_the_hosts_api_key(
    tmp_path: Path, env_save_restore
) -> None:
    # Arrange
    env_save_restore.set("HOME", str(tmp_path))
    env_save_restore.set("CODEX_API_KEY", "made-up")
    seen: list[dict[str, str]] = []

    def run(argv, **kwargs):
        seen.append(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="OK\n", stderr="")

    # Act
    preflight_subscription(
        _subscription_agent(tmp_path),
        tmp_path / "state",
        which=lambda name: "/usr/bin/codex",
        run=run,
    )
    # Assert
    assert "made-up" not in seen[0].values()


def _running_on_another_account(home: Path) -> tuple[AgentConfig, Path]:
    """An agent whose spec names account-one while its home is on account-two."""
    config = _subscription_agent(home)
    login = home / ".scitex/agent-container/accounts/openai/account-two/auth.json"
    login.parent.mkdir(parents=True)
    login.write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
    codex_home = home / "state" / "codex-home"
    codex_home.mkdir(parents=True)
    (codex_home / "auth.json").symlink_to(login)
    return config, login


def _render_flags(config: AgentConfig, state_dir: Path) -> None:
    codex_env_flags(config, state_dir)


def _refused_admission(config: AgentConfig, state_dir: Path) -> None:
    def run(argv, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="refused")

    with pytest.raises(ProviderEnvError):
        preflight_subscription(
            config, state_dir, which=lambda name: "/usr/bin/codex", run=run
        )


@pytest.mark.parametrize("step", [_render_flags, _refused_admission])
def test_nothing_before_the_launch_changes_the_login_of_a_running_agent(
    tmp_path: Path, env_save_restore, step
) -> None:
    # Arrange
    env_save_restore.set("HOME", str(tmp_path))
    env_save_restore.set("CODEX_HOME", "")
    config, login = _running_on_another_account(tmp_path)
    # Act
    step(config, tmp_path / "state")
    # Assert
    home = tmp_path / "state" / "codex-home"
    assert {p.name: os.readlink(p) for p in home.iterdir()} == {"auth.json": str(login)}


def test_admission_uses_a_login_the_agent_renewed_in_its_own_file(
    tmp_path: Path, env_save_restore
) -> None:
    # Arrange -- an older sac gave every agent a copy of the login.
    env_save_restore.set("HOME", str(tmp_path))
    env_save_restore.set("CODEX_HOME", "")
    config = _subscription_agent(tmp_path)

    def login(renewed: str) -> str:
        tokens = {"account_id": "acct-1", "refresh_token": f"made-up-{renewed}"}
        return json.dumps(
            {"auth_mode": "chatgpt", "tokens": tokens, "last_refresh": renewed}
        )

    accounts = tmp_path / ".scitex/agent-container/accounts/openai"
    (accounts / "account-one/auth.json").write_text(login("2026-12-01T00:00:00Z"))
    own = tmp_path / "state" / "codex-home" / "auth.json"
    own.parent.mkdir(parents=True)
    own.write_text(login("2026-12-20T00:00:00Z"))
    seen: list[str] = []

    def run(argv, **kwargs):
        seen.append((Path(kwargs["env"]["CODEX_HOME"]) / "auth.json").read_text())
        return SimpleNamespace(returncode=0, stdout="OK\n", stderr="")

    # Act
    preflight_subscription(
        config, tmp_path / "state", which=lambda name: "/usr/bin/codex", run=run
    )
    # Assert
    assert seen == [login("2026-12-20T00:00:00Z")]
