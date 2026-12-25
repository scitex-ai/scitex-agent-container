"""A database that lacks a column a new sac declares.

Runs against a real throwaway PostgreSQL. The login of the agents is a role of
its own that may read and write the tables but does not own them, as in a
managed database. No mocks.
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import pkgutil
import re
import subprocess
from pathlib import Path
from typing import Iterator

import pytest
from scitex_dev.store import Schema, StoreProvisionError

import scitex_agent_container._state as state_package
from scitex_agent_container._lifecycle import lifecycle as lc
from scitex_agent_container._state._store_not_ready import (
    SCHEMA_FACTORIES,
    all_schemas,
    not_ready_message,
)
from scitex_agent_container._state.registry import Registry
from scitex_agent_container._state.state_store_acl_policy import (
    read_comms_policy,
    record_comms_policy,
)
from scitex_agent_container._state.state_store_acl_policy_store import (
    open_policy_store,
)
from scitex_agent_container.cli_pkg.lifecycle._start_bulk import run_bulk_path
from scitex_agent_container.cli_pkg.lifecycle._start_single import run_single_targets
from tests.scitex_agent_container._helpers.managed_database import (
    DSN,
    create_hidden_table,
    policy_table_of_a_role,
    policy_table_without_column,
)
from tests.scitex_agent_container._helpers.spec_authority import (
    establish_test_spec_authority,
)
from tests.scitex_agent_container._lifecycle.test__restart_preflight_integration import (
    _FakeHandover,
    _FakeRuntime,
    _no_sleep,
    _write_spec,
)


@pytest.fixture
def old_database(pg_schema: str) -> Iterator[str]:
    with policy_table_without_column(pg_schema) as owner_dsn:
        yield owner_dsn


@pytest.fixture
def on_host(tmp_path: Path, env_save_restore) -> Path:
    """Not inside a container; an empty home and a project to work in."""
    for key in (
        "APPTAINER_CONTAINER",
        "SINGULARITY_CONTAINER",
        "SAC_NAME",
        "SCITEX_AGENT_CONTAINER_NAME",
    ):
        env_save_restore.delete(key)
    env_save_restore.set("HOME", str(tmp_path))
    readme = tmp_path / "work" / "README.md"
    readme.parent.mkdir()
    readme.write_text("project")
    establish_test_spec_authority(readme)
    return tmp_path


def _refusal() -> Exception:
    try:
        open_policy_store()
    except StoreProvisionError as exc:
        return exc
    raise AssertionError("the old table was accepted")


def _start(spec: Path, *, as_json: bool) -> int:
    try:
        run_single_targets(
            [str(spec)],
            no_preflight=True,
            force=False,
            resume_id=None,
            session_mode=None,
            dry_run=False,
            as_json=as_json,
            foreground=False,
            one_shot=False,
            strict_drift=False,
            no_redispatch=True,
            multi_foreground=False,
            preflight_runner=lambda: None,
            yes=True,
        )
    except SystemExit as exc:
        return int(exc.code)
    return 0


def _restart(tmp_path: Path) -> tuple[Exception | None, _FakeRuntime]:
    registry = Registry(registry_dir=tmp_path / "reg")
    registry.add("alpha", str(_write_spec(tmp_path)), "cld-alpha")
    runtime = _FakeRuntime(running=True)
    try:
        lc.agent_restart(
            "alpha",
            registry=registry,
            runtime_factory=lambda _config: runtime,
            sleep_fn=_no_sleep,
            handover_mod=_FakeHandover(),
            successor_auth_check=lambda _path: None,
        )
    except StoreProvisionError as exc:
        return exc, runtime
    return None, runtime


def test_each_store_name_leads_to_the_schema_of_that_name() -> None:
    # Arrange
    expected = list(SCHEMA_FACTORIES)
    # Act
    names = [schema.name for schema in all_schemas()]
    # Assert
    assert names == expected


def test_no_schema_of_the_state_package_is_left_out() -> None:
    # Arrange
    found = set()
    for info in pkgutil.iter_modules(state_package.__path__):
        module = importlib.import_module(f"{state_package.__name__}.{info.name}")
        for name, value in vars(module).items():
            if (
                name.endswith("_schema")
                and not name.startswith(("init", "ensure"))
                and inspect.isfunction(value)
                and value.__module__ == module.__name__
                and not inspect.signature(value).parameters
            ):
                schema = value()
                if isinstance(schema, Schema):
                    found.add(schema.name)
    # Act
    missing = found - set(SCHEMA_FACTORIES)
    # Assert
    assert missing == set()


def test_message_names_the_table_and_the_missing_column(old_database: str) -> None:
    # Arrange
    refusal = _refusal()
    # Act
    message = not_ready_message(refusal)
    # Assert
    assert "node_comms_policy_rows lacks declared field(s) ['host_programs']" in message


def test_message_holds_for_a_login_that_inherits_the_owner(old_database: str) -> None:
    # Arrange — this refusal of scitex-dev does not name the column.
    refusal = StoreProvisionError("Store 'node_comms_policy' needs PostgreSQL DDL")
    # Act
    message = not_ready_message(refusal)
    # Assert
    assert "['host_programs']" in message


def test_printed_command_makes_the_table_writable_again(old_database: str) -> None:
    # Arrange
    message = not_ready_message(_refusal())
    command = re.search(r"^Run once: (.*)$", message, re.M).group(1)
    subprocess.run(
        ["bash", "-c", command],
        env={**os.environ, "SCITEX_AGENT_CONTAINER_OWNER_DSN": old_database},
        check=True,
        capture_output=True,
    )
    # Act — with the login of the agents.
    record_comms_policy(name="alpha", group_name="developer")
    # Assert
    assert read_comms_policy(name="alpha")["group_name"] == "developer"


def test_printed_command_works_with_inherited_rights_only(pg_schema: str) -> None:
    # Arrange — a login that may not SET ROLE to the owner of the tables.
    with policy_table_of_a_role(pg_schema, "INHERIT TRUE, SET FALSE") as login_dsn:
        message = not_ready_message(
            StoreProvisionError("Store 'node_comms_policy' needs PostgreSQL DDL")
        )
        command = re.search(r"^Run once: (.*)$", message, re.M).group(1)
        # Act
        finished = subprocess.run(
            ["bash", "-c", command],
            env={**os.environ, "SCITEX_AGENT_CONTAINER_OWNER_DSN": login_dsn},
            capture_output=True,
            text=True,
        )
        # Assert
        assert finished.returncode == 0, finished.stdout + finished.stderr


def test_a_hidden_table_does_not_get_the_command_that_creates_tables(
    pg_schema: str, env_save_restore
) -> None:
    # Arrange
    with policy_table_of_a_role(pg_schema, None) as login_dsn:
        create_hidden_table("openai_sessions")
        env_save_restore.set(DSN, login_dsn)
        # Act
        message = not_ready_message(
            StoreProvisionError("Store 'openai_sessions' needs PostgreSQL DDL")
        )
    # Assert
    assert "provision_store_acl" not in message


def test_a_missing_table_gets_the_command_that_creates_tables(pg_schema: str) -> None:
    # Arrange — nothing was created in this schema.
    refusal = StoreProvisionError("Store 'node_comms_policy' needs PostgreSQL DDL")
    # Act
    message = not_ready_message(refusal)
    # Assert
    assert "provision_store_acl" in message


def test_another_error_gets_no_database_message() -> None:
    # Arrange
    error = RuntimeError("image not found")
    # Act
    message = not_ready_message(error)
    # Assert
    assert message is None


def test_start_reports_the_missing_column(
    old_database: str, on_host: Path, capsys
) -> None:
    # Arrange
    spec = _write_spec(on_host)
    # Act
    _start(spec, as_json=True)
    lines = capsys.readouterr().out.splitlines()
    report = next(json.loads(line) for line in lines if line.startswith("{"))
    # Assert
    assert "['host_programs']" in report["error"]


def test_start_ends_with_a_failure_status(old_database: str, on_host: Path) -> None:
    # Arrange
    spec = _write_spec(on_host)
    # Act
    status = _start(spec, as_json=False)
    # Assert
    assert status == 1


def test_start_prints_no_traceback(old_database: str, on_host: Path, capfd) -> None:
    # Arrange
    spec = _write_spec(on_host)
    # Act
    _start(spec, as_json=False)
    # Assert
    assert "Traceback" not in "".join(capfd.readouterr())


def test_bulk_start_prints_the_command(
    old_database: str, on_host: Path, capsys
) -> None:
    # Arrange
    spec = _write_spec(on_host)
    # Act
    run_bulk_path(
        [str(spec)],
        yes=True,
        no_preflight=True,
        force=False,
        dry_run=False,
        preflight_runner=lambda: None,
    )
    # Assert
    assert "_state._store_upgrade" in capsys.readouterr().err


def test_restart_is_refused_when_the_column_is_missing(
    old_database: str, on_host: Path
) -> None:
    # Arrange
    folder = on_host
    # Act
    refusal, _runtime = _restart(folder)
    # Assert
    assert isinstance(refusal, StoreProvisionError)


def test_refused_restart_leaves_the_agent_running(
    old_database: str, on_host: Path
) -> None:
    # Arrange
    folder = on_host
    # Act
    _refusal_, runtime = _restart(folder)
    # Assert
    assert runtime.stop_calls == []


# EOF
