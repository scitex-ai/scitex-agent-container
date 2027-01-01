"""Tests for ``sac agents explain`` — the effective-launch-plan renderer.

Covers the two safety-critical behaviours (secret redaction, the
workdir-backing check) plus the unknown-agent error path.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    WorktreePolicyProof,
)
from scitex_agent_container.cli_pkg import _explain as explain_module
from scitex_agent_container.cli_pkg._explain import (
    _argv_for,
    _channel_lines,
    _delegation_line,
    _pwd_is_backed,
    _redact,
    _worktree_policy_lines,
    explain,
)
from scitex_agent_container.cli_pkg._explain_engine import engine_lines
from scitex_agent_container.config import AgentConfig


@contextmanager
def _replace_attribute(target, name, value):
    original = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, original)


def test_redact_masks_a_secret_named_value() -> None:
    # Arrange — an env entry whose KEY looks like a secret.
    entry = "SAC_ANTHROPIC_API_KEY=sk-ant-oat01-supersecret"
    # Act
    out = _redact(entry)
    # Assert — the value never appears verbatim.
    assert "sk-ant-oat01-supersecret" not in out


def test_redact_reports_the_secret_length_not_value() -> None:
    # Arrange
    entry = "SAC_LISTEN_BEARER=abcdef"
    # Act
    out = _redact(entry)
    # Assert
    assert out == "SAC_LISTEN_BEARER=<redacted: 6 chars>"


def test_redact_leaves_non_secret_env_untouched() -> None:
    # Arrange — an ordinary, non-secret env entry.
    entry = "CLAUDE_AGENT_ID=proj-scitex-dev"
    # Act
    out = _redact(entry)
    # Assert
    assert out == "CLAUDE_AGENT_ID=proj-scitex-dev"


def test_pwd_is_backed_true_when_under_a_bind_target() -> None:
    # Arrange — workdir nested inside a bound directory.
    binds = [("/home/u", "/home/u", "rw")]
    # Act
    backed = _pwd_is_backed("/home/u/proj/x", binds)
    # Assert
    assert backed is True


def test_pwd_is_backed_false_when_no_bind_covers_it() -> None:
    # Arrange — workdir not under any bind target (no cwd in container).
    binds = [("/data", "/capsule", "ro")]
    # Act
    backed = _pwd_is_backed("/work", binds)
    # Assert
    assert backed is False


def test_delegation_line_exposes_effective_deny_and_bound() -> None:
    # Arrange
    config = AgentConfig(name="worker", harness="hermes", runtime="headless")
    config.lineage.may_spawn = False
    config.delegation.max_concurrent_children = 1
    config.delegation.worktree_isolation = False
    # Act
    line = _delegation_line(config)
    # Assert
    assert all(
        fragment in line
        for fragment in (
            "disabled (delegate_task removed)",
            "max children: 1",
            "Git worktree isolation: off",
        )
    )


def test_a2a_line_separates_configured_auto_from_durable_resolved_port(
) -> None:
    # Arrange
    config = AgentConfig(name="worker", harness="hermes", runtime="tui")
    config.a2a.port = "auto"

    def port_reader(name: str) -> int | None:
        return 19_556 if name == "worker" else None

    # Act
    line = explain_module._a2a_line(config, port_reader=port_reader)

    # Assert
    assert line == (
        "A2A port: configured=auto; resolved=19556; "
        "source=durable_port_claim"
    )


def test_engine_explain_exposes_the_effective_timeout_contract() -> None:
    # Arrange
    config = AgentConfig(name="worker", harness="hermes", runtime="headless")
    config.upstream_deadline_seconds = 1800
    config.client_abandonment_seconds = 1860

    # Act
    rendered = "\n".join(engine_lines(config))

    # Assert
    assert (
        "upstream_deadline_seconds: 1800" in rendered
        and "client_abandonment_seconds: 1860" in rendered
    )


def test_channel_explain_separates_cards_ingress_from_tools() -> None:
    # Arrange: Cards delivery is a declared rail, but no Cards MCP tool is
    # exposed to the model. These are intentionally independent facts.
    # The store check shells `scitex-cards health` (subprocess + DB) — out
    # of scope here; stub the lifecycle module's function (save/restore,
    # no monkeypatch) and assert the declaration/tool separation.
    from scitex_agent_container.runtimes import _channel_inbox_dispatcher_lifecycle as inbox

    config = AgentConfig(name="worker", harness="hermes", runtime="tui")

    # Act
    with _replace_attribute(inbox, "cards_store_check", lambda *a, **k: _ok_check()):
        rendered = "\n".join(_channel_lines(config, ["server:sac", "server:scitex-cards"]))

    # Assert
    assert (
        "cards_inbound_delivery: resolved" in rendered,
        "cards_tools: unavailable" in rendered,
        "CCT is optional" in rendered,
    ) == (True, True, True)


def _ok_check():
    from scitex_dev.status import Check

    return Check.ok("cards_store_ready", "synthetic ready for explain test")


def test_channel_explain_reports_cards_tools_independently() -> None:
    # Arrange
    from scitex_agent_container.runtimes import _channel_inbox_dispatcher_lifecycle as inbox

    config = AgentConfig(name="worker", harness="hermes", runtime="tui")
    config.mcp_servers["scitex-cards"] = {"command": "scitex-cards-mcp"}

    # Act
    with _replace_attribute(inbox, "cards_store_check", lambda *a, **k: _ok_check()):
        rendered = "\n".join(_channel_lines(config, ["server:sac", "server:scitex-cards"]))

    # Assert
    assert (
        "cards_inbound_delivery: resolved" in rendered,
        "cards_tools: resolved" in rendered,
    ) == (True, True)


def test_explain_unknown_agent_raises_click_exception() -> None:
    # Arrange
    from click.testing import CliRunner

    runner = CliRunner()
    # Act
    result = runner.invoke(explain, ["definitely-no-such-agent-xyz"])
    # Assert — fail-loud with a hint, not a stack trace.
    assert "no agent named" in result.output


@pytest.fixture
def hermes_argv(tmp_path):
    """The argv that explain gets from a selected runtime, and what it asked for."""
    from scitex_agent_container._lifecycle import _runtime_select

    config = AgentConfig(name="worker", harness="hermes", runtime="headless")
    calls = []

    class SelectedRuntime:
        def preview_sif(self, value):
            calls.append(("resolve", value))
            return tmp_path / "hermes.sif"

        def _state_dir(self, value):
            calls.append(("state", value))
            return tmp_path / "state"

        def build_run_argv(self, value, *, state_dir, sif_path, write_secrets):
            calls.append(("build", value, state_dir, sif_path, write_secrets))
            return ["apptainer", "exec", str(sif_path), "hermes", "gateway", "run"]

    with _replace_attribute(
        _runtime_select, "_get_runtime", lambda value: SelectedRuntime()
    ):
        return _argv_for(config), calls


def test_argv_for_uses_the_selected_hermes_runtime(hermes_argv) -> None:
    # Arrange
    argv, _calls = hermes_argv
    # Act
    command = argv[-3:]
    # Assert
    assert command == ["hermes", "gateway", "run"]


def test_argv_for_resolves_the_image_and_state_before_it_builds(hermes_argv) -> None:
    # Arrange
    _argv, calls = hermes_argv
    # Act
    names = [call[0] for call in calls]
    # Assert
    assert names == ["resolve", "state", "build"]


def test_argv_for_asks_the_runtime_to_write_no_secrets(hermes_argv) -> None:
    # Arrange
    _argv, calls = hermes_argv
    # Act
    asked = calls[-1][-1]
    # Assert
    assert asked is False


def test_explain_renders_resolved_worktree_and_policy_identity() -> None:
    from scitex_agent_container._lifecycle import _worktree_policy

    # Arrange
    proof = WorktreePolicyProof(
        policy_id="policy",
        schema_version=1,
        policy_sha256="1" * 64,
        projection_sha256="2" * 64,
        repo_root="/repo/.worktrees/sac-worker",
        branch="feature/sac-worker",
        surface="planned-linked-worktree",
        authored_workdir="/repo",
        resolved_workdir="/repo/.worktrees/sac-worker",
        worktree_action="create",
    )
    # Act
    with _replace_attribute(
        _worktree_policy, "enforce_task_worktree_policy", lambda *_a, **_k: proof
    ):
        rendered = "\n".join(_worktree_policy_lines(AgentConfig(name="worker")))

    # Assert
    assert (
        "Worktree policy: create" in rendered,
        "resolved: /repo/.worktrees/sac-worker" in rendered,
        f"projection_sha256: {'2' * 64}" in rendered,
    ) == (True, True, True)


def test_explain_names_fail_closed_launch() -> None:
    from scitex_agent_container._lifecycle import _worktree_policy

    # Arrange
    def refuse(*_args, **_kwargs):
        raise WorktreePolicyError("dirty authority")

    # Act
    with _replace_attribute(_worktree_policy, "enforce_task_worktree_policy", refuse):
        rendered = "\n".join(_worktree_policy_lines(AgentConfig(name="worker")))

    # Assert
    assert ("START WILL REFUSE" in rendered, "dirty authority" in rendered) == (
        True,
        True,
    )


@pytest.fixture
def throwaway_home(tmp_path, env_save_restore):
    """A home as explain makes it, whose files take a value from the environment."""
    from scitex_agent_container.runtimes._to_home import deploy_to_home

    agent = tmp_path / "agents" / "worker"
    files = {
        ".env": "KEY_A=${SAC_TEST_VALUE}\n",
        ".envrc": f"touch {tmp_path}/ran\nexport KEY_B=$SAC_TEST_VALUE\n",
        ".mcp.json": '{"mcpServers": {"a": {"env": {"KEY_C": "${SAC_TEST_VALUE}"}}}}',
        ".claude/CLAUDE.md": "<!-- x -->\n",
        "sub/.env": "KEY_D=${SAC_TEST_VALUE}\n",
    }
    for name, text in files.items():
        path = agent / "to_home" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    env_save_restore.set("HOME", str(tmp_path / "home"))
    env_save_restore.set("SAC_TEST_VALUE", "invented-value-4711")
    env_save_restore.set("GITHUB_TOKEN", "invented-value-4711")
    config = AgentConfig(name="worker", config_path=str(agent / "spec.yaml"))
    config.to_home_layers = ["per-agent"]
    out = tmp_path / "out"
    deploy_to_home(config, str(out), write_secrets=False)
    return out


def test_a_throwaway_home_of_explain_gets_the_home_files(throwaway_home) -> None:
    # Arrange
    path = throwaway_home / ".claude" / "CLAUDE.md"
    # Act
    written = path.is_file()
    # Assert
    assert written


def test_the_throwaway_homes_of_explain_get_no_secret_value(throwaway_home) -> None:
    # Arrange
    written = [p for p in throwaway_home.rglob("*") if p.is_file()]
    # Act
    holders = [p for p in written if "invented-value-4711" in p.read_text()]
    # Assert
    assert holders == []


def test_a_throwaway_home_of_explain_does_not_run_the_envrc(throwaway_home) -> None:
    # Arrange
    trace = throwaway_home.parent / "ran"
    # Act
    ran = trace.exists()
    # Assert
    assert not ran
