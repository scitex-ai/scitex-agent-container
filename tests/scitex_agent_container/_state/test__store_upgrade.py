"""The upgrade command of a database whose tables belong to a role of their own.

Runs against a real throwaway PostgreSQL with real logins. No mocks.
"""

from __future__ import annotations

import os
import re
import time
from typing import Iterator

import psycopg
import pytest

from scitex_agent_container._state._store_not_ready import OWNER_DSN_ENV
from scitex_agent_container._state._store_upgrade import LOCK_LIMIT_ENV, main
from tests.scitex_agent_container._helpers.managed_database import (
    create_hidden_table,
    has_host_programs,
    policy_table_of_a_role,
)

INHERITS_ONLY = "INHERIT TRUE, SET FALSE"
SETS_ONLY = "INHERIT FALSE, SET TRUE"


@pytest.fixture
def inheriting_login(pg_schema: str, env_save_restore) -> Iterator[str]:
    """A login with the owner's rights that may not ``SET ROLE`` to the owner."""
    env_save_restore.delete(LOCK_LIMIT_ENV)
    with policy_table_of_a_role(pg_schema, INHERITS_ONLY) as dsn:
        env_save_restore.set(OWNER_DSN_ENV, dsn)
        yield dsn


def _line(output: str, store: str) -> str:
    return next(line for line in output.splitlines() if f" {store}" in line)


def test_upgrade_ends_well_although_stores_have_no_tables(
    inheriting_login: str,
) -> None:
    # Arrange — only the policy store has tables here.
    arguments: list[str] = []
    # Act
    status = main(arguments)
    # Assert
    assert status == 0


def test_upgrade_adds_the_column_with_inherited_rights(inheriting_login: str) -> None:
    # Arrange
    arguments: list[str] = []
    # Act
    main(arguments)
    # Assert
    assert has_host_programs()


def test_upgrade_adds_the_column_for_a_login_that_only_may_set_role(
    pg_schema: str, env_save_restore
) -> None:
    # Arrange
    env_save_restore.delete(LOCK_LIMIT_ENV)
    with policy_table_of_a_role(pg_schema, SETS_ONLY) as dsn:
        env_save_restore.set(OWNER_DSN_ENV, dsn)
        # Act
        main([])
        # Assert
        assert has_host_programs()


def test_upgrade_names_a_store_without_tables(inheriting_login: str, capsys) -> None:
    # Arrange
    main([])
    # Act
    line = _line(capsys.readouterr().out, "dispatch_nudges")
    # Assert
    assert line.startswith("absent")


def test_upgrade_ends_well_although_a_store_is_hidden(inheriting_login: str) -> None:
    # Arrange
    create_hidden_table("openai_sessions")
    # Act
    status = main([])
    # Assert
    assert status == 0


def test_upgrade_names_the_owner_of_a_hidden_store(
    inheriting_login: str, capsys
) -> None:
    # Arrange
    create_hidden_table("openai_sessions")
    with psycopg.connect(os.environ["SCITEX_STORE_DSN"]) as conn:
        owner = conn.execute("SELECT current_user").fetchone()[0]
    # Act
    main([])
    line = _line(capsys.readouterr().out, "openai_sessions")
    # Assert
    assert re.match(rf"hidden .* belong to {re.escape(owner)} ", line)


def test_dry_run_names_the_column(inheriting_login: str, capsys) -> None:
    # Arrange
    main(["--dry-run"])
    # Act
    line = _line(capsys.readouterr().out, "node_comms_policy")
    # Assert
    assert line.endswith("would add declared field(s) ['host_programs']")


def test_dry_run_changes_nothing(inheriting_login: str) -> None:
    # Arrange
    arguments = ["--dry-run"]
    # Act
    main(arguments)
    # Assert
    assert not has_host_programs()


def test_second_run_finds_the_store_current(inheriting_login: str, capsys) -> None:
    # Arrange
    main([])
    capsys.readouterr()
    # Act
    main([])
    line = _line(capsys.readouterr().out, "node_comms_policy")
    # Assert
    assert line.startswith("current")


@pytest.mark.parametrize("arguments", [[], ["--dry-run"]])
def test_upgrade_fails_for_a_login_without_the_rights_of_the_owner(
    pg_schema: str, env_save_restore, arguments: list[str]
) -> None:
    # Arrange
    env_save_restore.delete(LOCK_LIMIT_ENV)
    with policy_table_of_a_role(pg_schema, None) as dsn:
        env_save_restore.set(OWNER_DSN_ENV, dsn)
        # Act
        status = main(arguments)
        # Assert
        assert status == 1


def test_upgrade_fails_where_no_table_of_sac_is(
    pg_schema: str, env_save_restore
) -> None:
    # Arrange — an empty schema, as in a wrong database.
    env_save_restore.delete(LOCK_LIMIT_ENV)
    env_save_restore.set(OWNER_DSN_ENV, os.environ["SCITEX_STORE_DSN"])
    # Act
    status = main([])
    # Assert
    assert status == 1


def test_upgrade_gives_up_soon_when_the_table_is_in_use(inheriting_login: str) -> None:
    # Arrange — an open transaction that has read the table.
    with psycopg.connect(os.environ["SCITEX_STORE_DSN"]) as reader:
        reader.execute("SELECT count(*) FROM node_comms_policy_rows")
        start = time.monotonic()
        # Act
        main([])
        # Assert — the limit of scitex-dev alone is 15 s.
        assert time.monotonic() - start < 10


def test_upgrade_without_an_address_says_which_variable(
    env_save_restore, capsys
) -> None:
    # Arrange
    env_save_restore.delete(OWNER_DSN_ENV)
    # Act
    main([])
    # Assert
    assert OWNER_DSN_ENV in capsys.readouterr().err


@pytest.mark.parametrize(
    "address",
    [
        "postgresql://someone:geheim@127.0.0.1:1/x",
        "host=127.0.0.1 port=1 user=someone password=geheim",
    ],
)
def test_upgrade_prints_no_password(env_save_restore, capfd, address: str) -> None:
    # Arrange — nothing listens on port 1.
    env_save_restore.delete(LOCK_LIMIT_ENV)
    env_save_restore.set(OWNER_DSN_ENV, address)
    # Act
    main([])
    # Assert
    assert "geheim" not in "".join(capfd.readouterr())


# EOF
