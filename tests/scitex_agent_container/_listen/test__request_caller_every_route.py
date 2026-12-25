"""``listen.require_agent_tokens`` holds for every route that acts on an agent.

Each request goes through the real app and its real auth middleware on throw-away
folders (``listener_env``). The switch stands in a real ``config.yaml``.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import types

import pytest
import yaml

from scitex_agent_container._listen._agent_exec import agents_start
from scitex_agent_container._listen.operator_token import (
    OPERATOR_TOKEN_HEADER,
    ensure_operator_token,
)
from scitex_agent_container._state.state_store_nodes import record_lineage

SPEC = {
    "apiVersion": "scitex-agent-container/v3",
    "kind": "Agent",
    "metadata": {"name": "lead"},
    "spec": {"role": "head"},
}
INLINE = {"name": "lead", "spec": SPEC, "overwrite": True}

#: route -> (method, path, body, status once the request got past the rule)
ROUTES = {
    "start": ("POST", "/agents", {"name": "lead"}, 200),
    "inline_spec": ("POST", "/agents", INLINE, 200),
    "restart": ("POST", "/agents/lead/restart", {}, 200),
    "delete": ("DELETE", "/agents/lead", None, 200),
    "tail": ("GET", "/agents/lead/tail", None, 200),
    # 404: the definition of this test names no image, so nothing is sent.
    "send_prompt": ("POST", "/agents/lead/send", {"prompt": "hello"}, 404),
    "send_key": ("POST", "/agents/lead/send", {"type": "key", "key": "ESC"}, 200),
    # As before: with the host key alone host_exec needs a name.
    "host_exec": ("POST", "/v1/host_exec", {"argv": ["true"]}, 403),
}
#: The routes whose body may name the caller.
NAMING = ["start", "inline_spec", "restart", "host_exec"]


def _define(env, name, group):
    folder = env.agents / name
    folder.mkdir()
    doc = {**SPEC, "metadata": {"name": name, "labels": {"group": group}}}
    (folder / "spec.yaml").write_text(yaml.safe_dump(doc))


@pytest.fixture
def fleet(listener_env, env_save_restore):
    """``lead`` runs; ``boss`` may manage it. ``fleet.switch(on)`` sets the rule."""
    config = listener_env.home / ".scitex" / "agent-container" / "config.yaml"
    env_save_restore.set("SCITEX_AGENT_CONTAINER_CONFIG", str(config))
    env_save_restore.set("SAC_AGENT_SCOPE", "user")

    def switch(on):
        text = yaml.safe_dump({"listen": {"require_agent_tokens": on}})
        config.write_text(text)

    listener_env.switch = switch
    listener_env.config = config
    for name in ("lead", "boss"):
        _define(listener_env, name, "developer")
    log = listener_env.home / ".scitex/agent-container/runtime/lead/session.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text('{"text": "private"}\n')
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    state = listener_env.runtime / "lead"
    state.mkdir()
    (state / "pid").write_text(str(process.pid))
    listener_env.process = process
    yield listener_env
    process.kill()
    process.wait()


def _ask(env, route, headers, **extra):
    method, path, body, _ = ROUTES[route]
    if body is not None:
        body = {**body, **extra}
    with env.client() as client:
        return client.request(method, path, headers=headers, json=body)


@pytest.mark.parametrize("route", ROUTES)
def test_switch_on_refuses_the_host_key_alone(fleet, route) -> None:
    # Arrange
    fleet.switch(True)
    # Act
    got = _ask(fleet, route, fleet.host_headers())
    # Assert
    assert got.status_code == 403


@pytest.mark.parametrize("route", NAMING)
def test_switch_on_refuses_a_name_without_a_token(fleet, route) -> None:
    # Arrange
    fleet.switch(True)
    # Act
    got = _ask(fleet, route, fleet.host_headers(), caller="boss")
    # Assert
    assert got.status_code == 403


def test_switch_on_keeps_a_definition_from_a_request_without_a_token(fleet) -> None:
    # Arrange
    fleet.switch(True)
    before = (fleet.agents / "lead" / "spec.yaml").read_text()
    # Act
    _ask(fleet, "inline_spec", fleet.host_headers())
    # Assert
    assert (fleet.agents / "lead" / "spec.yaml").read_text() == before


@pytest.mark.parametrize("route", ROUTES)
def test_switch_off_takes_the_host_key_as_before(fleet, route) -> None:
    # Arrange
    fleet.switch(False)
    # Act
    got = _ask(fleet, route, fleet.host_headers())
    # Assert
    assert got.status_code == ROUTES[route][3]


@pytest.mark.parametrize("route", NAMING)
def test_switch_off_takes_a_name_as_sent(fleet, pg_schema, route) -> None:
    # Arrange
    fleet.switch(False)
    allowed = {"start": 200, "inline_spec": 403, "restart": 200, "host_exec": 200}
    # Act
    got = _ask(fleet, route, fleet.host_headers(), caller="boss")
    # Assert
    assert got.status_code == allowed[route]


#: With proof, host_exec runs; the others answer as they did before.
PROVEN = {route: ROUTES[route][3] for route in ROUTES} | {"host_exec": 200}


@pytest.mark.parametrize("route", PROVEN)
def test_switch_on_takes_the_operator_token(fleet, route) -> None:
    # Arrange
    fleet.switch(True)
    # Act
    got = _ask(fleet, route, fleet.operator_headers())
    # Assert
    assert got.status_code == PROVEN[route]


@pytest.mark.parametrize("route", ["restart", "delete", "tail", "send_key", "host_exec"])
def test_switch_on_takes_the_token_of_an_agent_that_may(fleet, route) -> None:
    # Arrange
    fleet.switch(True)
    # Act
    got = _ask(fleet, route, fleet.agent_headers("boss"))
    # Assert
    assert got.status_code == PROVEN[route]


@pytest.mark.parametrize("route", ["start", "send_prompt"])
def test_switch_on_lets_an_agent_start_and_write_to_another(
    fleet, pg_schema, route
) -> None:
    # Arrange
    fleet.switch(True)
    # Act
    got = _ask(fleet, route, fleet.agent_headers("boss"))
    # Assert
    assert got.status_code == PROVEN[route]


def test_switch_on_start_asks_for_the_rights_of_the_token_owner(fleet) -> None:
    # Arrange
    fleet.switch(True)
    asked = []

    def gate(*, caller):
        asked.append(caller)
        return ("deny", "no")

    async def body():
        return {"name": "lead"}

    state = types.SimpleNamespace(authenticated_agent="boss")
    # Act
    asyncio.run(
        agents_start(types.SimpleNamespace(json=body, state=state), spawn_gate=gate)
    )
    # Assert
    assert asked == ["boss"]


@pytest.mark.parametrize("route", [r for r in PROVEN if r != "send_prompt"])
def test_switch_on_refuses_the_token_of_an_agent_that_may_not(
    fleet, pg_schema, route
) -> None:
    # Arrange
    fleet.switch(True)
    _define(fleet, "limited", "solitary")
    record_lineage(child="limited", parent="boss")
    # Act
    got = _ask(fleet, route, fleet.agent_headers("limited"))
    # Assert
    assert got.status_code == 403


@pytest.mark.parametrize("route", ROUTES)
def test_switch_on_refuses_a_wrong_operator_token(fleet, route) -> None:
    # Arrange
    fleet.switch(True)
    headers = {**fleet.operator_headers(), OPERATOR_TOKEN_HEADER: "made-up"}
    # Act
    got = _ask(fleet, route, headers)
    # Assert
    assert got.status_code == 403


def test_switch_on_refuses_an_agent_token_beside_the_operator_token(fleet) -> None:
    # Arrange
    fleet.switch(True)
    headers = {**fleet.operator_headers(), **fleet.agent_headers("lead")}
    # Act
    got = _ask(fleet, "tail", headers)
    # Assert
    assert got.status_code == 403


def test_operator_token_without_the_host_key_opens_nothing(fleet) -> None:
    # Arrange
    fleet.switch(True)
    headers = fleet.operator_headers()
    headers.pop("authorization")
    # Act
    got = _ask(fleet, "tail", headers)
    # Assert
    assert got.status_code == 401


@pytest.mark.parametrize("route", ROUTES)
def test_switch_off_does_not_look_at_an_operator_token(fleet, route) -> None:
    # Arrange
    fleet.switch(False)
    headers = {**fleet.host_headers(), OPERATOR_TOKEN_HEADER: "made-up"}
    # Act
    got = _ask(fleet, route, headers)
    # Assert
    assert got.status_code == ROUTES[route][3]


def test_refusal_says_what_to_do(fleet) -> None:
    # Arrange
    fleet.switch(True)
    # Act
    got = _ask(fleet, "tail", fleet.host_headers())
    # Assert
    assert "have it restarted" in got.json()["reason"]


def test_creator_may_replace_the_definition(fleet, pg_schema) -> None:
    # Arrange
    fleet.switch(True)
    record_lineage(child="lead", parent="boss")
    # Act
    got = _ask(fleet, "inline_spec", fleet.agent_headers("boss"))
    # Assert
    assert got.status_code == 200


def test_definition_in_another_agent_folder_counts_as_existing(
    fleet, pg_schema, env_save_restore
) -> None:
    # Arrange
    fleet.switch(True)
    other = fleet.root / "more-agents"
    other.mkdir()
    (fleet.agents / "lead").rename(other / "lead")
    env_save_restore.set("SCITEX_AGENT_CONTAINER_YAML_DIRS", f"{fleet.agents}:{other}")
    # Act
    got = _ask(fleet, "inline_spec", fleet.agent_headers("boss"))
    # Assert
    assert got.status_code == 403


def test_half_saved_config_does_not_switch_the_rule_off(fleet) -> None:
    # Arrange
    fleet.switch(True)
    _ask(fleet, "tail", fleet.host_headers())
    fleet.config.write_text("listen: {require_agent")
    # Act
    got = _ask(fleet, "tail", fleet.host_headers())
    # Assert
    assert got.status_code == 403


def test_operator_run_is_in_the_log_as_the_operators(fleet) -> None:
    # Arrange
    fleet.switch(True)
    log = fleet.home / ".scitex/agent-container/runtime/logs/host_exec.log"
    # Act
    _ask(fleet, "host_exec", fleet.operator_headers())
    # Assert
    assert json.loads(log.read_text())["identity"] == "operator-token"


def test_tail_does_not_follow_a_link_of_the_agent(fleet) -> None:
    # Arrange
    folder = fleet.home / ".scitex/agent-container/runtime/lead"
    (folder / "session.jsonl").unlink()
    (folder / "session.jsonl").symlink_to(ensure_operator_token())
    # Act
    got = _ask(fleet, "tail", fleet.host_headers())
    # Assert
    assert got.status_code == 404
