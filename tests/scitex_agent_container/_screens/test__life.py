"""The last traces of a session: its own transcript and its status files."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scitex_agent_container._screens._life import (
    Life,
    agent_homes,
    entries_from_end,
    last_entry,
    longest_stretch,
)

#: In the past: an entry is never younger than its file.
T0 = 1_700_000_000.0


def entry(at: float, kind: str = "assistant", **more) -> str:
    stamp = datetime.fromtimestamp(at, timezone.utc).isoformat()
    return json.dumps({"type": kind, "timestamp": stamp.replace("+00:00", "Z"), **more})


def write(path: Path, *lines: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return path


def note(home: Path, pid: int, started: str, conversation: str) -> None:
    """The file in which Claude Code notes the conversation of a process."""
    noted = {"pid": pid, "procStart": started, "sessionId": conversation}
    write(home / ".claude" / "sessions" / f"{pid}.json", json.dumps(noted))


def start_of(pid: int) -> str:
    return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]


@pytest.fixture
def pane():
    """A shell, as tmux starts it, with a program below it: ``(shell, program)``."""
    shell = subprocess.Popen(
        ["bash", "-c", "sleep 60 & echo $!; wait"], stdout=subprocess.PIPE, text=True
    )
    program = int(shell.stdout.readline())
    yield shell.pid, program
    subprocess.run(["kill", str(program), str(shell.pid)])
    shell.wait()
    shell.stdout.close()


def test_two_sessions_in_one_folder_keep_their_own_transcript(tmp_path, pane):
    # Arrange
    shell, program = pane
    folder = tmp_path / ".claude" / "projects" / "shared"
    note(tmp_path, program, start_of(program), "mine")
    write(folder / "mine.jsonl", entry(T0))
    write(folder / "other.jsonl", entry(T0 + 500))
    # Act
    signs = Life(home=tmp_path).signs("cc-a", shell)
    # Assert
    assert signs.transcript == T0


def test_a_working_subagent_is_a_sign_of_life(tmp_path, pane):
    # Arrange
    shell, program = pane
    folder = tmp_path / ".claude" / "projects" / "shared"
    note(tmp_path, program, start_of(program), "mine")
    write(folder / "mine.jsonl", entry(T0))
    write(folder / "mine" / "subagents" / "agent-1.jsonl", entry(T0 + 60))
    # Act
    signs = Life(home=tmp_path).signs("cc-a", shell)
    # Assert
    assert signs.transcript == T0 + 60


@pytest.mark.parametrize(
    ("started", "conversation"),
    [
        pytest.param("1", "mine", id="note of an older process"),
        pytest.param("", "gone", id="no such transcript"),
    ],
)
def test_a_broken_chain_means_transcript_unknown(tmp_path, pane, started, conversation):
    # Arrange
    shell, program = pane
    note(tmp_path, program, started or start_of(program), conversation)
    write(tmp_path / ".claude" / "projects" / "shared" / "mine.jsonl", entry(T0))
    # Act
    signs = Life(home=tmp_path).signs("cc-a", shell)
    # Assert
    assert signs.transcript is None


def test_two_programs_side_by_side_are_not_guessed_between(tmp_path):
    # Arrange
    shell = subprocess.Popen(
        ["bash", "-c", "sleep 60 & a=$!; sleep 60 & echo $a $!; wait"],
        stdout=subprocess.PIPE,
        text=True,
    )
    programs = [int(pid) for pid in shell.stdout.readline().split()]
    for pid in programs:
        note(tmp_path, pid, start_of(pid), "mine")
    write(tmp_path / ".claude" / "projects" / "shared" / "mine.jsonl", entry(T0))
    # Act
    signs = Life(home=tmp_path).signs("cc-a", shell.pid)
    subprocess.run(["kill", *map(str, programs), str(shell.pid)])
    shell.communicate()
    # Assert
    assert signs.transcript is None


def test_an_agent_in_a_container_is_found_in_its_own_home(tmp_path):
    # Arrange
    proc, home = tmp_path / "proc", tmp_path / "container-home"
    fields = " ".join(["S", "7", *["0"] * 17, "4711"])
    write(proc / "70" / "stat", f"70 (my (odd) name) {fields}")
    write(proc / "70" / "status", "Name:\tclaude", "NSpid:\t70\t15")
    note(home, 15, "4711", "mine")
    write(home / ".claude" / "projects" / "work" / "mine.jsonl", entry(T0))
    life = Life(proc=proc, home=tmp_path, homes_of=lambda session: [home])
    # Act
    signs = life.signs("agent", 7)
    # Assert
    assert signs.transcript == T0


def test_a_touched_file_with_notes_is_no_sign_of_life(tmp_path):
    # Arrange
    file = write(
        tmp_path / "mine.jsonl",
        entry(T0),
        entry(T0 + 900, "pr-link"),
        json.dumps({"type": "mode"}),
    )
    os.utime(file, (T0 + 999, T0 + 999))
    # Act
    at = last_entry(file)
    # Assert
    assert at == T0


def test_an_entry_far_before_the_end_is_found(tmp_path):
    # Arrange
    file = write(
        tmp_path / "mine.jsonl",
        entry(T0),
        json.dumps({"type": "api-request-blob", "blob": "x" * 700_000}),
    )
    # Act
    at = last_entry(file)
    # Assert
    assert at == T0


def test_a_half_written_last_line_is_skipped(tmp_path):
    # Arrange
    file = write(tmp_path / "mine.jsonl", entry(T0), entry(T0 + 5)[:-9])
    # Act
    at = last_entry(file)
    # Assert
    assert at == T0


_RESULT = {"message": {"content": [{"type": "tool_result", "content": "done"}]}}


@pytest.mark.parametrize(
    ("entries", "seconds"),
    [
        ([], 0),
        ([(10, "user", {}), (70, "assistant", {})], 60),
        # Two short turns with a pause between them.
        ([(10, "user", {}), (70, "assistant", {}), (900, "user", {})], 60),
        # A command that ran for ten minutes, also when it began before.
        ([(10, "assistant", {}), (610, "user", _RESULT)], 610),
        # A prompt in the middle of the work does not end it.
        ([(10, "user", {}), (300, "assistant", {}), (320, "user", {})], 310),
    ],
)
def test_the_longest_work_in_one_go(tmp_path, entries, seconds):
    # Arrange
    before = [entry(T0 - 5000, "user"), entry(T0 - 1)]
    after = [entry(T0 + at, kind, **more) for at, kind, more in entries]
    file = write(tmp_path / "mine.jsonl", *before, *after)
    # Act
    stretch = longest_stretch(file, T0)
    # Assert
    assert stretch == seconds


def test_work_of_a_subagent_counts(tmp_path, pane):
    # Arrange
    shell, program = pane
    folder = tmp_path / ".claude" / "projects" / "shared"
    note(tmp_path, program, start_of(program), "mine")
    write(folder / "mine.jsonl", entry(T0))
    helper = folder / "mine" / "subagents" / "agent-1.jsonl"
    write(helper, entry(T0 + 60, "user"), entry(T0 + 660))
    # Act
    worked = Life(home=tmp_path).worked_since("cc-a", shell, T0 + 1)
    # Assert
    assert worked == 600


def test_a_program_without_a_terminal_is_not_in_front(tmp_path):
    # Arrange
    alone = subprocess.Popen(["sleep", "60"], start_new_session=True)
    note(tmp_path, alone.pid, start_of(alone.pid), "mine")
    # Act
    front = Life(home=tmp_path).in_front("cc-a", alone.pid)
    alone.kill()
    alone.wait()
    # Assert
    assert front is False


def test_the_newest_of_several_status_files_counts(tmp_path):
    # Arrange
    for folder, at in (("one", T0), ("two", T0 + 60)):
        file = write(tmp_path / folder / "cc-a.md", "fine")
        os.utime(file, (at, at))
    patterns = [str(tmp_path / name / "{name}.md") for name in ("one", "two", "none")]
    # Act
    signs = Life(patterns, home=tmp_path).signs("cc-a", None)
    # Assert
    assert signs.newest == T0 + 60


def test_an_unknown_agent_has_no_home():
    # Arrange
    name = f"nobody-{time.time_ns()}"
    # Act
    homes = agent_homes(name)
    # Assert
    assert homes == []


def test_a_long_transcript_is_read_backwards_without_a_gap(tmp_path):
    # Arrange
    rows = [json.dumps({"n": n, "text": "x" * 1000}) for n in range(600)]
    file = write(tmp_path / "long.jsonl", *rows)
    # Act
    seen = [entry["n"] for entry in entries_from_end(file, b'"n"')]
    # Assert
    assert seen == list(range(599, -1, -1))
