"""A message to a Claude Code pane in the middle of a turn.

The frames are the ones captured on 2026-12-23 from a real agent.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from scitex_agent_container._runners._tmux._unscrolled import NotTyped
from scitex_agent_container.runtimes._tui_queue import (
    holds_only,
    input_box,
    is_mid_turn,
    queue_turn_in_pane,
    why_not_queueable,
)
from scitex_agent_container.runtimes._tui_turn_bridge import _build_on_turn

_RULE = "─" * 50
_FOOTER = (
    "  agent@host | Opus 5.6 | ctx:14%\n  ⏵⏵ bypass permissions on (shift+tab to cycle)"
)
_WORKING = "● Sleeping six seconds · 3s\n✶ Razzmatazzing… (6s · ↓ 89 tokens)\n"
_SHORT = "The deadline moved to 17:00."


def _pane(box: str, *, above: str = _WORKING, top: str = _RULE) -> str:
    return f"{above}{top}\n{box}\n{_RULE}\n{_FOOTER}\n"


_BUSY = _pane("❯ ")
_WAITING = _pane("❯ Press up to edit queued messages")
_LONG_TYPED = _pane(
    "  00000000000000\n  end of a long message", top="─── ↑ 3 more " + _RULE
)
_QUESTION = f"{_WORKING}Do you want to proceed?\n❯ 1. Yes\n  2. No\n"


class _Claude:
    """A pane that behaves like Claude Code during a turn."""

    def __init__(
        self,
        *,
        dropped_enters=0,
        typed=None,
        after_typing=None,
        pasting=0,
        after_enter="❯ Press up to edit queued messages",
        scrolls_at="",
    ):
        self.after_enter = after_enter
        self.scrolls_at = scrolls_at
        self.pasting = pasting
        self.box = "❯ "
        self.typed = typed
        self.after_typing = after_typing
        self.dropped_enters = dropped_enters
        self.keys: list[str] = []
        self.looks_since_typing = None

    def capture_content(self, _name):
        if self.looks_since_typing is not None:
            self.looks_since_typing += 1
            if self.after_typing and self.looks_since_typing > 1:
                return self.after_typing
            if self.looks_since_typing <= self.pasting:
                return _pane(self.box).replace(_FOOTER, "  Pasting text…")
        return self.box if self.box.startswith("●") else _pane(self.box)

    def paste_unless_scrolled(self, _name, text):
        if self.scrolls_at == "paste":
            raise NotTyped("somebody scrolls")
        self.looks_since_typing = 0
        self.box = self.typed or f"❯ {text}"

    def press_unless_scrolled(self, _name, key):
        if self.scrolls_at == key:
            raise NotTyped("somebody scrolls")
        self.keys.append(key)
        if self.dropped_enters:
            self.dropped_enters -= 1
            return
        self.box = self.after_enter


def _queue(mux, text=_SHORT):
    return queue_turn_in_pane(
        mux,
        "agent",
        text,
        poll_s=0.5,
        step_timeout_s=1.5,
        paste_timeout_s=5.0,
        sleep_fn=lambda _s: None,
    )


@pytest.mark.parametrize(
    ("pane", "expected"),
    [
        (_BUSY, ""),
        (_WAITING, ""),
        (_pane(f"❯ {_SHORT}"), _SHORT),
        (_LONG_TYPED, "00000000000000 end of a long message"),
        (_QUESTION, None),
        ("", None),
    ],
    ids=["empty", "others-waiting", "typed", "long-typed", "question", "no-screen"],
)
def test_reads_the_input_box(pane, expected):
    # Arrange
    screen = pane
    # Act
    box = input_box(screen)
    # Assert
    assert box == expected


def test_a_working_agent_takes_the_message():
    # Arrange
    mux = _Claude()
    # Act
    receipt = _queue(mux)
    # Assert
    assert (receipt.status, mux.keys) == ("queued", ["Enter"])


def test_waits_until_a_large_paste_is_taken_in():
    # Arrange
    mux = _Claude(typed="❯ [Pasted text #1 +32 lines]", pasting=6)
    # Act
    receipt = _queue(mux)
    # Assert
    assert (receipt.status, mux.keys) == ("queued", ["Enter"])


def test_a_dropped_enter_is_repeated():
    # Arrange
    mux = _Claude(dropped_enters=1)
    # Act
    receipt = _queue(mux)
    # Assert
    assert (receipt.status, mux.keys) == ("queued", ["Enter", "Enter"])


def test_a_message_that_stays_in_the_box_is_not_delivered():
    # Arrange
    mux = _Claude(dropped_enters=99)
    # Act
    receipt = _queue(mux)
    # Assert
    assert receipt is None


def test_no_enter_into_a_question_that_popped_up():
    # Arrange
    mux = _Claude(after_typing=_QUESTION)
    # Act
    _queue(mux)
    # Assert
    assert mux.keys == []


@pytest.mark.parametrize(
    ("box", "top"),
    [
        ("❯ The deadline moved to 17:00.", _RULE),
        ("❯ The deadline mo\n  ved to 17:00.", _RULE),
        ("  moved to 17:00.", "─── ↑ 3 more " + _RULE),
        ("❯ [Pasted text #3]", _RULE),
        ("❯ [Pasted text #1 +3 lines]", _RULE),
        ("❯ The [...Truncated text #1 +9 lines...] 17:00.", _RULE),
    ],
)
def test_our_own_message_is_recognised(box, top):
    # Arrange
    pane = _pane(box, top=top)
    # Act
    ours = holds_only(pane, _SHORT)
    # Assert
    assert ours is True


@pytest.mark.parametrize(
    ("box", "top"),
    [
        ("❯ ", _RULE),
        ("❯ no The deadline moved to 17:00.", _RULE),
        ("❯ The deadline moved to 17:00. no", _RULE),
        ("❯ The deadline moved", _RULE),
        ("  moved to 17:00. no", "─── ↑ 3 more " + _RULE),
        ("❯ no [Pasted text #1 +3 lines]", _RULE),
        ("❯ [Pasted text #1] [Pasted text #2 +3 lines]", _RULE),
    ],
)
def test_text_of_somebody_else_is_recognised(box, top):
    # Arrange
    pane = _pane(box, top=top)
    # Act
    ours = holds_only(pane, _SHORT)
    # Assert
    assert ours is False


def test_no_enter_for_a_line_typed_right_after_ours():
    # Arrange
    mux = _Claude(after_enter="❯ half a line")
    # Act
    receipt = _queue(mux)
    # Assert
    assert (receipt.status, mux.keys) == ("queued", ["Enter"])


def test_no_second_enter_when_the_text_was_changed():
    # Arrange
    mux = _Claude(after_enter="❯ The deadline moved to 1")
    # Act
    receipt = _queue(mux)
    # Assert
    assert (receipt, mux.keys) == (None, ["Enter"])


@pytest.mark.parametrize("moment", ["paste", "Enter"])
def test_a_pane_in_which_somebody_scrolls_gets_no_key(moment):
    # Arrange
    mux = _Claude(scrolls_at=moment)
    # Act
    receipt = _queue(mux)
    # Assert
    assert (receipt, mux.keys) == (None, [])


def test_text_somebody_is_typing_is_left_alone():
    # Arrange
    pane = _pane("❯ half a sentence by a per")
    # Act
    reason = why_not_queueable(pane)
    # Assert
    assert "already holds text" in reason


@pytest.mark.parametrize("pane", [_BUSY, _WAITING], ids=["working", "others-waiting"])
def test_recognises_an_agent_in_the_middle_of_a_turn(pane):
    # Arrange
    screen = pane
    # Act
    busy = is_mid_turn(screen)
    # Assert
    assert busy is True


class _BusyRuntime:
    """The terminal runtime of a working agent, as the turn bridge sees it."""

    def __init__(self):
        self.mux = _Claude()

    def send_turn(self, _config, _text, *, wait_ready):
        return False

    def queue_turn(self, _config, text):
        return _queue(self.mux, text)


def _on_turn():
    return _build_on_turn(SimpleNamespace(name="agent"), runtime=_BusyRuntime())


def test_the_bridge_queues_on_request():
    # Arrange
    on_turn = _on_turn()
    # Act
    receipt = on_turn(_SHORT, delivery_mode="queue")
    # Assert
    assert receipt.status == "queued"


def test_the_bridge_still_refuses_a_busy_agent_without_the_request():
    # Arrange
    on_turn = _on_turn()
    # Act
    refusal = pytest.raises(RuntimeError, match="sac agents send --queue")
    # Assert
    with refusal:
        on_turn(_SHORT)
