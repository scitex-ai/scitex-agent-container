"""``reachability_block``: the ``model_reachability`` key of agent status.

Real state dirs on disk with a real Hermes log in the agent's home; the
config is a plain namespace carrying only the fields the block reads.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace

from scitex_agent_container._lifecycle._model_reachability import HERMES_AGENT_LOG
from scitex_agent_container._lifecycle._status_reachability import reachability_block

FAILED_LINE = (
    "{t},981 ERROR [s] agent.conversation_loop: API call failed after 3 "
    "retries. Connection error. | provider=custom"
)


def _state_dir(tmp_path: Path) -> Path:
    """A home whose Hermes log ended with a connection failure 10 s ago."""
    then = time.time() - 10
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(then))
    log = tmp_path / "state" / "home" / HERMES_AGENT_LOG
    log.parent.mkdir(parents=True)
    log.write_text(FAILED_LINE.format(t=stamp) + "\n", encoding="utf-8")
    os.utime(log, (then, then))
    return tmp_path / "state"


def _config(harness: str) -> SimpleNamespace:
    return SimpleNamespace(name="a", harness=harness, apptainer=None)


def test_status_block_honours_default_grace(tmp_path):
    # Arrange
    state = _state_dir(tmp_path)
    # Act
    block = reachability_block(_config("hermes"), state)
    # Assert
    assert block["state"] == "unknown"


def test_status_block_honours_a_short_grace(tmp_path):
    # Arrange
    state = _state_dir(tmp_path)
    # Act
    block = reachability_block(_config("hermes"), state, grace_seconds=5)
    # Assert
    assert block["state"] == "unreachable"


def test_status_block_without_config_is_unknown(tmp_path):
    # Arrange
    state = _state_dir(tmp_path)
    # Act
    block = reachability_block(None, state)
    # Assert
    assert block["state"] == "unknown"


def test_status_block_for_other_harness_is_unknown(tmp_path):
    # Arrange
    state = _state_dir(tmp_path)
    # Act
    block = reachability_block(_config("anthropic"), state)
    # Assert
    assert block["state"] == "unknown"
