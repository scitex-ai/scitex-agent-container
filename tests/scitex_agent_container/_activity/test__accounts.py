"""Whose login a process uses, and that each login is asked once."""

from __future__ import annotations

import json

import pytest

from scitex_agent_container._activity._accounts import (
    API_KEY,
    OTHER_PROVIDER,
    UNNAMED,
    Account,
    Quotas,
    Usage,
    claude_account,
    codex_account,
)

TOKEN = "example-login-one"


@pytest.fixture
def tokens(tmp_path):
    files = []
    for name, token in (("spare", "example-login-two"), ("work", TOKEN)):
        file = tmp_path / "logins" / name / "token"
        file.parent.mkdir(parents=True)
        file.write_text(token + "\n")
        file.chmod(0o600)
        files.append(file)
    return files


@pytest.mark.parametrize(
    ("environment", "name"),
    [
        pytest.param({"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}, "work", id="stored login"),
        pytest.param({"CLAUDE_CODE_OAUTH_TOKEN": "x"}, None, id="login not stored"),
        pytest.param({"ANTHROPIC_API_KEY": "x"}, API_KEY, id="key"),
        pytest.param(
            {"ANTHROPIC_BASE_URL": "https://models.example.com", "ANTHROPIC_API_KEY": "x"},
            OTHER_PROVIDER,
            id="another server",
        ),
        pytest.param(
            {
                "ANTHROPIC_BASE_URL": "https://api.anthropic.com",
                "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
            },
            "work",
            id="the usual server, named",
        ),
        pytest.param({}, None, id="no login at all"),
    ],
)
def test_the_account_comes_from_the_process(tmp_path, tokens, environment, name):
    # Arrange
    home = tmp_path / "home"
    # Act
    account = claude_account(environment, home, tokens)
    # Assert
    assert (account and account.name) == name


def test_a_browser_login_that_is_not_stored_has_no_name(tmp_path):
    # Arrange
    file = tmp_path / ".claude" / ".credentials.json"
    file.parent.mkdir()
    file.write_text(json.dumps({"claudeAiOauth": {"accessToken": "example"}}))
    # Act
    account = claude_account({}, tmp_path, [])
    # Assert
    assert account == Account("Claude", UNNAMED, file)


def test_a_codex_without_a_login_file_has_no_account(tmp_path):
    # Arrange
    home = tmp_path / ".codex"
    # Act
    account = codex_account(home)
    # Assert
    assert account is None


def test_agents_that_share_a_login_share_one_question(tmp_path):
    # Arrange
    asked = []
    places = [tmp_path / name / "token" for name in ("a", "b")]
    accounts = [Account("Claude", "work", place, True) for place in places]
    quotas = Quotas(lambda account: asked.append(account) or Usage(used_7d=40.0))
    # Act
    used = quotas.of(accounts)
    # Assert
    assert (len(asked), [used[a].used_7d for a in accounts]) == (1, [40.0, 40.0])


def test_an_account_that_cannot_be_asked_is_unknown(tmp_path):
    # Arrange
    account = Account("Claude", "work", tmp_path / "missing", one_year_token=True)
    # Act
    used = Quotas().of([account])
    # Assert
    assert used[account] == Usage(None, None, "FileNotFoundError")
