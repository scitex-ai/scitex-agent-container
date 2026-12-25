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
        ("apptainer-base.def", "rsync unzip zstd unar"),
        ("apptainer-scitex.def", "python -m compileall -q -j 0 /opt/venv-sac/lib"),
        ("apptainer-scitex.def", "/opt/python-packages.txt"),
        ("apptainer-scitex.def", '"$PARTS/tex-packages.txt"'),
        ("apptainer-scitex.def", 'sh "$PARTS/japanese-papers.sh"'),
        ("apptainer-scitex.def", 'sh "$PARTS/japanese-figures.sh" /opt/venv-sac'),
        ("apptainer-workspace.def", '"$PARTS/tex-packages.txt"'),
        ("apptainer-workspace.def", 'sh "$PARTS/yq.sh"'),
        ("apptainer-base.def", "containers/parts/yq.sh"),
        ("apptainer-workspace.def", 'sh "$PARTS/japanese-papers.sh"'),
        ("apptainer-workspace.def", 'sh "$PARTS/japanese-figures.sh" /usr/local'),
        ("apptainer-workspace.def", "python -m compileall -q -j 0 /usr/local/lib"),
        ("parts/japanese-figures.sh", "font.family: DejaVu Sans, Noto Sans CJK JP"),
        ("parts/japanese-papers.sh", "setCJKmainfont{Noto Serif CJK JP}"),
        ("parts/tex-packages.txt", "texlive-lang-cjk"),
        ("apptainer-scitex.def", "from scitex._mcp import get_server"),
        # 1.3.0 and older compute wrong p-values.
        ("apptainer-scitex.def", '"scitex-stats>=1.4.2"'),
        # Without a floor, a package index that lags behind gives an older one.
        ("apptainer-scitex.def", '"figrecipe>=0.57.2"'),
        ("apptainer-scitex.def", '"scitex-session>=0.9.3"'),
        ("apptainer-scitex.def", '"scitex-live-paper>=0.5.72"'),
        ("apptainer-scitex.def", '"scitex-writer>=2.60.2"'),
    ],
)
def test_recipe_runs_the_command(recipe: str, command: str) -> None:
    # Arrange
    commands = _commands(recipe)
    # Act
    present = command in commands
    # Assert
    assert present


@pytest.mark.parametrize("recipe", ["apptainer-scitex.def", "apptainer-workspace.def"])
def test_precompile_runs_after_the_last_install(recipe: str) -> None:
    # Arrange
    commands = _commands(recipe)
    # Act
    last_install = max(commands.rfind("pip install"), commands.rfind("system-deps install"))
    # Assert
    assert last_install < commands.index("-m compileall")
