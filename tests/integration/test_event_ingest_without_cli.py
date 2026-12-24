"""``event ingest KIND`` stores an event without loading the CLI.

Every agent runs this command as a hook on every tool call. The console entry
answers it itself; whatever does not fit goes through the CLI, with the same
event as a result.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
EVENTS = Path(".scitex") / "agent-container" / "runtime" / "events"

#: What the installed console script does, then the names of all modules.
ENTRY = """\
import sys
from _scitex_agent_container_bootstrap import cli_entry_point
try:
    code = cli_entry_point()
except SystemExit as exc:
    code = exc.code
print("\\n".join(["", "MODULES", *sys.modules]))
sys.exit(code)
"""

BASH = {"tool_name": "Bash", "tool_input": {"command": "ls", "run_in_background": 1}}


@pytest.fixture
def ingest(tmp_path):
    """Run the console entry in a home of its own; the working folder is there."""

    def _run(*args: str, stdin: str = "{}", path: str = "", **env: str):
        base = {
            "HOME": str(tmp_path),
            "PATH": os.environ["PATH"],
            "PYTHONPATH": os.pathsep.join(
                p for p in (path, str(SRC), os.environ.get("PYTHONPATH", "")) if p
            ),
        }
        return subprocess.run(
            [sys.executable, "-c", ENTRY, "event", "ingest", *args],
            input=stdin,
            env={**base, **env},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    return _run


def _modules(done: subprocess.CompletedProcess) -> set[str]:
    return set(done.stdout.partition("MODULES\n")[2].split())


def _records(home: Path, agent: str) -> list[dict]:
    lines = (home / EVENTS / f"{agent}.jsonl").read_text().splitlines()
    return [{**json.loads(line), "ts": ""} for line in lines]


def test_the_hook_command_loads_no_cli(ingest):
    # Arrange
    slow = {"click", "yaml", "importlib.metadata", "scitex_agent_container.cli"}
    # Act
    done = ingest("pretool", SCITEX_AGENT_CONTAINER_AGENT="a")
    # Assert
    assert (_modules(done) & slow, "json" in _modules(done)) == (set(), True)


@pytest.mark.parametrize("kind", ["pretool", "posttool", "prompt", "stop", "OTHER"])
@pytest.mark.parametrize(
    "stdin",
    [
        pytest.param(json.dumps(BASH), id="bash"),
        pytest.param(
            json.dumps({**BASH, "tool_response": {"output": "token=abc \u3042"}}),
            id="secret in the output",
        ),
        pytest.param('{"prompt": "hello", "stop_hook_active": true}', id="no tool"),
        pytest.param("{not json", id="malformed"),
        pytest.param("", id="empty"),
        pytest.param(json.dumps({"prompt": "x" * 200_000}), id="long"),
    ],
)
def test_the_event_is_the_one_the_cli_stores(ingest, tmp_path, kind, stdin):
    # Arrange
    ingest(kind, "--agent", "cli", stdin=stdin)
    # Act
    ingest(kind, stdin=stdin, SCITEX_AGENT_CONTAINER_AGENT="hook")
    # Assert
    assert _records(tmp_path, "hook") == _records(tmp_path, "cli")


def test_a_flag_goes_through_the_cli(ingest):
    # Arrange
    args = ("pretool", "--agent", "a")
    # Act
    done = ingest(*args)
    # Assert
    assert "click" in _modules(done)


def test_an_unknown_kind_is_still_refused(ingest):
    # Arrange
    kind = "nonsense"
    # Act
    done = ingest(kind)
    # Assert
    assert done.returncode == 2


def test_an_agent_name_from_the_host_config_is_used(ingest, tmp_path):
    # Arrange
    config = tmp_path / ".scitex" / "agent-container" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
        "spec:\n  fleet_default_env:\n    SCITEX_AGENT_CONTAINER_AGENT: configured\n"
    )
    # Act
    ingest("stop")
    # Assert
    assert len(_records(tmp_path, "configured")) == 1


def test_another_layout_of_scitex_config_loses_no_event(ingest, tmp_path):
    # Arrange: the same resolver, but not in the module that the entry expects
    import scitex_config._ecosystem._local_state as resolver

    other = tmp_path / "other" / "scitex_config" / "_ecosystem"
    other.mkdir(parents=True)
    (other.parent / "__init__.py").write_text("")
    (other / "__init__.py").write_text("from . import local_state\n")
    (other / "local_state.py").write_text(Path(resolver.__file__).read_text())
    # Act
    ingest(
        "stop",
        path=str(tmp_path / "other"),
        SCITEX_AGENT_CONTAINER_AGENT="a",
    )
    # Assert
    assert len(_records(tmp_path, "a")) == 1
