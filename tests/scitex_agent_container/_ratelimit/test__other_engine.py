"""An agent goes on with Codex while no Claude account can run, and comes back."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from scitex_agent_container._account.claude_tokens import TokenState, save_token
from scitex_agent_container._lifecycle._engine_used_up import (
    begin_stay,
    read_stay,
    stay_path,
)
from scitex_agent_container._ratelimit._account_move import NotQuiet
from scitex_agent_container._ratelimit._codex_screen import why_codex_not_quiet
from scitex_agent_container._ratelimit._left_down import LeftDown
from scitex_agent_container._ratelimit._limit_age import LimitAge
from scitex_agent_container._ratelimit._other_engine import STAY_S, _find
from scitex_agent_container._ratelimit._pass import resume_pass
from scitex_agent_container._ratelimit._rule import Verdict
from scitex_agent_container._ratelimit._running import Running
from scitex_agent_container.config import load_config
from tests.scitex_agent_container._reconcile._fleet import Recorder, write_spec

NOW = 1_800_000_000.0
LONG_AGO = NOW - STAY_S - 1
CLAUDE_LIMIT = "  ⎿ You’ve hit your weekly limit · resets 7:10pm (UTC)\n❯ "
# As tmux gives the screen of Codex 0.180.0 with ``capture-pane -e``.
RULE = "\x1b[38;5;244m" + "─" * 60
FOOTER = "\x1b[39m  \x1b[38;5;223mGPT-6.3 Astra default\x1b[39m · \x1b[38;5;151m/work"
HINT = "\x1b[1m\x1b[39m›\x1b[0m \x1b[2mAsk Codex to do anything\x1b[0m"


def _codex(*above: str, box: str = HINT) -> str:
    return "\n".join(["\x1b[0m• Done.", *above, RULE, box, RULE, FOOTER])


IDLE = _codex()
TYPED = _codex(box="\x1b[1m\x1b[39m›\x1b[0m unsent words")
GPT_LIMIT = (
    "■ You've hit your usage limit. Try again later.\n\n› Ask Codex\n\n  gpt-5 high"
)
ON_CLAUDE = Running("anthropic", "opus", "/logins/work/token", "work")
ON_CODEX = Running("codex", "gpt", account="openai:work")


class Fleet:
    """One agent, ``alpha``, whose spec names Claude and allows ``gpt``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.process: Running | None = ON_CLAUDE
        self.free = {"opus": False, "gpt": True}
        self.left = 0.5
        self.start_works = True
        self.busy_at_the_end = False
        self.moves: list[tuple[str, bool]] = []
        self.find_other = None

    def write(
        self,
        allowed: str = "gpt",
        account: str = "openai:*",
        login: dict | None = None,
    ) -> None:
        path = write_spec(self.root / "agents", "alpha")
        document = yaml.safe_load(path.read_text())
        spec = document["spec"]
        spec["claude"] |= login or {"token_file": str(self.root / "logins/*/token")}
        spec["engines"] = {
            "opus": {"harness": "anthropic", "model": "opus"},
            "gpt": {
                "harness": "codex",
                "model": "gpt-5",
                "subscription": {"provider": "openai", "account": account},
            },
        }
        spec |= {"engine": "opus", "engine_when_used_up": allowed}
        path.write_text(yaml.safe_dump(document))

    @property
    def stay(self) -> str | None:
        stay = read_stay(load_config(self.root / "agents/alpha/spec.yaml"))
        return stay and stay.engine

    @property
    def left_down(self) -> list[str]:
        return LeftDown(self.root / "account-moves-open.json").names()

    def _find(self, config, spent="") -> str:
        if not self.free[config.engine_key]:
            raise RuntimeError(f"no account of {config.engine_key} can run now")
        return f"a-{config.engine_key}"

    def _restart(self, name: str, *message, engine: str = "") -> bool:
        """What a real one does: the engine of the stay, else of the spec."""
        if self.busy_at_the_end:
            raise NotQuiet("it began to work")
        self.moves.append((engine or self.stay or "opus", self.start_works))
        if not self.start_works:
            self.process = None
            return False
        self.process = ON_CODEX if self.moves[-1][0] == "gpt" else ON_CLAUDE
        return True

    def run(self, pane=CLAUDE_LIMIT, screen=IDLE, present=True, **options):
        self.told = Recorder()
        outcome = resume_pass(
            **{
                "apply": True,
                "switch_account": True,
                "engine_when_used_up": True,
                "now": NOW,
                **options,
            },
            specs_dir=self.root / "agents",
            history_file=self.root / "history.json",
            events_path=self.root / "events.jsonl",
            capture_fn=lambda: {"alpha": (pane, pane)} if present else {},
            limit_age=lambda config: LimitAge.CURRENT,
            running=lambda config: self.process,
            find_account=self._find,
            move_fn=self._restart,
            resume_fn=self.told,
            other_seams={
                "find": self.find_other or self._find,
                "states": lambda pattern: {
                    self.root / "logins/work/token": TokenState(
                        True, used_7d=1 - self.left
                    )
                },
                "screen": lambda name: screen,
                "move": self._restart,
            },
        )
        return outcome.reports[0]


@pytest.fixture
def fleet(tmp_path: Path, env_save_restore):
    env_save_restore.delete("CODEX_HOME")
    name = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"
    saved = os.environ.get(name)
    os.environ[name] = str(tmp_path / "runtime")
    fleet = Fleet(tmp_path)
    fleet.write()
    yield fleet
    if saved is None:
        del os.environ[name]
    else:
        os.environ[name] = saved


@pytest.fixture
def away(fleet: Fleet) -> Fleet:
    """``alpha`` has been on Codex for long enough, and is idle."""
    begin_stay("alpha", "gpt", now=LONG_AGO)
    fleet.process = ON_CODEX
    return fleet


# --- there ------------------------------------------------------------------


def test_an_agent_goes_on_with_codex_when_no_claude_account_can_run(fleet):
    # Arrange
    fleet.free = {"opus": False, "gpt": True}
    # Act
    verdict = fleet.run().verdict
    # Assert
    assert (verdict, fleet.moves, fleet.stay) == (
        Verdict.RESUMED,
        [("gpt", True)],
        "gpt",
    )


@pytest.fixture
def home(tmp_path):
    """A home with a stored login of the account ``work``."""
    saved = os.environ.get("HOME")
    os.environ["HOME"] = str(tmp_path)
    yield save_token("work", "sk-ant-oat-invented").parent.parent
    if saved is None:
        del os.environ["HOME"]
    else:
        os.environ["HOME"] = saved


ONE_FILE = {"token_file": "~/.scitex/agent-container/claude-login/work/token"}


@pytest.mark.parametrize("login", [ONE_FILE, {"account": "work"}])
def test_an_agent_with_one_login_goes_on_with_codex_too(fleet, home, login):
    # Arrange
    fleet.write(login=login)
    # Act
    verdict = fleet.run(several_accounts_only=True).verdict
    # Assert
    assert (verdict, fleet.moves, fleet.stay) == (
        Verdict.RESUMED,
        [("gpt", True)],
        "gpt",
    )


@pytest.mark.parametrize(
    ("login", "options"),
    [
        pytest.param(ONE_FILE, {"engine_when_used_up": False}, id="no flag"),
        pytest.param({"account": "other"}, {}, id="login that cannot be asked"),
    ],
)
def test_otherwise_an_agent_with_one_login_is_only_reported(
    fleet, home, login, options
):
    # Arrange
    fleet.write(login=login)
    # Act
    verdict = fleet.run(several_accounts_only=True, **options).verdict
    # Assert
    assert (verdict, fleet.moves) == (Verdict.ONE_ACCOUNT, [])


def test_an_agent_with_a_named_account_comes_back(away, home):
    # Arrange
    away.write(login={"account": "work"})
    # Act
    verdict = away.run(pane=IDLE).verdict
    # Assert
    assert (verdict, away.stay) == (Verdict.MOVED_EARLY, None)


def test_a_free_claude_account_comes_first(fleet):
    # Arrange
    fleet.free = {"opus": True, "gpt": True}
    # Act
    fleet.run()
    # Assert
    assert (fleet.moves, fleet.stay) == ([("opus", True)], None)


def test_without_the_flag_nothing_changes_the_engine(fleet):
    # Arrange
    flag = False
    # Act
    verdict = fleet.run(engine_when_used_up=flag).verdict
    # Assert
    assert (verdict, fleet.moves) == (Verdict.NO_FREE_ACCOUNT, [])


def test_without_the_key_nothing_changes_the_engine(fleet):
    # Arrange
    fleet.write(allowed="")
    # Act
    verdict = fleet.run().verdict
    # Assert
    assert (verdict, fleet.moves) == (Verdict.NO_FREE_ACCOUNT, [])


def test_a_check_only_says_what_it_would_do(fleet):
    # Arrange
    apply = False
    # Act
    verdict = fleet.run(apply=apply).verdict
    # Assert
    assert (verdict, fleet.moves, fleet.stay) == (Verdict.WOULD_RESUME, [], None)


def test_when_nobody_has_quota_the_report_names_both_engines(fleet):
    # Arrange
    fleet.free = {"opus": False, "gpt": False}
    # Act
    report = fleet.run()
    # Assert
    assert (
        report.verdict is Verdict.NO_FREE_ACCOUNT
        and "of opus can run" in report.detail
        and "of gpt can run" in report.detail
    )


def test_it_does_not_go_there_without_its_conversation(fleet, env_save_restore):
    # Arrange -- a start takes no conversation to a folder the operator named.
    env_save_restore.set("CODEX_HOME", str(fleet.root / "shared"))
    # Act
    report = fleet.run()
    # Assert
    assert (
        report.verdict is Verdict.NO_FREE_ACCOUNT
        and "CODEX_HOME is set to" in report.detail
        and (fleet.moves, fleet.stay) == ([], None)
    )


def test_a_failed_start_leaves_no_stay_and_a_findable_agent(fleet):
    # Arrange
    fleet.start_works = False
    # Act
    verdict = fleet.run().verdict
    # Assert
    assert (verdict, fleet.stay, fleet.left_down) == (Verdict.FAILED, None, ["alpha"])


def test_an_agent_left_down_is_started_where_an_account_is_free(fleet):
    # Arrange
    fleet.start_works = False
    fleet.run()
    fleet.start_works = True
    # Act
    fleet.run(present=False, now=NOW + 3600)
    # Assert
    assert (fleet.moves[-1], fleet.stay, fleet.left_down) == (("gpt", True), "gpt", [])


def test_an_agent_left_down_prefers_its_own_engine(fleet):
    # Arrange
    fleet.start_works = False
    fleet.run()
    fleet.start_works = True
    fleet.free["opus"] = True
    # Act
    fleet.run(present=False, now=NOW + 3600)
    # Assert
    assert (fleet.moves[-1], fleet.stay) == (("opus", True), None)


# --- at the limit of the other engine -----------------------------------------


@pytest.mark.parametrize("flag", [True, False])
def test_at_the_gpt_limit_a_stay_goes_on_with_another_gpt_account(away, flag):
    # Arrange
    away.free = {"opus": True, "gpt": True}
    # Act
    away.run(GPT_LIMIT, engine_when_used_up=flag)
    # Assert
    assert (away.moves, away.stay) == ([("gpt", True)], "gpt")


@pytest.mark.parametrize("flag", [True, False])
def test_at_the_gpt_limit_without_gpt_it_returns_at_once(away, flag):
    # Arrange
    away.free = {"opus": True, "gpt": False}
    # Act
    away.run(GPT_LIMIT, engine_when_used_up=flag)
    # Assert
    assert (away.moves, away.stay) == ([("opus", True)], None)


@pytest.mark.parametrize("flag", [True, False])
def test_at_the_gpt_limit_it_does_not_return_without_its_conversation(
    away, env_save_restore, flag
):
    # Arrange
    env_save_restore.set("CODEX_HOME", str(away.root / "shared"))
    away.free = {"opus": True, "gpt": False}
    # Act
    report = away.run(GPT_LIMIT, engine_when_used_up=flag)
    # Assert
    assert (
        report.verdict is Verdict.NO_FREE_ACCOUNT
        and "CODEX_HOME is set to" in report.detail
        and (away.moves, away.stay) == ([], "gpt")
    )


def test_another_gpt_account_needs_no_conversion(away, env_save_restore):
    # Arrange
    env_save_restore.set("CODEX_HOME", str(away.root / "shared"))
    away.free = {"opus": False, "gpt": True}
    # Act
    away.run(GPT_LIMIT)
    # Assert
    assert away.moves == [("gpt", True)]


@pytest.fixture
def one_gpt_login(away: Fleet, env_save_restore) -> Fleet:
    """The only stored GPT login is the one in use; its quota is not readable."""
    env_save_restore.set("HOME", str(away.root))
    login = away.root / ".scitex/agent-container/accounts/openai/work/auth.json"
    login.parent.mkdir(parents=True)
    login.write_text("{}")
    away.free = {"opus": False, "gpt": False}
    away.find_other = _find
    return away


@pytest.mark.parametrize("account", ["openai:*", "openai:work"])
def test_at_the_gpt_limit_it_is_not_sent_back_to_its_used_up_account(
    one_gpt_login, account
):
    # Arrange
    one_gpt_login.write(account=account)
    # Act
    report = one_gpt_login.run(GPT_LIMIT)
    # Assert
    assert (report.verdict, one_gpt_login.moves) == (Verdict.NO_FREE_ACCOUNT, [])


def test_a_try_that_cannot_help_does_not_restart_the_five_hours(one_gpt_login):
    # Arrange
    before = stay_path("alpha").read_text()
    # Act
    one_gpt_login.run(GPT_LIMIT)
    # Assert
    assert stay_path("alpha").read_text() == before


# --- back -------------------------------------------------------------------


def test_an_idle_agent_comes_back_when_claude_has_quota_again(away):
    # Arrange
    away.left = 0.5
    # Act
    verdict = away.run(IDLE).verdict
    # Assert
    assert (verdict, away.moves, away.stay) == (
        Verdict.MOVED_EARLY,
        [("opus", True)],
        None,
    )


def test_an_idle_agent_does_not_come_back_without_its_conversation(
    away, env_save_restore
):
    # Arrange
    env_save_restore.set("CODEX_HOME", str(away.root / "shared"))
    # Act
    report = away.run(IDLE)
    # Assert
    assert (report.reason, away.moves, away.stay) == ("conversation-stays", [], "gpt")


def test_a_check_only_says_that_it_would_come_back(away):
    # Arrange
    apply = False
    # Act
    verdict = away.run(IDLE, apply=apply).verdict
    # Assert
    assert (verdict, away.moves, away.stay) == (Verdict.WOULD_MOVE, [], "gpt")


def test_it_does_not_come_back_with_less_than_30_percent_left(away):
    # Arrange
    away.left = 0.29
    # Act
    report = away.run(IDLE)
    # Assert
    assert (report.reason, away.moves) == ("not-enough-left", [])


def test_it_does_not_come_back_before_five_hours(away):
    # Arrange
    begin_stay("alpha", "gpt", now=NOW - STAY_S + 60)
    # Act
    report = away.run(IDLE)
    # Assert
    assert (report.reason, away.moves) == ("went-lately", [])


@pytest.mark.parametrize(
    "screen",
    [
        pytest.param(TYPED, id="text not sent"),
        pytest.param(_codex("• Working (3m 02s • esc to interrupt)"), id="in a turn"),
        pytest.param(_codex("  1 background terminal running · /ps"), id="background"),
        pytest.param(None, id="no screen"),
    ],
)
def test_a_busy_agent_does_not_come_back(away, screen):
    # Arrange
    pane = IDLE
    # Act
    report = away.run(pane, screen=screen)
    # Assert
    assert (report.reason, away.moves, away.stay) == ("not-idle", [], "gpt")


def test_an_agent_that_begins_to_work_first_keeps_its_stay(away):
    # Arrange
    away.busy_at_the_end = True
    # Act
    report = away.run(IDLE)
    # Assert
    assert (report.verdict, away.stay, away.left_down) == (
        Verdict.KEEPS_ACCOUNT,
        "gpt",
        [],
    )


def test_a_return_does_not_shorten_the_wait_when_it_is_called_off(away):
    # Arrange
    away.busy_at_the_end = True
    # Act
    away.run(IDLE)
    # Assert
    assert f'"since": {LONG_AGO}' in stay_path("alpha").read_text()


def test_a_dead_agent_may_start_on_its_own_engine_again(away):
    # Arrange
    away.process = None
    # Act
    away.run(present=False)
    # Assert
    assert (away.stay, away.moves) == (None, [])


def test_an_agent_that_is_not_away_is_left_alone(fleet):
    # Arrange
    pane = "● Done.\n❯ "
    # Act
    report = fleet.run(pane)
    # Assert
    assert (report.verdict, fleet.moves) == (Verdict.NOT_LIMITED, [])


# --- the screen of Codex ----------------------------------------------------


def test_the_hint_in_an_empty_box_is_no_text():
    # Arrange
    screen = IDLE
    # Act
    why = why_codex_not_quiet(screen)
    # Assert
    assert why is None


@pytest.mark.parametrize(
    "box",
    [
        pytest.param("\x1b[1m›\x1b[0m unsent words", id="typed"),
        pytest.param("\x1b[1m›\x1b[0m \x1b[2mhint\x1b[0m word", id="part"),
        pytest.param("\x1b[1m›\x1b[0m \x1b[38;5;2mcoloured", id="colour number 2"),
        pytest.param("\x1b[1m›\x1b[0m ", id="nothing visible"),
    ],
)
def test_a_box_that_may_hold_text_is_not_quiet(box):
    # Arrange
    screen = _codex(box=box)
    # Act
    why = why_codex_not_quiet(screen)
    # Assert
    assert "input box" in why
