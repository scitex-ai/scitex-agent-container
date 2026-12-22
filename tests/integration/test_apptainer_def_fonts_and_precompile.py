"""Static contract for the image parts SciTeX Hub Workspaces depend on.

Without a Japanese font, labels in agent-made figures are empty boxes; without
.pyc files every fresh container compiles all imports again (2026-12-22).
"""

from __future__ import annotations

from pathlib import Path

import pytest

_CONTAINERS = (
    Path(__file__).resolve().parents[2] / "src/scitex_agent_container/containers"
)


def _commands(name: str) -> str:
    """The recipe without comment lines, so prose cannot satisfy a check."""
    lines = (_CONTAINERS / name).read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


@pytest.mark.parametrize(
    ("recipe", "command"),
    [
        ("apptainer-base.def", "fonts-noto-cjk"),
        ("apptainer-base.def", "fc-list :lang=ja"),
        ("apptainer-scitex.def", "python -m compileall -q -j 0 /opt/venv-sac/lib"),
        ("apptainer-scitex.def", "/opt/python-packages.txt"),
        ("apptainer-scitex.def", "font.family: DejaVu Sans, Noto Sans CJK JP"),
        ("apptainer-scitex.def", "from scitex._mcp import get_server"),
    ],
)
def test_recipe_runs_the_command(recipe: str, command: str) -> None:
    # Arrange
    commands = _commands(recipe)
    # Act
    present = command in commands
    # Assert
    assert present


def test_precompile_runs_after_the_last_install() -> None:
    # Arrange
    commands = _commands("apptainer-scitex.def")
    # Act
    last_install = max(commands.rfind("pip install"), commands.rfind("system-deps install"))
    # Assert
    assert last_install < commands.index("-m compileall")
