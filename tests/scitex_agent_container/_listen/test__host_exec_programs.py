"""``POST /v1/host_exec`` for a caller whose spec has ``host_programs``.

The handler runs with its real resolver: real ``spec.yaml`` files, a real
policy row (``pg_schema``) and real child processes. Only the groups are given,
by the handler's own seam. AAA, one assertion per test.
"""

from __future__ import annotations

import asyncio
import json
import os
import types
from pathlib import Path
from typing import Any

import pytest
import yaml

from scitex_agent_container._lifecycle._spawn_gate import persist_acl_policy
from scitex_agent_container._listen._host_exec import host_exec
from scitex_agent_container._listen._host_exec_programs import program_refusal
from scitex_agent_container._state.state_store_acl_policy import (
    read_host_programs,
    record_comms_policy,
    rename_comms_policy,
)
from scitex_agent_container.config._types import AgentConfig

_YAML_DIRS_ENV = "SCITEX_AGENT_CONTAINER_YAML_DIRS"


class _Fleet:
    """An agents folder, one script in it, and calls as one agent."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.audit: list[dict[str, Any]] = []
        self.script = str(root / "hello.sh")
        Path(self.script).write_text('echo "hello $1 $EXTRA"\n')
        self.entry = ["bash", self.script]

    def spec(self, text: str) -> None:
        folder = self.root / "limited"
        folder.mkdir(exist_ok=True)
        (folder / "spec.yaml").write_text(text)

    def programs(self, value: Any) -> None:
        self.spec(yaml.safe_dump({"spec": {"host_programs": value}}))

    def call(self, argv: list[str], groups=("developer",), **body: Any):
        async def _json() -> dict[str, Any]:
            return {"argv": argv, **body}

        request = types.SimpleNamespace(
            state=types.SimpleNamespace(authenticated_agent="limited"), json=_json
        )
        response = asyncio.run(
            host_exec(
                request,
                group_resolver=lambda name: set(groups),
                registration_probe=lambda name: True,
                audit_writer=self.audit.append,
            )
        )
        return response.status_code, json.loads(bytes(response.body))


@pytest.fixture()
def fleet(tmp_path: Path):
    previous = os.environ.get(_YAML_DIRS_ENV)
    os.environ[_YAML_DIRS_ENV] = str(tmp_path)
    yield _Fleet(tmp_path)
    if previous is None:
        os.environ.pop(_YAML_DIRS_ENV, None)
    else:
        os.environ[_YAML_DIRS_ENV] = previous


def test_a_listed_program_runs_with_its_arguments(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    _, body = fleet.call([*fleet.entry, "world"])
    # Assert
    assert body["stdout"].split() == ["hello", "world"]


def test_an_unlisted_program_is_refused(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    status, _ = fleet.call(["true"])
    # Assert
    assert status == 403


def test_the_refusal_names_the_field_and_the_programs(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    _, body = fleet.call(["true"])
    # Assert
    assert (
        "spec.host_programs" in json.dumps(body)
        and fleet.script in json.dumps(body)
    )


def test_a_refusal_leaves_exactly_one_audit_line(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    fleet.call(["true"])
    # Assert
    assert [(e["caller"], e["argv"], "refused" in e) for e in fleet.audit] == [
        ("limited", ["true"], True)
    ]


def test_an_empty_list_refuses_every_command(fleet):
    # Arrange
    fleet.programs([])
    # Act
    status, _ = fleet.call(["true"])
    # Assert
    assert status == 403


def test_a_spec_without_the_field_keeps_cwd_and_env(fleet):
    # Arrange
    fleet.spec("spec: {workdir: /tmp}\n")
    # Act
    _, body = fleet.call(["sh", "-c", "pwd; echo $EXTRA"], cwd="/", env={"EXTRA": "x"})
    # Assert
    assert body["stdout"].split() == ["/", "x"]


def test_env_is_refused_for_a_listed_program(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    status, _ = fleet.call(fleet.entry, env={"BASH_ENV": "/x"})
    # Assert
    assert status == 403


def test_an_env_refusal_never_repeats_the_value(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    _, body = fleet.call(fleet.entry, env={"EXTRA": "value-to-hide"})
    # Assert
    assert "value-to-hide" not in json.dumps([body, fleet.audit])


@pytest.mark.parametrize("cwd", ["/tmp", ".", ""])
def test_cwd_is_refused_for_a_listed_program(fleet, cwd):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    status, _ = fleet.call(fleet.entry, cwd=cwd)
    # Assert
    assert status == 403


def test_a_command_that_restarts_the_listener_is_held_to_the_list(fleet):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    status, _ = fleet.call(["systemctl", "--user", "restart", "sac-listen"])
    # Assert
    assert status == 403


def test_a_list_gives_nothing_to_an_ineligible_group(fleet, pg_schema: str):
    # Arrange
    fleet.programs([fleet.entry])
    # Act
    _, body = fleet.call(fleet.entry, groups=("generalist",))
    # Assert
    assert "restricted to groups" in json.dumps(body)


@pytest.mark.parametrize(
    "text",
    [
        "spec: {host_programs: [",
        "just text",
        "metadata: {}",
        "spec: {host_programs: }",
        "spec: {host_programs: [[bash]]}",
    ],
)
def test_a_spec_that_cannot_be_read_refuses(fleet, text):
    # Arrange
    fleet.spec(text)
    # Act
    _, body = fleet.call(["true"])
    # Assert
    assert "could not be read" in json.dumps(body)


def test_an_edited_spec_counts_at_the_next_request(fleet):
    # Arrange
    fleet.programs([])
    fleet.call(["true"])
    fleet.programs([["true"]])
    # Act
    status, _ = fleet.call(["true"])
    # Assert
    assert status == 200


# --- no spec here: the policy row written at agent start -------------------


def test_an_unreachable_store_refuses():
    # Arrange
    def _unreachable(*, name: str):
        raise ConnectionError(f"no store for {name}")

    # Act
    refusal = program_refusal("limited", ["true"], None, None, _unreachable)
    # Assert
    assert "could not be read" in str(refusal)


def test_no_spec_and_no_row_refuses(fleet, pg_schema: str):
    # Arrange
    argv = ["true"]
    # Act
    _, body = fleet.call(argv)
    # Assert
    assert "no spec and no policy row" in json.dumps(body)


def test_the_row_written_at_start_limits_the_agent(fleet, pg_schema: str):
    # Arrange
    persist_acl_policy(AgentConfig(name="limited", host_programs=[fleet.entry]))
    # Act
    status, _ = fleet.call(["true"])
    # Assert
    assert status == 403


def test_the_row_written_at_start_permits_a_listed_program(fleet, pg_schema: str):
    # Arrange
    persist_acl_policy(AgentConfig(name="limited", host_programs=[fleet.entry]))
    # Act
    status, _ = fleet.call(fleet.entry)
    # Assert
    assert status == 200


def test_a_row_without_a_list_does_not_limit(fleet, pg_schema: str):
    # Arrange
    persist_acl_policy(AgentConfig(name="limited"))
    # Act
    status, _ = fleet.call(["true"])
    # Assert
    assert status == 200


def test_a_removed_list_is_removed_from_the_row(pg_schema: str):
    # Arrange
    record_comms_policy(name="limited", host_programs=[])
    # Act
    record_comms_policy(name="limited")
    # Assert
    assert read_host_programs(name="limited") == ""


def test_a_renamed_agent_keeps_its_list(pg_schema: str):
    # Arrange
    record_comms_policy(name="limited", host_programs=[])
    # Act
    rename_comms_policy(old="limited", new="renamed")
    # Assert
    assert read_host_programs(name="renamed") == "[]"


def test_a_table_from_before_the_field_opens_and_reads_as_no_list(pg_schema: str):
    # Arrange — an old row in a table without the column
    from scitex_dev.store import Schema, Store, WriterPolicy, host_store

    from scitex_agent_container._state.state_store_acl_policy_store import (
        policy_schema,
    )

    new = policy_schema()
    fields = {k: v for k, v in new.fields.items() if k != "host_programs"}
    values = dict.fromkeys(fields, "allow") | {
        "name": "limited",
        "may_spawn": True,
        "updated_at": 1.0,
    }
    old = Store(
        host_store(pkg="scitex_agent_container", name=new.name),
        Schema(name=new.name, fields=fields),
        node="old",
        writer_policy=WriterPolicy.MULTI_WRITER,
        actor="old",
    )
    old.put(values, expected_revision=None)
    old.close()
    # Act
    raw = read_host_programs(name="limited")
    # Assert
    assert raw == ""
