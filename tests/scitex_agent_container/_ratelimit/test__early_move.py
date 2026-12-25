"""Tests for moving an idle agent before its account is used up."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._lifecycle._birth_certificate import compiled_spec_snapshot
from scitex_agent_container._ratelimit._early_move import (
    COOLDOWN_S,
    Running,
    running_from_birth,
    why_not_quiet,
)
from scitex_agent_container._ratelimit._left_down import LeftDown
from scitex_agent_container._ratelimit._limit_age import LimitAge
from scitex_agent_container._ratelimit._pass import resume_pass
from scitex_agent_container._ratelimit._rule import Verdict
from scitex_agent_container.config import load_config
from scitex_agent_container.config._claude_spec import ClaudeSpec
from scitex_agent_container.config._types import AgentConfig
from tests.scitex_agent_container._reconcile._fleet import Recorder, write_spec

NOW = 1_800_000_000.0
RULE = "────────────────────────────────────────────"
FOOTER = "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents"


def _pane(*above: str, box: str = "❯ ", footer: str = FOOTER) -> str:
    return "\n".join(["● Done.", *above, RULE, box, RULE, footer])


IDLE = _pane()
WORKING = _pane("✻ Slithering… (5m 39s · ↓ 12.2k tokens)")
TYPED = _pane(box="❯ please also")
SHELL = _pane(footer="  ⏵⏵ bypass permissions on · 1 shell · ← for agents")
SUBAGENT = _pane("✻ Waiting for 1 background agent to finish")
WALLED = _pane("  ⎿ You’ve hit your weekly limit · resets 7:10pm (UTC)")


def _used(**accounts: float | None) -> dict[str, TokenState]:
    return {name: TokenState(True, used_7d=used) for name, used in accounts.items()}


@pytest.fixture
def run(tmp_path: Path):
    """One pass over idle agents on account ``work``; returns (outcome, moved)."""
    logins = tmp_path / "logins"
    pattern = str(logins / "*" / "token")

    def add(name: str, token_file: str = pattern) -> None:
        path = write_spec(tmp_path / "agents", name)
        spec = yaml.safe_load(path.read_text())
        spec["spec"]["claude"]["token_file"] = token_file
        path.write_text(yaml.safe_dump(spec))

    def _run(accounts=None, pane=IDLE, names=("alpha",), moves=True, **options):
        for name in names:
            add(name, options.pop("token_file", pattern))
        states = {
            logins / account / "token": state
            for account, state in (accounts or _used(work=0.95, private=0.3)).items()
        }
        moved: list[str] = []

        def move(name: str) -> bool | None:
            moved.append(name)
            return moves

        engine = load_config(tmp_path / "agents" / names[0] / "spec.yaml").engine_key
        running = options.pop(
            "running", Running(str(logins / "work" / "token"), engine)
        )
        panes = pane if isinstance(pane, tuple) else (pane, pane)
        outcome = resume_pass(
            **{
                "apply": True,
                "switch_account": True,
                "move_before_limit": True,
                "now": NOW,
                **options,
            },
            specs_dir=tmp_path / "agents",
            history_file=tmp_path / "history.json",
            events_path=tmp_path / "events.jsonl",
            capture_fn=lambda: {name: panes for name in names},
            limit_age=lambda config: LimitAge.CURRENT,
            find_account=lambda config: "private",
            move_fn=Recorder(),
            resume_fn=Recorder(),
            early_seams={
                "running": lambda config: running,
                "states": lambda path: states,
                "move": move,
            },
        )
        return outcome, moved

    _run.open = lambda: LeftDown(tmp_path / "account-moves-open.json").names()
    return _run


def test_an_idle_agent_moves_before_its_account_is_used_up(run):
    # Arrange
    accounts = _used(work=0.95, private=0.3)
    # Act
    outcome, moved = run(accounts)
    # Assert
    assert (moved, outcome.reports[0].verdict) == (["alpha"], Verdict.MOVED_EARLY)


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        pytest.param({"pane": WORKING}, "not-idle", id="in a turn"),
        pytest.param({"pane": (IDLE, TYPED)}, "not-idle", id="screen changes"),
        pytest.param({"pane": TYPED}, "not-idle", id="text not sent"),
        pytest.param({"pane": SHELL}, "not-idle", id="background shell"),
        pytest.param({"pane": SUBAGENT}, "not-idle", id="subagent"),
        pytest.param({"token_file": "~/one/token"}, "one-account", id="one account"),
        pytest.param({"running": None}, "account-not-known", id="no record"),
        pytest.param(
            {"running": Running("~/work/token", "other")}, "other-engine", id="engine"
        ),
        pytest.param(
            {"accounts": _used(work=0.85, private=0.1)}, "enough-left", id="enough left"
        ),
        pytest.param(
            {"accounts": _used(work=None, private=0.1)}, "quota-not-known", id="unknown"
        ),
        pytest.param(
            {"accounts": _used(work=0.95, private=0.89)},
            "no-better-account",
            id="other hardly better",
        ),
        pytest.param(
            {"accounts": _used(work=0.95, private=None)},
            "no-better-account",
            id="other unknown",
        ),
        pytest.param(
            {
                "accounts": {
                    **_used(work=0.95),
                    "private": TokenState(False, used_7d=0.1),
                }
            },
            "no-better-account",
            id="other refused",
        ),
    ],
)
def test_otherwise_it_keeps_its_account_and_the_reason_is_named(run, case, reason):
    # Arrange
    options = dict(case)
    # Act
    outcome, moved = run(**options)
    # Assert
    assert (moved, [r.reason for r in outcome.reports]) == ([], [reason])


@pytest.mark.parametrize("switched_off", ["move_before_limit", "switch_account"])
def test_nothing_moves_early_unless_it_is_switched_on(run, switched_off):
    # Arrange
    options = {switched_off: False}
    # Act
    outcome, moved = run(**options)
    # Assert
    assert (moved, outcome.reports[0].verdict) == ([], Verdict.NOT_LIMITED)


def test_a_check_only_says_that_it_would_move(run):
    # Arrange
    options = {"apply": False}
    # Act
    outcome, moved = run(**options)
    # Assert
    assert (moved, outcome.reports[0].verdict, outcome.exit_code()) == (
        [],
        Verdict.WOULD_MOVE,
        0,
    )


def test_an_agent_at_its_limit_is_moved_the_usual_way(run):
    # Arrange
    pane = WALLED
    # Act
    outcome, moved = run(pane=pane)
    # Assert
    assert (moved, outcome.reports[0].verdict) == ([], Verdict.RESUMED)


def test_one_pass_sends_one_agent_to_an_account(run):
    # Arrange
    names = ("alpha", "beta", "gamma")
    # Act
    _, moved = run(names=names)
    # Assert
    assert moved == ["alpha"]


def test_the_next_pass_sends_the_next_agent(run):
    # Arrange
    names = ("alpha", "beta", "gamma")
    run(names=names)
    # Act
    _, moved = run(names=names, now=NOW + 300)
    # Assert
    assert moved == ["beta"]


@pytest.mark.parametrize(
    ("later", "expected"),
    [
        pytest.param(COOLDOWN_S - 60, [], id="within three hours"),
        pytest.param(COOLDOWN_S + 60, ["alpha"], id="after them"),
    ],
)
def test_an_agent_moves_early_once_in_three_hours(run, later, expected):
    # Arrange
    run()
    # Act
    _, moved = run(now=NOW + later)
    # Assert
    assert moved == expected


def test_an_agent_that_began_to_work_may_move_in_the_next_pass(run):
    # Arrange
    run(moves=None)
    # Act
    _, moved = run(now=NOW + 300)
    # Assert
    assert moved == ["alpha"]


def test_an_agent_that_began_to_work_is_not_noted_as_stopped(run):
    # Arrange
    began_to_work = None
    # Act
    run(moves=began_to_work)
    # Assert
    assert run.open() == []


def test_an_early_move_that_fails_is_noted_for_the_next_pass(run):
    # Arrange
    failed = False
    # Act
    outcome, _ = run(moves=failed)
    # Assert
    assert (outcome.reports[0].verdict, run.open()) == (Verdict.FAILED, ["alpha"])


def test_an_unreadable_record_of_early_moves_stops_them(run, tmp_path):
    # Arrange
    (tmp_path / "account-moves-early.json").write_text("not json")
    # Act
    outcome, moved = run()
    # Assert
    assert (moved, outcome.reports[0].reason) == ([], "record-unreadable")


def test_a_screen_that_cannot_be_read_is_not_quiet():
    # Arrange
    pane = None
    # Act
    why = why_not_quiet(pane)
    # Assert
    assert why == "its screen could not be read"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        pytest.param({}, Running("/logins/work/token", "opus"), id="Claude account"),
        pytest.param({"harness": "codex"}, None, id="Codex"),
        pytest.param({"claude": ClaudeSpec(account="work")}, None, id="no token file"),
    ],
)
def test_the_account_is_read_from_the_birth_record(changes, expected):
    # Arrange
    config = AgentConfig(
        name="alpha",
        harness="anthropic",
        engine_key="opus",
        claude=ClaudeSpec(token_file="/logins/work/token"),
    )
    # Act
    running = running_from_birth(compiled_spec_snapshot(replace(config, **changes)))
    # Assert
    assert running == expected
