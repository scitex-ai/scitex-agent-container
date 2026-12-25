"""The detached form of a plane-restarting command.

Mirrors ``src/scitex_agent_container/_listen/_plane_restart_detach.py``
(PS-204 §2).

Asserts the CONSTRUCTED command rather than spawning one — the module exposes
``build_detached_command`` as a pure seam precisely so these properties are
checkable without forking a process that would restart the daemon running the
tests. That is the same save/restore-seam idiom ``_agent_restart`` uses for its
own detached bounce.

Each property here is load-bearing, and each maps to a way the inline form
failed on 2026-08-09 (``exit_code -15``, empty stdout, outcome unknowable):

  * ``setsid``      — the child must survive the daemon it is about to restart;
  * ``sleep <n>``   — the 202 must reach the caller BEFORE the daemon goes down;
  * append to a LOG — the command outlives whatever could have reported it, so
                      the log is the only post-hoc evidence it ran;
  * ``shlex`` quoting — argv is a list by contract and must not word-split into
                      shell text.
"""

from __future__ import annotations

import asyncio
import time
import types
from typing import Any

from scitex_agent_container._listen._host_exec import host_exec
from scitex_agent_container._listen._plane_restart_detach import (
    PLANE_RESTART_DELAY_S,
    build_detached_command,
    plane_restart_log_path,
    spawn_detached_plane_command,
)

_ARGV = ["systemctl", "--user", "restart", "sac-listen.service"]
_LOG = "/tmp/plane-restart-test.log"


def test_the_detached_command_starts_a_new_session() -> None:
    """Without setsid the child dies with the daemon it is restarting."""
    # Arrange
    argv = _ARGV
    # Act
    built = build_detached_command(argv, delay_s=3, log_path=_LOG)
    # Assert
    assert built[0] == "setsid"


def test_the_detached_command_runs_through_a_shell() -> None:
    # Arrange
    argv = _ARGV
    # Act
    built = build_detached_command(argv, delay_s=3, log_path=_LOG)
    # Assert
    assert built[1:3] == ["sh", "-c"]


def test_the_detached_command_defers_by_the_requested_delay() -> None:
    """The delay is what lets the 202 reach the caller before the bounce."""
    # Arrange
    argv = _ARGV
    # Act
    built = build_detached_command(argv, delay_s=7, log_path=_LOG)
    # Assert
    assert built[3].startswith("sleep 7;")


def test_the_detached_command_carries_the_original_argv() -> None:
    # Arrange
    argv = _ARGV
    # Act
    built = build_detached_command(argv, delay_s=3, log_path=_LOG)
    # Assert
    assert "systemctl --user restart sac-listen.service" in built[3]


def test_the_detached_command_appends_to_the_log() -> None:
    """Never /dev/null: this output is the only evidence the command ran."""
    # Arrange
    argv = _ARGV
    # Act
    built = build_detached_command(argv, delay_s=3, log_path=_LOG)
    # Assert
    assert f">> {_LOG} 2>&1" in built[3]


def test_the_detached_command_quotes_hostile_tokens() -> None:
    """argv is a LIST by contract; it must not become splittable shell text."""
    # Arrange
    argv = ["echo", "a b; rm -rf /"]
    # Act
    built = build_detached_command(argv, delay_s=3, log_path=_LOG)
    # Assert
    assert "'a b; rm -rf /'" in built[3]


def test_the_log_path_is_under_the_runtime_logs_dir() -> None:
    # Arrange
    # (no setup — the path is derived from HOME)
    # Act
    path = plane_restart_log_path()
    # Assert
    assert path.endswith(
        "/.scitex/agent-container/runtime/logs/host_exec-plane-restart.log"
    )


def test_the_default_delay_matches_the_agent_self_restart_delay() -> None:
    """Same hazard, same number — so the two cannot drift into different answers.

    ``_agent_restart._SELF_RESTART_DELAY_S`` is the original; this pins the
    host_exec copy to it so a future change to one is visible against the other.
    """
    # Arrange
    from scitex_agent_container._listen._agent_restart import _SELF_RESTART_DELAY_S

    # Act
    here = PLANE_RESTART_DELAY_S
    # Assert
    assert here == _SELF_RESTART_DELAY_S


def test_the_detached_command_runs_in_the_requested_folder(tmp_path) -> None:
    # Arrange
    folder = tmp_path / "here"
    folder.mkdir()
    seen = tmp_path / "seen"
    # Act
    spawn_detached_plane_command(
        ["sh", "-c", f"pwd > {seen}.part && mv {seen}.part {seen}"],
        env=None,
        log_path=str(tmp_path / "log"),
        cwd=str(folder),
        delay_s=0,
    )
    deadline = time.monotonic() + 10
    while not seen.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    # Assert
    assert seen.read_text().strip() == str(folder)


# --------------------------------------------------------------------------
# A command that restarts the listener runs detached: audit line first
# --------------------------------------------------------------------------


class _DevRequest:
    """A request of the agent ``dev``: only what the handler reads."""

    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body
        self.state = types.SimpleNamespace(authenticated_node="dev")

    async def json(self) -> dict[str, Any]:
        return self._body


def _restart_listener(*, cwd=None, fails=False):
    """Ask for a listener restart; return (response, what happened in order)."""
    events: list[tuple[str, dict[str, Any]]] = []

    def spawner(argv, **kwargs):
        events.append(("start", {"argv": argv, **kwargs}))
        if fails:
            raise FileNotFoundError("no such folder")

    body = {"argv": ["systemctl", "--user", "restart", "sac-listen"], "cwd": cwd}
    resp = asyncio.run(
        host_exec(
            _DevRequest(body),
            group_resolver=lambda name: {"developer"},
            audit_writer=lambda entry: events.append(("audit", entry)),
            program_resolver=lambda name: None,
            plane_spawner=spawner,
        )
    )
    return resp, events


def test_detached_command_is_audited_before_it_starts():
    # Arrange
    cwd = None
    # Act
    _, events = _restart_listener(cwd=cwd)
    # Assert
    assert [kind for kind, _ in events] == ["audit", "start"]


def test_detached_command_audit_line_names_caller_and_command():
    # Arrange
    cwd = None
    # Act
    _, events = _restart_listener(cwd=cwd)
    # Assert
    assert (events[0][1]["caller"], events[0][1]["argv"][0]) == ("dev", "systemctl")


def test_detached_command_gets_the_requested_folder():
    # Arrange
    cwd = "/tmp"
    # Act
    _, events = _restart_listener(cwd=cwd)
    # Assert
    assert events[1][1]["cwd"] == "/tmp"


def test_detached_command_that_fails_to_start_is_audited_as_failed():
    # Arrange
    fails = True
    # Act
    _, events = _restart_listener(fails=fails)
    # Assert
    assert "FileNotFoundError" in events[-1][1]["exec_error"]
