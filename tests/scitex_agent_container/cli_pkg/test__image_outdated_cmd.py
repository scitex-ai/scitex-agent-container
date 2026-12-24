"""Tests for ``sac image list-outdated``: output and exit status."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from scitex_agent_container._drift._image_packages import ImageUnreadable
from scitex_agent_container._drift._pypi_latest import NoAnswer, Release
from scitex_agent_container._drift._running_images import StartedAgent
from scitex_agent_container.cli_pkg._image_outdated_cmd import run_list_outdated
from scitex_agent_container.cli_pkg.image_group import image_group


@pytest.fixture
def image(tmp_path: Path) -> Path:
    path = tmp_path / "my-image-2026-1224.sif"
    path.write_text("")
    return path


def _run(image: Path, *, as_json=False, images=(), latest="1.0", failed=None, **more):
    """Run the command body for two agents that share ``image``."""
    config = SimpleNamespace(
        apptainer=SimpleNamespace(image=str(image), def_file=""), image=""
    )
    answer = Release(latest, "2026-12-23") if isinstance(latest, str) else latest
    sources = {
        "load": lambda: ([("agent-a", config), ("agent-b", config)], failed or {}),
        "read_packages": lambda path: {"scitex-io": "1.0", "scitex-dev": "1.0"},
        "latest_of": lambda names: {
            name: answer if name == "scitex-io" else Release("1.0") for name in names
        },
        "family": (),
        "load_running": lambda names: [],
        "pinned_elsewhere": lambda config: "",
        **more,
    }
    return run_list_outdated(images, as_json, **sources)


_LOST = StartedAgent("agent-a", None, "no record of its start was found")
_OLD_IMAGE = StartedAgent("agent-a", Path("/gone/old-2026-1222.sif"))


def _unreadable(path):
    raise ImageUnreadable("no fuse here")


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ({"latest": "1.0"}, 0),
        ({"latest": "0.9"}, 0),
        ({"latest": "1.1"}, 1),
        ({"latest": NoAnswer("not on PyPI")}, 3),
        ({"read_packages": _unreadable}, 3),
        ({"load": lambda: ([], {})}, 3),
        ({"failed": {"agent-c": "broken"}}, 3),
        ({"failed": {"agent-c": "broken"}, "latest": "1.1"}, 1),
        ({"load_running": lambda names: [_LOST]}, 3),
        ({"load_running": lambda names: 1 / 0}, 3),
        ({"load_running": lambda names: [_OLD_IMAGE]}, 1),
        ({"pinned_elsewhere": lambda config: "host-b"}, 0),
    ],
    ids=[
        "current",
        "ahead",
        "old",
        "unknown",
        "unreadable-image",
        "no-image",
        "broken-definition",
        "old-wins",
        "running-without-record",
        "store-unreachable",
        "running-on-a-deleted-old-image",
        "only-other-hosts",
    ],
)
def test_exit_status_tells_the_cases_apart(image: Path, case, status) -> None:
    # Arrange
    # Act
    result = _run(image, **case)
    # Assert
    assert result == status


def test_broken_definition_does_not_matter_for_a_named_image(image: Path) -> None:
    # Arrange
    failed = {"agent-c": "broken"}
    # Act
    result = _run(image, images=(str(image),), failed=failed)
    # Assert
    assert result == 0


def test_current_image_gets_one_line(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image)
    # Assert
    assert "all 2 packages are current" in capsys.readouterr().out


def test_shared_image_lists_both_agents(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image)
    # Assert
    assert "agents: agent-a, agent-b" in capsys.readouterr().out


def test_old_package_row_shows_versions_and_date(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image, latest="1.1")
    row = next(ln for ln in capsys.readouterr().out.splitlines() if "scitex-io" in ln)
    # Assert
    assert row.split()[-5:] == ["scitex-io", "1.0", "1.1", "2026-12-23", "old"]


def test_current_package_is_not_listed(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image, latest="1.1")
    # Assert
    assert "scitex-dev" not in capsys.readouterr().out


def test_unreadable_image_is_shown_as_not_checked(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image, read_packages=_unreadable)
    # Assert
    assert "NOT CHECKED: no fuse here" in capsys.readouterr().out


def test_progress_stays_out_of_the_result(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image)
    # Assert
    assert "asking PyPI" not in capsys.readouterr().out


def test_json_output_is_one_document(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image, as_json=True, latest="1.1", failed={"agent-c": "broken"})
    payload = json.loads(capsys.readouterr().out)
    # Assert
    assert (
        payload["exit_status"],
        payload["images"][0]["agents"],
        [row["name"] for row in payload["images"][0]["packages"]],
        payload["unreadable_definitions"],
    ) == (1, ["agent-a", "agent-b"], ["scitex-io"], {"agent-c": "broken"})


def test_running_agent_on_an_old_image_shows_both(image: Path, capsys) -> None:
    # Arrange
    expected = (
        f"running agent-a on /gone/old-2026-1222.sif, its definition names {image}: "
        "takes effect at its next start"
    )
    # Act
    _run(image, load_running=lambda names: [_OLD_IMAGE])
    # Assert
    assert expected in capsys.readouterr().out


def test_other_hosts_get_one_honest_line(image: Path, capsys) -> None:
    # Arrange
    # Act
    _run(image, pinned_elsewhere=lambda config: "host-b")
    # Assert
    assert (
        "2 definitions belong to other hosts: host-b (2); not checked here"
        in capsys.readouterr().out
    )


def test_unrelated_running_agent_does_not_matter_for_a_named_image(
    image: Path, tmp_path: Path
) -> None:
    # Arrange
    other = tmp_path / "other.sif"
    other.write_text("")
    # Act
    status = _run(image, images=(str(other),), load_running=lambda names: [_OLD_IMAGE])
    # Assert
    assert status == 0


def test_unknown_word_is_wrong_use() -> None:
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(image_group, ["list-outdated", "bogus-layer"])
    # Assert
    assert result.exit_code == 2


def test_missing_image_file_exits_as_not_checked(tmp_path: Path) -> None:
    # Arrange
    missing = str(tmp_path / "gone.sif")
    # Act
    result = CliRunner().invoke(image_group, ["list-outdated", missing, "--json"])
    # Assert
    assert (result.exit_code, json.loads(result.stdout)["exit_status"]) == (3, 3)
