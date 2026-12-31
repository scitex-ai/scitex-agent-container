"""A program wakes an agent: it leaves a text in a folder, a timer types it.

``sac agents send-from-folder`` and ``sac agents validate-wake``; see
``docs/wake-from-folder.md``.
"""

from ._folder import Outcome, wake_from_folders
from ._selftest import Stage, check_wake
from ._settings import Settings, WakeConfigError

__all__ = [
    "Outcome",
    "Settings",
    "Stage",
    "WakeConfigError",
    "check_wake",
    "wake_from_folders",
]
