"""One task for a sealed agent (``sac sandbox exec-agent``): inputs, instance, verdict.

The run itself needs apptainer, an image and a login; it was tried on a real
host. Here: everything around it, on real files.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._sandbox._agent_run import (
    EXIT_CODES,
    _answer,
    _collect,
    _judge,
    _missing,
    build_task,
    input_hashes,
    task_config,
)
from scitex_agent_container._sandbox._layout import RunPaths
from scitex_agent_container._sandbox._spec import parse_sandbox
from scitex_agent_container.config._claude_spec import ClaudeSpec
from scitex_agent_container.config._types import StartupCommand

SANDBOX = {
    "tools": ["Bash", "Read"],
    "egress": {"allow": ["api.anthropic.com:443"]},
    "env": {"allow": [], "model_key": "CLAUDE_CODE_OAUTH_TOKEN"},
    "run": {"root": "/srv/sac-unit-runs", "size": "64M", "after": "archive"},
}
DONE = {"type": "result", "is_error": False, "result": "ok"}


def _config(**changes):
    config = SimpleNamespace(
        name="reader",
        harness="anthropic",
        sandbox=parse_sandbox({"sandbox": SANDBOX}),
        workdir="/somewhere",
        apptainer=SimpleNamespace(binds=["/opt/a:/opt/a:ro"]),
        claude=ClaudeSpec(flags=["--effort", "low"], session="continue"),
        startup_commands=[StartupCommand(command="true")],
    )
    for key, value in changes.items():
        setattr(config, key, value)
    return config


@pytest.fixture
def folder(tmp_path) -> Path:
    source = tmp_path / "in"
    source.mkdir()
    (source / "paper.txt").write_text("words\n")
    return source


def _task(folder: Path, config=None, **changes):
    args = {
        "input_dir": folder,
        "prompt": "Count the words.",
        "expect": ["report.md"],
        "out": folder.parent / "out",
        "timeout_s": 60,
    }
    args.update(changes)
    return build_task(config or _config(), **args)


def test_a_complete_call_is_accepted(folder):
    # Arrange
    expect = ["report.md", "report.md", "sub/report.json"]
    # Act
    task = _task(folder, expect=expect)
    # Assert
    assert task.expect == ("report.md", "sub/report.json")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"input_dir": "/no/such/folder"}, "not a folder"),
        ({"prompt": " \n"}, "is empty"),
        ({"expect": []}, "at least one"),
        ({"expect": ["../report.md"]}, "below outputs"),
        ({"expect": ["/etc/passwd"]}, "below outputs"),
        ({"timeout_s": 0}, "--timeout"),
        ({"out": "/no/such/folder/out"}, "does not exist"),
    ],
)
def test_a_wrong_call_is_refused(folder, changes, message):
    # Arrange
    call = dict(changes)
    # Act
    # Assert
    with pytest.raises(ValueError, match=message):
        _task(folder, **call)


def test_an_existing_result_folder_is_refused(folder):
    # Arrange
    out = folder.parent / "out"
    out.mkdir()
    # Act
    # Assert
    with pytest.raises(ValueError, match="already exists"):
        _task(folder, out=out)


def test_a_link_in_the_input_is_refused(folder):
    # Arrange
    (folder / "more").symlink_to("/etc")
    # Act
    # Assert
    with pytest.raises(ValueError, match="symbolic link"):
        _task(folder)


def test_an_agent_that_is_not_sealed_is_refused(folder):
    # Arrange
    config = _config(sandbox=None)
    # Act
    # Assert
    with pytest.raises(ValueError, match="not a sealed agent"):
        _task(folder, config)


@pytest.mark.parametrize(
    "limit", [{"launch_guard": "/opt/guard"}, {"memory_max": "2G"}]
)
def test_a_limit_that_one_task_does_not_apply_is_refused(folder, limit):
    # Arrange
    config = _config(apptainer=SimpleNamespace(binds=[], **limit))
    # Act
    # Assert
    with pytest.raises(ValueError, match="would run without it"):
        _task(folder, config)


def test_another_harness_is_refused(folder):
    # Arrange
    config = _config(harness="hermes")
    # Act
    # Assert
    with pytest.raises(ValueError, match="only Claude Code and Codex"):
        _task(folder, config)


def test_the_instance_mounts_the_input_read_only(tmp_path):
    # Arrange
    config = _config()
    # Act
    one = task_config(config, "reader-1", tmp_path / "task", tmp_path / "in")
    # Assert
    assert f"{tmp_path / 'in'}:/task/inputs:ro" in one.apptainer.binds


def test_the_instance_starts_a_new_conversation_in_print_mode(tmp_path):
    # Arrange
    config = _config()
    # Act
    one = task_config(config, "reader-1", tmp_path / "task", tmp_path / "in")
    # Assert
    assert (one.claude.session, one.claude.flags[-2:]) == (
        "fresh",
        ["--print", "--output-format=json"],
    )


def test_the_task_is_read_on_stdin_after_the_other_startup_steps(tmp_path):
    # Arrange
    config = _config()
    # Act
    one = task_config(config, "reader-1", tmp_path / "task", tmp_path / "in")
    # Assert
    assert [c.command for c in one.startup_commands] == [
        "true",
        "exec < /task/task.md",
    ]


def test_the_definition_itself_stays_as_it_was(tmp_path):
    # Arrange
    config = _config()
    # Act
    task_config(config, "reader-1", tmp_path / "task", tmp_path / "in")
    # Assert
    assert (config.name, config.apptainer.binds) == ("reader", ["/opt/a:/opt/a:ro"])


def test_input_hashes_can_be_checked_with_sha256sum(folder):
    # Arrange
    known = "a8f30d2e0e5f6ff9f5cd2a3aebc6cb44d5d3b1aae5bb0f6ec4e1ab2d2a5b7a90"
    # Act
    line = input_hashes(folder)
    # Assert
    assert line.endswith("  paper.txt\n") and len(line.split()[0]) == len(known)


@pytest.mark.parametrize(
    ("status", "answer", "missing", "verdict"),
    [
        (0, DONE, [], "finished"),
        (0, DONE, ["report.md"], "file-missing"),
        (0, {}, [], "agent-failed"),
        (1, DONE, [], "agent-failed"),
        (0, {**DONE, "is_error": True}, [], "agent-failed"),
        (124, {}, ["report.md"], "timeout"),
        (96, {}, ["report.md"], "could-not-start"),
    ],
)
def test_every_ending_has_its_own_word(status, answer, missing, verdict):
    # Arrange
    expected = EXIT_CODES[verdict]
    # Act
    word, _ = _judge(status, answer, missing)
    # Assert
    assert EXIT_CODES[word] == expected


def test_the_closing_record_is_found_behind_other_output(tmp_path):
    # Arrange
    rp = RunPaths(tmp_path)
    rp.out.mkdir()
    (rp.out / "stdout.log").write_text(f"bootstrap\n[1]\n{json.dumps(DONE)}\n")
    # Act
    answer = _answer(_config(), rp)
    # Assert
    assert answer == DONE


def test_an_empty_file_and_a_link_count_as_missing(tmp_path):
    # Arrange
    (tmp_path / "empty.md").write_text("")
    (tmp_path / "link.md").symlink_to("/etc/hostname")
    (tmp_path / "good.md").write_text("text")
    # Act
    missing = _missing(tmp_path, ("empty.md", "link.md", "good.md"))
    # Assert
    assert missing == ["empty.md", "link.md"]


def test_a_file_behind_a_linked_folder_counts_as_missing(tmp_path):
    # Arrange
    outputs = tmp_path / "outputs"
    outputs.mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "other/report.md").write_text("not the agent's")
    (outputs / "sub").symlink_to(tmp_path / "other")
    # Act
    missing = _missing(outputs, ("sub/report.md",))
    # Assert
    assert missing == ["sub/report.md"]


@pytest.fixture
def collected(tmp_path) -> Path:
    rp = RunPaths(tmp_path / "run")
    outputs = tmp_path / "run/task/outputs"
    for made in (rp.out, outputs, rp.home / ".claude/projects/-task"):
        made.mkdir(parents=True)
    (outputs / "report.md").write_text("text")
    (outputs / "report.md").chmod(0o000)
    (outputs / "secret").symlink_to("/etc/hostname")
    (rp.out / "egress_blocked.jsonl").write_text("{}\n")
    (rp.home / ".claude/projects/-task/a.jsonl").write_text("{}\n")
    part = tmp_path / "part"
    part.mkdir()
    _collect(rp, outputs, rp.home / ".claude/projects", part)
    return part


def test_results_and_evidence_are_handed_over_without_links(collected):
    # Arrange
    root = collected
    # Act
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
    # Assert
    assert files == [
        "evidence/conversation/-task/a.jsonl",
        "evidence/egress_blocked.jsonl",
        "outputs/report.md",
    ]
