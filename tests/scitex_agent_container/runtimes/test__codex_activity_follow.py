"""A followed rollout gives the answer of a full replay and reads only what is new."""

import os
import random
from pathlib import Path

import pytest

from scitex_agent_container.runtimes._codex_activity import (
    CodexActivityError,
    read_codex_activity,
)
from scitex_agent_container.runtimes._codex_activity_follow import (
    MAX_RECORD_BYTES,
    CodexActivityFollower,
)

from .test__codex_activity import CHILD, THREAD, _meta, _row, _tool, _turn

#: The most that one look reads again: two blocks.
COMPARED = 2 * 256 * 1024
SEPARATORS = _row("response_item", {"type": "message", "content": "a#b"}).replace(
    "#", "\u2028\u2029\u0085"
)
NOISE = _row("response_item", {"type": "message", "content": "x" * 1000})


def _ask(read, path, *, thread=THREAD, now=100):
    """The observation, or why there is none."""
    found = path.stat()
    try:
        return read(
            path,
            expected_thread_id=thread,
            observed_at=now,
            expected_file_identity=(found.st_dev, found.st_ino),
        )
    except CodexActivityError as exc:
        return str(exc)


def _append(path, *lines):
    with path.open("a", encoding="utf-8") as file:
        file.writelines(lines)


def _bytes_read_by(action) -> int:
    """What this process really got from ``read`` calls, as the kernel counts."""

    def counted():
        return int(Path("/proc/self/io").read_text().split()[1])

    before = counted()
    nothing = counted() - before
    before = counted()
    action()
    return counted() - before - nothing


@pytest.fixture
def followed(tmp_path):
    """A rollout of 2 MB that a follower has read once."""
    path = tmp_path / "rollout.jsonl"
    path.write_text(
        _meta() + _turn("task_started") + NOISE * 2000 + _tool("function_call")
    )
    follower = CodexActivityFollower()
    _ask(follower.read, path)
    follower.start_round()
    return path, follower


def _history(seed: int) -> list[str]:
    """An invented history; some are damaged, as real ones can be."""
    pick = random.Random(seed)
    lines, now, turn, call = [_meta()], 11, 0, 0
    if seed % 4 == 0:  # begun in the middle
        lines += [_turn("task_complete", f"early-{n}", now) for n in range(3)]
    for _ in range(60):
        now += pick.choice([0, 0, 1])
        kind = pick.randrange(8)
        if kind == 0:
            turn += 1
            lines.append(_turn("task_started", f"turn-{turn}", now))
        elif kind == 1 and turn:
            end = pick.choice(["task_complete", "turn_aborted"])
            error = pick.choice([{}, {"error": {"message": "invented"}}])
            lines.append(_turn(end, f"turn-{turn}", now, **error))
            turn += 1
            lines.append(_turn("task_started", f"turn-{turn}", now))
        elif kind == 2:
            call += 1
            lines.append(_tool("function_call", f"call-{call}", now))
        elif kind == 3 and call:
            lines.append(_tool("function_call_output", f"call-{call}", now))
        elif kind == 4:
            lines.append(_tool("custom_tool_call", f"custom-{now}", now))
        elif kind == 5:
            lines.append(pick.choice(lines[1:] or lines))  # said twice
        elif kind == 6:
            lines.append(_tool("function_call", "foreign", now, thread_id=CHILD))
        else:
            lines.append(pick.choice([NOISE, SEPARATORS]))
    if seed % 3 == 0:
        damage = [
            "not JSON\n",
            "[]\n",
            _meta(CHILD),
            _tool("function_call_output", "unknown", now),
            _turn("task_started", "turn-late", 95),
            _tool("function_call", "call-early", 1),
            _row("event_msg", {"type": 5}),
            _turn("task_complete", "never-started", now),
        ]
        lines.insert(pick.randrange(len(lines)), pick.choice(damage))
    return lines


@pytest.mark.parametrize("seed", range(60))
def test_every_step_gives_what_a_full_replay_gives(tmp_path, seed):
    # Arrange: a file that grows by pieces, also in the middle of a record.
    text = "".join(_history(seed))
    pick = random.Random(seed)
    path = tmp_path / "rollout.jsonl"
    path.write_text("")
    follower = CodexActivityFollower()
    old, new = [], []
    # Act
    for now in range(90, 100):  # the late record becomes good on the way
        cut = pick.randrange(len(text) // 4) if now < 98 else len(text)
        _append(path, text[:cut])
        text = text[cut:]
        old.append(_ask(read_codex_activity, path, now=now))
        new.append(_ask(follower.read, path, now=now))
        follower.start_round()
    # Assert
    assert new == old


def test_a_second_look_reads_only_what_is_new(followed):
    # Arrange
    path, follower = followed
    _append(path, _tool("function_call_output", timestamp=13))
    # Act
    count = _bytes_read_by(lambda: _ask(follower.read, path))
    # Assert: the new record and the two blocks that are compared, of 2 MB.
    assert 0 < count < COMPARED + 1000


def test_a_look_at_an_unchanged_file_reads_almost_nothing(followed):
    # Arrange
    path, follower = followed
    # Act
    count = _bytes_read_by(lambda: [_ask(follower.read, path) for _ in range(10)])
    # Assert
    assert count <= 10 * COMPARED


def test_a_round_reads_no_more_than_its_bound(tmp_path):
    # Arrange: ten new histories of 1 MB, and a bound of 2 MB for all.
    paths = [tmp_path / f"{n}.jsonl" for n in range(10)]
    for path in paths:
        path.write_text(_meta() + NOISE * 1000)
    follower = CodexActivityFollower(bytes_per_round=2_000_000)
    # Act
    count = _bytes_read_by(lambda: [_ask(follower.read, path) for path in paths])
    # Assert: and one buffer for each file that was begun.
    assert count < 2_000_000 + 3 * 256 * 1024


def test_all_new_histories_are_read_after_some_rounds(tmp_path):
    # Arrange
    paths = [tmp_path / f"{n}.jsonl" for n in range(10)]
    for path in paths:
        path.write_text(_meta() + _turn("task_started") + NOISE * 1000)
    follower = CodexActivityFollower(bytes_per_round=2_000_000)
    # Act
    for _ in range(6):
        follower.start_round()
        seen = [_ask(follower.read, path) for path in paths]
    # Assert
    assert seen == [_ask(read_codex_activity, path) for path in paths]


def test_an_unfinished_history_gives_no_answer(tmp_path):
    # Arrange
    path = tmp_path / "rollout.jsonl"
    path.write_text(_meta() + _turn("task_started") + NOISE * 1000)
    # Act
    seen = _ask(CodexActivityFollower(bytes_per_round=100_000).read, path)
    # Assert
    assert "still being read" in seen


def _another_file(path):
    new = path.with_name("new")
    new.write_text(_meta() + _turn("task_started", "turn-9"))
    new.replace(path)


def _emptied(path):
    path.write_text(_meta() + _turn("task_started", "turn-9"))


def _emptied_and_longer(path):
    path.write_text(_meta() + _tool("function_call", "call-9") + NOISE * 3000)


def _another_kind(path):
    """The one tool call becomes something else of the same length."""
    data = path.read_bytes()
    with path.open("r+b") as file:
        file.seek(data.rindex(b'"function_call"'))
        file.write(b'"function_kall"')


def _middle_and_longer(path):
    _another_kind(path)
    _append(path, NOISE)


def _middle_moved_and_longer(path):
    text = path.read_text()
    text = text.replace(NOISE, _turn("task_started", "turn-9") + NOISE, 1)
    path.write_text(text + NOISE)


def _other_text_of_the_same_size(path):
    text = path.read_text().replace('"function_call"', '"function_kall"')
    was = path.stat()
    path.write_text(text)
    os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns + 1))


@pytest.mark.parametrize(
    "change",
    [
        _another_file,
        _emptied,
        _emptied_and_longer,
        _other_text_of_the_same_size,
        _middle_moved_and_longer,
    ],
)
def test_a_replaced_or_rewritten_file_is_read_from_its_start(followed, change):
    # Arrange
    path, follower = followed
    # Act
    change(path)
    # Assert
    assert _ask(follower.read, path) == _ask(read_codex_activity, path)


@pytest.mark.parametrize("before", [0, 150, 3000], ids=["short", "a block", "3 MB"])
def test_a_refused_history_that_was_mended_is_read_at_the_next_look(tmp_path, before):
    # Arrange: a damaged line, seen once, then a good one of the same length.
    path = tmp_path / "rollout.jsonl"
    good = _turn("task_started", timestamp=12)
    bad = "#" * (len(good) - 1) + "\n"
    path.write_text(_meta() + NOISE * before + bad + NOISE * 600)
    follower = CodexActivityFollower()
    refused = _ask(follower.read, path)
    with path.open("r+b") as file:
        file.seek(len(_meta() + NOISE * before))
        file.write(good.encode())
    _append(path, _tool("function_call", timestamp=13))
    # Act
    seen = _ask(follower.read, path)
    # Assert
    assert "malformed" in refused and seen == _ask(read_codex_activity, path)


def test_a_mended_long_record_is_read_anew_in_the_end(tmp_path):
    # Arrange: 2 MB in one line, mended in its middle: no block seen at every look.
    path = tmp_path / "rollout.jsonl"
    line = _row("response_item", {"type": "message", "content": "x" * 2_000_000})
    path.write_text(_meta() + line[:1_000_000] + '"' + line[1_000_001:])
    follower = CodexActivityFollower()
    refused = _ask(follower.read, path)
    with path.open("r+b") as file:
        file.seek(len(_meta()) + 1_000_000)
        file.write(b"x")
    # Act
    for _ in range(path.stat().st_size // (COMPARED // 2) + 1):
        _append(path, NOISE)
        seen = _ask(follower.read, path)
    # Assert
    assert "malformed" in refused and seen == _ask(read_codex_activity, path)


@pytest.fixture
def small(tmp_path):
    """400 KB with a tool call in its middle, read once."""
    path = tmp_path / "small.jsonl"
    path.write_text(_meta() + NOISE * 150 + _tool("function_call") + NOISE * 150)
    follower = CodexActivityFollower()
    _ask(follower.read, path)
    return path, follower


def test_a_small_file_rewritten_in_its_middle_and_longer_is_read_anew(small):
    # Arrange
    path, follower = small
    # Act
    _middle_and_longer(path)
    # Assert
    assert _ask(follower.read, path) == _ask(read_codex_activity, path)


def test_a_change_in_any_block_is_noticed_after_as_many_looks_as_blocks(tmp_path):
    # Arrange: 4 MB, the change in the second MB, and it grows at every look.
    path = tmp_path / "rollout.jsonl"
    path.write_text(_meta() + NOISE * 1000 + _tool("function_call") + NOISE * 3000)
    follower = CodexActivityFollower()
    _ask(follower.read, path)
    _another_kind(path)
    # Act
    for _ in range(path.stat().st_size // (COMPARED // 2) + 1):
        _append(path, NOISE)
        seen = _ask(follower.read, path)
    # Assert
    assert seen == _ask(read_codex_activity, path)


def test_a_new_follower_gives_the_same_after_a_restart(followed):
    # Arrange
    path, follower = followed
    _append(path, _tool("function_call_output", timestamp=13))
    # Act
    restarted = _ask(CodexActivityFollower().read, path)
    # Assert
    assert restarted == _ask(follower.read, path)


def test_a_new_agent_beside_a_known_one_is_answered(followed, tmp_path):
    # Arrange
    _path, follower = followed
    path = tmp_path / "new-agent.jsonl"
    path.write_text(_meta(CHILD) + _turn("task_started"))
    # Act
    seen = _ask(follower.read, path, thread=CHILD)
    # Assert
    assert (seen.thread_id, seen.turns_accepted) == (CHILD, 1)


def test_a_history_that_is_refused_for_good_is_not_read_again(followed):
    # Arrange
    path, follower = followed
    _append(path, "not JSON\n", NOISE * 1000)
    _ask(follower.read, path)
    # Act
    count = _bytes_read_by(lambda: _ask(follower.read, path))
    # Assert
    assert count <= COMPARED


@pytest.fixture
def large(tmp_path):
    """A rollout beyond what the full replay reads: 70 MB."""
    path = tmp_path / "large.jsonl"
    noise = _row("response_item", {"type": "message", "content": "x" * 1_000_000})
    path.write_text(_meta() + _turn("task_started"))
    _append(path, *[noise] * 70, _turn("task_complete", timestamp=20))
    return path


def test_the_full_replay_still_refuses_a_large_file(large):
    # Arrange
    path = large
    # Act
    seen = _ask(read_codex_activity, path)
    # Assert
    assert "exceeds bounded replay" in seen


def test_a_large_file_is_followed(large):
    # Arrange
    path = large
    # Act
    seen = _ask(CodexActivityFollower().read, path)
    # Assert
    assert (seen.turns_completed, seen.activity_at) == (1, 20)


def test_a_large_file_is_read_in_rounds_of_the_bound(large):
    # Arrange
    follower = CodexActivityFollower(bytes_per_round=30_000_000)
    counts = []
    # Act
    for _ in range(4):
        follower.start_round()
        counts.append(_bytes_read_by(lambda: _ask(follower.read, large)))
    # Assert: three rounds to catch up, then nothing is new.
    assert (
        max(counts[:3]) < 30_000_000 + 512 * 1024 + COMPARED and counts[3] <= COMPARED
    )


def test_a_record_without_an_end_is_refused_and_not_read_for_ever(followed):
    # Arrange: 65 MiB of zeros, as a broken disk can leave them.
    path, follower = followed
    os.truncate(path, path.stat().st_size + MAX_RECORD_BYTES + 1024 * 1024)
    _ask(follower.read, path)
    # Act
    count = _bytes_read_by(lambda: _ask(follower.read, path))
    # Assert
    assert count <= COMPARED * 3 // 2  # and the block where the record begins


def test_what_nobody_asks_for_is_forgotten(followed):
    # Arrange
    path, follower = followed
    for _ in range(20):
        follower.start_round()
    # Act
    count = _bytes_read_by(lambda: _ask(follower.read, path))
    # Assert
    assert count > 2_000_000
