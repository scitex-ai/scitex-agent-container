"""Shared fixtures for _listen tests.

Registered here so test modules request them by parameter name instead of
importing them (an imported fixture is redefined by every test parameter of
the same name, which ruff reports as F811).
"""

import importlib
import os

import pytest

from .._django.test__control_listener_message import endpoints
from ._listener_env import ListenerEnv
from .test__agent_handshake import rig

__all__ = ["endpoints", "listener_env", "rig"]


@pytest.fixture
def listener_env(tmp_path, env_save_restore):
    """A :class:`ListenerEnv` with the environment pointed at it."""
    import scitex_agent_container._runners._session_state as session_state

    made = ListenerEnv(tmp_path)
    env_save_restore.set("HOME", str(made.home))
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(made.runtime))
    env_save_restore.set("SCITEX_AGENT_CONTAINER_YAML_DIRS", str(made.agents))
    env_save_restore.set("PATH", f"{made.bin}:{os.environ['PATH']}")
    env_save_restore.set("SAC_LISTEN_POST_ACK_LIVENESS_TIMEOUT_S", "0")
    importlib.reload(session_state)
    env_save_restore.reload_after_restore(session_state)
    yield made
