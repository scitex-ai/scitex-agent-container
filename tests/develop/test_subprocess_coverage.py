"""Child interpreters are measured by coverage's own setting.

``patch = ["subprocess"]`` in pyproject.toml does the whole job. Loading the
tests must leave no file in site-packages, because it would stay in a shared
environment, and must not touch the coverage variables of the caller.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from coverage import CoverageData

_REPO = Path(__file__).resolve().parents[2]
_COVERAGE_KEYS = ("COVERAGE_PROCESS_START", "COVERAGE_PROCESS_CONFIG", "COVERAGE_FILE")

_LOAD_CONFTEST = """\
import json, os, runpy, sysconfig
from pathlib import Path

hook = Path(sysconfig.get_paths()["purelib"]) / "{hook}"
opened = []

import sys
sys.addaudithook(
    lambda event, args: opened.append(str(args[0])) if event == "open" else None
)
runpy.run_path("{conftest}")
print(json.dumps({{
    "hook_touched": str(hook) in opened,
    "start": os.environ.get("COVERAGE_PROCESS_START"),
    "file": os.environ.get("COVERAGE_FILE"),
}}))
"""

_PARENT = """\
import subprocess, sys
subprocess.run(
    [sys.executable, "-c",
     "from scitex_agent_container._runners.a2a_proxy import _parse_argv; "
     "_parse_argv(['--name', 'x', '--upstream', 'http://127.0.0.1:1'])"],
    check=True,
)
"""


def _env_without_coverage() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _COVERAGE_KEYS}
    env["PYTHONPATH"] = os.pathsep.join(
        [str(_REPO / "src"), str(_REPO), env.get("PYTHONPATH", "")]
    )
    return env


@pytest.fixture(scope="module")
def after_conftest() -> dict:
    """What loading tests/conftest.py did to a fresh interpreter."""
    code = _LOAD_CONFTEST.format(
        hook="_scitex_agent_container_subprocess_coverage.pth",
        conftest=_REPO / "tests" / "conftest.py",
    )
    env = {
        **_env_without_coverage(),
        "COVERAGE_PROCESS_START": "",
        "COVERAGE_FILE": "file-of-the-caller",
    }
    child = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(child.stdout.splitlines()[-1])


def test_conftest_does_not_touch_a_start_file_in_site_packages(after_conftest):
    # Arrange
    key = "hook_touched"
    # Act
    touched = after_conftest[key]
    # Assert
    assert not touched


def test_conftest_keeps_the_coverage_variables_of_the_caller(after_conftest):
    # Arrange
    keys = ("start", "file")
    # Act
    kept = tuple(after_conftest[key] for key in keys)
    # Assert
    assert kept == ("", "file-of-the-caller")


def test_a_child_interpreter_is_measured_with_the_repo_settings(tmp_path):
    # Arrange
    script = tmp_path / "parent.py"
    script.write_text(_PARENT)
    # Act
    subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            f"--rcfile={_REPO / 'pyproject.toml'}",
            f"--data-file={tmp_path / '.coverage'}",
            str(script),
        ],
        env=_env_without_coverage(),
        cwd=tmp_path,
        check=True,
    )
    measured = set()
    for shard in tmp_path.glob(".coverage*"):
        data = CoverageData(basename=str(shard))
        data.read()
        measured |= {Path(name).name for name in data.measured_files()}
    # Assert
    assert "a2a_proxy.py" in measured
