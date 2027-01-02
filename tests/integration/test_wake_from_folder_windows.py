"""Texts from a wake folder into windows of a tmux server that belongs to the test.

The windows run a small program with the input box of Claude Code or of Codex. Every
part is real: files, tmux, terminal. The default tmux server is never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from scitex_agent_container._screens import Screens
from scitex_agent_container._wake import Settings, wake_from_folders
from scitex_agent_container._wake._selftest import stand_in
from scitex_agent_container._wake._window import why_not_now

LONG = "".join(f"line {n}: 納期は17時です\n" for n in range(120)) + "END"
KINDS = pytest.mark.parametrize("kind", ["claude", "codex"])
UNSENT = "the input box already holds text that somebody has not sent"


class Agent:
    """One stand-in window with a wake folder of its own."""

    def __init__(self, home: Path, screens: Screens):
        self.home, self.screens = home, screens
        self.folder = home / "wake"
        self.folder.mkdir(mode=0o700)

    def drop(self, text: str, id_: str = "1") -> Path:
        file = self.folder / f"alpha--{id_}.txt"
        file.write_text(text)
        os.utime(file, (time.time() - 60,) * 2)
        return file

    def run(self, **limits):
        settings = Settings((self.folder,), **limits)
        return wake_from_folders(settings, self.screens, apply=True)[0]

    @property
    def sent(self) -> list[str]:
        file = self.home / "sent"
        rows = file.read_text().splitlines() if file.exists() else []
        return [json.loads(row) for row in rows]

    @property
    def whole(self) -> str:
        return "".join(part.split(") ", 1)[1] for part in self.sent)

    def key(self, *keys: str) -> None:
        self.screens._tmux("send-keys", "-t", "=alpha:", *keys)

    def until_free(self) -> None:
        end = time.monotonic() + 20
        while why := why_not_now(self.screens, "alpha"):
            assert time.monotonic() < end, why
            time.sleep(0.05)

    def until_shown(self, words: str) -> None:
        end = time.monotonic() + 20
        while words not in self.screens.read("alpha").text:
            assert time.monotonic() < end, f"the window does not show {words!r}"
            time.sleep(0.05)


@pytest.fixture
def agent(kind, tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    with stand_in(kind, tmp_path, "alpha") as screens:
        agent = Agent(tmp_path, screens)
        agent.until_free()
        yield agent


@KINDS
def test_a_text_is_taken_by_the_window(agent):
    # Arrange
    agent.drop("/srv/report is ready.\n\nPlease read it.")
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, agent.sent) == (
        "delivered",
        ["(wake 1) /srv/report is ready.\n\nPlease read it."],
    )


@KINDS
def test_a_long_text_arrives_whole(agent):
    # Arrange
    agent.drop(LONG)
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, outcome.parts > 2, agent.whole) == ("delivered", True, LONG)


@KINDS
def test_a_long_text_arrives_whole_while_the_agent_works(agent):
    # Arrange
    agent.drop(LONG)
    (agent.home / "busy").touch()
    agent.key("x", "Enter")  # any key makes it draw itself anew
    agent.until_shown("(12s")
    agent.until_free()
    (agent.home / "sent").unlink()
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, outcome.parts > 2, agent.whole) == ("delivered", True, LONG)


@KINDS
def test_the_receipt_is_the_renamed_file(agent):
    # Arrange
    agent.drop("words")
    # Act
    agent.run()
    # Assert
    assert [file.name for file in agent.folder.iterdir()] == ["alpha--1.txt.delivered"]


@KINDS
def test_the_unsent_text_of_a_person_is_left_alone(agent):
    # Arrange
    agent.key("-l", "half a thought")
    agent.until_shown("half a thought")
    agent.drop("words")
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, outcome.reason, agent.sent) == ("retry", UNSENT, [])


@KINDS
def test_the_next_run_delivers_what_was_refused(agent):
    # Arrange
    agent.key("-l", "half a thought")
    agent.until_shown("half a thought")
    agent.drop("words")
    agent.run()
    agent.key("Enter")
    agent.until_free()
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, outcome.tries) == ("delivered", 2)


@KINDS
def test_a_window_that_ignores_enter_is_no_delivery(agent):
    # Arrange
    (agent.home / "deaf").touch()
    agent.drop("words")
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, outcome.reason) == (
        "retry",
        "it was typed but not taken, and may still stand in the input box",
    )


@KINDS
def test_parts_that_the_agent_has_are_not_typed_again(agent):
    # Arrange
    file = agent.drop(LONG)
    (agent.home / "deaf").touch()
    agent.run()  # the first part stands in the box
    state = file.with_name(f"{file.name}.state")
    known = json.loads(state.read_text())
    state.write_text(json.dumps({**known, "parts_done": 1}))
    (agent.home / "deaf").unlink()
    agent.key("Enter")  # a person sends it
    agent.until_shown("(wake 1, part 1")
    # Act
    agent.run()
    # Assert
    assert agent.whole == LONG


@KINDS
def test_nothing_is_typed_while_somebody_scrolls(agent):
    # Arrange
    agent.drop("words")
    agent.screens._tmux("copy-mode", "-t", "=alpha:")
    # Act
    outcome = agent.run()
    # Assert
    assert (outcome.result, outcome.reason) == (
        "retry",
        "somebody scrolls in the window",
    )
