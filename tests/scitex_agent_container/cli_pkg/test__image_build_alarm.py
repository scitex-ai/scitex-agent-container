"""One message about an image build that fails, and none about one that works."""

from __future__ import annotations

import contextlib
import os
import signal

import pytest

from scitex_agent_container._events import read_events
from scitex_agent_container.cli_pkg._image_build_alarm import BuildStopped, tell_failure


def _build(tmp_path, body, *, command="tell", run=None, tell_lead=None):
    """Run *body* under the alarm; return the messages of both ways."""
    sent = []
    with contextlib.suppress(RuntimeError):
        with tell_failure(
            "image",
            command,
            log=tmp_path / "events.jsonl",
            run=run or (lambda command, text: sent.append((command, text))),
            tell_lead=tell_lead or (lambda text, detail: sent.append(("lead", text))),
        ):
            body()
    return sent


def _fail():
    raise RuntimeError("no space")


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("tell", ("tell", "The build of the image image failed: no space\n")),
        (None, ("lead", "The build of the image image failed: no space")),
    ],
)
def test_a_failure_is_told_once(tmp_path, command, expected):
    # Arrange
    body = _fail
    # Act
    sent = _build(tmp_path, body, command=command)
    # Assert
    assert sent == [expected]


def test_a_good_build_is_not_told(tmp_path):
    # Arrange
    body = int
    # Act
    sent = _build(tmp_path, body)
    # Assert
    assert sent == []


def test_the_end_of_the_time_is_told(tmp_path):
    # Arrange
    def body():
        os.kill(os.getpid(), signal.SIGTERM)

    # Act
    sent = _build(tmp_path, body)
    # Assert
    assert "stopped by signal 15" in sent[0][1]


def test_the_failure_is_in_the_event_log(tmp_path):
    # Arrange
    log = tmp_path / "events.jsonl"
    # Act
    _build(tmp_path, _fail)
    # Assert
    assert [event.verdict for event in read_events(path=log)] == ["build_failed"]


def test_an_alarm_that_fails_does_not_hide_the_error(tmp_path):
    # Arrange
    def run(command, text):
        raise OSError("no such program")

    log = tmp_path / "events.jsonl"
    # Act
    error = pytest.raises(BuildStopped, match="the reason")
    # Assert
    with error, tell_failure("image", "tell", log=log, run=run):
        raise BuildStopped("the reason")
