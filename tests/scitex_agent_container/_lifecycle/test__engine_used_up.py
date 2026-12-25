"""An agent whose accounts are used up stays on the engine its spec allows."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from scitex_agent_container._lifecycle._engine_select import (
    check_engine_before_stop,
    select_engine_at_start,
)
from scitex_agent_container._lifecycle._engine_used_up import (
    begin_stay,
    end_stay,
    read_stay,
    stay_path,
)
from scitex_agent_container.cli_pkg.build_cmds import check
from scitex_agent_container.config import load_config, validate_config
from tests.scitex_agent_container._reconcile._fleet import write_spec

ENGINES = {
    "opus": {"harness": "anthropic", "model": "claude-opus-4-8[1m]"},
    "sonnet": {"harness": "anthropic", "model": "sonnet"},
    "gpt": {
        "harness": "codex",
        "model": "gpt-5",
        "subscription": {"provider": "openai", "account": "openai:*"},
    },
}


@pytest.fixture
def runtime_dir(tmp_path: Path):
    name = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"
    saved = os.environ.get(name)
    os.environ[name] = str(tmp_path / "runtime")
    yield tmp_path / "runtime"
    if saved is None:
        del os.environ[name]
    else:
        os.environ[name] = saved


@pytest.fixture
def spec(tmp_path: Path, runtime_dir: Path):
    """Write the spec of ``alpha`` with this value of the key; its path."""

    def _spec(allowed: object = "gpt") -> Path:
        path = write_spec(tmp_path / "agents", "alpha")
        document = yaml.safe_load(path.read_text())
        document["spec"] |= {"engines": ENGINES, "engine": "opus"}
        if allowed is not None:
            document["spec"]["engine_when_used_up"] = allowed
        path.write_text(yaml.safe_dump(document))
        return path

    return _spec


def _started(path: Path, requested: str | None = None, **options) -> str:
    config = load_config(path)
    select_engine_at_start(config, requested, probe=False, **options)
    return config.engine_key


def test_a_start_without_an_engine_stays_on_the_other_one(spec):
    # Arrange
    path = spec()
    begin_stay("alpha", "gpt")
    # Act
    engine = _started(path)
    # Assert
    assert engine == "gpt"


def test_without_a_stay_the_spec_decides(spec):
    # Arrange
    path = spec()
    # Act
    engine = _started(path)
    # Assert
    assert engine == "opus"


def test_an_engine_that_a_person_names_wins(spec):
    # Arrange
    path = spec()
    begin_stay("alpha", "gpt")
    # Act
    engine = _started(path, "sonnet")
    # Assert
    assert engine == "sonnet"


def test_a_single_task_does_not_follow_the_stay(spec):
    # Arrange
    path = spec()
    begin_stay("alpha", "gpt")
    # Act
    engine = _started(path, follow_stay=False)
    # Assert
    assert engine == "opus"


@pytest.mark.parametrize("allowed", [None, ""])
def test_a_stay_without_the_key_in_the_spec_counts_no_more(spec, allowed):
    # Arrange
    path = spec(allowed)
    begin_stay("alpha", "gpt")
    # Act
    engine = _started(path)
    # Assert
    assert engine == "opus"


@pytest.mark.parametrize(
    "content", ["", "{", "[]", "null", '{"engine": "gpt"}', '{"engine": 3, "since": 1}']
)
def test_a_damaged_file_takes_the_engine_of_the_spec(spec, content):
    # Arrange
    path = spec()
    begin_stay("alpha", "gpt")
    stay_path("alpha").write_text(content)
    # Act
    engine = _started(path)
    # Assert
    assert engine == "opus"


def test_an_unreadable_file_takes_the_engine_of_the_spec(spec):
    # Arrange
    path = spec()
    stay_path("alpha").mkdir(parents=True)
    # Act
    engine = _started(path)
    # Assert
    assert engine == "opus"


def test_the_check_before_a_stop_accepts_the_other_engine(spec):
    # Arrange
    path = spec()
    begin_stay("alpha", "gpt")
    # Act
    refused = check_engine_before_stop(str(path), None, probe=False)
    # Assert
    assert refused is None


def test_an_ended_stay_is_gone(spec):
    # Arrange
    config = load_config(spec())
    begin_stay("alpha", "gpt")
    # Act
    end_stay("alpha")
    # Assert
    assert read_stay(config) is None


@pytest.mark.parametrize(
    ("allowed", "words"),
    [
        ("typo", "names an engine nothing declares"),
        ("sonnet", "on Codex only"),
        (["gpt"], "must be one engine key"),
    ],
)
def test_a_key_that_cannot_work_is_refused_with_the_spec(spec, allowed, words):
    # Arrange
    path = spec(allowed)
    # Act
    errors = "\n".join(validate_config(path))
    # Assert
    assert words in errors


@pytest.mark.parametrize("allowed", ["gpt", "", None])
def test_a_key_that_works_or_is_empty_is_accepted(spec, allowed):
    # Arrange
    path = spec(allowed)
    # Act
    errors = validate_config(path)
    # Assert
    assert errors == []


def test_agents_check_names_the_engine_and_the_company(spec):
    # Arrange
    path = spec()
    # Act
    result = CliRunner().invoke(check, [str(path)])
    # Assert
    assert "the conversation goes to OpenAI" in " ".join(result.output.split())
