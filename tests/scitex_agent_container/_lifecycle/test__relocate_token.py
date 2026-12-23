"""The move check finds a one-year Claude login on the target host."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._relocate_checks import check_credentials
from scitex_agent_container._lifecycle._relocate_preflight_facts import TargetFacts
from scitex_agent_container._lifecycle._relocate_probe_adapter import (
    questions_from_spec,
)
from scitex_agent_container._lifecycle._relocate_probe_script import (
    render_probe_script,
)
from scitex_agent_container._lifecycle._relocate_render import render_coordinator_env
from scitex_agent_container._lifecycle._relocate_token import (
    token_patterns_from_spec,
    token_section,
)

_STORE = ".scitex/agent-container/claude-login"


def _spec(**claude) -> dict:
    return {"spec": {"claude": claude}}


def _ask(home: Path, spec: dict) -> str:
    """Run the real shell lines with ``home`` as the target's home."""
    script = 'M="@"\n' + token_section(token_patterns_from_spec(spec))
    done = subprocess.run(
        ["sh", "-c", script], env={"HOME": str(home)}, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def target(tmp_path: Path) -> Path:
    folder = tmp_path / _STORE / "work"
    folder.mkdir(parents=True)
    (folder / "token").write_text("not-shown")
    return tmp_path


@pytest.mark.parametrize(
    "claude",
    [
        {"account": "work"},
        {"token_file": f"~/{_STORE}/work/token"},
        {"token_file": f"~/{_STORE}/*/token"},
    ],
    ids=["account", "file", "any-account"],
)
def test_finds_the_token_of_the_target(target, claude):
    # Arrange
    spec = _spec(**claude)
    # Act
    answer = _ask(target, spec)
    # Assert
    assert answer == f"@ token={target}/{_STORE}/work/token"


def test_reports_an_account_without_a_token(target):
    # Arrange
    spec = _spec(account="private")
    # Act
    answer = _ask(target, spec)
    # Assert
    assert answer == "@ token=none"


def test_a_path_cannot_run_a_command(target):
    # Arrange
    spec = _spec(token_file="~/x; touch $HOME/ran; #")
    # Act
    _ask(target, spec)
    # Assert
    assert not (target / "ran").exists()


@pytest.mark.parametrize(
    "claude",
    [{}, {"account": "../x"}, {"account": "work", "credentials_file": "/c.json"}],
    ids=["no-login", "no-account-name", "login-file"],
)
def test_does_not_ask_for_a_token_that_is_not_used(claude):
    # Arrange
    spec = _spec(**claude)
    # Act
    patterns = token_patterns_from_spec(spec)
    # Assert
    assert patterns == ()


@pytest.mark.parametrize(("found", "ok"), [("/h/token", True), ("", False)])
def test_only_the_token_counts_not_another_login(found, ok):
    # Arrange
    facts = TargetFacts(
        long_lived_token=found,
        credential_expires_in_s=9999.0,
        credential_refresh_token_present=True,
    )
    # Act
    check = check_credentials(facts)
    # Assert
    assert check.ok is ok


def test_a_login_without_a_date_is_not_called_expired():
    # Arrange
    facts = TargetFacts(
        credential_expires_in_s=-1.8e9, credential_refresh_token_present=True
    )
    # Act
    check = check_credentials(facts)
    # Assert
    assert "no real expiry date" in check.detail


def test_an_image_given_by_name_is_looked_up_in_the_targets_home(tmp_path):
    # Arrange
    folder = tmp_path / ".scitex/agent-container/containers"
    folder.mkdir(parents=True)
    (folder / "sac-base.sif").write_text("x")
    spec = {"spec": {"apptainer": {"image": "sac-base"}}}
    script = render_probe_script(questions_from_spec(spec, env={}))
    lines = script.splitlines()
    start = next(i for i, line in enumerate(lines) if "sac-base.sif" in line)
    # Act
    done = subprocess.run(
        ["sh", "-c", "\n".join(['M="@"', *lines[start : start + 5]])],
        env={"HOME": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    # Assert
    assert done.stdout.strip() == "@ image=present"


def test_on_a_host_only_the_hub_address_can_be_missing():
    # Arrange
    env: dict[str, str] = {}
    # Act
    text = "\n".join(render_coordinator_env(env, on_host=True))
    # Assert
    assert [n for n in text.split() if n.startswith("SAC_")] == [
        "SAC_RELOCATE_HUB_ADDR"
    ]
