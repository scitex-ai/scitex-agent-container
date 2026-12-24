"""``spec_uuid`` on every row of ``sac agents list --json``.

A start keeps the identity of a spec without ``uuid`` in the runtime state
file and in the instances row (issue #1777), so the spec alone is not enough.
The tests with ``pg_schema`` use a real throwaway PostgreSQL schema.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from scitex_agent_container._state.state_store import (
    _resolve_host,
    record_instance_start,
)
from scitex_agent_container.cli_pkg._helpers._agent_list import get_agent_list_data
from scitex_agent_container.cli_pkg._helpers._agent_list_discover import (
    defined_agent_rows,
)
from scitex_agent_container.cli_pkg._helpers._agent_list_remote_rows import (
    remote_instance_rows,
)
from scitex_agent_container.config import load_config
from scitex_agent_container.runtimes.tui_session import state_dir_for_config
from tests.scitex_agent_container._helpers.explicit_spec import explicitize_yaml

ROW_UUID = "11111111-1111-4111-8111-111111111111"
SPEC_UUID = "22222222-2222-4222-8222-222222222222"
FILE_UUID = "33333333-3333-4333-8333-333333333333"

_SPEC = """\
apiVersion: scitex-agent-container/v3
kind: Agent
metadata: {}
spec:
  runtime: apptainer
  host: ${HOSTNAME}
  workdir: /home/agent/work
  apptainer:
    image: /x.sif
    binds: []
  claude:
    model: sonnet
"""


class _Registry:
    """The one method of the real registry that the list reads."""

    def __init__(self, spec: Path) -> None:
        self._spec = spec

    def list_all(self) -> list[dict]:
        return [{"name": self._spec.parent.name, "config": str(self._spec)}]


@pytest.fixture
def write_spec(tmp_path: Path):
    """Write a real spec. Its name is new, because the state root is shared."""

    def write(uuid: str = "") -> Path:
        spec = tmp_path / f"uuid-row-{uuid4().hex[:8]}" / "spec.yaml"
        spec.parent.mkdir(parents=True)
        text = explicitize_yaml(_SPEC)
        if uuid:
            text = text.replace("\nspec:\n", f"\nspec:\n  uuid: {uuid}\n", 1)
        spec.write_text(text)
        return spec

    return write


def _write_state(spec: Path, text: str) -> None:
    state = state_dir_for_config(load_config(str(spec)))
    state.mkdir(parents=True)
    (state / "spec_uuid").write_text(text)


def _defined_row(spec: Path) -> dict:
    return defined_agent_rows(
        registered=set(),
        port_claims={},
        display_host="h",
        discover=lambda: [(spec.parent.name, spec)],
    )[0]


def _local_row(spec: Path) -> dict:
    rows = get_agent_list_data(_Registry(spec))
    return next(row for row in rows if row["name"] == spec.parent.name)


def test_stopped_row_takes_the_uuid_of_the_spec(write_spec) -> None:
    # Arrange
    spec = write_spec(SPEC_UUID)
    _write_state(spec, FILE_UUID + "\n")
    # Act
    row = _defined_row(spec)
    # Assert
    assert row["spec_uuid"] == SPEC_UUID


def test_stopped_row_reads_the_runtime_state_file(write_spec) -> None:
    # Arrange
    spec = write_spec()
    _write_state(spec, FILE_UUID + "\n")
    # Act
    row = _defined_row(spec)
    # Assert
    assert row["spec_uuid"] == FILE_UUID


def test_stopped_row_without_any_identity_is_empty(write_spec) -> None:
    # Arrange
    spec = write_spec()
    # Act
    row = _defined_row(spec)
    # Assert
    assert row["spec_uuid"] == ""


def test_listing_creates_no_identity(write_spec) -> None:
    # Arrange
    spec = write_spec()
    # Act
    _defined_row(spec)
    # Assert
    assert not state_dir_for_config(load_config(str(spec))).exists()


def test_damaged_state_file_does_not_stop_the_list(write_spec) -> None:
    # Arrange
    spec = write_spec()
    _write_state(spec, "not a uuid\n")
    # Act
    row = _defined_row(spec)
    # Assert
    assert row["spec_uuid"] == ""


def test_remote_row_takes_the_uuid_of_its_instance() -> None:
    # Arrange
    instance = {"name": "far", "host": "peer", "remote": 1, "spec_uuid": ROW_UUID}
    # Act
    rows = remote_instance_rows(
        registered=set(),
        display_host="h",
        port_claims={},
        status_probe=lambda name, host: "running",
        instances_oracle=lambda: [instance],
    )
    # Assert
    assert rows[0]["spec_uuid"] == ROW_UUID


def test_local_row_takes_the_uuid_of_its_instance(pg_schema: str, write_spec) -> None:
    # Arrange
    spec = write_spec()
    record_instance_start(
        spec.parent.name, host=_resolve_host(None), spec_uuid=ROW_UUID
    )
    # Act
    row = _local_row(spec)
    # Assert
    assert row["spec_uuid"] == ROW_UUID


def test_local_row_ignores_an_instance_on_another_host(
    pg_schema: str, write_spec
) -> None:
    # Arrange
    spec = write_spec(SPEC_UUID)
    record_instance_start(spec.parent.name, host="other-host", spec_uuid=ROW_UUID)
    # Act
    row = _local_row(spec)
    # Assert
    assert row["spec_uuid"] == SPEC_UUID
