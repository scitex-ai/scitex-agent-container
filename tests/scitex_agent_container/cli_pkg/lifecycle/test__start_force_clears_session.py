"""Tests for the forced fresh-session wipe seam.

``sac agents start --force --fresh <name>`` must clear any persisted SDK
``session_id`` resume marker so the next runtime.start cannot silently
re-resume an aged-out conversation (server-side TTL is finite; a stale
id surfaces as ``ProcessError: Command failed with exit code 1`` ~90s
into the first turn).

The seam is :func:`scitex_agent_container._lifecycle.lifecycle.agent_start`
— that is the entry point both the CLI (``sac agents start``) and the
MCP/programmatic callers delegate to. Driving the test through
``agent_start`` covers every caller in one pass.

Process force with ``session: continue`` must preserve both artifacts.

These tests follow project conventions:

* No ``monkeypatch`` / ``mocker`` (STX-NM002). HOME and the runtime
  root env var are flipped via a ``yield``-based env-var fixture.
* One assert per test (STX-TQ007), AAA markers.
* Real collaborators throughout: real :class:`Registry`, real on-disk
  YAML loaded by the real ``load_config``, hand-rolled ``FakeRuntime``
  / ``FakeHandover`` mirroring the production call surface.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterator

import pytest

from scitex_agent_container._lifecycle import lifecycle as lc
from scitex_agent_container._runners._codex_saved_thread import thread_to_resume
from scitex_agent_container._state.registry import Registry
from scitex_agent_container.config import AgentConfig
from tests.scitex_agent_container._helpers.spec_authority import (
    establish_test_spec_authority,
)

# ---------------------------------------------------------------------------
# Fixtures — real env, real Registry, no monkeypatch
# ---------------------------------------------------------------------------


@pytest.fixture
def runtime_root(tmp_path: Path, pg_schema: str) -> Iterator[Path]:
    """Point sac's runtime root at ``tmp_path/runtime`` for this test.

    DEPENDS ON ``pg_schema`` since 2026-08-28: these drive a real
    ``agent_start``, which resolves the agent's a2a port, and that ledger
    moved to PostgreSQL — so runtime-root isolation alone no longer covers
    everything a start writes.

    The lifecycle code reads ``SCITEX_AGENT_CONTAINER_RUNTIME_DIR`` at
    call time (not import time), so an env-var swap is the honest
    injection seam — no monkeypatch needed.
    """
    root = tmp_path / "runtime"
    root.mkdir(parents=True, exist_ok=True)
    prev = os.environ.get("SCITEX_AGENT_CONTAINER_RUNTIME_DIR")
    os.environ["SCITEX_AGENT_CONTAINER_RUNTIME_DIR"] = str(root)
    try:
        yield root
    finally:
        if prev is None:
            os.environ.pop("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", None)
        else:
            os.environ["SCITEX_AGENT_CONTAINER_RUNTIME_DIR"] = prev


@pytest.fixture
def isolated_home(tmp_path: Path) -> Iterator[Path]:
    """Redirect HOME for any code path that still falls back to ``Path.home()``."""
    prev = os.environ.get("HOME")
    os.environ["HOME"] = str(tmp_path)
    try:
        yield tmp_path
    finally:
        if prev is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = prev


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    return Registry(registry_dir=tmp_path / "reg")


# ---------------------------------------------------------------------------
# Real hand-rolled fakes (no unittest.mock) — same surface as
# test_lifecycle.py's FakeRuntime / FakeHandover.
# ---------------------------------------------------------------------------


class FakeRuntime:
    """Real collaborator implementing the runtime surface lifecycle uses."""

    def __init__(
        self,
        *,
        running: bool = False,
        start_result: bool = True,
    ) -> None:
        self.running = running
        self.start_result = start_result
        self.start_calls: list[AgentConfig] = []
        self.stop_calls: list[AgentConfig] = []

    def is_running(self, config: AgentConfig) -> bool:
        return self.running

    def start(self, config: AgentConfig, **_kwargs: Any) -> bool:
        self.start_calls.append(config)
        return self.start_result

    def stop(self, config: AgentConfig) -> None:
        self.stop_calls.append(config)

    def logs(self, config: AgentConfig, lines: int) -> str:
        return ""


class FakeThread:
    """Hand-rolled stand-in for ``threading.Thread`` that NEVER runs.

    ``_write_spec`` enables ``health``, so ``agent_start`` reaches
    ``_start_supervision``, which does::

        thread = thread_factory(target=health_monitor, ..., daemon=True)
        thread.start()

    With the real ``threading.Thread`` that daemon thread OUTLIVES the test
    and keeps looping ``health_monitor -> restart_and_record ->
    write_birth_certificate`` for the rest of the worker process. Its
    ``logger.error`` then lands in whatever capture buffer happens to be open
    -- an unrelated test's ``CliRunner`` -- ahead of that command's own
    output, which is how a PASSING test here turns a stranger's assertion red
    three files later. Measured on develop 2026-08-21: 31 stray certificates
    in one run, plus ``ValueError: I/O operation on closed file`` from writing
    into a stream pytest had already torn down.

    Recording ``start()`` rather than swallowing it keeps the seam honest: a
    test that wants to assert the monitor was launched still can. Same shape
    as ``_RecordingThread`` in ``test__start_supervision.py`` and
    ``_CapturingThread`` in ``test__instances_auto_grant.py``.

    PA-306: a hand-written stand-in, not a mock.
    """

    def __init__(self, *, target=None, args=(), daemon=False, **_kw) -> None:
        self.target = target
        self.args = args
        self.daemon = daemon
        self.started = False

    def start(self) -> None:
        self.started = True

    def join(self, timeout=None) -> None:
        return None

    def is_alive(self) -> bool:
        return False


class FakeHandover:
    """Real collaborator implementing the handover module surface."""

    def __init__(self) -> None:
        self.ensure_calls: list[AgentConfig] = []
        self.hydrate_calls: list[AgentConfig] = []

    def ensure_instance_uuid(self, config: AgentConfig) -> str:
        self.ensure_calls.append(config)
        return "fake-uuid"

    def hydrate_from_hub(self, config: AgentConfig) -> bool:
        self.hydrate_calls.append(config)
        return True

    def push_pre_stop_snapshot(
        self, config: AgentConfig, payload: dict | None = None
    ) -> bool:
        return True

    def start_failback_poller(self, config: AgentConfig) -> None:
        return None


def _no_sleep(_seconds: float) -> None:
    return None


def _write_spec(
    workdir_root: Path, *, name: str = "alpha", session: str = ""
) -> Path:
    """Write a minimal valid v3 YAML at ``<workdir_root>/<name>/spec.yaml``."""
    agent_dir = workdir_root / name
    agent_dir.mkdir(parents=True, exist_ok=True)
    body = (
        "apiVersion: scitex-agent-container/v3\n"
        "kind: Agent\n"
        "spec:\n"
        "  runtime: apptainer\n"
        "  host: ${HOSTNAME}\n"
        f"  workdir: {workdir_root / 'work'}\n"
        "  apptainer:\n    image: /x.sif\n    binds: []\n"
        "  health:\n    enabled: true\n    interval: 60\n"
        "  restart:\n    policy: on-failure\n    max_retries: 3\n"
        "  claude:\n"
        "    model: sonnet\n"
        + (f"    session: {session}\n" if session else "")
        +
        "  hooks:\n"
        "    pre_start: []\n"
        "    post_start: []\n"
        "    pre_stop: []\n"
        "    post_stop: []\n"
    )
    from tests.scitex_agent_container._helpers.explicit_spec import (
        explicitize_yaml,
    )

    spec = agent_dir / "spec.yaml"
    # Red-start ruling 2026-07-21: every field explicit (body wins).
    spec.write_text(explicitize_yaml(body))
    return establish_test_spec_authority(spec)


def _seed_session_id(runtime_root: Path, name: str, sid: str) -> Path:
    """Plant a persisted session_id file under the test runtime root."""
    state_dir = runtime_root / name
    state_dir.mkdir(parents=True, exist_ok=True)
    sid_path = state_dir / "session_id"
    sid_path.write_text(sid, encoding="utf-8")
    return sid_path


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_force_fresh_removes_persisted_session_id_file(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
) -> None:
    # Arrange
    spec = _write_spec(tmp_path, name="alpha")
    sid_path = _seed_session_id(
        runtime_root, "alpha", "17f7cf41-94f5-41d1-a20d-535a22b254a1"
    )
    runtime = FakeRuntime(running=False, start_result=True)
    # Act
    lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: runtime,
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
        force=True,
        session_override="fresh",
    )
    # Assert
    assert not sid_path.exists()


@pytest.mark.parametrize(
    ("in_spec", "on_command_line"), [("", "fresh"), ("fresh", None)]
)
def test_a_plain_fresh_start_leaves_nothing_to_resume(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
    env_save_restore,
    in_spec: str,
    on_command_line: str | None,
) -> None:
    # Arrange -- a stopped agent, and Codex still has the conversation.
    thread_id = "17f7cf41-94f5-41d1-a20d-535a22b254a1"
    spec = _write_spec(tmp_path, name="alpha", session=in_spec)
    _seed_session_id(runtime_root, "alpha", thread_id)
    env_save_restore.set("CODEX_HOME", str(tmp_path / "codex"))
    saved = tmp_path / f"codex/sessions/2026/rollout-2026-{thread_id}.jsonl"
    saved.parent.mkdir(parents=True)
    saved.write_text("{}\n", encoding="utf-8")
    # Act
    lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: FakeRuntime(),
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
        session_override=on_command_line,
    )
    # Assert
    assert thread_to_resume(runtime_root / "alpha") is None


@pytest.mark.parametrize("whose", ["project", "home"])
def test_a_fresh_start_clears_only_the_agent_of_the_project(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
    whose: str,
) -> None:
    # Arrange -- "alpha" of a project, and another "alpha" in the home folder.
    spec = _write_spec(tmp_path, name="alpha", session="fresh")
    scope = spec.parent / ".scitex/agent-container"
    (spec.parent / ".git/info/exclude").write_text(".scitex/\n")
    marker = {
        "project": _seed_session_id(scope / "runtime", "alpha", "of-the-project"),
        "home": _seed_session_id(runtime_root, "alpha", "of-the-home"),
    }[whose]
    # Act
    lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: FakeRuntime(),
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
    )
    # Assert
    assert marker.exists() is (whose == "home")


def test_force_fresh_leaves_other_runtime_state_alone(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
) -> None:
    # Arrange: seed session_id plus unrelated runtime files that --force --fresh
    # MUST NOT touch (heartbeat.json, stdout.log, quota.json, …).
    spec = _write_spec(tmp_path, name="alpha")
    _seed_session_id(runtime_root, "alpha", "stale-sid")
    state_dir = runtime_root / "alpha"
    other_files = {
        state_dir / "heartbeat.json": '{"ts":1,"pid":1,"state":"idle"}',
        state_dir / "stdout.log": "previous run output\n",
        state_dir / "quota.json": '{"input_tokens":42}',
    }
    for path, body in other_files.items():
        path.write_text(body, encoding="utf-8")
    runtime = FakeRuntime(running=False, start_result=True)
    # Act
    lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: runtime,
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
        force=True,
        session_override="fresh",
    )
    # Assert: every untouched file still exists with original contents.
    assert all(
        p.exists() and p.read_text(encoding="utf-8") == body
        for p, body in other_files.items()
    )


def test_no_force_leaves_session_id(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
) -> None:
    # Arrange: persisted session_id present, agent NOT running so the
    # default (no --force) launch path is exercised end-to-end.
    spec = _write_spec(tmp_path, name="alpha")
    sid_path = _seed_session_id(runtime_root, "alpha", "preserve-me")
    runtime = FakeRuntime(running=False, start_result=True)
    # Act
    lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: runtime,
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
        force=False,
    )
    # Assert
    assert sid_path.read_text(encoding="utf-8") == "preserve-me"


def test_force_with_continue_session_preserves_id_and_history(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
) -> None:
    # Arrange
    spec = _write_spec(tmp_path, name="alpha")
    sid_path = _seed_session_id(runtime_root, "alpha", "resume-me")
    history = runtime_root / "alpha" / "session_id_history"
    history.write_text("older\nresume-me\n", encoding="utf-8")
    runtime = FakeRuntime(running=False, start_result=True)

    # Act
    lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: runtime,
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
        force=True,
        session_override="continue",
    )

    # Assert
    assert (
        sid_path.read_text(encoding="utf-8"),
        history.read_text(encoding="utf-8"),
        runtime.start_calls[0].claude.session,
    ) == ("resume-me", "older\nresume-me\n", "continue")


def test_missing_session_id_file_under_force_is_no_op(
    pg_schema: str,
    tmp_path: Path,
    runtime_root: Path,
    isolated_home: Path,
    registry: Registry,
) -> None:
    # Arrange: first-ever start — no session_id file on disk.
    spec = _write_spec(tmp_path, name="alpha")
    runtime = FakeRuntime(running=False, start_result=True)
    # Act
    ok = lc.agent_start(
        str(spec),
        thread_factory=FakeThread,
        registry=registry,
        runtime_factory=lambda _c: runtime,
        handover_mod=FakeHandover(),
        sleep_fn=_no_sleep,
        force=True,
    )
    # Assert: agent_start completed without raising; no file means no file.
    assert ok is True
