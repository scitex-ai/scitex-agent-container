"""Names, refusals and parts of a text; no window is needed."""

from __future__ import annotations

import os

import pytest

from scitex_agent_container._wake._text import Refused, named, parts_of, text_in

LONG = "".join(f"line {n}: 納期は17時です 🚀\n" for n in range(300))


def refusal(call, *args) -> str:
    with pytest.raises(Refused) as caught:
        call(*args)
    return str(caught.value)


@pytest.mark.parametrize(
    "file, expected",
    [
        ("alpha--1.txt", ("alpha", "1")),
        ("my-agent--mail-5995.v2_a.txt", ("my-agent", "mail-5995.v2_a")),
        ("alpha--a--b.txt", ("alpha", "a--b")),
    ],
)
def test_the_name_holds_agent_and_id(file, expected):
    # Arrange
    # Act
    found = named(file)
    # Assert
    assert found == expected


@pytest.mark.parametrize(
    "file",
    [
        "alpha.txt",
        "--1.txt",
        "alpha--.txt",
        "alpha--1.md",
        "../x--1.txt",
        "-L--1.txt",
        "=alpha--1.txt",
        "al pha--1.txt",
        "alpha--a b.txt",
        "alpha--1.txt\n",
        f"alpha--{'x' * 81}.txt",
    ],
)
def test_another_name_is_refused(file):
    # Arrange
    # Act
    said = refusal(named, file)
    # Assert
    assert said == "the name is not NAME--ID.txt"


def test_a_short_text_is_one_part_with_its_id():
    # Arrange
    # Act
    parts = parts_of("/clear is not a command here", "a1", 1400)
    # Assert
    assert parts == ["(wake a1) /clear is not a command here"]


@pytest.mark.parametrize("most", [200, 201, 1400])
@pytest.mark.parametrize("id_", ["a", "x" * 80])
def test_no_part_is_longer_than_the_limit(most, id_):
    # Arrange
    # Act
    longest = max(len(part.encode()) for part in parts_of(LONG, id_, most))
    # Assert
    assert longest <= most


@pytest.mark.parametrize("most", [200, 201, 1400])
def test_the_parts_together_are_the_whole_text(most):
    # Arrange
    parts = parts_of(LONG, "a1", most)
    # Act
    whole = "".join(part.split(") ", 1)[1] for part in parts)
    # Assert
    assert whole == LONG


def test_the_parts_are_numbered():
    # Arrange
    # Act
    heads = [part.split(") ")[0] for part in parts_of("a" * 400, "a1", 200)]
    # Assert
    assert heads == [
        "(wake a1, part 1 of 3, read all parts first",
        "(wake a1, part 2 of 3",
        "(wake a1, part 3 of 3",
    ]


def test_a_text_at_the_limit_is_read(tmp_path):
    # Arrange
    file = tmp_path / "a"
    file.write_text("x" * 1000)
    # Act
    text = text_in(file, 1000)
    # Assert
    assert text == "x" * 1000


@pytest.mark.parametrize(
    "data, reason",
    [
        (b"x" * 1001, "it is longer than 1000 bytes"),
        (b" \n\t\n", "it is empty"),
        (b"\xff\xfe", "it is not UTF-8 text"),
        (b"a\x1b[201~\rrm", "it holds control characters"),
        (b"a\rb", "it holds control characters"),
        ("a\x9b201~".encode(), "it holds control characters"),
    ],
)
def test_a_text_that_can_never_go_is_refused(tmp_path, data, reason):
    # Arrange
    file = tmp_path / "a"
    file.write_bytes(data)
    # Act
    said = refusal(text_in, file, 1000)
    # Assert
    assert said == reason


def test_a_link_is_not_followed(tmp_path):
    # Arrange
    (tmp_path / "private").write_text("secret words")
    (tmp_path / "a").symlink_to(tmp_path / "private")
    # Act
    said = refusal(text_in, tmp_path / "a", 1000)
    # Assert
    assert said == "it cannot be read (OSError)"


def test_a_pipe_does_not_block(tmp_path):
    # Arrange
    os.mkfifo(tmp_path / "a")
    # Act
    said = refusal(text_in, tmp_path / "a", 1000)
    # Assert
    assert said == "it is not a plain file"
