"""The image for customers: its build context, its name and the files beside it."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg import (
    _image_files,
    _image_secrets,
    _image_versions,
)
from scitex_agent_container.cli_pkg import _image_source_build as source_build
from scitex_agent_container.cli_pkg import _image_workspace as workspace
from scitex_agent_container.cli_pkg import image_group as ig

SOURCE = "scitex-stats @ git+https://example.org/scitex-stats@v1.4.2"
CONTENTS = {
    "python_version": "3.12.0",
    "python": [{"name": "scitex-stats", "version": "1.4.2"}],
    "debian": [{"name": "git", "version": "1:2.47.3-0"}],
}


@pytest.fixture
def apptainer_that_lists(tmp_path, env_save_restore):
    """A real ``apptainer`` program on PATH that answers with CONTENTS."""
    program = tmp_path / "bin" / "apptainer"
    program.parent.mkdir()
    program.write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(CONTENTS)}\nEOF\n")
    program.chmod(0o755)
    env_save_restore.set("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    return program


@pytest.fixture
def recorded_build():
    """Replace the apptainer build by one that writes a small file.

    The look for secrets needs a real image; here it finds none.
    """
    calls = []

    def build(**arguments):
        calls.append(arguments)
        folder = arguments["output_dir"] / arguments["image_name"]
        folder.mkdir(parents=True, exist_ok=True)
        version = f"2026-1225-04000{len(calls) - 1}"
        sif = folder / f"{arguments['image_name']}-{version}.sif"
        sif.write_bytes(b"image")
        return sif

    saved = source_build._container_build, workspace._look_for_secrets
    source_build._container_build = build
    workspace._look_for_secrets = lambda sif, own: _image_secrets.Report(files=1)
    try:
        yield calls
    finally:
        source_build._container_build, workspace._look_for_secrets = saved


def _own_list(output: Path) -> Path:
    path = output.parent / "own.yaml"
    path.write_text("private_packages: [ours]\nprivate_text: [ours]\n")
    return path


def _build(output: Path, *sources: str) -> Path:
    return workspace.build(
        recipes_dir=ig._RECIPES_DIR,
        output_dir=output,
        trial_sources=sources,
        own_list=_own_list(output),
    )


def _states(output: Path) -> list[str]:
    listed = _image_versions.load(output / workspace.IMAGE_NAME, workspace.IMAGE_NAME)
    return [entry["state"] for entry in listed["versions"]]


def _finds_a_key(sif, own):
    finding = _image_secrets.Finding("private key", "/etc/key")
    return _image_secrets.Report(files=1, findings=[finding])


def _cannot_read(sif, own):
    raise _image_files.ImageUnreadable("the image ends inside /etc/key")


@pytest.mark.parametrize(
    "inside",
    [
        "apptainer-workspace.def",
        "parts/downloads.sh",
        "parts/japanese-papers.sh",
        "parts/japanese-figures.sh",
        "parts/tex-packages.txt",
        "parts/yq.sh",
        "workspace/check_image.py",
        "workspace/left-out.txt",
        "workspace/profile.sh",
        "workspace/requirements.txt",
        "workspace/trial-sources.txt",
        "workspace/try-image.sh",
    ],
)
def test_the_build_context_has_every_file_the_recipe_uses(tmp_path, inside):
    # Arrange
    context = tmp_path / "context"
    # Act
    workspace.stage(ig._RECIPES_DIR, context, ())
    # Assert
    assert (context / inside).is_file()


def test_the_build_context_has_no_code_of_sac(tmp_path):
    # Arrange
    context = tmp_path / "context"
    # Act
    workspace.stage(ig._RECIPES_DIR, context, ())
    # Assert
    assert sorted(path.name for path in context.iterdir()) == [
        "apptainer-workspace.def",
        "parts",
        "workspace",
    ]


@pytest.mark.parametrize(("sources", "text"), [((), ""), ((SOURCE,), f"{SOURCE}\n")])
def test_only_a_trial_names_other_sources(tmp_path, sources, text):
    # Arrange
    context = tmp_path / "context"
    # Act
    workspace.stage(ig._RECIPES_DIR, context, sources)
    # Assert
    assert (context / "workspace/trial-sources.txt").read_text() == text


@pytest.mark.parametrize(
    ("sources", "name"),
    [((), "scitex-workspace"), ((SOURCE,), "scitex-workspace-trial")],
)
def test_a_trial_has_a_name_of_its_own(
    tmp_path, recorded_build, apptainer_that_lists, sources, name
):
    # Arrange
    output = tmp_path / "out"
    # Act
    built = _build(output, *sources)
    # Assert
    assert built == output / name / f"{name}-2026-1225-040000.sif"


def test_the_package_list_is_beside_the_image(
    tmp_path, recorded_build, apptainer_that_lists
):
    # Arrange
    expected = {
        "image": "scitex-workspace-2026-1225-040000",
        "sha256": hashlib.sha256(b"image").hexdigest(),
        "size_bytes": 5,
        **CONTENTS,
    }
    # Act
    built = _build(tmp_path / "out")
    # Assert
    assert json.loads(built.with_suffix(".packages.json").read_text()) == expected


def test_the_checksum_file_is_what_sha256sum_reads(
    tmp_path, recorded_build, apptainer_that_lists
):
    # Arrange
    digest = hashlib.sha256(b"image").hexdigest()
    # Act
    built = _build(tmp_path / "out")
    # Assert
    assert Path(f"{built}.sha256").read_text() == f"{digest}  {built.name}\n"


def test_an_image_that_does_not_answer_is_an_error(tmp_path, apptainer_that_lists):
    # Arrange
    apptainer_that_lists.write_text("#!/bin/sh\necho broken >&2\nexit 255\n")
    sif = tmp_path / "scitex-workspace.sif"
    sif.write_bytes(b"image")
    # Act
    call = pytest.raises(workspace.ImageContentsUnreadable, match="broken")
    # Assert
    with call:
        workspace.write_release_files(sif)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["base", "--trial-source", SOURCE], "only for workspace"),
        (["workspace", "--reproducible"], "not available for workspace"),
        (["base", "--alarm"], "only for workspace"),
    ],
)
def test_options_that_do_not_fit_are_refused(arguments, message):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(ig.image_group, ["build", *arguments, "--dry-run"])
    # Assert
    assert (result.exit_code, message in result.output) == (2, True)


def test_a_new_version_waits_for_its_verdict(
    tmp_path, recorded_build, apptainer_that_lists
):
    # Arrange
    output = tmp_path / "out"
    # Act
    _build(output)
    # Assert
    assert (_states(output), (output / "scitex-workspace.sif").exists()) == (
        ["built"],
        False,
    )


def test_a_trial_is_not_in_the_list(tmp_path, recorded_build, apptainer_that_lists):
    # Arrange
    output = tmp_path / "out"
    # Act
    _build(output, SOURCE)
    # Assert
    assert (_states(output), (output / "scitex-workspace-trial.sif").exists()) == (
        [],
        True,
    )


@pytest.mark.parametrize(
    ("answer", "why"),
    [(_finds_a_key, "private key: /etc/key"), (_cannot_read, "ends inside /etc/key")],
)
def test_an_image_that_fails_the_check_is_refused(
    tmp_path, recorded_build, apptainer_that_lists, answer, why
):
    # Arrange
    workspace._look_for_secrets = answer
    # Act
    refusal = pytest.raises(workspace.ImageRefused, match=why)
    # Assert
    with refusal:
        _build(tmp_path / "out")


def test_a_refused_image_is_not_among_the_others(
    tmp_path, recorded_build, apptainer_that_lists
):
    # Arrange
    output = tmp_path / "out"
    _build(output)
    workspace._look_for_secrets = _finds_a_key
    # Act
    with contextlib.suppress(workspace.ImageRefused):
        _build(output)
    # Assert
    assert (_states(output), len(list(output.glob("scitex-workspace/*.sif")))) == (
        ["built"],
        1,
    )


def test_without_a_list_of_own_names_nothing_is_built(
    tmp_path, recorded_build, env_save_restore
):
    # Arrange
    env_save_restore.set("HOME", str(tmp_path))
    # Act
    with contextlib.suppress(_image_secrets.OwnListInvalid):
        workspace.build(recipes_dir=ig._RECIPES_DIR, output_dir=tmp_path / "out")
    # Assert
    assert recorded_build == []


def _run_build(tmp_path, *arguments):
    saved = ig._CONTAINERS_DIR
    ig._CONTAINERS_DIR = tmp_path / "containers"
    own = str(_own_list(ig._CONTAINERS_DIR))
    command = ["build", "workspace", "--yes", "--no-nice", "--own-list", own]
    try:
        return CliRunner().invoke(ig.image_group, [*command, *arguments])
    finally:
        ig._CONTAINERS_DIR = saved


def test_the_command_builds_the_workspace(
    tmp_path, recorded_build, apptainer_that_lists
):
    # Arrange
    expected = [("scitex-workspace", tmp_path / "containers/scitex-workspace/new")]
    # Act
    _run_build(tmp_path)
    # Assert
    assert [(c["image_name"], c["output_dir"]) for c in recorded_build] == expected


def test_a_refused_image_gives_status_1_and_one_line(
    tmp_path, recorded_build, apptainer_that_lists
):
    # Arrange
    workspace._look_for_secrets = _finds_a_key
    # Act
    result = _run_build(tmp_path)
    # Assert
    assert (result.exit_code, result.stderr.count("not published")) == (1, 1)


def test_the_alarm_command_gets_the_reason(
    tmp_path, recorded_build, apptainer_that_lists, env_save_restore
):
    # Arrange
    env_save_restore.set("SAC_EVENT_LOG", str(tmp_path / "events.jsonl"))
    workspace._look_for_secrets = _finds_a_key
    told = tmp_path / "told"
    # Act
    _run_build(tmp_path, "--alarm", "--alarm-command", f"tee {told}")
    # Assert
    assert "private key: /etc/key" in told.read_text()
