"""Hermes managed-stop guard: native activity, bounded wait, explicit force."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._lifecycle import lifecycle as lc
from scitex_agent_container._lifecycle._managed_turn_drain import (
    ManagedTurnDrainRefusal,
    guard_managed_turn,
)
from scitex_agent_container.cli_pkg.lifecycle._restart_remote import (
    remote_restart_argv,
)
from scitex_agent_container.cli_pkg.lifecycle._stop import remote_stop_argv
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._hermes_tui_rpc import HermesTurnActivity
from scitex_agent_container.runtimes.hermes_tui import HermesTuiSessionRuntime
from tests.scitex_agent_container._helpers.explicit_spec import explicitize_yaml
from tests.scitex_agent_container._helpers.spec_authority import (
    establish_test_spec_authority,
)


def _config(harness: str = "hermes") -> AgentConfig:
    return AgentConfig(name="hub", harness=harness, runtime="tui")


def _activity(status: str) -> HermesTurnActivity:
    return HermesTurnActivity(
        state="idle" if status == "idle" else "active",
        session_status=status,
        session_id="live-hub",
    )


class _LiveMux:
    @staticmethod
    def exists(_name: str) -> bool:
        return True


class _Registry:
    def __init__(self, spec: Path):
        self._row = {"name": "hub", "config": str(spec)}

    def get(self, _name: str) -> dict:
        return self._row

    @staticmethod
    def remove(_name: str) -> None:
        raise AssertionError("registry removal reached after active-turn refusal")


def _hermes_spec(tmp_path: Path) -> Path:
    agent_dir = tmp_path / "hub"
    agent_dir.mkdir()
    path = agent_dir / "spec.yaml"
    path.write_text(
        explicitize_yaml(
            "apiVersion: scitex-agent-container/v3\n"
            "kind: Agent\n"
            "spec:\n"
            "  runtime: tui\n"
            "  harness: hermes\n"
            "  host: ${HOSTNAME}\n"
            f"  workdir: {tmp_path}\n"
            "  available_engines:\n"
            "    test-engine:\n"
            "      model: test-model\n"
            "      provider:\n"
            "        base_url: http://synthetic.invalid/v1\n"
            "        auth_token_env: SAC_TEST_START_ENGINE_KEY\n"
            "  engine: test-engine\n"
        )
    )
    return path


def test_idle_native_session_allows_stop_without_waiting():
    # Arrange
    sleeps = []
    # Act
    result = guard_managed_turn(
        _config(),
        allow_active_turn_kill=False,
        probe=lambda _config: _activity("idle"),
        sleep_fn=sleeps.append,
    )
    # Assert
    assert (result and result.status, result and result.forced, sleeps) == (
        "idle",
        False,
        [],
    )


def test_active_session_refuses_before_any_stop_side_effect():
    # Arrange
    pattern = r"is 'working'.*--drain-timeout SECONDS.*Tmux detach is always safe"

    def action():
        guard_managed_turn(
            _config(),
            allow_active_turn_kill=False,
            probe=lambda _config: _activity("working"),
        )

    # Act
    run = action
    # Assert
    with pytest.raises(ManagedTurnDrainRefusal, match=pattern):
        run()


def test_agent_stop_wires_guard_before_runtime_teardown(tmp_path: Path):
    # Arrange
    spec = _hermes_spec(tmp_path)
    runtime = HermesTuiSessionRuntime(multiplexer=_LiveMux())
    runtime.stop = lambda _config: (_ for _ in ()).throw(  # type: ignore[method-assign]
        AssertionError("runtime teardown reached after active-turn refusal")
    )

    def action():
        lc.agent_stop(
            "hub",
            registry=_Registry(spec),  # type: ignore[arg-type]
            runtime_factory=lambda _config: runtime,
            stop_instance_resolver=lambda _config, _runtime: None,
            managed_turn_probe=lambda _config: _activity("working"),
        )

    # Act
    run = action
    # Assert
    with pytest.raises(
        ManagedTurnDrainRefusal, match="session 'live-hub' is 'working'"
    ):
        run()


def test_bounded_drain_waits_until_native_session_is_idle():
    # Arrange
    observations = iter([_activity("working"), _activity("waiting"), _activity("idle")])
    clock = iter([0.0, 0.0, 0.5, 1.0, 1.0])
    sleeps = []

    # Act
    result = guard_managed_turn(
        _config(),
        allow_active_turn_kill=False,
        timeout_s=2.0,
        poll_s=0.5,
        probe=lambda _config: next(observations),
        monotonic_fn=lambda: next(clock),
        sleep_fn=sleeps.append,
    )

    # Assert
    assert (result and result.status, sleeps) == ("idle", [0.5, 0.5])


def test_unobservable_native_session_fails_closed():
    # Arrange
    def unavailable(_config):
        raise OSError("gateway socket disappeared")

    def action():
        guard_managed_turn(_config(), allow_active_turn_kill=False, probe=unavailable)

    # Act
    run = action
    # Assert
    with pytest.raises(
        ManagedTurnDrainRefusal, match=r"activity is unavailable.*tmux detach"
    ):
        run()


def test_explicit_force_bypasses_probe_and_names_risk(caplog):
    # Arrange
    called = []
    # Act
    result = guard_managed_turn(
        _config(),
        allow_active_turn_kill=True,
        probe=lambda config: called.append(config) or _activity("working"),
    )

    # Assert
    assert (
        bool(result and result.forced),
        called,
        "prefix-cache residency may be lost" in caplog.text,
    ) == (True, [], True)


def test_non_hermes_harness_is_outside_this_guard():
    # Arrange
    def probe(_config):
        raise RuntimeError("non-Hermes harness unexpectedly probed")

    # Act
    result = guard_managed_turn(
        _config("codex"), allow_active_turn_kill=False, probe=probe
    )
    # Assert
    assert result is None


def test_remote_lifecycle_argv_preserves_explicit_drain_policy():
    # Arrange
    expected_stop = [
        "sac",
        "agents",
        "stop",
        "hub",
        "--json",
        "--drain-timeout",
        "12.5",
    ]
    expected_restart = [
        "sac",
        "agents",
        "restart",
        "hub",
        "--yes",
        "--json",
        "--drain-timeout",
        "12.5",
    ]
    # Act
    observed = (
        remote_stop_argv("hub", drain_timeout_s=12.5),
        remote_restart_argv("hub", drain_timeout_s=12.5),
    )
    # Assert
    assert observed == (expected_stop, expected_restart)


def test_remote_force_stop_is_refused():
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError, match="stop cannot bypass teardown checks"):
        remote_stop_argv("hub", force=True)


@pytest.mark.parametrize("session_override", [None, "fresh"])
def test_restart_preserves_active_turn_guard(
    tmp_path, session_override, env_save_restore, pg_schema
):
    # Arrange — a restart proves its spec and opens the policy table before
    # its stop leg.
    spec = establish_test_spec_authority(_hermes_spec(tmp_path))
    # Admin path: no SAC_NAME, so the spawn gate takes the admin branch
    # and skips the lineage Postgres write (this host has no DB for it).
    env_save_restore.delete("SAC_NAME")
    env_save_restore.delete("SCITEX_AGENT_CONTAINER_NAME")
    # The declared test engine's key is synthetic and exported, so the
    # pre-stop static engine check passes on any host; the turn-guard
    # under test is unrelated to gateway credentials.
    env_save_restore.set("SAC_TEST_START_ENGINE_KEY", "sk-test-key")
    runtime = HermesTuiSessionRuntime(multiplexer=_LiveMux())
    runtime.stop = lambda _config: (_ for _ in ()).throw(
        AssertionError("teardown reached after active-turn refusal")
    )
    from scitex_agent_container._lifecycle import _stop as stop_module

    saved = stop_module.resolve_local_stop_instance
    stop_module.resolve_local_stop_instance = lambda _config, _runtime: None
    # Act
    try:
        # Assert — the real stop runs; only its database lookup is isolated.
        with pytest.raises(ManagedTurnDrainRefusal, match="is 'working'"):
            lc.agent_restart(
                "hub",
                registry=_Registry(spec),
                runtime_factory=lambda _config: runtime,
                successor_auth_check=lambda _path: None,
                managed_turn_probe=lambda _config: _activity("working"),
                session_override=session_override,
            )
    finally:
        stop_module.resolve_local_stop_instance = saved
