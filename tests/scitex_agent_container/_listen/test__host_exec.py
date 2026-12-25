"""Tests for the ``POST /v1/host_exec`` handler.

No mocks and no monkeypatching (STX-NM002). The handler exposes two keyword
seams — ``group_resolver`` and ``audit_writer`` — with production defaults, so
each test constructs plain hand-rolled fakes (a lambda for the group resolver;
a list ``append`` for the audit writer) and passes them explicitly. Body
parsing, argv validation, and the "no caller" branch return before the group
seam is touched, so those tests don't need to inject anything.

A tiny ``_FakeRequest`` mirrors only the two Request attributes the handler
uses: ``state.authenticated_node`` and ``.json()``. AAA-marked, one assert per
test.
"""

from __future__ import annotations

import asyncio
import json
import time
import types
from typing import Any

import pytest

from scitex_agent_container._listen._host_exec import (
    ELIGIBLE_GROUPS,
    host_exec,
)

_BAD_BODY = object()


class _FakeRequest:
    def __init__(self, body: object, *, authenticated_node: str | None = None) -> None:
        self._body = body
        self.state = types.SimpleNamespace(authenticated_node=authenticated_node)

    async def json(self) -> object:
        if self._body is _BAD_BODY:
            raise ValueError("no body")
        return self._body


def _no_list(*, name: str) -> None:
    """The caller's spec has no ``host_programs``."""
    return None


def _run(coro):
    """Async runner that opens a fresh event loop per call so tests don't leak
    state between each other."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _resp_json(resp) -> dict:
    return json.loads(bytes(resp.body).decode("utf-8"))


def _noop_audit(_entry: dict[str, Any]) -> None:
    return None


# --------------------------------------------------------------------------
# Body / argv validation — returns 400 before group check, so no seams needed.
# --------------------------------------------------------------------------


def test_host_exec_returns_400_on_malformed_body():
    # Arrange
    req = _FakeRequest(_BAD_BODY, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_argv_missing():
    # Arrange
    req = _FakeRequest({}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_argv_empty_list():
    # Arrange
    req = _FakeRequest({"argv": []}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_argv_is_string_form():
    # Arrange — refuse a shell-form string; argv must be a list.
    req = _FakeRequest({"argv": "echo hi"}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_argv_element_not_string():
    # Arrange
    req = _FakeRequest({"argv": ["echo", 42]}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_timeout_out_of_range():
    # Arrange
    req = _FakeRequest(
        {"argv": ["echo", "hi"], "timeout_s": -1.0},
        authenticated_node="dev",
    )
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


@pytest.mark.parametrize(
    "timeout_s", [float("nan"), float("inf"), float("-inf"), 0, -1, 10**400]
)
def test_host_exec_accepts_only_finite_positive_time_limits(timeout_s):
    # Arrange
    req = _FakeRequest(
        {"argv": ["true"], "timeout_s": timeout_s}, authenticated_node="dev"
    )
    # Act
    resp = _run(
        host_exec(
            req,
            group_resolver=lambda name: {"developer"},
            audit_writer=_noop_audit,
            program_resolver=_no_list,
        )
    )
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_env_is_not_a_mapping():
    # Arrange
    req = _FakeRequest(
        {"argv": ["echo", "hi"], "env": ["not", "a", "map"]},
        authenticated_node="dev",
    )
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


def test_host_exec_returns_400_when_caller_is_not_a_string():
    # Arrange
    req = _FakeRequest({"argv": ["echo", "hi"], "caller": 42}, authenticated_node=None)
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 400


# --------------------------------------------------------------------------
# ACL / group gate — inline hand-rolled group_resolver
# --------------------------------------------------------------------------


def test_host_exec_denies_when_no_caller_resolves():
    # Arrange — no per-node bearer and no body claim; refused before the
    # group check even runs.
    req = _FakeRequest({"argv": ["echo", "hi"]}, authenticated_node=None)
    # Act
    resp = _run(host_exec(req))
    # Assert
    assert resp.status_code == 403


def test_host_exec_denies_when_group_is_not_eligible(pg_schema: str):
    # Arrange — hand-rolled resolver that reports a non-eligible group.
    req = _FakeRequest({"argv": ["echo", "hi"]}, authenticated_node="some-agent")
    # Act
    resp = _run(
        host_exec(
            req,
            group_resolver=lambda name: {"generalist"},
            audit_writer=_noop_audit,
            program_resolver=_no_list,
        )
    )
    # Assert
    assert resp.status_code == 403


def test_host_exec_allows_the_researcher_group():
    # Arrange — researcher is eligible per operator scope.
    req = _FakeRequest({"argv": ["true"]}, authenticated_node="a-researcher")
    # Act
    resp = _run(
        host_exec(
            req,
            group_resolver=lambda name: {"researcher"},
            audit_writer=_noop_audit,
            program_resolver=_no_list,
        )
    )
    # Assert
    assert resp.status_code == 200


def test_host_exec_allows_the_privileged_group():
    # Arrange — privileged is eligible per operator scope (2026-07-02).
    req = _FakeRequest({"argv": ["true"]}, authenticated_node="a-privileged")
    # Act
    resp = _run(
        host_exec(
            req,
            group_resolver=lambda name: {"privileged"},
            audit_writer=_noop_audit,
            program_resolver=_no_list,
        )
    )
    # Assert
    assert resp.status_code == 200


def test_host_exec_denies_unlabeled_privileged_style_caller_helpfully(pg_schema: str):
    # Arrange — an agent that has NOT been labeled into the privileged group
    # resolves to the ungrouped "" (or any non-eligible group) and is refused
    # with a structured 403 that names the eligible groups.
    req = _FakeRequest({"argv": ["true"]}, authenticated_node="unlabeled-agent")
    # Act
    resp = _run(
        host_exec(
            req,
            group_resolver=lambda name: set(),
            audit_writer=_noop_audit,
            program_resolver=_no_list,
        )
    )
    # Assert
    assert resp.status_code == 403


def test_host_exec_eligible_groups_set_matches_operator_scope():
    # Arrange
    expected = frozenset({"developer", "researcher", "privileged"})
    # Act
    actual = ELIGIBLE_GROUPS
    # Assert
    assert actual == expected


# --------------------------------------------------------------------------
# Execution — real subprocess, no mocks
# --------------------------------------------------------------------------


def _dev_resolver(name: str) -> set[str]:
    return {"developer"}


def test_host_exec_returns_zero_exit_on_true_command():
    # Arrange
    req = _FakeRequest({"argv": ["true"]}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=_noop_audit, program_resolver=_no_list))
    # Assert
    assert _resp_json(resp)["exit_code"] == 0


def test_host_exec_returns_non_zero_exit_on_false_command():
    # Arrange
    req = _FakeRequest({"argv": ["false"]}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=_noop_audit, program_resolver=_no_list))
    # Assert
    assert _resp_json(resp)["exit_code"] != 0


def test_host_exec_captures_stdout():
    # Arrange
    req = _FakeRequest({"argv": ["echo", "hello"]}, authenticated_node="dev")
    # Act
    resp = _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=_noop_audit, program_resolver=_no_list))
    # Assert
    assert _resp_json(resp)["stdout"].strip() == "hello"


def test_host_exec_marks_timed_out_when_command_exceeds_timeout():
    # Arrange
    req = _FakeRequest(
        {"argv": ["sleep", "5"], "timeout_s": 0.05},
        authenticated_node="dev",
    )
    # Act
    resp = _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=_noop_audit, program_resolver=_no_list))
    # Assert
    assert _resp_json(resp)["timed_out"] is True


def test_host_exec_returns_500_when_command_not_found():
    # Arrange
    req = _FakeRequest(
        {"argv": ["/nonexistent/binary/definitely-not-here-20260701"]},
        authenticated_node="dev",
    )
    # Act
    resp = _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=_noop_audit, program_resolver=_no_list))
    # Assert
    assert resp.status_code == 500


# --------------------------------------------------------------------------
# Audit — recording audit_writer
# --------------------------------------------------------------------------


def test_host_exec_calls_audit_writer_exactly_once_on_success():
    # Arrange
    entries: list[dict[str, Any]] = []
    req = _FakeRequest({"argv": ["true"]}, authenticated_node="dev")
    # Act
    _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=entries.append, program_resolver=_no_list))
    # Assert
    assert len(entries) == 1


def test_host_exec_audit_entry_records_caller_and_group():
    # Arrange
    entries: list[dict[str, Any]] = []
    req = _FakeRequest({"argv": ["true"]}, authenticated_node="named-caller")
    # Act
    _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=entries.append, program_resolver=_no_list))
    # Assert
    assert (entries[0]["caller"], entries[0]["caller_group"]) == (
        "named-caller",
        "developer",
    )


def test_host_exec_audit_entry_records_argv():
    # Arrange
    entries: list[dict[str, Any]] = []
    req = _FakeRequest({"argv": ["echo", "audit"]}, authenticated_node="dev")
    # Act
    _run(host_exec(req, group_resolver=_dev_resolver, audit_writer=entries.append, program_resolver=_no_list))
    # Assert
    assert entries[0]["argv"] == ["echo", "audit"]


def test_host_exec_does_not_block_the_event_loop():
    # Arrange — the invariant is "host_exec dispatches its blocking
    # subprocess.run OFF the event loop", i.e. two concurrent execs OVERLAP
    # rather than serialize. A hard wall-clock ceiling (the old `< 0.5s`)
    # flakes under shared-runner load, where subprocess spawn + scheduler
    # overhead is unbounded (observed 0.54s on the CI SIF). So measure a
    # RELATIVE invariant instead: run the same two ~0.3s execs serially, then
    # concurrently. If the loop is NOT blocked, the concurrent run overlaps to
    # ~half the serial time; if host_exec ran subprocess.run ON the loop, the
    # two runs are ~equal. Both measurements absorb the same per-exec
    # overhead, so their RATIO is load-independent where an absolute wall
    # threshold is not.
    def _mk():
        return host_exec(
            _FakeRequest({"argv": ["sleep", "0.3"]}, authenticated_node="dev"),
            group_resolver=_dev_resolver,
            audit_writer=_noop_audit,
            program_resolver=_no_list,
        )

    async def _serial() -> float:
        start = time.monotonic()
        await _mk()
        await _mk()
        return time.monotonic() - start

    async def _concurrent() -> float:
        start = time.monotonic()
        await asyncio.gather(_mk(), _mk())
        return time.monotonic() - start

    # Act
    serial = _run(_serial())
    concurrent = _run(_concurrent())

    # Assert — concurrent dispatch is clearly less than serial (they overlap).
    # The 0.75 factor sits well below the ~1.0 ratio a loop-blocking
    # implementation would produce, yet far enough above the ~0.5 ideal to
    # absorb scheduler jitter.
    assert concurrent < serial * 0.75


# ---------------------------------------------------------------------------
# A denial must say WHICH empty-group case it hit, and where it looked
#
# INCIDENT 2026-08-09. Three agents were refused inside fifteen minutes with
# "caller '<name>' resolves to group ''". That message ASSERTS one cause — you
# are registered here and ungrouped — while the truth was the other: no policy
# row in the store being consulted. Three readers went looking at their group
# labels when the real question was WHICH DATABASE was consulted.
#
# The empty string is produced by two different facts and BOTH layers collapse
# them, each documented as intended: `resolve_group_name` ("no policy row, or a
# row with an empty group_name, is ungrouped") and `read_comms_policy` ("a
# missing row yields DEFAULT_COMMS_POLICY so the distinction is invisible").
# Right for policy evaluation, wrong for diagnosis — which is where the cost
# landed.
#
# THE DECISION IS UNCHANGED. Both cases still deny, both still fail CLOSED.
# The first two tests below exist to guard exactly that: this is observability,
# not a permissions change, and "improving" it into one is the obvious way to
# get it wrong.
# ---------------------------------------------------------------------------


def _deny_reason(caller: str, *, group: str, registered: bool):
    """Drive the gate with both seams injected; return the response.

    ``group`` stays a single name for these fixtures' readability; the
    seam itself answers with the caller's whole group SET (2026-08-10),
    so an empty ``group`` becomes the empty set — still "ungrouped",
    still denied, which is exactly what these tests pin.
    """
    req = _FakeRequest({"argv": ["true"]}, authenticated_node=caller)
    return _run(
        host_exec(
            req,
            group_resolver=lambda name: {group} if group else set(),
            registration_probe=lambda name: registered,
            audit_writer=lambda *a, **k: None,
            program_resolver=_no_list,
        )
    )


def test_registered_but_ungrouped_caller_is_still_denied():
    # Arrange
    caller, group, registered = "known-agent", "", True
    # Act
    response = _deny_reason(caller, group=group, registered=registered)
    # Assert
    assert response.status_code == 403


def test_unregistered_caller_is_still_denied():
    # Arrange
    caller, group, registered = "stranger", "", False
    # Act
    response = _deny_reason(caller, group=group, registered=registered)
    # Assert
    assert response.status_code == 403


def test_registered_caller_is_told_it_is_registered():
    # Arrange
    caller, registered = "known-agent", True
    # Act
    response = _deny_reason(caller, group="", registered=registered)
    # Assert
    assert "IS registered here" in json.loads(response.body)["reason"]


def test_unregistered_caller_is_told_it_has_no_row():
    # Arrange
    caller, registered = "stranger", False
    # Act
    response = _deny_reason(caller, group="", registered=registered)
    # Assert
    assert "NO policy row" in json.loads(response.body)["reason"]


def test_unregistered_message_says_it_is_not_the_same_as_a_denial():
    # Arrange: the reader must not go looking at group labels, which is
    # exactly what the old message caused three agents to do.
    caller = "stranger"
    # Act
    response = _deny_reason(caller, group="", registered=False)
    # Assert
    assert "NOT the same as being denied" in json.loads(response.body)["reason"]


def test_unregistered_message_points_at_the_wrong_store_cause():
    # Arrange
    caller = "stranger"
    # Act
    response = _deny_reason(caller, group="", registered=False)
    # Assert
    assert "DIFFERENT store" in json.loads(response.body)["reason"]


def test_denial_names_the_store_it_consulted():
    # Arrange: the single fact that was missing on 2026-08-09. Without it a
    # reader cannot tell "I lack a group" from "you asked the wrong database".
    caller = "stranger"
    # Act
    response = _deny_reason(caller, group="", registered=False)
    # Assert
    assert "Store consulted:" in json.loads(response.body)["reason"]


def test_ineligible_named_group_still_reports_the_group():
    # Arrange: a caller with a REAL but ineligible group was never ambiguous
    # and must not regress.
    caller = "guest-agent"
    # Act
    response = _deny_reason(caller, group="guest", registered=True)
    # Assert
    assert "'guest'" in json.loads(response.body)["reason"]


# --------------------------------------------------------------------------
# A command that restarts the listener runs detached: audit line first
# --------------------------------------------------------------------------


def _restart_listener(*, cwd=None, fails=False):
    """Ask for a listener restart; return (response, what happened in order)."""
    events: list[tuple[str, dict[str, Any]]] = []

    def spawner(argv, **kwargs):
        events.append(("start", {"argv": argv, **kwargs}))
        if fails:
            raise FileNotFoundError("no such folder")

    body = {"argv": ["systemctl", "--user", "restart", "sac-listen"], "cwd": cwd}
    resp = _run(
        host_exec(
            _FakeRequest(body, authenticated_node="dev"),
            group_resolver=lambda name: {"developer"},
            audit_writer=lambda entry: events.append(("audit", entry)),
            program_resolver=_no_list,
            plane_spawner=spawner,
        )
    )
    return resp, events


def test_detached_command_is_audited_before_it_starts():
    # Arrange
    cwd = None
    # Act
    _, events = _restart_listener(cwd=cwd)
    # Assert
    assert [kind for kind, _ in events] == ["audit", "start"]


def test_detached_command_audit_line_names_caller_and_command():
    # Arrange
    cwd = None
    # Act
    _, events = _restart_listener(cwd=cwd)
    # Assert
    assert (events[0][1]["caller"], events[0][1]["argv"][0]) == ("dev", "systemctl")


def test_detached_command_gets_the_requested_folder():
    # Arrange
    cwd = "/tmp"
    # Act
    _, events = _restart_listener(cwd=cwd)
    # Assert
    assert events[1][1]["cwd"] == "/tmp"


def test_detached_command_that_fails_to_start_is_audited_as_failed():
    # Arrange
    fails = True
    # Act
    _, events = _restart_listener(fails=fails)
    # Assert
    assert "FileNotFoundError" in events[-1][1]["exec_error"]
