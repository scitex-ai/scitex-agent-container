"""The footer line of the agent program's dialogs, whatever its capitals.

Claude Code wrote "Enter to confirm" for a long time and writes "enter to
confirm" in newer versions. A detector that asks for one spelling misses the
dialog, and the start then waits at a question nobody answers.
"""

from __future__ import annotations


def asks_to_confirm(content: str) -> bool:
    """A dialog on this screen waits for Enter to confirm a choice."""
    return "enter to confirm" in content.lower()


def asks_to_select(content: str) -> bool:
    """A dialog on this screen waits for Enter to select an option."""
    return "enter to select" in content.lower()


__all__ = ["asks_to_confirm", "asks_to_select"]
