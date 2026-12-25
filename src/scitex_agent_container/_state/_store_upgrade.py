"""Bring sac's deployed tables up to this release, once per database.

    SCITEX_AGENT_CONTAINER_OWNER_DSN=... python -m scitex_agent_container._state._store_upgrade [--dry-run]

scitex-dev owns the change itself (``migrate_stores``). Its command line fails
as a whole when one store of the list has no tables yet, and it asks the caller
which role to act as. This module knows sac's stores, so it

* changes every store whose tables are there,
* names a store without tables, and one whose tables belong to another role and
  are hidden from this login, without failing because of them,
* acts with the inherited rights of the owner, or takes the owner's role when
  the login may only do that.

It never creates a table. It exits 1 when a store could not be brought up to
date, or when it saw no table of sac at all (wrong database or login).
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Any

import click

from ._store_not_ready import OWNER_DSN_ENV, all_schemas

__all__ = ["StoreTables", "look_at_tables", "main", "upgrade_stores"]

LOCK_LIMIT_ENV = "SCITEX_STORE_SCHEMA_LOCK_TIMEOUT_S"

#: While the change waits for a lock, everybody who needs the table waits
#: behind it. Two seconds is a pause; the 15 s of scitex-dev is an outage.
LOCK_LIMIT_S = "2"

_CONNECT_TIMEOUT_S = 10

# ``pg_class`` shows a table to every login; ``information_schema``, which
# scitex-dev reads, only to a login with a right on it. The difference between
# the two is the difference between "hidden" and "not there".
_TABLES_SQL = """
SELECT c.relname,
       pg_get_userbyid(c.relowner),
       pg_has_role(current_user, c.relowner, 'USAGE'),
       pg_has_role(current_user, c.relowner, 'MEMBER'),
       EXISTS (SELECT 1 FROM information_schema.columns i
               WHERE i.table_schema = n.nspname AND i.table_name = c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p')
  AND c.relname = ANY(%s)
"""


@dataclass(frozen=True, slots=True)
class StoreTables:
    """Who owns the tables of one store, and what this login may do there."""

    owner: str
    inherits_owner: bool
    member_of_owner: bool
    visible: bool

    @property
    def hidden(self) -> bool:
        return not (self.visible or self.member_of_owner)

    @property
    def role_to_take(self) -> str | None:
        """The role for ``SET ROLE``; ``None`` when the login's own rights do."""
        if self.member_of_owner and not self.inherits_owner:
            return self.owner
        return None


def look_at_tables(dsn: str, names: list[str]) -> dict[str, StoreTables]:
    """Read the catalogue for the main table of each store; absent: no entry."""
    import psycopg

    with psycopg.connect(dsn, connect_timeout=_CONNECT_TIMEOUT_S) as connection:
        rows = connection.execute(
            _TABLES_SQL, ([f"{name}_rows" for name in names],)
        ).fetchall()
    return {row[0].removesuffix("_rows"): StoreTables(*row[1:]) for row in rows}


def upgrade_stores(
    dsn: str, schemas: list[Any], *, dry_run: bool = False
) -> tuple[list[str], bool]:
    """Upgrade ``schemas``; returns the lines to print and whether it is done."""
    from scitex_dev.store import StoreTarget, migrate_stores

    target = StoreTarget.postgres(dsn, pkg="scitex_agent_container", name="upgrade")
    tables = look_at_tables(dsn, [schema.name for schema in schemas])
    lines: list[str] = []
    done = True
    checked = 0
    for schema in schemas:
        found = tables.get(schema.name)
        if found is None:
            lines.append(
                f"absent   {schema.name}: has no tables yet; not part of an upgrade"
            )
            continue
        if found.hidden:
            lines.append(
                f"hidden   {schema.name}: its tables belong to {found.owner} and "
                "this login has no rights on them; not checked"
            )
            continue
        checked += 1
        (result,) = migrate_stores(
            target, [schema], owner_role=found.role_to_take, dry_run=dry_run
        )
        if result.ok and not result.before.current and not found.member_of_owner:
            # Only a dry run gets here: scitex-dev checks the owner on a change.
            lines.append(
                f"FAILED   {schema.name}: lacks {result.before.describe()}, and this "
                f"login may not act as {found.owner}, the owner of the table"
            )
            done = False
            continue
        lines.append(result.describe())
        done = done and result.ok
    if not checked:
        lines.append("FAILED   no table of sac is visible: wrong database or login?")
        done = False
    return lines, done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scitex_agent_container._state._store_upgrade",
        description="Add to sac's tables what this release needs. Creates no table. "
        f"Reads the database address from {OWNER_DSN_ENV}.",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show what is missing, change nothing"
    )
    options = parser.parse_args(argv)
    dsn = os.environ.get(OWNER_DSN_ENV, "").strip()
    if not dsn:
        click.echo(
            f"{OWNER_DSN_ENV} is not set: the address of the database with a login "
            "that has the rights of the owner of the tables",
            err=True,
        )
        return 2
    if not dsn.startswith(("postgresql://", "postgres://")):
        # Said here without the value: it may hold a password.
        click.echo(f"{OWNER_DSN_ENV} must start with postgresql://", err=True)
        return 2
    os.environ.setdefault(LOCK_LIMIT_ENV, LOCK_LIMIT_S)

    import psycopg

    try:
        lines, done = upgrade_stores(dsn, all_schemas(), dry_run=options.dry_run)
    except psycopg.Error as error:
        click.echo(f"FAILED   cannot read the database: {error}", err=True)
        return 1
    click.echo("\n".join(lines))
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())


# EOF
