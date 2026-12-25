"""Tests for the image a running agent was started with.

The records are real: birth certificates built by the launch code and read
back from files, and one that goes through PostgreSQL.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scitex_agent_container._drift._image_packages import ImageUse
from scitex_agent_container._drift._running_images import (
    StartedAgent,
    compare_running,
    definitions_of,
    load_started_agents,
    recorded_image,
    started_agents,
    with_started_images,
)
from scitex_agent_container._lifecycle._birth_certificate import (
    compiled_launch_snapshot,
    write_birth_certificate,
)
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_image_ref import (
    image_artifact_identity,
)


@pytest.fixture
def old_image(tmp_path: Path) -> Path:
    path = tmp_path / "image-2026-1222.sif"
    path.write_text("old")
    return path


@pytest.fixture
def new_image(tmp_path: Path) -> Path:
    path = tmp_path / "image-2026-1224.sif"
    path.write_text("new")
    return path


def _record_file(folder: Path, image: Path | None) -> Path:
    """Write the certificate that a start on ``image`` produces."""
    identity = image_artifact_identity(image) if image else None
    snapshot = compiled_launch_snapshot(AgentConfig(name="a"), image_identity=identity)
    path = folder / "record.json"
    path.write_text(
        json.dumps({"compiled_spec_json": json.dumps(snapshot, default=str)})
    )
    return path


def _row(name: str, status: str = "running", host: str = "local", **more) -> dict:
    return {"name": name, "status": status, "host": host, **more}


def test_record_file_gives_the_started_image(tmp_path: Path, old_image: Path) -> None:
    # Arrange
    record = _record_file(tmp_path, old_image)
    # Act
    found = recorded_image(json.loads(record.read_text()))
    # Assert
    assert found == (old_image, "")


def test_moved_image_with_a_link_left_behind_is_the_same(
    tmp_path: Path, old_image: Path
) -> None:
    # Arrange
    record = _record_file(tmp_path, old_image)
    moved = old_image.rename(tmp_path / "moved.sif")
    old_image.symlink_to(moved)
    # Act
    image, _ = recorded_image(json.loads(record.read_text()))
    # Assert
    assert image == moved


@pytest.mark.parametrize("damage", ["missing", "no-image", "not-json"])
def test_unusable_record_gives_a_reason(tmp_path: Path, damage: str) -> None:
    # Arrange
    record = json.loads(_record_file(tmp_path, None).read_text())
    birth = {
        "missing": None,
        "no-image": record,
        "not-json": {"compiled_spec_json": "{"},
    }[damage]
    # Act
    image, reason = recorded_image(birth)
    # Assert
    assert image is None and reason


def test_only_live_agents_of_this_host_are_taken(
    tmp_path: Path, old_image: Path
) -> None:
    # Arrange
    record = json.loads(_record_file(tmp_path, old_image).read_text())
    rows = [
        _row("a"),
        _row("b", host="host-a"),
        _row("stopped", "stopped"),
        _row("far", host="host-b"),
        _row("sent", remote=True),
        _row("unsure", "unknown", liveness_unknown=True),
        _row("leftover", "unknown", liveness_unknown=True),
    ]
    # Act
    found = started_agents(
        rows,
        lambda wanted: {row["name"]: record for row in wanted},
        local_host="host-a",
        defined_here=["a", "b", "unsure"],
    )
    # Assert
    assert [(item.agent, item.image) for item in found] == [
        ("a", old_image),
        ("b", old_image),
        ("unsure", None),
    ]


def test_inside_a_container_nobody_is_called_stopped() -> None:
    # Arrange
    env = {"APPTAINER_CONTAINER": "/images/x.sif"}
    # Act
    refused = pytest.raises(RuntimeError, match="run the command on the host")
    # Assert
    with refused:
        load_started_agents([], env=env)


def test_live_agent_without_a_record_has_a_problem() -> None:
    # Arrange
    rows = [_row("a")]
    # Act
    found = started_agents(
        rows, lambda wanted: {}, local_host="host-a", defined_here=["a"]
    )
    # Assert
    assert found == [StartedAgent("a", None, "no record of its start was found")]


def test_definition_outside_the_search_comes_from_the_registry_path(
    tmp_path: Path, old_image: Path
) -> None:
    # Arrange
    broken = tmp_path / "spec.yaml"
    broken.write_text("kind: nothing\n")
    started = [
        StartedAgent("known", old_image, definition_file=str(broken)),
        StartedAgent("a", old_image, definition_file=str(broken)),
    ]
    # Act
    loaded, failed = definitions_of(started, known=["known"])
    # Assert
    assert (loaded, list(failed)) == ([], ["a"])


@pytest.mark.parametrize(
    ("started", "state"), [("old", "old"), ("new", "current"), ("lost", "unknown")]
)
def test_running_agent_gets_its_state(
    old_image: Path, new_image: Path, started: str, state: str
) -> None:
    # Arrange
    image = {"old": old_image, "new": new_image, "lost": None}[started]
    uses = [ImageUse(str(new_image), new_image, agents=["a"])]
    # Act
    rows = compare_running([StartedAgent("a", image, "why")], uses)
    # Assert
    assert rows[0].state == state


@pytest.mark.parametrize("uses", [[], [ImageUse("sac-base", None, agents=["a"])]])
def test_started_image_without_a_definition_image_is_unknown(
    old_image: Path, uses: list[ImageUse]
) -> None:
    # Arrange
    started = [StartedAgent("a", old_image)]
    # Act
    rows = compare_running(started, uses)
    # Assert
    assert rows[0].state == "unknown"


def test_image_that_only_a_running_agent_holds_is_checked_too(
    old_image: Path, new_image: Path
) -> None:
    # Arrange
    uses = [ImageUse(str(new_image), new_image, agents=["a"])]
    rows = compare_running([StartedAgent("a", old_image)], uses)
    # Act
    checked = with_started_images(uses, rows)
    # Assert
    assert [use.path for use in checked] == [new_image, old_image]


def test_certificate_in_the_store_gives_the_started_image(
    pg_schema: str, old_image: Path
) -> None:
    # Arrange
    from scitex_agent_container._state.state_store_incarnations import get_incarnation

    write_birth_certificate(
        AgentConfig(name="a"),
        "incarnation-1",
        image_identity=image_artifact_identity(old_image),
    )
    # Act
    found = recorded_image(get_incarnation("incarnation-1"))
    # Assert
    assert found == (old_image, "")
