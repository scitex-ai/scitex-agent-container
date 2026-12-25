from __future__ import annotations

import os
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from scitex_agent_container._runners._tmux._process_group import (
    ProcessIdentity,
    _control_group_empty,
    _control_group_members,
    _identity,
    _is_dedicated_to,
    _survivors,
    capture_owned_process_group,
    capture_owned_process_tree,
    terminate_owned_process_group,
    terminate_owned_process_tree,
)


def test_term_escalates_to_kill_for_lingering_owned_child() -> None:
    # Arrange
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "print('ready',flush=True); time.sleep(60)",
        ],
        start_new_session=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        ready = process.stdout.readline() if process.stdout is not None else ""
        snapshot = capture_owned_process_group(process.pid)
        # Act
        stopped = terminate_owned_process_group(
            snapshot, term_timeout_s=0.05, kill_timeout_s=1.0
        )
        process.wait(timeout=2)
        # Assert
        assert (ready, stopped, process.returncode) == (
            "ready\n",
            True,
            -signal.SIGKILL,
        )
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)


def test_refuses_to_signal_callers_own_process_group() -> None:
    # Arrange
    pid = os.getpid()
    # Act
    snapshot = capture_owned_process_group(pid)
    # Assert
    assert snapshot == ()


def test_process_tree_refuses_success_without_a_dedicated_cgroup() -> None:
    # Arrange
    child_code = (
        "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "time.sleep(60)"
    )
    parent_code = (
        "import signal,subprocess,sys,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"p=subprocess.Popen([sys.executable,'-c',{child_code!r}],start_new_session=True); "
        "print(p.pid,flush=True); time.sleep(60)"
    )
    parent = subprocess.Popen(
        [sys.executable, "-c", parent_code],
        start_new_session=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    child_pid = int(parent.stdout.readline()) if parent.stdout is not None else 0
    try:
        snapshot = capture_owned_process_tree(parent.pid)
        # Act
        stopped = terminate_owned_process_tree(snapshot)
        # Assert
        assert (
            stopped,
            {item.pid for item in snapshot},
        ) == (False, {parent.pid, child_pid})
    finally:
        for pid in (parent.pid, child_pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if parent.poll() is None:
            parent.wait(timeout=2)


def test_dedicated_cgroup_kill_catches_process_absent_from_snapshot() -> None:
    # Arrange
    identity = ProcessIdentity(
        pid=999_999_991,
        parent_pid=1,
        process_group=999_999_991,
        session=999_999_991,
        start_time=1,
        uid=os.getuid(),
        state="S",
        control_group="/sac-test.scope",
    )
    events: list[tuple[str, object]] = []
    empty_answers = iter((False, True))

    def record_group_signal(pgid: int, sig: int) -> None:
        events.append(("signal", (pgid, sig)))

    def record_cgroup_kill(control_group: str) -> bool:
        events.append(("cgroup.kill", control_group))
        return True

    # Act
    stopped = terminate_owned_process_tree(
        (identity,),
        killpg_fn=record_group_signal,
        cgroup_members_fn=lambda _group: (identity,),
        cgroup_empty_fn=lambda _group: next(empty_answers),
        cgroup_kill_fn=record_cgroup_kill,
    )
    # Assert
    assert (stopped, events) == (
        True,
        [
            ("signal", (999_999_991, signal.SIGTERM)),
            ("cgroup.kill", "/sac-test.scope"),
        ],
    )


# No test below touches a real cgroup or a pane: these process ids are above
# the largest one Linux gives out, and every signal goes to a recorder.
_PANE = ProcessIdentity(
    pid=999_999_991,
    parent_pid=1,
    process_group=999_999_991,
    session=999_999_991,
    start_time=1,
    uid=os.getuid(),
    state="S",
    control_group="/sac-test.scope",
)


def _other(pid: int, *, parent: int = 1, session: int | None = None, start: int = 2):
    """A process in the same cgroup that is not in the snapshot."""
    leader = pid if session is None else session
    return replace(
        _PANE,
        pid=pid,
        parent_pid=parent,
        process_group=leader,
        session=leader,
        start_time=start,
    )


def _stop_with_members(members):
    """Stop the pane's tree in a cgroup holding ``members``; return the effects."""
    effects: list[str] = []
    child = _other(999_999_992, parent=_PANE.pid)
    stopped = terminate_owned_process_tree(
        (_PANE, child),
        term_timeout_s=0.0,
        kill_timeout_s=0.0,
        killpg_fn=lambda pgid, _sig: effects.append(f"signal {pgid}"),
        cgroup_members_fn=lambda _group: members,
        cgroup_empty_fn=lambda _group: False,
        cgroup_kill_fn=lambda group: bool(effects.append(f"cgroup.kill {group}")),
    )
    return stopped, effects


def test_a_cgroup_with_a_process_of_somebody_else_is_not_killed() -> None:
    # Arrange: another pane of a tmux server that made no scope per pane.
    members = (_PANE, _other(999_999_980))
    # Act
    outcome = _stop_with_members(members)
    # Assert
    assert outcome == (False, [])


def test_a_cgroup_that_cannot_be_read_is_not_killed() -> None:
    # Arrange
    members = None
    # Act
    outcome = _stop_with_members(members)
    # Assert
    assert outcome == (False, [])


def test_a_grandchild_started_after_the_snapshot_belongs_to_the_pane() -> None:
    # Arrange: listed before its parent, to need more than one pass.
    members = (
        _other(999_999_970, parent=999_999_980),
        _other(999_999_980, parent=_PANE.pid),
        _PANE,
    )
    # Act
    dedicated = _is_dedicated_to(members, (_PANE,))
    # Assert
    assert dedicated is True


def test_an_orphan_in_the_session_of_the_pane_belongs_to_the_pane() -> None:
    # Arrange: its parent is gone, but only a descendant can be in this session.
    members = (_PANE, _other(999_999_980, parent=1, session=_PANE.pid))
    # Act
    dedicated = _is_dedicated_to(members, (_PANE,))
    # Assert
    assert dedicated is True


def test_a_reused_process_id_does_not_belong_to_the_pane() -> None:
    # Arrange: same number as the pane, but born later.
    members = (replace(_PANE, start_time=99),)
    # Act
    dedicated = _is_dedicated_to(members, (_PANE,))
    # Assert
    assert dedicated is False


def _fake_cgroup(tmp_path: Path, pids: str) -> Path:
    nested = tmp_path / "cgroup" / "sac-test.scope" / "nested"
    nested.mkdir(parents=True)
    (nested.parent / "cgroup.procs").write_text("")
    (nested / "cgroup.procs").write_text(pids)
    return tmp_path / "cgroup"


def test_members_of_nested_cgroups_are_read(tmp_path: Path) -> None:
    # Arrange
    cgroup_root = _fake_cgroup(tmp_path, f"{os.getpid()}\n")
    # Act
    members = _control_group_members("/sac-test.scope", cgroup_root=cgroup_root)
    # Assert
    assert [item.pid for item in members or ()] == [os.getpid()]


def test_a_missing_cgroup_is_unknown_and_not_empty(tmp_path: Path) -> None:
    # Arrange
    cgroup_root = tmp_path / "cgroup"
    # Act
    members = _control_group_members("/sac-test.scope", cgroup_root=cgroup_root)
    # Assert
    assert members is None


def test_a_member_whose_identity_cannot_be_read_makes_the_answer_unknown(
    tmp_path: Path,
) -> None:
    # Arrange: the process exists, but its ``stat`` file is not there.
    cgroup_root = _fake_cgroup(tmp_path, "4242\n")
    (tmp_path / "proc" / "4242").mkdir(parents=True)
    # Act
    members = _control_group_members(
        "/sac-test.scope", cgroup_root=cgroup_root, proc_root=tmp_path / "proc"
    )
    # Assert
    assert members is None


def test_a_cgroup_removed_before_its_kill_counts_as_stopped() -> None:
    # Arrange: systemd removes the scope between the last look and the kill,
    # so the real kill finds no cgroup of this name.
    looks = iter((False, True))
    # Act
    stopped = terminate_owned_process_tree(
        (_PANE,),
        killpg_fn=lambda _pgid, _sig: None,
        cgroup_members_fn=lambda _group: (_PANE,),
        cgroup_empty_fn=lambda _group: next(looks),
    )
    # Assert
    assert stopped is True


def test_a_cgroup_removed_while_it_is_read_is_empty(tmp_path: Path) -> None:
    # Arrange: the file is listed, but cannot be opened any more.
    scope = tmp_path / "sac-test.scope"
    scope.mkdir()
    (scope / "cgroup.procs").symlink_to(tmp_path / "removed")
    # Act
    empty = _control_group_empty("/sac-test.scope", cgroup_root=tmp_path)
    # Assert
    assert empty is True


def test_a_cgroup_that_must_not_be_read_is_not_empty(tmp_path: Path) -> None:
    # Arrange: a directory in place of the file gives another error.
    (tmp_path / "sac-test.scope" / "cgroup.procs").mkdir(parents=True)
    # Act
    empty = _control_group_empty("/sac-test.scope", cgroup_root=tmp_path)
    # Assert
    assert empty is False


def test_a_process_that_was_moved_to_another_cgroup_still_runs() -> None:
    # Arrange
    listed = replace(_identity(os.getpid()), control_group="/before-the-move")
    # Act
    survivors = _survivors((listed,))
    # Assert
    assert survivors == (listed,)
