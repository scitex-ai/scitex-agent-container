"""A created spec declares its ``to_home`` layers (real files, no mocks)."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg._create import create
from scitex_agent_container.config import load_config


@pytest.mark.parametrize("template", ["minimal", "full"])
def test_created_spec_declares_its_own_layer(tmp_path: Path, template: str) -> None:
    # Arrange
    args = ["new-x", "--template", template, "--base-dir", str(tmp_path), "--yes"]
    # Act
    CliRunner().invoke(create, args)
    # Assert
    layers = load_config(str(tmp_path / "new-x" / "spec.yaml")).to_home_layers
    assert "per-agent" in (layers or [])
