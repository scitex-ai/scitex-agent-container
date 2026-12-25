"""A visible-channel ACK requires Codex to admit the pasted turn.

The regression was a legitimate Cards CI notification left in Codex's live
composer after Enter was dropped.  ``send_turn_to_pane`` nevertheless returned
True, so Cards confirmed it and the parked composer then blocked CCT.  These
tests use Codex-shaped pane frames and the real submission verifier.
"""

from __future__ import annotations

import pytest

from scitex_agent_container.runtimes._tui_delivery import send_turn_to_pane

_PAYLOAD = "CI feedback [channel-submit:7f6c2d]: tests failed"
_PENDING = (
    "› CI feedback [channel-submit:7f6c2d]: tests failed\n"
    "  gpt-5.6-sol high · /home/ywatanabe/proj/scitex-agent-container\n"
)
_SUBMITTED = (
    "› CI feedback [channel-submit:7f6c2d]: tests failed\n"
    "• Working (0s • esc to interrupt)\n"
    "› Ask Codex to do anything\n"
    "  gpt-5.6-sol high · /home/ywatanabe/proj/scitex-agent-container\n"
)


class _CodexMux:
    submitted = False
    drop_enter = False
    pasted: list[str] = []

    @classmethod
    def reset(cls, *, drop_enter: bool) -> None:
        cls.submitted = False
        cls.drop_enter = drop_enter
        cls.pasted = []

    @staticmethod
    def exists(_name: str) -> bool:
        return True

    @classmethod
    def capture_content(cls, _name: str) -> str:
        if not cls.pasted:
            return "› Ask Codex to do anything\n  gpt-5.6-sol high\n"
        return _SUBMITTED if cls.submitted else _PENDING

    @classmethod
    def send_text_literal(cls, _name: str, text: str) -> None:
        cls.pasted.append(text)

    @classmethod
    def send_keys(cls, _name: str, key: str) -> None:
        if key == "Enter" and not cls.drop_enter:
            cls.submitted = True


def _deliver() -> bool:
    return send_turn_to_pane(
        _CodexMux,
        "tui-agent",
        _PAYLOAD,
        wait_ready=False,
        require_accepting=False,
        submission_poll_s=0.0,
        submission_appear_timeout_s=0.01,
        submission_idle_wait_s=0.01,
        submission_proof_stable_s=0.0,
        submission_max_resends=2,
    )


def test_codex_turn_is_acknowledged_after_observable_submission() -> None:
    # Arrange
    _CodexMux.reset(drop_enter=False)

    # Act
    delivered = _deliver()

    # Assert
    assert delivered is True


def test_codex_turn_is_not_acknowledged_when_enter_is_dropped() -> None:
    # Arrange
    _CodexMux.reset(drop_enter=True)

    # Act
    delivered = _deliver()

    # Assert
    assert delivered is False


def test_legitimate_ci_feedback_is_not_suppressed() -> None:
    # Arrange
    _CodexMux.reset(drop_enter=False)

    # Act
    _deliver()

    # Assert
    assert _CodexMux.pasted == [_PAYLOAD]


class _ClaudePane:
    """A Claude Code pane; Enter is lost while ``drop_enter`` is set."""

    def __init__(self, shown=lambda box: box):
        self.box = ""
        self.sent: list[str] = []
        self.drop_enter = True
        self.shown = shown

    def exists(self, _name: str) -> bool:
        return True

    def capture_content(self, _name: str) -> str:
        rule = "─" * 40
        rows = [f"> {turn}" for turn in self.sent]
        rows += [rule, f"❯ {self.shown(self.box)}", rule]
        return "\n".join([*rows, "  ⏵⏵ bypass permissions on (shift+tab to cycle)"])

    def send_text_literal(self, _name: str, text: str) -> None:
        self.box += text

    def send_keys(self, _name: str, key: str) -> None:
        if key == "Enter" and self.box and not self.drop_enter:
            self.sent.append(self.box)
            self.box = ""


def _deliver_to(pane: _ClaudePane, text: str, name: str) -> bool:
    return send_turn_to_pane(
        pane,
        name,
        text,
        wait_ready=False,
        submission_poll_s=0.01,
        submission_appear_timeout_s=0.1,
        submission_idle_wait_s=0.1,
        submission_proof_stable_s=0.02,
        submission_max_resends=1,
    )


def test_a_turn_whose_enter_was_lost_is_sent_once_by_the_retry() -> None:
    # Arrange
    pane = _ClaudePane()
    _deliver_to(pane, "move the file", "short-turn")
    pane.drop_enter = False
    # Act
    _deliver_to(pane, "move the file", "short-turn")
    # Assert
    assert pane.sent == ["move the file"]


def test_a_long_turn_shown_as_a_placeholder_is_sent_once_by_the_retry() -> None:
    # Arrange
    pane = _ClaudePane(shown=lambda box: "[Pasted text #1 +3 lines]" if box else "")
    _deliver_to(pane, "a\nb\nc\nd", "long-turn")
    pane.drop_enter = False
    # Act
    _deliver_to(pane, "a\nb\nc\nd", "long-turn")
    # Assert
    assert pane.sent == ["a\nb\nc\nd"]


@pytest.mark.parametrize("suggestion", ["commit this", "the file"])
def test_a_suggestion_in_the_box_is_not_taken_for_the_turn(suggestion) -> None:
    # Arrange -- the text of the first attempt is lost; the box shows a suggestion.
    pane = _ClaudePane(shown=lambda box: box or suggestion)
    type_text = pane.send_text_literal
    pane.send_text_literal = lambda _name, _text: None
    _deliver_to(pane, "move the file", f"suggestion-{suggestion}")
    pane.send_text_literal = type_text
    pane.drop_enter = False
    # Act
    _deliver_to(pane, "move the file", f"suggestion-{suggestion}")
    # Assert
    assert pane.sent == ["move the file"]
