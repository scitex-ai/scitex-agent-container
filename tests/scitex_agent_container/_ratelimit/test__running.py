"""An agent is judged by the engine it runs on, not only by its spec."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime, timezone

import pytest
import yaml

from scitex_agent_container._lifecycle._birth_certificate import compiled_spec_snapshot
from scitex_agent_container._ratelimit._account_move import (
    decide_move,
    find_free_account,
)
from scitex_agent_container._ratelimit._limit_age import LimitAge
from scitex_agent_container._ratelimit._pass import resume_pass
from scitex_agent_container._ratelimit._rule import Decision, Verdict
from scitex_agent_container._ratelimit._running import (
    Running,
    real_running,
    running_from_birth,
)
from scitex_agent_container.config._claude_spec import ClaudeSpec
from scitex_agent_container.config._types import AgentConfig
from tests.scitex_agent_container._reconcile._fleet import Recorder, write_spec

COMPOSER = "› Use /skills to list available skills\n\n  gpt-5 high · /work"
CODEX_LIMIT = f"■ You've hit your usage limit. Try again later.\n\n{COMPOSER}"
CLAUDE_LIMIT = f"• You've hit your weekly limit · resets 7:10pm (UTC)\n\n{COMPOSER}"
NOW = datetime(2026, 8, 28, 18, 0, tzinfo=timezone.utc).timestamp()
AFTER_RESET = NOW + 2 * 3600
ON_CODEX = Running("codex", "gpt", account="openai:codex")


@pytest.fixture
def run(tmp_path):
    """One pass over an agent whose spec names Claude and that runs on Codex.

    ``limit_age`` answers what the transcript of its time on Claude says: the
    last thing in it is the limit, older than the session.
    """
    path = write_spec(tmp_path / "agents", "alpha")
    spec = yaml.safe_load(path.read_text())
    spec["spec"]["engines"] = {
        "opus": {"harness": "anthropic", "model": "claude-opus-4-8[1m]"},
        "gpt": {
            "harness": "codex",
            "model": "gpt-5",
            "subscription": {"provider": "openai", "account": "openai:*"},
        },
    }
    spec["spec"]["engine"] = "opus"
    path.write_text(yaml.safe_dump(spec))

    def _run(pane=CODEX_LIMIT, free=("claude", "codex"), now=NOW, real_search=False):
        moved: list[tuple[str, str]] = []
        resumed = Recorder()

        def find(config) -> str:
            kind = "codex" if config.harness == "codex" else "claude"
            if kind not in free:
                raise RuntimeError(f"no {kind} account can run now")
            return kind

        def move(name: str, engine: str = "") -> bool:
            moved.append((name, engine))
            return True

        outcome = resume_pass(
            apply=True,
            switch_account=True,
            now=now,
            specs_dir=tmp_path / "agents",
            history_file=tmp_path / "history.json",
            events_path=tmp_path / "events.jsonl",
            capture_fn=lambda: {"alpha": (pane, pane)},
            limit_age=lambda config: LimitAge.UNANSWERED,
            running=lambda config: ON_CODEX,
            find_account=None if real_search else find,
            move_fn=move,
            resume_fn=resumed,
        )
        return outcome.reports[0].verdict, moved, resumed.names

    return _run


def test_a_codex_agent_at_its_limit_moves_to_another_gpt_account(run):
    # Arrange
    pane = CODEX_LIMIT
    # Act
    result = run(pane)
    # Assert
    assert result == (Verdict.RESUMED, [("alpha", "gpt")], [])


def test_without_a_free_gpt_account_it_goes_to_the_engine_of_its_spec(run):
    # Arrange
    free = ("claude",)
    # Act
    result = run(free=free)
    # Assert
    assert result == (Verdict.RESUMED, [("alpha", "")], [])


def test_without_any_free_account_it_is_reported(run):
    # Arrange
    free = ()
    # Act
    result = run(free=free)
    # Assert
    assert result == (Verdict.NO_FREE_ACCOUNT, [], [])


@pytest.mark.parametrize("now", [NOW, AFTER_RESET])
def test_an_old_limit_of_claude_on_a_codex_screen_means_nothing(run, now):
    # Arrange
    pane = CLAUDE_LIMIT
    # Act
    result = run(pane, now=now)
    # Assert
    assert result == (Verdict.NOT_LIMITED, [], [])


def test_a_codex_config_is_not_offered_a_claude_account(tmp_path):
    # Arrange
    config = AgentConfig(
        name="alpha",
        harness="codex",
        subscription_account="openai:work",
        claude=ClaudeSpec(token_file=str(tmp_path / "*" / "token")),
    )
    # Act
    account = find_free_account(config)
    # Assert
    assert account is None


@pytest.fixture
def one_silent_account(tmp_path):
    """A store with one GPT login whose quota cannot be read."""
    folder = tmp_path / ".scitex/agent-container/accounts/openai/codex"
    folder.mkdir(parents=True)
    (folder / "auth.json").write_text("{}")
    saved = os.environ.get("HOME")
    os.environ["HOME"] = str(tmp_path)
    yield
    if saved is None:
        del os.environ["HOME"]
    else:
        os.environ["HOME"] = saved


def test_an_agent_is_not_restarted_on_its_own_silent_account(run, one_silent_account):
    # Arrange
    pane = CODEX_LIMIT
    # Act
    result = run(pane, real_search=True)
    # Assert
    assert result == (Verdict.NO_FREE_ACCOUNT, [], [])


def test_a_restart_on_the_same_account_does_not_claim_another(tmp_path):
    # Arrange
    config = AgentConfig(name="alpha", harness="codex", engine_key="gpt")
    held = Decision(Verdict.RESET_UNKNOWN, "no-reset", "no reset time")
    # Act
    move = decide_move(config, held, lambda _: "openai:codex", running=ON_CODEX)
    # Assert
    assert "that account, openai:codex, has quota again" in move.detail


CLAUDE_AGENT = AgentConfig(
    name="alpha",
    harness="anthropic",
    engine_key="opus",
    claude=ClaudeSpec(token_file="/logins/work/token"),
)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        pytest.param(
            {},
            Running("anthropic", "opus", "/logins/work/token", "work"),
            id="Claude",
        ),
        pytest.param(
            {"harness": "codex", "subscription_account": "openai:work"},
            Running("codex", "opus", account="openai:work"),
            id="Codex",
        ),
        pytest.param(
            {"claude": ClaudeSpec(account="work")},
            Running("anthropic", "opus"),
            id="no token file",
        ),
    ],
)
def test_the_birth_record_names_harness_engine_and_account(changes, expected):
    # Arrange
    snapshot = compiled_spec_snapshot(replace(CLAUDE_AGENT, **changes))
    # Act
    running = running_from_birth(snapshot)
    # Assert
    assert running == expected


def test_an_unreadable_birth_record_is_not_known():
    # Arrange
    def broken(config):
        raise OSError("database is away")

    # Act
    running = real_running(CLAUDE_AGENT, read=broken)
    # Assert
    assert running is None
