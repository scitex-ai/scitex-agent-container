"""Behind a host's login every page and action is for listed operators only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.test import RequestFactory
from django.urls import resolve

from scitex_agent_container._django import urls
from scitex_agent_container._django._constants import OPERATORS_ENV
from scitex_agent_container._django._workspace_renderer import render_content

ROUTES = [
    ("get", "/"),
    ("get", "/api/fleet"),
    ("get", "/api/timeline"),
    ("get", "/timeline/"),
    ("get", "/launch/"),
    ("post", "/launch/"),
    ("get", "/create/"),
    ("post", "/create/"),
    ("get", "/a2a/"),
    ("post", "/a2a/action"),
    ("get", "/alpha/"),
    ("post", "/alpha/action"),
    ("post", "/alpha/message"),
    ("get", "/alpha/exchanges/xch_20261224T000000Z_gui_fixture_abcdef"),
    ("post", "/alpha/forget"),
    ("post", "/alpha/delete"),
]


def _call(method: str, path: str, name: str):
    request = getattr(RequestFactory(), method)(path)
    request.user = SimpleNamespace(username=name, is_authenticated=True, is_active=True)
    match = resolve(path, urlconf=urls)
    return match.func(request, *match.args, **match.kwargs)


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_another_user_is_refused(method, path, loopback, audit_log, env_save_restore):
    # Arrange
    env_save_restore.set(OPERATORS_ENV, "op1")
    # Act
    response = _call(method, path, "newcomer")
    # Assert
    assert response.status_code == 403


def test_a_refused_message_reaches_no_agent(
    listener_requests, listener_posts, audit_log, env_save_restore
):
    # Arrange
    env_save_restore.set(OPERATORS_ENV, "op1")
    # Act
    _call("post", "/alpha/message", "newcomer")
    # Assert
    assert (listener_requests, listener_posts) == ([], [])


def test_an_operator_sees_the_agent(loopback, audit_log, env_save_restore):
    # Arrange
    env_save_restore.set(OPERATORS_ENV, "op1")
    # Act
    response = _call("get", "/alpha/", "op1")
    # Assert
    assert response.status_code == 200


def test_every_route_has_the_gate():
    # Arrange
    patterns = urls.urlpatterns
    # Act
    open_routes = [
        p.name for p in patterns if not getattr(p.callback, "operators_only", False)
    ]
    # Assert
    assert open_routes == []


def test_the_workspace_page_has_the_gate(loopback, env_save_restore):
    # Arrange
    env_save_restore.set(OPERATORS_ENV, "op1")
    request = RequestFactory().get("/workspace/")
    request.user = SimpleNamespace(
        username="newcomer", is_authenticated=True, is_active=True
    )
    # Act
    response = render_content(request, None, stx_mount="/apps/agent-container/")
    # Assert
    assert response.status_code == 403
