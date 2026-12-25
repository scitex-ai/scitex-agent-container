"""Send, spawn and host_exec on a database that is older than this sac.

The real app over a real throwaway PostgreSQL. No mocks.
"""

from __future__ import annotations

import secrets
from typing import Any, Iterator

import pytest
from psycopg.conninfo import conninfo_to_dict
from starlette.testclient import TestClient

from scitex_agent_container._listen.server import create_app
from tests._store_isolation import PG_BASE_DSN
from tests.scitex_agent_container._helpers.managed_database import (
    create_all_tables,
    policy_table_without_column,
)

SEND = (
    "/agents/beta/message:send",
    {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "SendMessage",
        "params": {
            "message": {
                "message_id": "m",
                "role": "ROLE_USER",
                "parts": [{"text": "hi"}],
            },
            "metadata": {"from_agent": "alpha"},
        },
    },
)
SPAWN = ("/agents", {"name": "no-such-agent", "caller": "alpha"})
HOST_EXEC = ("/v1/host_exec", {"argv": ["true"], "caller": "alpha"})
ROUTES = pytest.mark.parametrize(
    "path, body", [SEND, SPAWN, HOST_EXEC], ids=["send", "spawn", "host_exec"]
)


@pytest.fixture
def client(pg_schema: str, env_save_restore, tmp_path) -> Iterator[TestClient]:
    env_save_restore.set("HOME", str(tmp_path))
    token = secrets.token_hex(8)
    create_all_tables()
    with policy_table_without_column(pg_schema):
        yield TestClient(
            create_app(token=token, local_host="example-host"),
            raise_server_exceptions=False,
            headers={"authorization": f"Bearer {token}"},
        )


@ROUTES
def test_old_database_is_answered_with_503(
    client: TestClient, path: str, body: dict[str, Any]
) -> None:
    # Arrange
    request = {"json": body}
    # Act
    response = client.post(path, **request)
    # Assert
    assert response.status_code == 503


@ROUTES
def test_answer_names_the_missing_column(
    client: TestClient, path: str, body: dict[str, Any]
) -> None:
    # Arrange
    request = {"json": body}
    # Act
    answer = client.post(path, **request).text
    # Assert
    assert "node_comms_policy_rows lacks declared field(s) ['host_programs']" in answer


def test_answer_names_the_command(client: TestClient) -> None:
    # Arrange
    path, body = SEND
    # Act
    hint = client.post(path, json=body).json()["hint"]
    # Assert
    assert "scitex_agent_container._state._store_upgrade" in hint


def test_answer_holds_no_database_address(client: TestClient) -> None:
    # Arrange
    path, body = SEND
    address = conninfo_to_dict(PG_BASE_DSN)
    # Act
    answer = client.post(path, json=body).text
    # Assert
    assert not [
        word
        for word in ("postgresql://", "Database:", str(address.get("port", "port=")))
        if word in answer
    ]


# EOF
