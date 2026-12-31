"""One tick over many Codex agents, on an invented ``/proc`` and a real store."""

import json
import os
import shutil
import socket
import sys

import pytest

from scitex_agent_container._lifecycle._tui_heartbeat_reads import FleetReads
from scitex_agent_container._runners._tmux._process_group import (
    _identity,
    capture_owned_process_tree,
    is_in_owned_tree,
    own_processes,
)
from scitex_agent_container.runtimes._codex_activity_projection import (
    promote_codex_activity,
)

from ..runtimes.test__codex_activity_binding import (
    AGENT,
    HOST,
    INSTANCE,
    _layout,
    _process,
)


def _opened(action, folder) -> list[str]:
    """The files below ``folder`` that ``action`` opens, as Python reports them."""
    seen: list[str] = []
    on = [True]

    def hook(event, args):
        if on and event == "open" and str(args[0]).startswith(str(folder)):
            seen.append(str(args[0]))

    sys.addaudithook(hook)
    action()
    on.clear()
    return seen


def _promote(layout, promote, write_fn=lambda *a, **k: None):
    return promote(
        layout["state"],
        AGENT,
        host=HOST,
        write_fn=write_fn,
        instance_reader=lambda _: dict(layout["record"]),
        birth_reader=lambda _: dict(layout["birth"]),
        proc_root=layout["proc"],
        now_fn=lambda: 100,
    )


def test_the_beat_with_shared_reads_is_the_beat_without(tmp_path):
    # Arrange
    layout = _layout(tmp_path)
    beats = []

    def write(_state_dir, **fields):
        beats.append(fields)

    processes = own_processes(proc_root=layout["proc"])
    reads = FleetReads()
    # Act
    _promote(layout, promote_codex_activity, write)
    _promote(
        layout,
        lambda *a, **k: promote_codex_activity(
            *a, processes=processes, activity_reader=reads._follower.read, **k
        ),
        write,
    )
    # Assert
    assert beats[1] == beats[0]


def test_a_beat_with_a_process_list_leaves_strangers_alone(tmp_path):
    # Arrange
    layout = _layout(tmp_path)
    for pid in range(5000, 5100):
        _process(layout["proc"], pid, 1, pid)
    processes = own_processes(proc_root=layout["proc"])

    def beat():
        _promote(
            layout,
            lambda *a, **k: promote_codex_activity(*a, processes=processes, **k),
        )

    # Act
    opened = _opened(beat, layout["proc"] / "50")
    # Assert
    assert opened == []


@pytest.mark.parametrize("pid", [4001, 4003, 4004, 4009, 4010])
def test_the_way_up_agrees_with_the_whole_tree(tmp_path, pid):
    # Arrange: 4009 is a stranger, 4010 its child.
    proc = _layout(tmp_path)["proc"]
    _process(proc, 4009, 0, 109)
    _process(proc, 4010, 4009, 110)
    tree = {item.pid for item in capture_owned_process_tree(4001, proc_root=proc)}
    # Act
    inside = is_in_owned_tree(_identity(pid, proc_root=proc), 4001, proc_root=proc)
    # Assert
    assert inside == (pid in tree)


def test_a_ring_of_parents_ends(tmp_path):
    # Arrange
    proc = _layout(tmp_path)["proc"]
    _process(proc, 4020, 4021, 120)
    _process(proc, 4021, 4020, 121)
    # Act
    inside = is_in_owned_tree(_identity(4020, proc_root=proc), 4001, proc_root=proc)
    # Assert
    assert inside is False


def test_a_process_that_took_the_number_after_the_list_is_refused(tmp_path):
    # Arrange
    layout = _layout(tmp_path)
    processes = own_processes(proc_root=layout["proc"])
    _process(layout["proc"], 4003, 4002, 999)
    # Act
    with pytest.raises(ValueError) as refused:
        _promote(
            layout,
            lambda *a, **k: promote_codex_activity(*a, processes=processes, **k),
        )
    # Assert
    assert "no exclusive CLI root" in str(refused.value)


def test_a_helper_that_ended_after_the_list_costs_no_beat(tmp_path):
    # Arrange
    layout = _layout(tmp_path)
    processes = own_processes(proc_root=layout["proc"])
    shutil.rmtree(layout["proc"] / "4004")
    beats = []
    # Act
    _promote(
        layout,
        lambda *a, **k: promote_codex_activity(*a, processes=processes, **k),
        lambda *a, **k: beats.append(k),
    )
    # Assert
    assert len(beats) == 1


def _agent(tmp_path, name, instance_id):
    state = tmp_path / name
    state.mkdir()
    (state / "instance_id").write_text(instance_id)
    return {"name": name, "state_dir": state, "config": object()}


@pytest.fixture
def fleet(tmp_path, pg_schema):
    """Three agents with their birth records in a real store."""
    from scitex_agent_container._state.state_store_incarnations import (
        record_incarnation_birth,
    )

    agents = [_agent(tmp_path, f"agent-{n}", f"birth-{n}") for n in range(3)]
    for n in range(3):
        record_incarnation_birth(
            f"birth-{n}",
            agent_id=f"agent-{n}",
            spec_id=None,
            spec_git_sha="0" * 40,
            host=socket.gethostname(),
            compiled_spec_json=json.dumps({"n": n}),
        )
    return agents


def test_a_birth_is_the_record_that_the_store_gives(fleet):
    # Arrange
    from scitex_agent_container._state.state_store_incarnations import get_incarnation

    reads = FleetReads()
    # Act
    reads.start_tick(fleet, dict.fromkeys(["agent-0", "tui-agent-1", "agent-2"], 1))
    # Assert
    assert [reads.birth(f"birth-{n}") for n in range(3)] == [
        get_incarnation(f"birth-{n}") for n in range(3)
    ]


def test_an_agent_that_started_after_the_query_is_found(fleet):
    # Arrange
    reads = FleetReads()
    reads.start_tick(fleet[:1], {"agent-0": 1})
    # Act
    birth = reads.birth("birth-2")
    # Assert
    assert birth["agent_id"] == "agent-2"


def test_an_unreachable_store_is_an_error_of_the_agent_and_not_of_the_tick(tmp_path):
    # Arrange
    was = os.environ.get("SCITEX_STORE_DSN")
    os.environ["SCITEX_STORE_DSN"] = "postgresql://nobody@127.0.0.1:1/none"
    reads = FleetReads()
    # Act
    try:
        reads.start_tick([_agent(tmp_path, "agent", INSTANCE)], {"agent": 1})
    finally:
        os.environ.pop("SCITEX_STORE_DSN")
        if was is not None:
            os.environ["SCITEX_STORE_DSN"] = was
    # Assert
    with pytest.raises(Exception, match="connect"):
        reads.birth(INSTANCE)
