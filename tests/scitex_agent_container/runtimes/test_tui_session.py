"""``TuiSessionRuntime`` — hedge runtime over the salvaged tmux modules.

Substantive impl (lead a2a 74193892, hedge for 2026-06-15 SDK cutoff):
wires ``spec.runtime: tui`` to a tmux-detached ``claude`` session sac
owns. Tests inject an in-memory ``MultiplexerProtocol`` fake (a real
class, not a mock — STX-policy bans MagicMock/monkeypatch-as-fixture-
param) so the suite runs in the CI container without requiring tmux
to be installed.

STX-TQ002 AAA-marker + STX-TQ007 one-assert. No mocks.
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest

from scitex_agent_container._runners._tmux.tmux import TuiInputNotReadyError
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes import _hermes_profile as hermes_profile
from scitex_agent_container.runtimes import prompts as _prompts
from scitex_agent_container.runtimes import tui_session as tui_module
from scitex_agent_container.runtimes._apptainer_runtime import (
    ApptainerContainerRuntime,
)
from scitex_agent_container.runtimes.tui_session import (
    TuiSessionRuntime,
    TuiStopVerificationError,
    session_name_for,
)

# ---------------------------------------------------------------------------
# In-memory multiplexer: a real class that satisfies MultiplexerProtocol.
# Backed by a dict instead of subprocess — no mocks, no MagicMock.
# ---------------------------------------------------------------------------


@dataclass
class _MemorySession:
    name: str
    command: str
    workdir: str
    pane: list[str] = field(default_factory=list)
    # Unix-epoch timestamp of last simulated pane activity. The runtime's
    # is_responsive probe reads session_activity to gate on a "moving"
    # window; tests that want to simulate a stale session mutate this
    # field directly to back-date the stamp.
    activity_at: float = 0.0
    # Identity liveness signals the runtime's is_running probe reads:
    # ``pane_pid`` is the pane's process (a live pid by default so a
    # started-but-idle session reads "running"); tests that simulate a
    # dead pane set ``pane_pid`` to a guaranteed-dead pid or ``pane_dead``
    # to True.
    pane_pid: int = 0
    pane_dead: bool = False
    submitted: bool = False
    literal_pending: bool = False


class _MemoryMultiplexer:
    """Real MultiplexerProtocol impl backed by a class-level dict.

    Each test gets a fresh subclass via the ``mux`` fixture so two
    parallel tests can't contaminate each other's sessions (pytest
    runs tests in the same process via xdist; a global registry would
    couple them).
    """

    _sessions: dict[str, _MemorySession]
    _stop_log: list[str]

    @classmethod
    def reset(cls) -> None:
        cls._sessions = {}
        cls._stop_log = []

    @classmethod
    def exists(cls, session_name: str) -> bool:
        return session_name in cls._sessions

    @classmethod
    def start(
        cls,
        session_name: str,
        command: str,
        workdir: str,
        env_exports: str = "",
        venv: str = "",
        session_env: dict[str, str] | None = None,
    ) -> bool:
        # ``session_env`` is the structural fix added 2026-06-14 (lead
        # a2a 8f910ea7) so the in-memory mux mirrors the real
        # TmuxManager signature; the fake doesn't actually plumb it
        # anywhere — capturing the kwarg is enough for the runtime
        # unit suite to exercise the dispatcher.
        cls._sessions[session_name] = _MemorySession(
            name=session_name,
            command=command,
            workdir=workdir,
            activity_at=time.time(),
            # Default to the test process's own pid — a guaranteed-live
            # pid — so a freshly started session reads "running" via the
            # identity-based liveness probe (os.kill(pane_pid, 0)).
            pane_pid=os.getpid(),
        )
        return True

    @classmethod
    def stop(cls, session_name: str) -> bool:
        cls._stop_log.append(session_name)
        if session_name not in cls._sessions:
            return False
        del cls._sessions[session_name]
        return True

    @classmethod
    def capture_content(cls, session_name: str) -> str:
        sess = cls._sessions.get(session_name)
        if sess is None:
            return ""
        # Append the input-ready marker so the runtime's boot-drain
        # (post-2026-06-14 lead a2a 278159b5) short-circuits in the
        # in-memory unit suite. The fake doesn't render first-launch
        # modals; the drain has no work to do and must not block.
        #
        # "bypass permissions" is the STATUS BAR a real idle pane carries, and
        # it is what `prompts._detect_done` keys on. Without it this fake
        # models a pane that is neither ready nor busy — a state no live agent
        # is ever in — so every delivery test would exercise the refusal path
        # rather than the path it means to test. Modelling an IDLE pane is the
        # honest default here; tests that want a busy one say so explicitly by
        # overriding capture_content (see the busy-pane tests below).
        busy = "\nWorking…" if sess.submitted else ""
        return (
            "\n".join(sess.pane)
            + busy
            + "\n? for shortcuts"
            + "\n  ⏵⏵ bypass permissions on (shift+tab to cycle)"
        )

    @classmethod
    def capture_logs(cls, session_name: str, lines: int = 50) -> str:
        sess = cls._sessions.get(session_name)
        if sess is None:
            return ""
        # Seed deterministic pane content so the logs test can assert
        # a single observable: the captured text.
        return f"<pane lines={lines}>{sess.command}@{sess.workdir}"

    @classmethod
    def send_keys(cls, session_name: str, *keys: str) -> None:
        sess = cls._sessions.get(session_name)
        if sess is None:
            return
        if "Enter" in keys and sess.literal_pending:
            sess.submitted = True
            sess.literal_pending = False
            return
        sess.pane.extend(keys)

    @classmethod
    def send_text_literal(cls, session_name: str, text: str) -> None:
        sess = cls._sessions.get(session_name)
        if sess is None:
            return
        sess.pane.append(text)
        sess.literal_pending = True

    @classmethod
    def send_text_and_submit(cls, session_name: str, text: str) -> None:
        sess = cls._sessions.get(session_name)
        if sess is None:
            return
        sess.pane.append(text)

    @classmethod
    def send_text_and_submit_verified(
        cls,
        session_name: str,
        text: str,
        **_: object,
    ) -> int:
        """In-memory analogue of the verified send: trivially "delivers"
        on attempt 1, since the memory backend has no Ink renderer race
        to simulate. The runtime's ``send_turn`` calls this primitive
        (lead a2a ``910ff436642948eb85f8b3100204ed9b``); the memory mux
        returns 1 to mirror the real TmuxManager's "delivered on first
        attempt" contract.
        """
        sess = cls._sessions.get(session_name)
        if sess is None:
            return 0
        sess.pane.append(text)
        return 1

    @classmethod
    def attach(cls, session_name: str) -> None:
        return None

    @classmethod
    def session_activity(cls, session_name: str) -> int | None:
        """Tui-alive probe (step 4/4): returns the last pane-activity
        epoch for ``session_name``, or ``None`` when no such session
        exists. Real ``tmux display -p '#{session_activity}'`` exposes
        this; the in-memory fake mirrors the contract so the runtime's
        ``is_running`` step-4 probe is exercised end-to-end without
        requiring tmux in the CI container.
        """
        sess = cls._sessions.get(session_name)
        if sess is None:
            return None
        return int(sess.activity_at)

    @classmethod
    def pane_pid(cls, session_name: str) -> int | None:
        """Identity liveness signal: PID of the process in the pane, or
        ``None`` when no such session exists. Mirrors the real
        ``TmuxManager.pane_pid`` contract so the runtime's ``is_running``
        liveness probe is exercised end-to-end without tmux.
        """
        sess = cls._sessions.get(session_name)
        if sess is None:
            return None
        return sess.pane_pid

    @classmethod
    def pane_dead(cls, session_name: str) -> bool | None:
        """Whether the pane's process exited but the pane is retained, or
        ``None`` when no such session exists. Mirrors
        ``TmuxManager.pane_dead``.
        """
        sess = cls._sessions.get(session_name)
        if sess is None:
            return None
        return sess.pane_dead


@dataclass
class _Config:
    """Minimal AgentConfig surface the runtime touches.

    The real AgentConfig is much richer; the runtime only reads
    ``name`` + ``workdir``, so a dataclass with those two fields
    is a complete substitute for unit-level testing.
    """

    name: str
    workdir: str = "/tmp"
    harness: str = ""


# Deterministic stand-in for the ``apptainer exec ... claude`` argv the
# production ``_default_argv`` resolves. Injected via ``command_builder``
# so the tmux-dispatch glue runs without a real apptainer/SIF on the CI
# runner — the realistic argv is exercised by the build_run_argv suite +
# the in-apptainer dry-run smoke. Ends in ``claude`` (the inner TUI).
_FAKE_ARGV = ["apptainer", "exec", "img.sif", "claude"]


@contextmanager
def _replace_attributes(replacements):
    originals = [
        (target, name, getattr(target, name)) for target, name, _ in replacements
    ]
    try:
        for target, name, value in replacements:
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in originals:
            setattr(target, name, value)


def _fake_builder(config: _Config) -> list[str]:
    return list(_FAKE_ARGV)


@pytest.fixture
def mux() -> Iterator[type[_MemoryMultiplexer]]:
    """Per-test fresh in-memory multiplexer class.

    Subclassing isolates the ``_sessions`` dict so xdist-parallel
    tests can't see each other's sessions.
    """

    class _PerTestMux(_MemoryMultiplexer):
        pass

    _PerTestMux.reset()
    yield _PerTestMux


def _prime_legacy(mux: type[_MemoryMultiplexer], agent: str) -> None:
    """Prime a pre-cutover ``tui-<agent>`` session with a live pane pid."""
    mux.start(f"tui-{agent}", command="apptainer exec img.sif claude", workdir="/tmp")


def test_legacy_session_reads_running_without_restart(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — a pre-cutover session, never re-minted under the new name.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="legacy-x")
    _prime_legacy(mux, "legacy-x")
    # Act
    alive = runtime.is_running(config)
    # Assert
    assert alive is True


def test_legacy_session_is_addressed_for_delivery(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — same shape: only the legacy session is live.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="legacy-y")
    _prime_legacy(mux, "legacy-y")
    # Act
    runtime.send_turn(config, "hello-legacy", wait_ready=False)
    # Assert
    assert mux._sessions["tui-legacy-y"].pane == ["hello-legacy"]


def test_stop_removes_a_live_legacy_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — only the legacy session is live.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="legacy-z")
    _prime_legacy(mux, "legacy-z")
    # Act
    stopped = runtime.stop(config)
    # Assert
    assert (stopped, mux.exists("tui-legacy-z")) == (True, False)


def test_start_refuses_over_a_live_legacy_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — pre-cutover session live; minting a bare one over it would
    # leave two TUIs for one agent.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="legacy-w", workdir="/tmp/legacy-w")
    _prime_legacy(mux, "legacy-w")
    # Act
    ok = runtime.start(config)
    # Assert — duplicate guard fired AND no bare session was minted.
    assert (ok, mux.exists("legacy-w")) == (True, False)


# ---------------------------------------------------------------------------
# session_name_for — bare canonical convention + legacy recognition
# ---------------------------------------------------------------------------


def test_session_name_for_mints_the_bare_agent_name() -> None:
    # Arrange
    config = _Config(name="alpha")
    # Act
    name = session_name_for(config)
    # Assert
    assert name == "alpha"


# ---------------------------------------------------------------------------
# start — creates the session via the injected multiplexer
# ---------------------------------------------------------------------------


def test_tui_runtime_start_creates_named_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="beta", workdir="/tmp/beta")
    # Act
    runtime.start(config)
    # Assert
    assert mux.exists("beta")


def test_tui_runtime_start_returns_true_on_success(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="gamma")
    # Act
    ok = runtime.start(config)
    # Assert
    assert ok is True


def test_tui_runtime_start_never_stages_heartbeat_over_initial_turn(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="hermes-auto")
    config.harness = "hermes"
    config.runtime = "tui"
    config.autonomous = SimpleNamespace(
        enabled=True,
        idle_kick_after_s=180,
        kick_text="Keep working.",
    )
    # Act
    runtime.start(config)
    # Assert
    assert not any(
        row.startswith("/heartbeat every ")
        for row in mux._sessions["hermes-auto"].pane
    )


@pytest.mark.parametrize("dry_run", [False, True])
def test_tui_runtime_materializes_hermes_profile_on_production_workspace_path(
    tmp_path, dry_run
) -> None:
    # Arrange
    config = AgentConfig(name="project-gui", harness="hermes", runtime="tui")
    home = tmp_path / "home"
    calls: list[tuple[str, Path, bool, bool]] = []
    runtime = TuiSessionRuntime()
    runtime._dry_run = dry_run

    def materialize(value, *, state_dir, deploy_home, stage_token):
        calls.append((value.name, state_dir, deploy_home, stage_token))
        return [home]

    replacements = [
        (tui_module, "_materialize_workspace", lambda *args, **kwargs: home),
        (hermes_profile, "materialize_hermes_tui_profile", materialize),
        (tui_module, "state_dir_for_config", lambda value: tmp_path),
    ]
    # Act
    with _replace_attributes(replacements):
        result = runtime.materialize_workspace(config)
    # Assert
    assert (result, calls) == (home, [("project-gui", tmp_path, False, not dry_run)])


def test_default_tui_argv_validates_hermes_profile_against_final_argv(tmp_path):
    # Arrange
    config = AgentConfig(name="project-gui", harness="hermes", runtime="tui")
    argv = ["apptainer", "exec", "--bind", "/host:/home/agent", "image", "hermes"]
    calls: list[tuple[str, Path, list[str]]] = []

    def validate(value, *, state_dir, launch_argv):
        calls.append((value.name, state_dir, list(launch_argv)))

    replacements = [
        (
            ApptainerContainerRuntime,
            "resolve_sif",
            lambda self, value: Path("/image.sif"),
        ),
        (tui_module, "build_run_argv", lambda *args, **kwargs: list(argv)),
        (hermes_profile, "validate_hermes_tui_profile", validate),
        (tui_module, "state_dir_for_config", lambda value: tmp_path),
    ]
    # Act
    with _replace_attributes(replacements):
        result = TuiSessionRuntime()._default_argv(config)
    # Assert
    assert (result, calls) == (argv, [("project-gui", tmp_path, argv)])


def test_tui_runtime_start_invokes_turn_bridge_seam(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — record the config handed to the injected bridge-start seam
    # (so start() wires A2A wake-on-push without spawning a real subprocess).
    started: list = []
    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        turn_bridge_start=started.append,
        turn_bridge_stop=lambda config: None,
    )
    config = _Config(name="bridge-start")
    # Act
    runtime.start(config)
    # Assert
    assert started == [config]


def test_tui_runtime_stop_invokes_turn_bridge_stop_seam(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    stopped: list = []
    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        turn_bridge_start=lambda config: None,
        turn_bridge_stop=stopped.append,
    )
    config = _Config(name="bridge-stop")
    runtime.start(config)
    # Act
    runtime.stop(config)
    # Assert
    assert stopped == [config]


def test_tui_runtime_start_swallows_turn_bridge_failure(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — a bridge-start seam that raises must NOT fail the start
    # (wake-on-push is best-effort; the agent still runs).
    def raise_bridge(config: object) -> None:
        raise RuntimeError("bridge spawn failed")

    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        turn_bridge_start=raise_bridge,
        turn_bridge_stop=lambda config: None,
    )
    config = _Config(name="bridge-boom")
    # Act
    ok = runtime.start(config)
    # Assert
    assert ok is True


def test_tui_runtime_stop_swallows_turn_bridge_failure(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — a bridge-stop seam that raises must NOT block stop().
    def raise_bridge(config: object) -> None:
        raise RuntimeError("bridge teardown failed")

    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        turn_bridge_start=lambda config: None,
        turn_bridge_stop=raise_bridge,
    )
    config = _Config(name="bridge-boom-stop")
    runtime.start(config)
    # Act
    stopped = runtime.stop(config)
    # Assert
    assert stopped is True


def test_codex_tui_owns_one_cct_poller_for_managed_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    events: list[str] = []
    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        turn_bridge_start=lambda config: events.append("bridge-start"),
        turn_bridge_stop=lambda config: events.append("bridge-stop"),
        inbox_dispatcher_start=lambda config: events.append("inbox-start"),
        inbox_dispatcher_stop=lambda config: events.append("inbox-stop"),
        cct_poller_start=lambda config: events.append("cct-start"),
        cct_poller_stop=lambda config: events.append("cct-stop"),
    )
    config = _Config(name="codex-cct", harness="codex")
    # Act
    started = runtime.start(config)
    stopped = runtime.stop(config)
    # Assert — exactly one external owner, after its sink; teardown reverses it.
    assert (started, stopped, events) == (
        True,
        True,
        [
            "bridge-start",
            "inbox-start",
            "cct-start",
            "cct-stop",
            "inbox-stop",
            "bridge-stop",
        ],
    )


def test_codex_cct_start_failure_unwinds_managed_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    events: list[str] = []

    def fail_cct(config: object) -> None:
        events.append("cct-start")
        raise RuntimeError("poller preflight failed")

    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        turn_bridge_start=lambda config: events.append("bridge-start"),
        turn_bridge_stop=lambda config: events.append("bridge-stop"),
        inbox_dispatcher_start=lambda config: events.append("inbox-start"),
        inbox_dispatcher_stop=lambda config: events.append("inbox-stop"),
        cct_poller_start=fail_cct,
        cct_poller_stop=lambda config: events.append("cct-stop"),
    )
    config = _Config(name="codex-cct-fail", harness="codex")
    # Act
    error = ""
    try:
        runtime.start(config)
    except RuntimeError as exc:
        error = str(exc)
    # Assert
    assert (error, events, mux.exists("codex-cct-fail")) == (
        "poller preflight failed",
        [
            "bridge-start",
            "inbox-start",
            "cct-start",
            "cct-stop",
            "inbox-stop",
            "bridge-stop",
        ],
        False,
    )


def test_codex_dry_run_never_starts_cct_poller(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    starts: list[object] = []
    runtime = TuiSessionRuntime(
        multiplexer=mux,
        command_builder=_fake_builder,
        cct_poller_start=starts.append,
    )
    # Act
    result = runtime.start(_Config(name="codex-dry", harness="codex"), dry_run=True)
    # Assert
    assert (result, starts) == (True, [])


def test_tui_runtime_start_invokes_claude_binary_in_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="delta")
    # Act
    runtime.start(config)
    # Assert
    assert (
        mux._sessions["delta"].command.split(" 2> ", 1)[0]
        == "apptainer exec img.sif claude"
    )


def test_tui_runtime_start_force_stops_existing_session_first(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="epsilon")
    runtime.start(config)
    pre_stop_calls = sum(1 for _ in mux._stop_log)
    # Act
    runtime.start(config, force=True)
    # Assert — force=True triggered an extra stop before the second start.
    assert sum(1 for _ in mux._stop_log) == pre_stop_calls + 1


def test_tui_runtime_start_dry_run_does_not_create_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="zeta")
    # Act
    runtime.start(config, dry_run=True)
    # Assert
    assert mux.exists("zeta") is False


def test_tui_runtime_start_dry_run_returns_true(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="eta")
    # Act
    ok = runtime.start(config, dry_run=True)
    # Assert
    assert ok is True


# ---------------------------------------------------------------------------
# stop — kills the session
# ---------------------------------------------------------------------------


def test_tui_runtime_stop_kills_named_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="theta")
    runtime.start(config)
    # Act
    runtime.stop(config)
    # Assert
    assert mux.exists("theta") is False


def test_tui_runtime_stop_returns_true_when_session_existed(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="iota")
    runtime.start(config)
    # Act
    ok = runtime.stop(config)
    # Assert
    assert ok is True


def test_tui_runtime_stop_returns_false_when_no_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="kappa")
    # Act
    ok = runtime.stop(config)
    # Assert
    assert ok is False


def test_tui_runtime_stop_raises_when_mux_cannot_verify_teardown() -> None:
    # Arrange
    class _UnverifiedStopMux(_MemoryMultiplexer):
        @classmethod
        def stop(cls, session_name: str) -> bool:
            cls._stop_log.append(session_name)
            return False

    _UnverifiedStopMux.reset()
    runtime = TuiSessionRuntime(
        multiplexer=_UnverifiedStopMux, command_builder=_fake_builder
    )
    config = _Config(name="unverified-stop")
    runtime.start(config)
    # Act
    call = lambda: runtime.stop(config)  # noqa: E731
    # Assert
    with pytest.raises(TuiStopVerificationError, match="owned process cgroup"):
        call()


# ---------------------------------------------------------------------------
# is_running — IDENTITY-BASED liveness (session exists AND pane alive)
# ---------------------------------------------------------------------------


def test_tui_runtime_is_running_true_when_session_active(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="lambda")
    runtime.start(config)
    # Act
    alive = runtime.is_running(config)
    # Assert
    assert alive is True


def test_tui_runtime_is_running_false_when_session_absent(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="mu")
    # Act
    alive = runtime.is_running(config)
    # Assert
    assert alive is False


def test_tui_runtime_is_running_true_when_idle_but_pane_alive(
    mux: type[_MemoryMultiplexer],
) -> None:
    # REGRESSION (card sac-fix-live-agents-read-stopped): a live-but-quiet
    # agent — no pane I/O for hours, so session_activity is far stale —
    # must still read RUNNING because its pane process is alive. The old
    # activity-freshness gate wrongly flipped this to "stopped".
    # Arrange — start, then back-date activity beyond any max-idle window.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="nu-idle")
    runtime.start(config)
    mux._sessions["nu-idle"].activity_at = time.time() - 99_999.0
    # Act
    alive = runtime.is_running(config)
    # Assert — pane pid is live ⇒ running, regardless of stale activity.
    assert alive is True


def test_tui_runtime_is_running_false_when_pane_process_dead(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — session exists but its pane pid is a guaranteed-dead pid.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="omicron-dead")
    runtime.start(config)
    mux._sessions["omicron-dead"].pane_pid = 2_147_483_646  # never a live pid
    # Act
    alive = runtime.is_running(config)
    # Assert
    assert alive is False


def test_tui_runtime_is_running_false_when_pane_dead_flag_set(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — a retained-dead pane (remain-on-exit) reads stopped even
    # though the session still exists and pane_pid is a live pid.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="pi-retained")
    runtime.start(config)
    mux._sessions["pi-retained"].pane_dead = True
    # Act
    alive = runtime.is_running(config)
    # Assert
    assert alive is False


def test_tui_runtime_is_running_true_when_mux_lacks_pane_pid_probe(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — a legacy multiplexer that predates the pane-pid probe
    # (no pane_pid / pane_dead attrs) falls back to session-exists =
    # alive, so an existing session still reads "running".
    class _LegacyMux(mux):  # type: ignore[valid-type, misc]
        pane_pid = None  # type: ignore[assignment]
        pane_dead = None  # type: ignore[assignment]

    runtime = TuiSessionRuntime(multiplexer=_LegacyMux, command_builder=_fake_builder)
    config = _Config(name="rho-legacy")
    runtime.start(config)
    # Act
    alive = runtime.is_running(config)
    # Assert
    assert alive is True


# ---------------------------------------------------------------------------
# is_responsive — the preserved activity-freshness (hang-detection) signal
# ---------------------------------------------------------------------------


def test_tui_runtime_is_responsive_true_when_activity_fresh(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="sigma-fresh")
    runtime.start(config)
    # Act
    responsive = runtime.is_responsive(config)
    # Assert
    assert responsive is True


def test_tui_runtime_is_responsive_false_when_activity_stale_beyond_window(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — back-date activity beyond the default max-idle window.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="tau-stale")
    runtime.start(config)
    mux._sessions["tau-stale"].activity_at = time.time() - 9_999.0
    # Act
    responsive = runtime.is_responsive(config)
    # Assert — pane silent past max-idle: responsiveness flips False.
    assert responsive is False


def test_tui_runtime_is_responsive_respects_max_idle_s_override(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — back-date activity 100s; tighten window to 50s.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="upsilon-tight")
    runtime.start(config)
    mux._sessions["upsilon-tight"].activity_at = time.time() - 100.0
    # Act
    responsive = runtime.is_responsive(config, max_idle_s=50.0)
    # Assert
    assert responsive is False


def test_tui_runtime_is_responsive_false_when_session_activity_unavailable(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — a multiplexer whose session_activity returns None must not
    # be treated as responsive (the hang-detection signal fails loud).
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="phi-noactivity")
    runtime.start(config)

    def _no_activity(_name: str) -> int | None:
        return None

    mux.session_activity = staticmethod(_no_activity)  # type: ignore[method-assign]
    # Act
    responsive = runtime.is_responsive(config)
    # Assert
    assert responsive is False


# ---------------------------------------------------------------------------
# logs — captured pane text
# ---------------------------------------------------------------------------


def test_tui_runtime_logs_returns_captured_pane_text(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="nu", workdir="/data/nu")
    runtime.start(config)
    # Act
    text = runtime.logs(config, lines=10)
    # Assert
    assert text == "<pane lines=10>apptainer exec img.sif claude@/data/nu"


def test_tui_runtime_logs_returns_empty_when_session_absent(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="xi")
    # Act
    text = runtime.logs(config)
    # Assert
    assert text == ""


# ---------------------------------------------------------------------------
# send_turn — delivery primitive (step 3/4)
# ---------------------------------------------------------------------------


def test_tui_runtime_send_turn_delivers_text_to_session_pane(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — start the session so the multiplexer has somewhere
    # to deliver. The in-memory multiplexer fake doesn't render an
    # input-ready marker, so the wait_ready=False path exercises
    # the delivery primitive in isolation; the registry-driven
    # ``wait_until_input_ready`` path is covered separately below.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="omicron")
    runtime.start(config)
    # Act
    runtime.send_turn(config, "hello-omicron", wait_ready=False)
    # Assert — _MemoryMultiplexer.send_text_and_submit_verified
    # appends to the pane list, so a single send shows up as exactly
    # one entry.
    assert mux._sessions["omicron"].pane == ["hello-omicron"]


def test_tui_runtime_send_turn_returns_true_when_session_alive(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="pi")
    runtime.start(config)
    # Act
    delivered = runtime.send_turn(config, "ping", wait_ready=False)
    # Assert
    assert delivered is True


def test_tui_runtime_send_turn_returns_false_when_no_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — no start() call; session does not exist.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="rho")
    # Act
    delivered = runtime.send_turn(config, "lost-turn", wait_ready=False)
    # Assert
    assert delivered is False


def test_tui_runtime_send_turn_skips_send_when_no_session(
    mux: type[_MemoryMultiplexer],
) -> None:
    # Arrange — no start() call.
    runtime = TuiSessionRuntime(multiplexer=mux, command_builder=_fake_builder)
    config = _Config(name="sigma")
    # Act
    runtime.send_turn(config, "lost-turn", wait_ready=False)
    # Assert — the multiplexer's session registry stays empty, proving
    # the runtime guarded the send instead of letting it create a
    # phantom entry via the implicit dict-insert path.
    assert "sigma" not in mux._sessions


# A pane frame captured VERBATIM from a live handyman mid-turn on
# scitex-compute-04, 2026-08-18. Kept literal rather than paraphrased: the
# whole point of the test below is which substrings are and are not present,
# so a tidied-up imitation would test the imitation.
_BUSY_PANE = """\
● Showing recent commits on hm01-audit branch
  ⎿  $ timeout 7 git -C /home/ywatanabe/proj/scitex-cards log --oneline -8
✻ Slithering… (5m 39s · ↓ 12.2k tokens)
  ⎿  Tip: Use /btw to ask a quick side question without interrupting Claude's
     current work
                                                          7% until auto-compact
────────────────────────────────────────────────────────────────────────────────
❯
────────────────────────────────────────────────────────────────────────────────
  handyman-01@compute-04 | local-coder | qwen38-27b | ctx:69%
  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents
"""


def test_busy_pane_still_satisfies_the_input_ready_predicate(
    mux: type[_MemoryMultiplexer],
) -> None:
    """The gate `send_turn` relies on cannot see a working agent.

    This is a CHARACTERISATION test: it asserts today's behaviour so the
    mechanism is pinned, not the behaviour we want. `_detect_done` keys on
    "bypass permissions", and the status bar carries that string while the
    agent is mid-turn — verified on live panes, busy and idle, in one capture.
    So the predicate documented as "at the main input prompt" is really
    "no modal is blocking", and it returns True for an agent that is working.
    """
    # Arrange
    del mux  # not needed; this exercises the predicate directly
    busy_frame = _BUSY_PANE
    # Act
    ready = _prompts.is_ready(busy_frame)
    # Assert — the busy frame passes the ready check. That is the defect.
    assert ready is True, (
        "if this now fails, is_ready() has learned to detect a working agent "
        "and the xfail below should be re-examined"
    )


def test_send_turn_refuses_when_the_pane_is_busy(
    mux: type[_MemoryMultiplexer],
) -> None:
    """A turn typed into a working pane must not be reported as delivered.

    The caller's only signal is this bool: the turn bridge answers
    200 {"delivered": true} on True, and `sac peer post-turn` exits 0. So a
    True here is the last point at which the fleet can distinguish "the agent
    took the work" from "keystrokes were sent at a busy terminal", and today
    it cannot. The operator's standing rule is "use handyman first, escalate
    when work does not progress" — an unobservable non-progress condition
    means that escalation can never trigger.
    """

    # Arrange — a live session whose pane is mid-turn.
    class _BusyMux(mux):  # type: ignore[misc, valid-type]
        @classmethod
        def capture_content(cls, session_name: str) -> str:
            del session_name
            return _BUSY_PANE

    _BusyMux.reset()
    runtime = TuiSessionRuntime(multiplexer=_BusyMux, command_builder=_fake_builder)
    config = _Config(name="busy-pane")
    runtime.start(config)
    # Act
    delivered = runtime.send_turn(config, "work-that-will-be-dropped")
    # Assert
    assert delivered is False


# ---------------------------------------------------------------------------
# wait_until_input_ready — state-table dispatch via runtimes/prompts.py
#
# Lead a2a 286ce8f6 (2026-06-14): reuse the existing 12-handler
# registry (theme picker / login picker / file-trust / dev-channels /
# etc.) rather than ad-hoc inline detection. The new method polls
# capture-pane and dispatches matched handlers via the registry.
# ---------------------------------------------------------------------------


class _PrimedMemoryMultiplexer(_MemoryMultiplexer):
    """In-memory mux whose ``capture_content`` returns a scripted sequence so
    the drain tests can simulate the pane evolving "modal up" → "marker
    present" deterministically. Real class, not a mock; mirrors the priority-0
    STX-policy.

    The scripted frame advances on ``send_keys`` (a STATE TRANSITION), not on
    every ``capture_content`` — mirroring real tmux, where a pane capture is
    IDEMPOTENT between renders and the screen only changes after input lands.
    This keeps the fake robust to the BUG-2 settle step, which polls
    ``capture_content`` several times per modal (waiting for a quiet window)
    before it sends the modal's keys.
    """

    _scripted_frames: list[str]

    @classmethod
    def prime(cls, frames: list[str]) -> None:
        cls._scripted_frames = list(frames)

    @classmethod
    def capture_content(cls, session_name: str) -> str:
        if not cls._scripted_frames:
            return "? for shortcuts"
        return cls._scripted_frames[0]

    @classmethod
    def send_keys(cls, session_name: str, *keys: str) -> None:
        # Record keys on the session pane (parent behaviour) AND advance the
        # scripted frame — the keystrokes are what make the modal dismiss.
        super().send_keys(session_name, *keys)
        if len(cls._scripted_frames) > 1:
            cls._scripted_frames = cls._scripted_frames[1:]


@pytest.fixture
def primed_mux():
    class _PerTestPrimedMux(_PrimedMemoryMultiplexer):
        pass

    _PerTestPrimedMux.reset()
    _PerTestPrimedMux._scripted_frames = []
    yield _PerTestPrimedMux


def test_wait_until_input_ready_returns_true_when_marker_present(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — first frame already has the marker.
    primed_mux.prime(["? for shortcuts"])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="ready-immediate")
    # ``drain_pickers_at_boot=False`` so the start path doesn't
    # consume the primed frame queue — the test wants the queue
    # intact for its own direct wait_until_input_ready call below.
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    ready = runtime.wait_until_input_ready(
        config, timeout_s=1.0, poll_s=0.0, sleep_fn=lambda _s: None
    )
    # Assert
    assert ready is True


def test_wait_until_input_ready_dismisses_theme_picker_then_returns(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — frame 0: theme picker active; frames 1+: ready marker.
    theme_pane = "Choose the text style\n1. Auto (match terminal)\n"
    primed_mux.prime([theme_pane, "? for shortcuts"])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="theme-dismiss")
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    runtime.wait_until_input_ready(
        config, timeout_s=2.0, poll_s=0.0, sleep_fn=lambda _s: None
    )
    # Assert — the registry's "theme-selection" handler keystrokes
    # ["1", "Enter"] landed in the pane via the memory mux's
    # send_keys hook. Sess.pane accumulates them in order.
    delivered = primed_mux._sessions["theme-dismiss"].pane
    assert delivered == ["1", "Enter"]


def test_wait_until_input_ready_raises_when_marker_never_appears(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — no marker, no modal: poll loop spins until timeout.
    primed_mux.prime(["just some noise"])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="never-ready")
    # Skip boot-drain so start() doesn't itself eat 30s + then
    # propagate the absent-marker timeout through this test.
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    do_wait = runtime.wait_until_input_ready
    # Assert
    with pytest.raises(TuiInputNotReadyError, match="input-ready marker"):
        do_wait(config, timeout_s=0.01, poll_s=0.0, sleep_fn=lambda _s: None)


def test_wait_until_input_ready_raises_when_session_missing(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — no start() call; session does not exist.
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="ghost")
    # Act
    do_wait = runtime.wait_until_input_ready
    # Assert
    with pytest.raises(TuiInputNotReadyError, match="does not exist"):
        do_wait(config, timeout_s=0.01, poll_s=0.0, sleep_fn=lambda _s: None)


# ---------------------------------------------------------------------------
# _drain_at_boot — dismiss first-run modals through a delayed claude start
# ---------------------------------------------------------------------------

# A bypass-permissions modal frame, then the launched (busy/idle) footer.
_BYPASS_FRAME = (
    "WARNING: Claude Code running in Bypass Permissions mode\n"
    "  1. No, exit\n  2. Yes, I accept\nEnter to confirm · Esc to cancel"
)
_LAUNCHED_FRAME = "✽ Propagating…\n❯\n⏵⏵ bypass permissions on (shift+tab to cycle)"


def test_drain_at_boot_returns_true_when_marker_present(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — claude already idle at the input field.
    primed_mux.prime(["? for shortcuts"])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="boot-ready")
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    ready = runtime._drain_at_boot(config, timeout_s=1.0, poll_s=0.0)
    # Assert
    assert ready is True


def test_drain_at_boot_dismisses_bypass_then_exits_on_is_ready(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — frame 0: bypass modal; frame 1+: launched footer (is_ready).
    primed_mux.prime([_BYPASS_FRAME, _LAUNCHED_FRAME])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="boot-bypass")
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    runtime._drain_at_boot(config, timeout_s=2.0, poll_s=0.0)
    # Assert — the bypass handler's keystrokes ["2", "Enter"] landed.
    assert primed_mux._sessions["boot-bypass"].pane == ["2", "Enter"]


def test_drain_at_boot_returns_true_after_dismissing_bypass(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — modal then launched footer.
    primed_mux.prime([_BYPASS_FRAME, _LAUNCHED_FRAME])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="boot-bypass-ok")
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    ready = runtime._drain_at_boot(config, timeout_s=2.0, poll_s=0.0)
    # Assert
    assert ready is True


def test_drain_at_boot_returns_false_on_timeout(
    primed_mux: type[_PrimedMemoryMultiplexer],
) -> None:
    # Arrange — only noise; no modal, no ready signal (claude still booting).
    primed_mux.prime(["uv: Preparing packages... (56/169)"])
    runtime = TuiSessionRuntime(multiplexer=primed_mux, command_builder=_fake_builder)
    config = _Config(name="boot-slow")
    runtime.start(config, drain_pickers_at_boot=False)
    # Act
    ready = runtime._drain_at_boot(config, timeout_s=0.01, poll_s=0.0)
    # Assert — best-effort: never raises, just reports not-ready.
    assert ready is False


def test_drain_fails_fast_when_inner_process_exited() -> None:
    # Arrange — the inner claude EXITED at boot (e.g. `claude -c` with no
    # conversation), so tmux tore down the session and the mux reports
    # exists() -> False. A dead session can NEVER reach ready.
    class _Exited(_MemoryMultiplexer):
        pass

    _Exited.reset()  # no session started -> exists() False, capture ""
    runtime = TuiSessionRuntime(multiplexer=_Exited, command_builder=_fake_builder)
    # Act — a HUGE window: only fail-fast-on-death can return promptly, so a
    # quick False proves the session-death detection fired instead of silently
    # spinning out the full boot-drain window (the 240s login-wall misdiagnosis).
    result = runtime._drain_modals_until_ready(
        "tui-exited", timeout_s=1000.0, poll_s=0.0
    )
    # Assert
    assert result is False
