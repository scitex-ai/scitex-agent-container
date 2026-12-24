"""``spec.host_programs``: what may be written, and what an entry permits.

No mocks. AAA, one assertion per test.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest
import yaml

from scitex_agent_container.config import load_config
from scitex_agent_container.config._acl_validation import validate_phase3_acl
from scitex_agent_container.config._host_programs import (
    decode_host_programs,
    encode_host_programs,
    host_program_problems,
    parse_host_programs,
    permits,
)
from tests.scitex_agent_container._helpers.explicit_spec import explicit_spec

SEND = ["bash", "/srv/bin/send.sh"]


@pytest.mark.parametrize(
    "entry",
    [
        SEND,
        ["python3", "/srv/bin/anywhere.py"],
        ["/srv/venv/bin/python3.12", "/srv/bin/anywhere.py", "--fast"],
        ["/srv/bin/send.sh"],
        ["hostname"],
        ["systemctl", "--user", "status"],
        ["gh", "api", "repos/a/b"],
    ],
)
def test_an_entry_that_names_one_program_is_valid(entry):
    # Arrange
    value = [entry]
    # Act
    problems = host_program_problems(value)
    # Assert
    assert problems == []


@pytest.mark.parametrize(
    "entry",
    [
        ["bash"],
        ["/bin/sh"],
        ["python3"],
        ["python3.12"],
        ["/usr/bin/python3.12"],
        ["BASH"],
        ["bash", "-c"],
        ["bash", "-c", "/srv/bin/send.sh"],
        ["python3", "-m", "pip"],
        ["bash", "send.sh"],
        ["awk", "BEGIN{}"],
    ],
)
def test_an_interpreter_without_an_absolute_script_is_refused(entry):
    # Arrange
    value = [entry]
    # Act
    problems = host_program_problems(value)
    # Assert
    assert "must be the absolute path of one script" in "".join(problems)


@pytest.mark.parametrize(
    "entry",
    [
        ["env"],
        ["/usr/bin/env", "bash", "/srv/bin/send.sh"],
        ["ssh", "host", "/srv/bin/send.sh"],
        ["systemd-run", "--user", "/srv/bin/send.sh"],
        ["xargs"],
        ["sudo", "/srv/bin/send.sh"],
        ["timeout", "5", "/srv/bin/send.sh"],
        ["busybox", "sh"],
    ],
)
def test_a_program_that_runs_any_command_is_refused(entry):
    # Arrange
    value = [entry]
    # Act
    problems = host_program_problems(value)
    # Assert
    assert "would permit every program" in "".join(problems)


@pytest.mark.parametrize(
    "entry",
    [
        [],
        "bash /srv/bin/send.sh",
        ["bash /srv/bin/send.sh"],
        ["bash", 5],
        ["bash", ""],
        ["./send.sh"],
        ["bin/send.sh"],
        ["bash", "/srv/bin/../bin/send.sh"],
        ["bash", "/srv//bin/send.sh"],
        ["bash", "//srv/bin/send.sh"],
        ["bash", "~/send.sh"],
    ],
)
def test_a_malformed_entry_is_refused_by_its_index(entry):
    # Arrange
    value = [SEND, entry]
    # Act
    problems = host_program_problems(value)
    # Assert
    assert [p.split(" ")[0] for p in problems] == ["spec.host_programs[1]"]


def test_a_link_to_a_shell_counts_as_that_shell(tmp_path: Path):
    # Arrange
    link = tmp_path / "helper"
    link.symlink_to("/bin/bash")
    # Act
    problems = host_program_problems([[str(link)]])
    # Assert
    assert "must be the absolute path of one script" in "".join(problems)


def test_an_absent_field_means_no_restriction():
    # Arrange
    spec: dict = {}
    # Act
    programs = parse_host_programs(spec)
    # Assert
    assert programs is None


def test_an_empty_list_is_kept_apart_from_an_absent_field():
    # Arrange
    spec = {"host_programs": []}
    # Act
    programs = parse_host_programs(spec)
    # Assert
    assert programs == []


def test_a_field_without_a_value_is_an_error():
    # Arrange
    spec = {"host_programs": None}
    # Act
    errors = validate_phase3_acl(spec)
    # Assert
    assert "must be a list of programs, got NoneType" in "".join(errors)


@pytest.mark.parametrize("programs", [None, [], [SEND]])
def test_the_stored_text_reads_back_as_written(programs):
    # Arrange
    text = encode_host_programs(programs)
    # Act
    back = decode_host_programs(text)
    # Assert
    assert back == programs


def test_further_arguments_are_permitted():
    # Arrange
    argv = [*SEND, "--to", "someone"]
    # Act
    ok = permits([SEND], argv)
    # Assert
    assert ok


@pytest.mark.parametrize(
    "argv",
    [
        ["bash"],
        ["bash", "-c", "/srv/bin/send.sh"],
        ["bash", "-x", "/srv/bin/send.sh"],
        ["bash", "/srv/bin/send.sh.bak"],
        ["bash", "/srv/bin/../bin/send.sh"],
        ["/bin/bash", "/srv/bin/send.sh"],
        ["bash /srv/bin/send.sh"],
        ["send.sh", "bash", "/srv/bin/send.sh"],
    ],
)
def test_anything_but_the_exact_elements_is_not_permitted(argv):
    # Arrange
    programs = [SEND]
    # Act
    ok = permits(programs, argv)
    # Assert
    assert not ok


def test_an_empty_list_permits_nothing():
    # Arrange
    programs: list[list[str]] = []
    # Act
    ok = permits(programs, ["true"])
    # Assert
    assert not ok


def _load(tmp_path: Path, **extra):
    path = tmp_path / "limited" / "spec.yaml"
    path.parent.mkdir()
    spec = explicit_spec(
        {
            "runtime": "apptainer",
            "host": "${HOSTNAME}",
            "workdir": "/home/agent/work",
            "apptainer": {"image": "x.sif", "binds": []},
            "claude": {"model": "sonnet"},
        }
    )
    body = {
        "apiVersion": "scitex-agent-container/v3",
        "kind": "Agent",
        "spec": {**spec, **extra},
    }
    path.write_text(yaml.safe_dump(body))
    return load_config(path)


def test_a_loaded_spec_carries_its_list(tmp_path: Path):
    # Arrange
    programs = [SEND]
    # Act
    config = _load(tmp_path, host_programs=programs)
    # Assert
    assert config.host_programs == programs


def test_a_loaded_spec_without_the_field_has_no_list(tmp_path: Path):
    # Arrange
    extra: dict = {}
    # Act
    config = _load(tmp_path, **extra)
    # Assert
    assert config.host_programs is None


def test_a_spec_that_permits_a_bare_shell_does_not_load(tmp_path: Path):
    # Arrange
    programs = [["bash"]]
    # Act
    act = partial(_load, tmp_path, host_programs=programs)
    # Assert
    with pytest.raises(ValueError, match="absolute path of one script"):
        act()
