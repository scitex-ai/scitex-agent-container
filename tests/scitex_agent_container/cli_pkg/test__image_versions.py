"""The list of versions: what the build, the verdict and the removal make of it."""

from __future__ import annotations

import contextlib
import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from scitex_agent_container.cli_pkg import _image_versions as versions

IMAGE = "scitex-workspace"
DAY = date(2026, 12, 27)
LATER = DAY + timedelta(days=365)
V1, V2, V3, V4 = (f"2026-120{day}-220000" for day in range(1, 5))


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / IMAGE
    path.mkdir()
    return path


def _files(folder: Path, version: str) -> Path:
    """An image of a few bytes with the files beside it."""
    sif = folder / f"{IMAGE}-{version}.sif"
    sif.write_bytes(b"image")
    built = int(version.replace("-", "")[4:])  # grows with the version
    os.utime(sif, (built, built))
    contents = {"sha256": "ab" * 32, "size_bytes": 5}
    sif.with_suffix(".packages.json").write_text(json.dumps(contents))
    sif.with_name(f"{sif.name}.sha256").write_text("ab\n")
    return sif


def _build(folder: Path, version: str) -> None:
    _files(folder, version)
    versions.add_built(folder, IMAGE, version, DAY)


def _verdict(folder: Path, version: str, reason: str | None = None) -> str:
    return versions.set_verdict(folder.parent, IMAGE, version, reason, DAY)


def _pass(folder: Path, *names: str) -> None:
    for version in names:
        _build(folder, version)
        _verdict(folder, version)


def _field(folder: Path, name: str) -> dict:
    listed = versions.load(folder, IMAGE)["versions"]
    return {entry["version"]: entry[name] for entry in listed}


def _live(folder: Path) -> str:
    return (folder.parent / f"{IMAGE}.sif").resolve().name


def _nobody(version: str) -> int:
    return 0


def _no_answer(version: str) -> int:
    raise versions.UseUnknown("no answer")


# --- build -----------------------------------------------------------------
def test_the_form_of_the_list(folder):
    # Arrange
    entry = {
        "version": V1,
        "built_at": "1970-01-15T02:46:40+00:00",
        "sha256": "ab" * 32,
        "size_bytes": 5,
        "state": "built",
        "reason": None,
        "ends_on": None,
        "last_good": False,
        "packages_file": f"{IMAGE}-{V1}.packages.json",
    }
    sif = _files(folder, V1)
    os.utime(sif, (1219600, 1219600))
    # Act
    versions.add_built(folder, IMAGE, V1, DAY)
    # Assert
    assert json.loads((folder / "versions.json").read_text()) == {
        "schema": 1,
        "image": IMAGE,
        "versions": [entry],
    }


def test_another_user_can_read_the_list(folder):
    # Arrange
    _files(folder, V1)
    # Act
    versions.add_built(folder, IMAGE, V1, DAY)
    # Assert
    assert (folder / "versions.json").stat().st_mode & 0o777 == 0o644


def test_a_new_build_leaves_the_current_one_alone(folder):
    # Arrange
    _pass(folder, V1)
    # Act
    _build(folder, V2)
    # Assert
    assert (_field(folder, "state"), _live(folder)) == (
        {V2: "built", V1: "current"},
        f"{IMAGE}-{V1}.sif",
    )


def test_images_from_before_the_list_are_taken_up(folder):
    # Arrange
    _files(folder, V1)
    (folder / f"{IMAGE}.sif").symlink_to(_files(folder, V2).name)
    # Act
    _build(folder, V3)
    # Assert
    assert _field(folder, "state") == {V3: "built", V2: "current", V1: "kept"}


# --- verdict ---------------------------------------------------------------
def test_a_passed_version_becomes_current(folder):
    # Arrange
    _pass(folder, V1)
    _build(folder, V2)
    # Act
    _verdict(folder, V2)
    # Assert
    assert (_field(folder, "state"), _live(folder)) == (
        {V2: "current", V1: "kept"},
        f"{IMAGE}-{V2}.sif",
    )


def test_the_one_before_may_be_used_30_more_days(folder):
    # Arrange
    _pass(folder, V1)
    # Act
    _pass(folder, V2)
    # Assert
    assert _field(folder, "ends_on") == {V2: None, V1: "2027-01-26"}


def test_only_the_one_before_is_the_last_good_one(folder):
    # Arrange
    _pass(folder, V1, V2)
    # Act
    _pass(folder, V3)
    # Assert
    assert _field(folder, "last_good") == {V3: False, V2: True, V1: False}


def test_a_failed_version_has_its_reason(folder):
    # Arrange
    _pass(folder, V1)
    _build(folder, V2)
    # Act
    _verdict(folder, V2, "no PDF")
    # Assert
    assert _field(folder, "reason") == {V2: "no PDF", V1: None}


def test_a_failed_version_leaves_the_current_one_alone(folder):
    # Arrange
    _pass(folder, V1)
    _build(folder, V2)
    # Act
    _verdict(folder, V2, "no PDF")
    # Assert
    assert (_field(folder, "state"), _live(folder)) == (
        {V2: "failed", V1: "current"},
        f"{IMAGE}-{V1}.sif",
    )


@pytest.mark.parametrize("reason", [None, "no PDF"])
def test_the_same_verdict_twice_changes_nothing(folder, reason):
    # Arrange
    _pass(folder, V1)
    _build(folder, V2)
    _verdict(folder, V2, reason)
    before = (folder / "versions.json").read_text()
    # Act
    _verdict(folder, V2, reason)
    # Assert
    assert (folder / "versions.json").read_text() == before


def test_a_failed_version_cannot_pass(folder):
    # Arrange
    _build(folder, V1)
    _verdict(folder, V1, "bad")
    # Act
    refusal = pytest.raises(versions.VersionsUnusable, match="is failed")
    # Assert
    with refusal:
        _verdict(folder, V1)


def test_a_kept_version_cannot_fail(folder):
    # Arrange
    _pass(folder, V1, V2)
    # Act
    refusal = pytest.raises(versions.VersionsUnusable, match="is kept")
    # Assert
    with refusal:
        _verdict(folder, V1, "bad")


# --- the way back ----------------------------------------------------------
def test_when_the_current_one_fails_the_last_good_one_comes_back(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    # Act
    _verdict(folder, V3, "bad")
    # Assert
    assert (_field(folder, "state"), _live(folder)) == (
        {V3: "failed", V2: "current", V1: "kept"},
        f"{IMAGE}-{V2}.sif",
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("reason", {V3: "bad", V2: None, V1: None}),
        ("ends_on", {V3: None, V2: None, V1: "2027-01-26"}),
        ("last_good", {V3: False, V2: False, V1: False}),
    ],
)
def test_the_fields_after_the_way_back(folder, name, expected):
    # Arrange
    _pass(folder, V1, V2, V3)
    # Act
    _verdict(folder, V3, "bad")
    # Assert
    assert _field(folder, name) == expected


def test_a_second_way_back_is_refused(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    _verdict(folder, V3, "bad")
    # Act
    refusal = pytest.raises(versions.VersionsUnusable, match="no last good")
    # Assert
    with refusal:
        _verdict(folder, V2, "bad too")


def test_no_way_back_to_an_image_that_is_missing(folder):
    # Arrange
    _pass(folder, V1, V2)
    (folder / f"{IMAGE}-{V1}.sif").unlink()
    # Act
    refusal = pytest.raises(versions.VersionsUnusable, match="is missing")
    # Assert
    with refusal:
        _verdict(folder, V2, "bad")


def test_a_refused_way_back_changes_nothing(folder):
    # Arrange
    _pass(folder, V1, V2)
    (folder / f"{IMAGE}-{V1}.sif").unlink()
    before = (folder / "versions.json").read_text(), _live(folder)
    # Act
    with contextlib.suppress(versions.VersionsUnusable):
        _verdict(folder, V2, "bad")
    # Assert
    assert ((folder / "versions.json").read_text(), _live(folder)) == before


def test_the_way_back_twice_changes_nothing(folder):
    # Arrange
    _pass(folder, V1, V2)
    _verdict(folder, V2, "bad")
    before = (folder / "versions.json").read_text()
    # Act
    _verdict(folder, V2, "bad")
    # Assert
    assert (folder / "versions.json").read_text() == before


def test_a_way_back_that_was_interrupted_can_be_taken_again(folder):
    # Arrange: the links were moved, the list was not written.
    _pass(folder, V1, V2)
    before = (folder / "versions.json").read_text()
    _verdict(folder, V2, "bad")
    (folder / "versions.json").write_text(before)
    # Act
    _verdict(folder, V2, "bad")
    # Assert
    assert _field(folder, "state") == {V2: "failed", V1: "current"}


def test_the_version_after_a_way_back_has_a_last_good_one(folder):
    # Arrange
    _pass(folder, V1, V2)
    _verdict(folder, V2, "bad")
    # Act
    _pass(folder, V3)
    # Assert
    assert _field(folder, "last_good") == {V3: False, V2: False, V1: True}


def test_the_removal_after_a_way_back_leaves_the_current_one(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    _verdict(folder, V3, "bad")
    # Act
    counts = versions.remove_ended(folder, IMAGE, _nobody, LATER)
    # Assert
    assert (list(counts), _live(folder), (folder / _live(folder)).is_file()) == (
        [V1],
        f"{IMAGE}-{V2}.sif",
        True,
    )


def test_a_verdict_on_an_unknown_version_is_refused(folder):
    # Arrange
    _build(folder, V1)
    # Act
    refusal = pytest.raises(versions.VersionsUnusable, match="no version")
    # Assert
    with refusal:
        _verdict(folder, V2)


def test_a_verdict_that_was_interrupted_can_be_given_again(folder):
    # Arrange: the links were moved, the list was not written.
    _pass(folder, V1)
    _build(folder, V2)
    before = (folder / "versions.json").read_text()
    _verdict(folder, V2)
    (folder / "versions.json").write_text(before)
    # Act
    _verdict(folder, V2)
    # Assert
    assert _field(folder, "last_good") == {V2: False, V1: True}


# --- removal ---------------------------------------------------------------
def test_a_version_past_its_last_day_is_removed(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    # Act
    versions.remove_ended(folder, IMAGE, _nobody, LATER)
    # Assert
    assert (
        _field(folder, "state"),
        sorted(path.name for path in folder.glob(f"*{V1}*")),
    ) == (
        {V3: "current", V2: "kept", V1: "ended"},
        [f"{IMAGE}-{V1}.packages.json"],
    )


@pytest.mark.parametrize(("days", "gone"), [(30, []), (31, [V1])])
def test_the_last_day_itself_still_counts(folder, days, gone):
    # Arrange
    _pass(folder, V1, V2, V3)
    today = DAY + timedelta(days=days)
    # Act
    counts = versions.plan_removal(folder, IMAGE, _nobody, today)
    # Assert
    assert list(counts) == gone


def test_the_plan_removes_nothing(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    before = sorted(folder.iterdir())
    # Act
    versions.plan_removal(folder, IMAGE, _nobody, LATER)
    # Assert
    assert sorted(folder.iterdir()) == before


def test_a_version_in_use_stays(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    # Act
    versions.remove_ended(folder, IMAGE, lambda version: 2, LATER)
    # Assert
    assert _field(folder, "state")[V1] == "kept"


def test_one_question_without_answer_stops_every_removal(folder):
    # Arrange
    _pass(folder, V1, V2, V3, V4)
    # Act
    with contextlib.suppress(versions.UseUnknown):
        versions.remove_ended(
            folder, IMAGE, lambda v: _no_answer(v) if v == V1 else 0, LATER
        )
    # Assert
    assert _field(folder, "state")[V2] == "kept"


@pytest.mark.parametrize("reason", [None, "no PDF"])
def test_only_the_newest_without_a_passed_trial_stays(folder, reason):
    # Arrange
    _pass(folder, V1)
    for version in (V2, V3):
        _build(folder, version)
        if reason:
            _verdict(folder, version, reason)
    # Act
    counts = versions.plan_removal(folder, IMAGE, _nobody, DAY)
    # Assert
    assert list(counts) == [V2]


def test_an_interrupted_removal_is_finished(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    versions.remove_ended(folder, IMAGE, _nobody, LATER)
    sif = _files(folder, V1)
    # Act
    versions.remove_ended(folder, IMAGE, _nobody, LATER)
    # Assert
    assert not sif.exists()


def test_a_list_that_differs_from_the_live_image_stops_the_removal(folder):
    # Arrange
    _pass(folder, V1, V2, V3)
    (folder / f"{IMAGE}.sif").unlink()
    (folder / f"{IMAGE}.sif").symlink_to(f"{IMAGE}-{V1}.sif")
    # Act
    refusal = pytest.raises(versions.VersionsUnusable, match="live image")
    # Assert
    with refusal:
        versions.remove_ended(folder, IMAGE, _nobody, LATER)


# --- what cannot be trusted ------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "not JSON",
        "[]",
        '{"schema": 2, "versions": []}',
        '{"schema": 1}',
        '{"schema": 1, "versions": [{"version": "../../x"}]}',
    ],
)
def test_a_list_of_another_form_is_refused(folder, text):
    # Arrange
    (folder / "versions.json").write_text(text)
    # Act
    refusal = pytest.raises(versions.VersionsUnusable)
    # Assert
    with refusal:
        versions.load(folder, IMAGE)


def _program(tmp_path: Path, body: str) -> str:
    path = tmp_path / "count-projects"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return f"{path} --json"


def test_the_command_gets_the_version_last(tmp_path):
    # Arrange
    command = _program(
        tmp_path, f'[ "$1 $2" = "--json {V1}" ] && echo \'{{"count": 3}}\''
    )
    # Act
    count = versions.ask_command(command, V1)
    # Assert
    assert count == 3


@pytest.mark.parametrize(
    "body",
    [
        "exit 0",
        "echo no",
        "echo 0",
        "echo '{}'",
        """echo '{"count": "0"}'""",
        """echo '{"count": false}'""",
        """echo '{"count": -1}'""",
        """echo '{"count": 0}'; exit 1""",
        """printf '\\377'""",
    ],
)
def test_an_unclear_answer_is_no_answer(tmp_path, body):
    # Arrange
    command = _program(tmp_path, body)
    # Act
    refusal = pytest.raises(versions.UseUnknown)
    # Assert
    with refusal:
        versions.ask_command(command, V1)


@pytest.mark.parametrize("command", ["/no/such/program", "'open quote", ""])
def test_a_command_that_cannot_run_is_no_answer(command):
    # Arrange
    version = V1
    # Act
    refusal = pytest.raises(versions.UseUnknown)
    # Assert
    with refusal:
        versions.ask_command(command, version)


def test_an_answer_that_takes_too_long_is_no_answer(tmp_path):
    # Arrange
    command = _program(tmp_path, "exec sleep 5")
    # Act
    refusal = pytest.raises(versions.UseUnknown)
    # Assert
    with refusal:
        versions.ask_command(command, V1, within_s=0.2)
