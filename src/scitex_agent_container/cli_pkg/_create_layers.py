"""Declare the ``to_home`` layers of a spec that was just created.

A spec without ``to_home_layers`` gets a warning at every start, and will be
refused once the existing specs are migrated. ``create`` writes the same line
``sac agents migrate-layers`` would write later, so a new spec starts clean.
"""

from __future__ import annotations

from pathlib import Path


def declare_layers(spec_path: Path) -> None:
    """Write the layers that contribute to ``spec_path`` today into it.

    Call it after ``to_home/`` exists: an absent directory contributes nothing.
    """
    from .._maintenance._layers_migration_plan import resolved_layer_names
    from ..config import load_config
    from ..config._to_home_layers_line import insert_to_home_layers

    layers = resolved_layer_names(load_config(str(spec_path)))
    text, changed = insert_to_home_layers(spec_path.read_text(), layers)
    if changed:
        spec_path.write_text(text)


__all__ = ["declare_layers"]
