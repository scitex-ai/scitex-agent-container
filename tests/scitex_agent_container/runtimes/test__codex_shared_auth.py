"""``runtimes._codex_shared_auth`` — one login file per OpenAI account.

NO MOCKS: real files and symlinks; the logins are made up.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from scitex_agent_container.runtimes._codex_shared_auth import KEPT_FILE, share_login

OLD = "2026-12-01T00:00:00Z"
NEW = "2026-12-20T00:00:00Z"


def _login(account: str, refreshed: str) -> bytes:
    return json.dumps(
        {
            "auth_mode": "chatgpt",
            "tokens": {"account_id": account, "refresh_token": f"made-up-{refreshed}"},
            "last_refresh": refreshed,
        }
    ).encode()


@pytest.fixture
def account_dir(tmp_path: Path) -> Path:
    path = tmp_path / "accounts" / "one"
    path.mkdir(parents=True)
    (path / "auth.json").write_bytes(_login("acct-1", OLD))
    return path


def _agent_home(tmp_path: Path, own: bytes | None = None) -> Path:
    home = tmp_path / "agent"
    home.mkdir()
    if own is not None:
        (home / "auth.json").write_bytes(own)
    return home


def test_two_agents_see_a_login_renewed_by_one(tmp_path: Path, account_dir) -> None:
    # Arrange
    first = share_login(account_dir, tmp_path / "first")
    second = share_login(account_dir, tmp_path / "second")
    renewed = account_dir / ".auth-renewed"
    renewed.write_bytes(_login("acct-1", NEW))
    # Act
    os.replace(renewed, first.resolve())
    # Assert
    assert second.read_bytes() == _login("acct-1", NEW)


def test_agents_on_one_account_share_the_lock(tmp_path: Path, account_dir) -> None:
    # Arrange
    share_login(account_dir, tmp_path / "first")
    share_login(account_dir, tmp_path / "second")
    # Act
    (tmp_path / "first" / "auth.lock").touch()
    # Assert
    assert (tmp_path / "second" / "auth.lock").samefile(account_dir / "auth.lock")


def test_newer_copy_of_the_agent_is_saved_to_the_store(
    tmp_path: Path, account_dir
) -> None:
    # Arrange
    home = _agent_home(tmp_path, _login("acct-1", NEW))
    # Act
    share_login(account_dir, home)
    # Assert
    assert (account_dir / "auth.json").read_bytes() == _login("acct-1", NEW)


def test_older_copy_of_the_agent_does_not_replace_the_store(
    tmp_path: Path, account_dir
) -> None:
    # Arrange
    (account_dir / "auth.json").write_bytes(_login("acct-1", NEW))
    home = _agent_home(tmp_path, _login("acct-1", OLD))
    # Act
    link = share_login(account_dir, home)
    # Assert
    assert link.read_bytes() == _login("acct-1", NEW)


def test_login_of_another_account_is_kept_aside(tmp_path: Path, account_dir) -> None:
    # Arrange
    home = _agent_home(tmp_path, _login("acct-2", NEW))
    # Act
    link = share_login(account_dir, home)
    # Assert
    assert ((home / KEPT_FILE).read_bytes(), link.read_bytes()) == (
        _login("acct-2", NEW),
        _login("acct-1", OLD),
    )


def test_account_switch_keeps_the_agent_sessions(tmp_path: Path, account_dir) -> None:
    # Arrange
    other = tmp_path / "accounts" / "two"
    other.mkdir()
    (other / "auth.json").write_bytes(_login("acct-2", NEW))
    home = tmp_path / "agent"
    share_login(account_dir, home)
    (home / "sessions").mkdir()
    (home / "sessions" / "rollout.jsonl").write_text("history")
    # Act
    link = share_login(other, home)
    # Assert
    assert (
        link.read_bytes(),
        (home / "sessions" / "rollout.jsonl").read_text(),
        (account_dir / "auth.json").read_bytes(),
    ) == (_login("acct-2", NEW), "history", _login("acct-1", OLD))


def test_the_account_folder_as_codex_home_keeps_its_login(account_dir) -> None:
    # Arrange
    home = account_dir
    # Act
    link = share_login(account_dir, home)
    # Assert
    assert link.read_bytes() == _login("acct-1", OLD)


def test_a_link_to_the_account_folder_as_codex_home_keeps_the_login(
    tmp_path: Path, account_dir
) -> None:
    # Arrange
    home = tmp_path / "home-link"
    home.symlink_to(account_dir)
    # Act
    link = share_login(account_dir, home)
    # Assert
    assert link.read_bytes() == _login("acct-1", OLD)
