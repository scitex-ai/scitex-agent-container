"""Tests for ``_django/_authorization`` (scoping + operator gate + audit).

Pure-function coverage — no HTTP, no mocks. Env is set through the shared
function-scoped ``env_save_restore`` fixture (auto-restored), never monkeypatch.
Each test has AAA markers and a single assertion (STX-TQ002/TQ007).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from scitex_agent_container._django._authorization import (
    can_control,
    is_own_scope,
    local_hostname,
    may_open,
    resolve_identity,
    scope_rows,
)

CROSS_ENV = "SCITEX_AGENT_CONTAINER_CROSSHOST_OPERATORS"
OPS_ENV = "SCITEX_AGENT_CONTAINER_LIFECYCLE_OPERATORS"
IDENT_ENV = "SCITEX_AGENT_CONTAINER_GUI_IDENTITY"
AUDIT_ENV = "SCITEX_AGENT_CONTAINER_GUI_AUDIT_LOG"

LOCAL = local_hostname()
REMOTE = "remote-node-" + (LOCAL[:8] or "x")


def _rows():
    return [
        {"name": "alpha", "turn_url": f"http://{LOCAL}:19000/v1/turn"},
        {"name": "beta", "turn_url": f"http://{LOCAL}:19001/v1/turn"},
        {"name": "gamma", "turn_url": f"http://{REMOTE}:19002/v1/turn"},
    ]


def test_local_row_is_own_scope():
    # Arrange
    row = {"name": "alpha", "turn_url": f"http://{LOCAL}:19000/v1/turn"}
    # Act
    own = is_own_scope(row)
    # Assert
    assert own is True


def test_row_without_turn_url_is_own_scope():
    # Arrange
    row = {"name": "alpha"}
    # Act
    own = is_own_scope(row)
    # Assert
    assert own is True


def test_other_node_row_is_cross_scope():
    # Arrange
    row = {"name": "gamma", "turn_url": f"http://{REMOTE}:19002/v1/turn"}
    # Act
    own = is_own_scope(row)
    # Assert
    assert own is False


def test_this_node_host_is_own_scope():
    # Arrange
    row = {"name": "x", "host": LOCAL}
    # Act
    own = is_own_scope(row)
    # Assert
    assert own is True


def test_ordinary_identity_sees_only_own_scope():
    # Arrange
    rows = _rows()
    # Act
    visible = scope_rows(rows, identity="alice")
    # Assert
    assert {r["name"] for r in visible} == {"alpha", "beta"}


def test_crosshost_operator_sees_fleet():
    # Arrange
    os.environ[CROSS_ENV] = "op1"
    rows = _rows()
    try:
        visible = scope_rows(rows, identity="op1")
    finally:
        del os.environ[CROSS_ENV]
    # Act
    names = {r["name"] for r in visible}
    # Assert
    assert names == {"alpha", "beta", "gamma"}


def test_crosshost_row_is_tagged():
    # Arrange
    os.environ[CROSS_ENV] = "op1"
    rows = _rows()
    try:
        visible = scope_rows(rows, identity="op1")
    finally:
        del os.environ[CROSS_ENV]
    # Act
    gamma = next(r for r in visible if r["name"] == "gamma")
    # Assert
    assert gamma["scope"] == "cross-host"


def test_own_operator_controls_own_agent():
    # Arrange
    os.environ[OPS_ENV] = "op1"
    try:
        # Act
        allowed = can_control("op1", cross_host=False)
    finally:
        del os.environ[OPS_ENV]
    # Assert
    assert allowed is True


def test_stranger_cannot_control_own_agent():
    # Arrange
    os.environ[OPS_ENV] = "op1"
    try:
        allowed = can_control("stranger", cross_host=False)
    finally:
        del os.environ[OPS_ENV]
    # Act
    denied = not allowed
    # Assert
    assert denied


def test_no_identity_is_never_an_operator():
    # Arrange
    os.environ[OPS_ENV] = "op1"
    os.environ[CROSS_ENV] = "op1"
    try:
        # Act
        own_ok = can_control("", cross_host=False)
        cross_ok = can_control("", cross_host=True)
    finally:
        del os.environ[OPS_ENV]
        del os.environ[CROSS_ENV]
    # Assert
    assert own_ok is False and cross_ok is False


def test_local_operator_is_not_a_crosshost_operator():
    # Arrange
    os.environ[OPS_ENV] = "localop"
    os.environ[CROSS_ENV] = "crossop"
    try:
        # Act
        allowed = can_control("localop", cross_host=True, agent="gamma")
    finally:
        del os.environ[OPS_ENV]
        del os.environ[CROSS_ENV]
    # Assert
    assert allowed is False


def test_crosshost_operator_is_allowed():
    # Arrange
    os.environ[CROSS_ENV] = "crossop"
    os.environ[AUDIT_ENV] = "/tmp/gui-audit-never-written.log"
    try:
        # Act
        allowed = can_control("crossop", cross_host=True, agent="gamma")
    finally:
        del os.environ[CROSS_ENV]
        del os.environ[AUDIT_ENV]
    # Assert
    assert allowed is True


def test_crosshost_grant_is_audited():
    # Arrange
    audit = "/tmp/gui-audit-crosshost-grant.log"
    os.environ[CROSS_ENV] = "crossop"
    os.environ[AUDIT_ENV] = audit
    try:
        can_control("crossop", cross_host=True, agent="gamma")
        last = json.loads(Path(audit).read_text().strip().splitlines()[-1])
    finally:
        del os.environ[CROSS_ENV]
        del os.environ[AUDIT_ENV]
        os.remove(audit)
    # Act
    is_grant = last.get("event") == "crosshost_control_granted"
    # Assert
    assert is_grant and last.get("agent") == "gamma"


def test_resolve_identity_prefers_django_user():
    # Arrange
    class _Req:
        class user:
            username = "django-user"
            is_authenticated = True
            is_active = True

    # Act
    identity = resolve_identity(_Req())
    # Assert
    assert identity == "django-user"


def test_resolve_identity_falls_back_to_declared():
    # Arrange
    os.environ[IDENT_ENV] = "declared"
    try:
        class _Req:
            user = None

        # Act
        identity = resolve_identity(_Req())
    finally:
        del os.environ[IDENT_ENV]
    # Assert
    assert identity == "declared"


def _signed_in(name="newcomer", active=True):
    """Minimal stand-in for a request that passed a host's own login."""
    from types import SimpleNamespace

    return SimpleNamespace(
        user=SimpleNamespace(username=name, is_authenticated=True, is_active=active),
        path="/apps/agent-container/create/",
        method="GET",
    )


@pytest.mark.parametrize("operators", ["op1", ""])
@pytest.mark.parametrize("cross_host", [False, True])
def test_being_signed_in_grants_no_control(env_save_restore, operators, cross_host):
    # Arrange
    env_save_restore.set(OPS_ENV, operators)
    env_save_restore.set(CROSS_ENV, operators)
    # Act
    allowed = can_control("newcomer", cross_host=cross_host, request=_signed_in())
    # Assert
    assert allowed is False


@pytest.mark.parametrize("env", [OPS_ENV, CROSS_ENV])
def test_a_listed_operator_may_open_the_app(env_save_restore, env):
    # Arrange
    env_save_restore.set(env, "op1")
    # Act
    allowed = may_open(_signed_in("op1"))
    # Assert
    assert allowed is True


@pytest.mark.parametrize("operators", ["op1", ""])
def test_another_signed_in_user_may_not_open_the_app(env_save_restore, operators):
    # Arrange
    env_save_restore.set(OPS_ENV, operators)
    env_save_restore.set(CROSS_ENV, "")
    # Act
    allowed = may_open(_signed_in())
    # Assert
    assert allowed is False


def test_a_locked_operator_account_may_not_open_the_app(env_save_restore):
    # Arrange
    env_save_restore.set(OPS_ENV, "op1")
    # Act
    allowed = may_open(_signed_in("op1", active=False))
    # Assert
    assert allowed is False


def test_a_visitor_never_acts_under_the_declared_identity(env_save_restore):
    # Arrange
    env_save_restore.set(IDENT_ENV, "op1")
    request = _signed_in("")
    request.user.is_authenticated = False
    # Act
    identity = resolve_identity(request)
    # Assert
    assert identity == ""


DECLARED_ENV = "SCITEX_AGENT_CONTAINER_HOSTNAME"


def test_declared_serving_host_is_own_scope(env_save_restore):
    # Arrange
    os.environ[DECLARED_ENV] = "scitex-compute-03"
    row = {"name": "helper", "host": "scitex-compute-03"}
    # Act
    own = is_own_scope(row)
    # Assert
    assert own is True


def test_declared_serving_host_short_form_is_own_scope(env_save_restore):
    # Arrange
    os.environ[DECLARED_ENV] = "scitex-compute-03.example.net"
    row = {"name": "helper", "host": "scitex-compute-03"}
    # Act
    own = is_own_scope(row)
    # Assert
    assert own is True
