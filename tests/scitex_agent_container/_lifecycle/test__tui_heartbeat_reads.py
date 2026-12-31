"""One tick over many Codex agents, on an invented ``/proc`` and a real store."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys

import pytest

from scitex_agent_container._lifecycle._tui_heartbeat_loop import _beat_one
from scitex_agent_container._lifecycle._tui_heartbeat_reads import FleetReads
from scitex_agent_container._runners._session_state import write_heartbeat
from scitex_agent_container._runners._tmux._process_group import (
    _identity,
    capture_owned_process_tree,
    is_in_owned_tree,
    own_processes,
    renewed_processes,
)
from scitex_agent_container._state.authoritative_heartbeat import (
    classify_resident_state,
)
from scitex_agent_container._state.registry import Registry
from scitex_agent_container.cli_pkg._helpers._agent_list_discover import (
    _discover_defined_agents,
)
from scitex_agent_container.runtimes._codex_activity import (
    CodexActivityError,
    read_codex_activity,
)
from scitex_agent_container.runtimes._codex_activity_follow import (
    CodexActivityFollower,
    CodexActivityUnfinished,
)
from scitex_agent_container.runtimes._codex_activity_projection import (
    promote_codex_activity,
)

from ..runtimes.test__codex_activity import CHILD, _meta, _row, _turn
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


def _outcome(layout, promote):
    """The error that refused the beat, or None, and the beats written."""
    beats = []
    try:
        _promote(layout, promote, lambda *a, **k: beats.append(k))
    except ValueError as error:
        return error, beats
    return None, beats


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
    _process(layout["proc"], 1, 0, 1, "init")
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
    refused, _ = _outcome(
        layout, lambda *a, **k: promote_codex_activity(*a, processes=processes, **k)
    )
    # Assert
    assert "no exclusive CLI root" in str(refused)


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


def _second_codex(layout):
    """Another Codex on the same terminal, with a session of its own."""
    other = layout["rollout"].with_name(f"rollout-second-{CHILD}.jsonl")
    other.write_text(_meta(CHILD, CHILD))
    process = _process(layout["proc"], 4010, 4002, 110)
    (process / "fd" / "3").symlink_to(other)


def test_a_second_codex_that_started_after_the_list_is_noticed(tmp_path):
    # Arrange
    layout = _layout(tmp_path)
    processes = own_processes(proc_root=layout["proc"])
    _second_codex(layout)
    # Act
    refused, beats = _outcome(
        layout, lambda *a, **k: promote_codex_activity(*a, processes=processes, **k)
    )
    # Assert
    assert (type(refused), beats) == (CodexActivityError, [])


@pytest.mark.parametrize("listed", [True, False])
def test_a_second_codex_that_started_during_the_reading_is_noticed(tmp_path, listed):
    # Arrange
    layout = _layout(tmp_path)
    processes = own_processes(proc_root=layout["proc"]) if listed else None

    def read(*args, **kwargs):
        _second_codex(layout)
        return read_codex_activity(*args, **kwargs)

    # Act
    refused, beats = _outcome(
        layout,
        lambda *a, **k: promote_codex_activity(
            *a, processes=processes, activity_reader=read, **k
        ),
    )
    # Assert
    assert (type(refused), beats) == (CodexActivityError, [])


@pytest.mark.parametrize("opens_a_session", [True, False])
def test_a_codex_whose_parent_ended_during_the_reading_is_not_overlooked(
    tmp_path, opens_a_session
):
    # Arrange: the list has it below 4009, which ends; the kernel hands it to 4002.
    layout = _layout(tmp_path)
    _process(layout["proc"], 4009, 4002, 109, "sh")
    _process(layout["proc"], 4010, 4009, 110)
    processes = own_processes(proc_root=layout["proc"])

    def read(*args, **kwargs):
        shutil.rmtree(layout["proc"] / "4009")
        if opens_a_session:
            _second_codex(layout)
        else:
            _process(layout["proc"], 4010, 4002, 110)
        return read_codex_activity(*args, **kwargs)

    # Act
    refused, beats = _outcome(
        layout,
        lambda *a, **k: promote_codex_activity(
            *a, processes=processes, activity_reader=read, **k
        ),
    )
    # Assert
    assert (type(refused), beats) == (CodexActivityError, [])


def test_an_agent_whose_process_got_a_new_parent_beats_again_next_round(tmp_path):
    # Arrange
    layout = _layout(tmp_path)
    _process(layout["proc"], 4010, 4002, 110, "sleep")  # was below another before
    beats = []
    # Act
    _promote(
        layout,
        lambda *a, **k: promote_codex_activity(
            *a, processes=own_processes(proc_root=layout["proc"]), **k
        ),
        lambda *a, **k: beats.append(k),
    )
    # Assert
    assert len(beats) == 1


def test_a_real_process_whose_parent_ended_has_its_new_parent():
    # Arrange: a shell that ends and leaves a child behind.
    shell = subprocess.Popen(
        ["sh", "-c", "sleep 30 & echo $!; read _"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    child = int(shell.stdout.readline())
    before = own_processes()
    shell.kill()
    shell.wait()
    # Act
    after = renewed_processes(before)
    os.kill(child, signal.SIGTERM)
    # Assert
    parents = [i.parent_pid for i in before + after if i.pid == child]
    assert parents[0] == shell.pid and parents[1] != shell.pid


def _agents(folder, count):
    agents = []
    for n in range(count):
        state = folder / f"a{n}"
        state.mkdir()
        agents.append({"name": f"a{n}", "state_dir": state, "config": _Config()})
    return agents


class _Config:
    """Of a harness that an observer beats for."""

    harness = "claude"
    runtime = "tui"


def _round(reads, agents) -> list[str]:
    """Who got a beat."""
    beats: list[str] = []
    snapshot = {agent["name"]: 1 for agent in agents}
    for agent in reads.start_tick(agents, snapshot):
        _beat_one(
            agent,
            snapshot=snapshot,
            write_fn=lambda state_dir, **_: beats.append(state_dir.name),
            codex_promote_fn=reads.promote_codex,
            birth_reader=reads.birth,
        )
    return beats


@pytest.fixture
def one_unreadable(tmp_path):
    """Three agents; the state folder of the middle one cannot be entered."""
    agents = _agents(tmp_path, 3)
    agents[1]["state_dir"].chmod(0)
    yield agents
    agents[1]["state_dir"].chmod(0o700)


def test_an_unreadable_state_folder_costs_only_its_own_agent_the_beat(one_unreadable):
    # Arrange
    reads = FleetReads()
    # Act
    beats = _round(reads, one_unreadable)
    # Assert
    assert beats == ["a0", "a2"]


def test_an_unreadable_state_folder_is_named_once(one_unreadable, caplog):
    # Arrange
    reads = FleetReads()
    # Act
    with caplog.at_level("WARNING"):
        for _ in range(3):
            _round(reads, one_unreadable)
    # Assert
    assert [r.getMessage().count("'a1'") for r in caplog.records] == [1]


def test_a_damaged_instance_id_stays_out_of_the_query_for_all(tmp_path):
    # Arrange: PostgreSQL refuses a text with a NUL, and with it the whole query.
    agents = _agents(tmp_path, 2)
    (agents[0]["state_dir"] / "instance_id").write_text("bad\0id")
    (agents[1]["state_dir"] / "instance_id").write_text(INSTANCE)
    reads = FleetReads()
    # Act
    reads.start_tick(agents, {"a0": 1, "a1": 1})
    # Assert
    assert list(reads._births) == [INSTANCE]


@pytest.fixture
def one_locked_spec(tmp_path):
    """Three defined agents; the folder of one cannot be entered."""
    root = tmp_path / "agents"
    for name in ("good-1", "locked", "good-2"):
        (root / name).mkdir(parents=True)
        (root / name / "spec.yaml").write_text("kind: Agent\n")
    key = "SCITEX_AGENT_CONTAINER_YAML_DIRS"
    before = os.environ.get(key)
    os.environ[key] = str(root)
    (root / "locked").chmod(0)
    yield root
    (root / "locked").chmod(0o700)
    if before is None:
        del os.environ[key]
    else:
        os.environ[key] = before


def test_one_damaged_spec_folder_hides_no_other_agent(one_locked_spec):
    # Arrange
    healthy = {"good-1", "good-2"}
    # Act
    found = {name for name, _ in _discover_defined_agents()}
    # Assert
    assert healthy <= found


def test_one_damaged_registry_file_hides_no_other_agent(tmp_path):
    # Arrange
    registry = Registry(tmp_path)
    registry.add("good", "spec.yaml", "good")
    (tmp_path / "bad.json").write_bytes(b"\xff\xfe{}")
    # Act
    found = [row["name"] for row in registry.list_all()]
    # Assert
    assert found == ["good"]


class _Fleet:
    """Agents with an own ``/proc`` each, asked as the tick asks them."""

    def __init__(self, folder, count, size, bound):
        self.layouts = {}
        for n in range(count):
            (folder / f"{n}").mkdir()
            layout = self.layouts[f"agent-{n}"] = _layout(folder / f"{n}")
            self.renew(layout, size)
        self.reads = FleetReads(CodexActivityFollower(bound))
        self.agents = [{"name": name} for name in self.layouts]

    def renew(self, layout, size):
        """Another history of ``size``: all of it is new again."""
        noise = _row("response_item", {"type": "message", "content": "x" * 10_000})
        layout["rollout"].write_text(_meta() + noise * (size // len(noise)))

    def tick(self) -> set[str]:
        """The agents that got their beat."""
        done = set()
        for agent in self.reads.start_tick(self.agents, {}):
            layout = self.layouts[agent["name"]]
            self.reads._processes = own_processes(proc_root=layout["proc"])
            try:
                _promote(
                    layout,
                    lambda state, _name, **k: self.reads.promote_codex(
                        state, AGENT, **k
                    ),
                )
            except CodexActivityUnfinished as unfinished:
                # The fixture has one name for all; the tick knows them apart.
                if self.reads._stopped_at == (AGENT, unfinished.alone):
                    self.reads._stopped_at = (agent["name"], unfinished.alone)
            else:
                done.add(agent["name"])
        return done


def test_every_agent_is_reached_though_all_files_are_new_in_every_tick(tmp_path):
    # Arrange: 12 agents of 1 MB, 3 MB for a tick, and all rewritten before each.
    fleet = _Fleet(tmp_path, 12, 1_000_000, 3_000_000)
    reached = set()
    # Act
    for _ in range(12):
        reached |= fleet.tick()
        for layout in fleet.layouts.values():
            fleet.renew(layout, 1_000_000)
    # Assert
    assert reached == set(fleet.layouts)


def test_one_file_beyond_the_bound_does_not_keep_the_others_waiting(tmp_path):
    # Arrange: the first agent alone would use up every tick.
    fleet = _Fleet(tmp_path, 4, 100_000, 1_000_000)
    first = fleet.layouts["agent-0"]
    reached = set()
    # Act
    for _ in range(4):
        fleet.renew(first, 2_000_000)
        reached |= fleet.tick()
    # Assert
    assert reached == {"agent-1", "agent-2", "agent-3"}


def test_all_agents_are_caught_up_after_the_bytes_that_were_new(tmp_path):
    # Arrange: 12 MB new in all, 3 MB for a tick.
    fleet = _Fleet(tmp_path, 12, 1_000_000, 3_000_000)
    # Act: one tick more than 12 / 3, for the records that were cut.
    ticks = [fleet.tick() for _ in range(6)]
    # Assert
    assert ticks[-1] == set(fleet.layouts)


@pytest.fixture
def large(tmp_path):
    """An agent whose turn ended at second 14, with a history of 70 MB."""
    layout = _layout(tmp_path)
    noise = _row("response_item", {"type": "message", "content": "x" * 1_000_000})
    with layout["rollout"].open("a") as file:
        file.writelines([noise] * 70)
    yield layout
    layout["rollout"].unlink()


def _beats(layout, times, between=lambda: None):
    """What stands in ``heartbeat.json`` after each round."""
    follower, seen = CodexActivityFollower(), []
    for now in times:
        follower.start_round()
        try:
            _promote(
                layout,
                lambda *a, **k: promote_codex_activity(
                    *a, activity_reader=follower.read, **{**k, "now_fn": lambda: now}
                ),
                write_heartbeat,
            )
        except ValueError as exc:
            seen.append(str(exc))
        else:
            seen.append(json.loads((layout["state"] / "heartbeat.json").read_text()))
        between()
    return seen


def test_a_large_agent_that_stands_still_beats_and_reads_as_idle(large):
    # Arrange
    layout = large
    # Act
    beats = _beats(layout, [1000, 2000])
    # Assert: seen again, at rest, and nothing done since second 14.
    assert [
        (b["ts"], b["state"], b["authoritative_heartbeat"]["state"], b["progress_at"])
        for b in beats
    ] == [(1000, "ready", "idle", 14), (2000, "ready", "idle", 14)]


def test_a_large_agent_that_stands_still_is_not_working(large):
    # Arrange
    beats = _beats(large, [1000, 1100])
    # Act
    verdict = classify_resident_state(
        [b["authoritative_heartbeat"] for b in beats], now=1101
    )
    # Assert
    assert verdict == "dead"


def test_a_large_agent_that_works_shows_its_new_progress(large):
    # Arrange
    def work():
        with large["rollout"].open("a") as file:
            file.write(_turn("task_started", "turn-2", 1500))

    # Act
    beats = _beats(large, [1000, 2000], work)
    # Assert
    assert [b["progress_at"] for b in beats] == [14, 1500]


def test_a_large_agent_whose_process_has_ended_beats_no_more(large):
    # Arrange
    def end():
        shutil.rmtree(large["proc"] / "4003", ignore_errors=True)

    # Act
    beats = _beats(large, [1000, 2000], end)
    # Assert
    assert (beats[0]["ts"], beats[1]) == (
        1000,
        "native owned tree has no exclusive CLI root rollout",
    )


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
