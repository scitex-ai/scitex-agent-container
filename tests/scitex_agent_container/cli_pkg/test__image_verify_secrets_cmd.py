"""The answer of ``sac image verify-no-secrets``: clean, found, not checked."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg.image_group import image_group

SECRET = "gh" + "p_" + "a1B2" * 9


@pytest.fixture
def image(tmp_path):
    root = tmp_path / "image"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "hostname").write_text("container\n")
    return root


@pytest.fixture
def own_list(tmp_path):
    path = tmp_path / "own.yaml"
    path.write_text("private_packages: [ours]\nprivate_text: ['corp-name']\n")
    return path


def _verify(*arguments):
    return CliRunner().invoke(image_group, ["verify-no-secrets", *map(str, arguments)])


def test_a_clean_image_gives_status_0(image, own_list):
    # Arrange
    arguments = (image, "--own-list", own_list)
    # Act
    result = _verify(*arguments)
    # Assert
    assert result.exit_code == 0


def test_an_own_name_gives_status_1(image, own_list):
    # Arrange
    (image / "etc" / "motd").write_text("welcome to corp-name")
    # Act
    result = _verify(image, "--own-list", own_list)
    # Assert
    assert (result.exit_code, "own address: /etc/motd" in result.output) == (1, True)


@pytest.mark.parametrize(("options", "status"), [([], 1), (["--internal"], 0)])
def test_an_own_name_in_a_package_is_allowed_only_inside(
    image, own_list, options, status
):
    # Arrange
    package = image / "usr/lib/python3/site-packages/public"
    package.mkdir(parents=True)
    (package / "x.py").write_text("# corp-name")
    # Act
    result = _verify(image, "--own-list", own_list, *options)
    # Assert
    assert result.exit_code == status


@pytest.mark.parametrize("form", [[], ["--json"]])
def test_a_secret_is_named_by_path_and_never_shown(image, form):
    # Arrange
    (image / "etc" / "notes").write_text(SECRET)
    # Act
    result = _verify(image, "--no-own-list", *form)
    # Assert
    assert (
        result.exit_code,
        "/etc/notes" in result.output,
        SECRET[4:12] in result.output,
    ) == (1, True, False)


def test_an_image_that_cannot_be_read_gives_status_3(image):
    # Arrange
    (image / "etc" / "hostname").chmod(0)
    # Act
    result = _verify(image, "--no-own-list")
    # Assert
    assert result.exit_code == 3


def test_a_folder_without_files_is_not_clean(tmp_path):
    # Arrange
    empty = tmp_path / "empty"
    empty.mkdir()
    # Act
    result = _verify(empty, "--no-own-list")
    # Assert
    assert result.exit_code == 3


def test_a_missing_list_of_own_names_is_not_clean(image, tmp_path, env_save_restore):
    # Arrange
    env_save_restore.set("HOME", str(tmp_path / "home"))
    # Act
    result = _verify(image)
    # Assert
    assert result.exit_code == 3


def test_json_gives_the_result(image, own_list):
    # Arrange
    (image / "etc" / ".netrc").write_text("machine")
    # Act
    result = json.loads(_verify(image, "--own-list", own_list, "--json").stdout)
    # Assert
    assert result == {
        "image": str(image),
        "status": "found",
        "problem": "",
        "own_names_checked": True,
        "internal": False,
        "files": 2,
        "size_bytes": 17,
        "findings": [{"rule": "secret file name", "path": "/etc/.netrc"}],
        "known": [],
    }
