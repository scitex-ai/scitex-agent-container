"""Say what the database lacks, and the command that adds it.

In a managed database the application logins may not change tables. When a new
sac declares a column that a table does not have yet, ``Store()`` refuses to
open it and every agent start stops there. :mod:`._store_upgrade` repairs that;
this module lists sac's stores for it and turns the refusal into one short
message.
"""

from __future__ import annotations

import importlib
import re
import sys
from dataclasses import dataclass
from typing import Any

__all__ = [
    "OWNER_DSN_ENV",
    "SCHEMA_FACTORIES",
    "NotReady",
    "all_schemas",
    "not_ready_message",
    "not_ready_report",
]

#: The address of the database with a login that may change sac's tables. An
#: environment variable, because a password in an argument shows in ``ps``.
OWNER_DSN_ENV = "SCITEX_AGENT_CONTAINER_OWNER_DSN"

_STATE = "scitex_agent_container._state."

#: Every table group sac opens: store name -> ``module:function`` that returns
#: its live schema.
#: The ``sac_*`` names in ``_store_plugin`` are other names, for replication.
SCHEMA_FACTORIES: dict[str, str] = {
    "a2a_ports": _STATE + "port_allocator_store:_schema",
    "acl_deny_notify_log": _STATE + "state_store_acl_deny_notify:_schema",
    "agent_residency": _STATE + "relocation_pg:_residency_schema",
    "auth_state": _STATE + "auth_state:_schema",
    "cct_token_owner": _STATE + "state_store_token_owner:_schema",
    "comms_blocks": _STATE + "state_store_blocks:_schema",
    "comms_grants": _STATE + "state_store_grants_store:grants_schema",
    "comms_nodes": _STATE + "state_store_comms_nodes_store:comms_nodes_schema",
    "diary_errors": _STATE + "state_store_diary:_errors_schema",
    "diary_heartbeats": _STATE + "state_store_diary:_heartbeats_schema",
    "diary_turns": _STATE + "state_store_diary:_turns_schema",
    "dispatch_feedback": _STATE + "dispatch_feedback:_schema",
    "dispatch_nudges": _STATE + "dispatch_nudges:_schema",
    "dispatches": _STATE + "dispatch_ledger_store:_schema",
    "inbound_dispatches": _STATE + "inbound_ledger:_schema",
    "incarnations": _STATE + "state_store_incarnations:_schema",
    "instances": _STATE + "state_store_instances_store:instances_schema",
    "lineage": _STATE + "state_store_lineage_store:lineage_schema",
    "node_comms_policy": _STATE + "state_store_acl_policy_store:policy_schema",
    "openai_sessions": _STATE + "openai_session_store:_schema",
    "pending_prompts": _STATE + "state_store_pending_approval:_schema",
    "relocation_journal": _STATE + "relocation_pg:_journal_schema",
    "relocation_leases": _STATE + "relocation_pg:_lease_schema",
    "status_exchanges": (
        "scitex_agent_container.runtimes._turn_exchange_ledger:ledger_schema"
    ),
    "verdict_delivered": _STATE + "state_store_verdict_dedup:_schema",
}


def _schema(name: str) -> Any:
    module, _, attr = SCHEMA_FACTORIES[name].partition(":")
    return getattr(importlib.import_module(module), attr)()


def all_schemas() -> list:
    """Every live schema, in the order of :data:`SCHEMA_FACTORIES`."""
    return [_schema(name) for name in SCHEMA_FACTORIES]


def _provision_error(exc: BaseException | None) -> Any:
    """The store refusal in ``exc`` or in what caused it, else ``None``."""
    from scitex_dev.store import StoreProvisionError

    while exc is not None and not isinstance(exc, StoreProvisionError):
        exc = exc.__cause__
    return exc


def _store_name(refusal: Any) -> str | None:
    name = getattr(refusal, "schema_name", None)
    if name is None:
        found = re.search(r"\bStore '([^']+)'", str(refusal))
        name = found.group(1) if found else None
    return name if name in SCHEMA_FACTORIES else None


@dataclass(frozen=True, slots=True)
class NotReady:
    """What is wrong with the database and how to repair it."""

    problem: str
    remedy: str
    database: str


def _creation_command(name: str, owner: str) -> str:
    module, _, attr = SCHEMA_FACTORIES[name].partition(":")
    return (
        f'{sys.executable} -c "import os; from {module} import {attr} as s; '
        "from scitex_dev.store import StoreTarget, provision_store_acl as p; "
        f"print(p(StoreTarget.postgres(os.environ['{OWNER_DSN_ENV}'], "
        f"pkg='sac', name='{name}'), s(), owner_role='{owner}'))\""
    )


def _owner_that_hides(dsn: str, name: str) -> str | None:
    """The owner of the store's tables when this login has no right on them."""
    import psycopg

    from ._store_upgrade import look_at_tables

    try:
        found = look_at_tables(dsn, [name]).get(name)
    except psycopg.Error:
        return None  # the caller reports what the first look found
    return found.owner if found is not None and found.hidden else None


def not_ready_report(exc: BaseException) -> NotReady | None:
    """What is missing, the command, who may run it; ``None`` if not our case.

    Reads the catalogue once more (``dry_run``) because the refusal of a login
    that inherits the owner role does not name the missing column.
    """
    refusal = _provision_error(exc)
    name = _store_name(refusal) if refusal is not None else None
    if name is None:
        return None

    from scitex_dev.store import (
        DEFAULT_OWNER_ROLE,
        StoreError,
        host_store,
        migrate_store,
    )

    target = host_store(pkg="scitex_agent_container", name=name)
    owners = getattr(refusal, "owners", ())
    owner = owners[0][1] if owners else DEFAULT_OWNER_ROLE
    # sys.executable: an older sac in another environment would find nothing
    # missing, because it does not know the new column.
    try:
        drift = migrate_store(target, _schema(name), dry_run=True).before
    except StoreError as error:
        if error.__cause__ is not None:
            return None  # the second look failed: report the first error
        hidden_by = _owner_that_hides(target.dsn, name)
        if hidden_by is not None:
            # scitex-dev calls these tables absent; creating them would fail.
            return NotReady(
                problem=f"the tables of {name} belong to {hidden_by}, and this "
                "login has no rights on them",
                remedy=f"{hidden_by} or a superuser has to hand the tables to {owner}.",
                database=str(target.locator),
            )
        missing = str(error).split(";")[0].split(". ")[0]
        command = _creation_command(name, owner)
        # Creating always takes the owner's role; inherited rights are not enough.
        who = f"a database login that may SET ROLE to {owner}, or a superuser"
    else:
        missing = f"table {drift.table} lacks {drift.describe()}"
        command = f"{sys.executable} -m scitex_agent_container._state._store_upgrade"
        who = (
            f"a database login that has the rights of {owner}, the owner of the tables"
        )
    return NotReady(
        problem=f"the database is older than this sac: {missing}",
        remedy=(
            f"Run once: {command}\n"
            f"Who: {who}. {OWNER_DSN_ENV} is the address of the same database with "
            "that login. An older sac keeps working afterwards."
        ),
        database=str(target.locator),
    )


def not_ready_message(exc: BaseException) -> str | None:
    """:func:`not_ready_report` as text for the terminal."""
    report = not_ready_report(exc)
    if report is None:
        return None
    return f"{report.problem}.\nDatabase: {report.database}\n{report.remedy}"


# EOF
