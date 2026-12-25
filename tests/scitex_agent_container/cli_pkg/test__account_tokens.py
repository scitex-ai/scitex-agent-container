"""Tests for ``sac accounts add-token`` and ``check-tokens``."""

from __future__ import annotations

import json
import time
from datetime import timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container._account.claude_tokens import (
    TokenState,
    save_token,
    store_root,
)
from scitex_agent_container.cli_pkg._account_tokens import (
    WIPE_SCREEN,
    _ask_token,
    add_token_cmd,
    check_tokens,
    check_tokens_cmd,
)


def test_the_printed_token_is_wiped_from_the_screen():
    # Arrange
    runner = CliRunner()
    # Act
    with runner.isolation(input="secret\n") as streams:
        _ask_token()
        shown = streams[0].getvalue().decode()
    # Assert
    assert (shown.endswith(WIPE_SCREEN), "secret" in shown) == (True, False)


def test_a_bad_account_name_is_refused_before_any_login(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(add_token_cmd, ["good", "../bad"])
    # Assert
    assert "account name '../bad'" in result.output


def test_a_login_that_cannot_start_stores_nothing(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    missing = str(tmp_path / "no-claude")
    # Act
    result = runner.invoke(add_token_cmd, ["work", "--claude-bin", missing])
    # Assert
    assert (result.exit_code, list(tmp_path.iterdir())) == (1, [])


def test_a_stored_login_is_skipped_without_yes(tmp_path: Path):
    # Arrange
    save_token("work", "sk-ant-oat01-old", store_root(tmp_path))
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(add_token_cmd, ["work"])
    # Assert
    assert (result.exit_code, "already stored" in result.output) == (0, True)


def test_dry_run_names_the_file(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(add_token_cmd, ["work", "--dry-run"])
    # Assert
    assert "claude-login/work/token" in result.output.replace("\n", "")


def test_checking_without_tokens_names_the_command(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(check_tokens_cmd, [])
    # Assert
    assert "sac accounts add-token NAME" in result.output


LEFT_OVER = ["--left-over-above", "30", "--within", "24h"]


@pytest.fixture
def check(tmp_path: Path, capsys):
    """Check made-up accounts: ``check(alpha=0.4)`` has used 40 % of its week.

    Every reset is ten hours away; ``None`` is an account that did not answer.
    Returns the exit status and what was printed.
    """
    resets = time.time() + 10 * 3600

    def _check(alarm_command: str = "", as_json: bool = False, **used):
        for name in used:
            save_token(name, f"sk-ant-oat01-{name}", store_root(tmp_path))

        def ask(token: str) -> TokenState:
            share = used[token.rsplit("-", 1)[1]]
            if share is None:
                return TokenState(None, detail="no answer: TimeoutError")
            return TokenState(True, used_7d=share, resets_7d_at=resets)

        code = check_tokens(
            sorted(store_root(tmp_path).glob("*/token")),
            above=30.0,
            within=timedelta(hours=24),
            alarm_command=alarm_command,
            as_json=as_json,
            ask=ask,
            state_file=tmp_path / "told.json",
        )
        return code, capsys.readouterr().out

    return _check


def test_every_account_is_named_with_its_verdict(check):
    # Arrange
    used = {"alpha": 0.4, "beta": 0.9, "gamma": None}
    # Act
    _, shown = check(**used)
    # Assert
    assert [line.split(":")[:2] for line in shown.splitlines()] == [
        ["alpha", " left-over"],
        ["beta", " fine"],
        ["gamma", " unknown"],
    ]


def test_json_carries_the_weekly_numbers(check):
    # Arrange
    used = {"alpha": 0.4}
    # Act
    _, shown = check(as_json=True, **used)
    weekly = json.loads(shown)[0]["weekly"]
    # Assert
    assert (weekly["state"], weekly["left_percent"], weekly["hours_until_reset"]) == (
        "left-over",
        60.0,
        10.0,
    )


@pytest.mark.parametrize(
    ("used", "command", "expected"),
    [
        pytest.param({"alpha": 0.4}, "", 0, id="left over"),
        pytest.param({"alpha": 0.9}, "false", 0, id="nothing to tell"),
        pytest.param({"alpha": 0.4}, "false", 1, id="alarm failed"),
        pytest.param({"alpha": 0.4, "beta": None}, "", 2, id="one not known"),
        pytest.param({"alpha": 0.4, "beta": None}, "false", 1, id="both"),
    ],
)
def test_the_exit_status_says_what_went_wrong(check, used, command, expected):
    # Arrange
    arguments = {"alarm_command": command, **used}
    # Act
    code, _ = check(**arguments)
    # Assert
    assert code == expected


def test_the_alarm_command_gets_the_account_once(check, tmp_path: Path):
    # Arrange
    heard = tmp_path / "heard.txt"
    check(alarm_command=f"tee -a {heard}", alpha=0.4)
    # Act
    check(alarm_command=f"tee -a {heard}", alpha=0.4)
    # Assert
    assert heard.read_text().count("alpha: left-over") == 1


def test_a_login_that_cannot_be_read_is_unknown(tmp_path: Path):
    # Arrange
    save_token("work", "sk-ant-oat01-x", store_root(tmp_path)).chmod(0o644)
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(check_tokens_cmd, LEFT_OVER)
    # Assert
    assert (result.exit_code, "work: unknown" in result.output) == (2, True)


@pytest.mark.parametrize(
    "arguments",
    [
        ["--left-over-above", "30"],
        ["--within", "24h"],
        ["--alarm-command", "cat"],
        ["--left-over-above", "101", "--within", "24h"],
        ["--left-over-above", "30", "--within", "soon"],
        ["--left-over-above", "30", "--within", "0h"],
        ["--left-over-above", "30", "--within", "99999999999999d"],
    ],
)
def test_options_that_make_no_sense_are_refused(tmp_path: Path, arguments):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(check_tokens_cmd, arguments)
    # Assert
    assert result.exit_code == 2
