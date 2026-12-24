"""Which panes run a message now, and which are still working."""

from __future__ import annotations

import pytest

from scitex_agent_container.runtimes._pane_acceptance import is_busy, refusal_reason

_PROMPT = """
────────────────────────────────────────
❯
────────────────────────────────────────
  cc-sac@compute-02 | Haiku 5.5 | ctx:4%
  ⏵⏵ bypass permissions on (shift+tab to cycle)
"""

#: The end of a live pane, 2026-12-24: idle, after a sub-agent has finished.
_AFTER_A_SUBAGENT = (
    "● Agent(Remember a word)\n  ⎿  Done (28.8k tokens)\n● a96d9dc7091c0f0ed\n"
    + _PROMPT
)


def test_a_finished_subagent_does_not_refuse_a_message():
    # Arrange
    pane = _AFTER_A_SUBAGENT
    # Act
    reason = refusal_reason(pane)
    # Assert
    assert reason is None


@pytest.mark.parametrize(
    "line",
    [
        "✽ Cascading… (1h 2m 25s · ↓ 23.9k tokens)",
        "✢ Cascading… (16s · ↓ 937 tokens · thinking with medium effort)",
        "· Running the tests… (3s)",
        "* Cascading… (1h 2m 27s · ↓ 23.9k tokens)",
        "• Working (28s • esc to interrupt)",
    ],
)
def test_a_working_line_is_busy(line):
    # Arrange
    pane = f"● Bash(sleep 5)\n{line}\n{_PROMPT}"
    # Act
    busy = is_busy(pane)
    # Assert
    assert busy is True


@pytest.mark.parametrize(
    "line",
    [
        "✻ Baked for 3m 12s",
        "● Agent(Read the logs… (part 2)) finished in 12s",
        "- waiting for the build… (took 12s)",
        "  ⎿  … +10 lines (8.1k tokens)",
    ],
)
def test_a_finished_line_is_not_busy(line):
    # Arrange
    pane = f"{line}\n{_PROMPT}"
    # Act
    busy = is_busy(pane)
    # Assert
    assert busy is False
