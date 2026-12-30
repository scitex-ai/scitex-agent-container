"""``spec.apptainer.launch_guard`` and ``memory_max``: read them, or refuse.

Both protect the host. A value that silently means "none", or a runtime that does
not apply it, would start an agent without the protection its definition states.
"""

from __future__ import annotations

import os
from collections.abc import Mapping


def _text(block: Mapping, name: str, example: str) -> str:
    value = block[name]
    if not isinstance(value, str):
        raise ValueError(
            f"spec.apptainer.{name} must be {example}, got {value!r}; "
            "for none, remove the key"
        )
    return value


def launch_guard_of(block: Mapping) -> str:
    """The guard; only a missing key or ``""`` means that there is none."""
    if "launch_guard" not in block:
        return ""
    guard = _text(block, "launch_guard", "the absolute path of a program")
    if guard and not os.path.isabs(guard):
        raise ValueError(
            f"spec.apptainer.launch_guard {guard!r} must be an absolute path "
            "(~ and $VAR are not expanded)"
        )
    return guard


def memory_max_of(block: Mapping) -> str:
    """The limit; a missing key, ``""`` or ``null`` means that there is none.

    A number has no unit and was already refused at the start.
    """
    if block.get("memory_max") is None:
        return ""
    return _text(block, "memory_max", "a size in quotes such as '16G'")


def launch_limit_errors(spec: Mapping, kind: object = None) -> list[str]:
    """What is wrong with the two fields of a definition (for ``validate_raw``)."""
    from ._harness_registry import (
        HARNESS_DESCRIPTORS,
        UnmappableHarnessError,
        resolve_harness_key,
    )
    from ._harness_types import HarnessKeyConflictError

    block = spec.get("apptainer")
    if not isinstance(block, Mapping):
        return []
    errors: list[str] = []
    stated: list[str] = []
    for name, read in (
        ("launch_guard", launch_guard_of),
        ("memory_max", memory_max_of),
    ):
        try:
            if read(block):
                stated.append(name)
        except ValueError as exc:
            errors.append(str(exc))
    if not stated:
        return errors
    # A proxy has no harness: its runtime alone decides, as in _runtime_select.
    chosen = {"runtime": spec.get("runtime")} if kind == "AgentProxy" else spec
    try:
        key = resolve_harness_key(chosen)
    except (UnmappableHarnessError, HarnessKeyConflictError):
        return errors  # the checks of harness and runtime report that
    if HARNESS_DESCRIPTORS[key].hosted != "external":
        errors += [
            f"spec.apptainer.{name} is applied only by the interactive runtime "
            f"(runtime: tui); this definition runs as '{key}' and would start "
            "without it. Remove the key or change the runtime"
            for name in stated
        ]
    return errors


__all__ = ["launch_guard_of", "launch_limit_errors", "memory_max_of"]
