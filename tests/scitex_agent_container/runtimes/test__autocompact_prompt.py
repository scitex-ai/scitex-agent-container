"""The autocompact notice of Claude Code 2.1.316 (seen 2026-12-23)."""

from __future__ import annotations

import pytest

from scitex_agent_container._runners._tmux import prompts as tmux_prompts
from scitex_agent_container.runtimes import prompts as runtime_prompts

NOTICE = """\
──────────────────────────────────────────────
  Autocompact now defaults to 400k tokens
  Auto will now compact near 400k tokens instead of 1M. Quality should stay
  the same for most tasks at lower usage and cost, especially on long
  sessions. You can change your model's compaction threshold at any time with
  /autocompact.
  ❯ Apply (all models)
    Apply (Haiku 5.5 only)
    Keep 1M
  enter to confirm · esc to close
"""
PROSE = """\
● Autocompact now defaults to 400k tokens, says the release note.
──────────────────────────────────────────────
❯
──────────────────────────────────────────────
"""


def _keys_sent(module, pane: str) -> list[str]:
    sent: list[str] = []
    module.detect_and_respond(pane, set(), sent.append)
    return sent


@pytest.mark.parametrize(
    "module", [runtime_prompts, tmux_prompts], ids=["runtimes", "tmux"]
)
@pytest.mark.parametrize(
    ("pane", "keys"),
    [
        pytest.param(NOTICE, ["Escape"], id="closed without a change"),
        pytest.param(PROSE, [], id="only mentioned"),
    ],
)
def test_the_notice_is_closed_and_never_confirmed(module, pane, keys):
    # Arrange
    expected = keys
    # Act
    sent = _keys_sent(module, pane)
    # Assert
    assert sent == expected
