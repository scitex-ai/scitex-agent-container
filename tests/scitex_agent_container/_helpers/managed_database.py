"""Databases in which the login of the agents does not own sac's tables.

Real roles in the throwaway PostgreSQL of the ``pg_schema`` fixture; no mocks.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg
from scitex_dev.store import Store, WriterPolicy, host_store

from scitex_agent_container._state._store_not_ready import all_schemas
from scitex_agent_container._state.state_store_acl_policy_store import (
    open_policy_store,
)
from scitex_agent_container._state.state_store_channel_store import (
    init_channel_schema,
)

DSN = "SCITEX_STORE_DSN"
_LOGIN_PASSWORD = "throwaway"


@contextmanager
def policy_table_without_column(pg_schema: str) -> Iterator[str]:
    """The policy table without ``host_programs``; yields the owner's DSN.

    ``SCITEX_STORE_DSN`` is the login of the agents meanwhile.
    """
    open_policy_store().close()
    owner_dsn = os.environ[DSN]
    role = pg_schema + "_agents"
    with psycopg.connect(owner_dsn, autocommit=True) as conn:
        owner = conn.execute("SELECT current_user").fetchone()[0]
        conn.execute("ALTER TABLE node_comms_policy_rows DROP COLUMN host_programs")
        conn.execute(f'CREATE ROLE "{role}" NOLOGIN')
        conn.execute(f'GRANT "{role}" TO "{owner}"')
        conn.execute(f'GRANT USAGE ON SCHEMA "{pg_schema}" TO "{role}"')
        conn.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "
            f'"{pg_schema}" TO "{role}"'
        )
    os.environ[DSN] = f"{owner_dsn}%20-crole%3D{role}"
    try:
        yield owner_dsn
    finally:
        os.environ[DSN] = owner_dsn
        with psycopg.connect(owner_dsn, autocommit=True) as conn:
            conn.execute(f'DROP OWNED BY "{role}"')
            conn.execute(f'DROP ROLE "{role}"')


@contextmanager
def policy_table_of_a_role(pg_schema: str, membership: str | None) -> Iterator[str]:
    """As above, but a role without login owns the table; yields a real login.

    ``membership`` is the ``WITH`` part of the login's grant on the owner role
    (``INHERIT TRUE, SET FALSE``). ``None``: read and write, not a member. A
    real login, because ``SET ROLE`` is judged by who logged in.
    """
    open_policy_store().close()
    base = os.environ[DSN]
    owner, login = pg_schema + "_owner", pg_schema + "_login"
    with psycopg.connect(base, autocommit=True) as conn:
        admin = conn.execute("SELECT current_user").fetchone()[0]
        conn.execute("ALTER TABLE node_comms_policy_rows DROP COLUMN host_programs")
        conn.execute(f'CREATE ROLE "{owner}" NOLOGIN')
        conn.execute(f"CREATE ROLE \"{login}\" LOGIN PASSWORD '{_LOGIN_PASSWORD}'")
        conn.execute(f'GRANT USAGE, CREATE ON SCHEMA "{pg_schema}" TO "{owner}"')
        conn.execute(f'GRANT USAGE ON SCHEMA "{pg_schema}" TO "{login}"')
        for (table,) in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s", (pg_schema,)
        ).fetchall():
            conn.execute(f'ALTER TABLE "{table}" OWNER TO "{owner}"')
        if membership is None:
            conn.execute(
                "GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA "
                f'"{pg_schema}" TO "{login}"'
            )
        else:
            conn.execute(f'GRANT "{owner}" TO "{login}" WITH {membership}')
    try:
        yield f"{base}&user={login}&password={_LOGIN_PASSWORD}"
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(f'REASSIGN OWNED BY "{owner}" TO "{admin}"')
            conn.execute(f'DROP OWNED BY "{login}", "{owner}"')
            conn.execute(f'DROP ROLE "{login}"')
            conn.execute(f'DROP ROLE "{owner}"')


def create_all_tables() -> None:
    """Every table of sac, as in a database that is in use."""
    for schema in all_schemas():
        Store(
            host_store(pkg="scitex_agent_container", name=schema.name),
            schema,
            node="example-host",
            writer_policy=WriterPolicy.MULTI_WRITER,
            actor="test",
        ).close()
    init_channel_schema()


def create_hidden_table(name: str) -> None:
    """``<name>_rows`` of the fixture's own user, with no right for anybody else."""
    with psycopg.connect(os.environ[DSN], autocommit=True) as conn:
        conn.execute(f'CREATE TABLE "{name}_rows" (_record text)')


def has_host_programs() -> bool:
    with psycopg.connect(os.environ[DSN]) as conn:
        return (
            conn.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = "
                "current_schema() AND table_name = 'node_comms_policy_rows' "
                "AND column_name = 'host_programs'"
            ).fetchone()
            is not None
        )


# EOF
