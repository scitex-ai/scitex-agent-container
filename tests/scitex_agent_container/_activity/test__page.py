"""The page: one file, nothing left out, nothing run from a name."""

from __future__ import annotations

import re
from zoneinfo import ZoneInfo

import pytest

from scitex_agent_container._activity import Activity, Agent, render_page

NOW = 1_700_000_000.0  # 2023-11-14 22:13 UTC


def page(*agents: Agent, **more) -> str:
    return render_page(Activity(NOW, list(agents), **more))


def working(name: str = "a", **more) -> Agent:
    return Agent(name, "host-a", state="working", vendor="Claude", **more)


def test_the_page_loads_nothing_from_elsewhere():
    # Arrange
    agent = working(account="work", used_7d=5.0)
    # Act
    text = page(agent)
    # Assert
    assert re.findall(r"https?:|src=|href=|@import|url\(", text) == []


@pytest.mark.parametrize("state", ["working", "stopped"])
def test_a_name_is_shown_as_text(state):
    # Arrange
    agent = Agent("<b>x</b>", "host-a", state=state)
    # Act
    text = page(agent)
    # Assert
    assert ("&lt;b&gt;x&lt;/b&gt;" in text, "<b>x</b>" in text) == (True, False)


@pytest.mark.parametrize(
    ("used", "bar"),
    [
        (None, '<span class="bar no"></span><span>?</span>'),
        (40.0, '<span class="bar"><i style="width:60%"></i></span><span>60</span>'),
        (80.0, '<span class="bar low"><i style="width:20%"></i></span><span>20</span>'),
        (100.0, '<span class="bar none"><i style="width:0%"></i></span><span>0</span>'),
    ],
)
def test_a_bar_shows_what_is_left_of_the_week(used, bar):
    # Arrange
    agent = working(account="work", used_7d=used)
    # Act
    text = page(agent)
    # Assert
    assert text.count(bar) == 1


def test_the_quota_of_a_shared_account_is_there_once():
    # Arrange
    agents = [working(name, account="work", used_7d=40.0) for name in "abc"]
    # Act
    text = page(*agents)
    # Assert
    assert text.count('class="bar') == 1


def test_without_a_quota_the_accounts_are_only_in_the_rows():
    # Arrange
    agent = working(account="jane-example-com")
    # Act
    text = page(agent, quota=False)
    # Assert
    assert ('class="quota"' in text, ">jane<" in text) == (
        False,
        True,
    )


def test_the_times_are_those_of_the_chosen_zone():
    # Arrange
    activity = Activity(NOW, [working(last_activity=NOW - 60)])
    # Act
    text = render_page(activity, tz=ZoneInfo("Asia/Tokyo"))
    # Assert
    assert ("11-15 07:13 JST" in text, ">07:12<" in text) == (True, True)


def test_the_page_speaks_japanese():
    # Arrange
    activity = Activity(NOW, [Agent("a", "host-a", state="question", note="permission")])
    # Act
    text = render_page(activity, lang="ja")
    # Assert
    assert [word for word in ('lang="ja"', "質問", "許可待ち") if word not in text] == []


def test_a_host_and_its_agents_carry_the_given_label():
    # Arrange
    activity = Activity(NOW, [working(), Agent("b", "host-a", state="stopped")])
    # Act
    text = render_page(activity, labels={"host-a": "desk"})
    # Assert
    assert ("host-a" in text, "desk" in text) == (False, True)


def test_names_of_stopped_agents_are_folded_behind_their_number():
    # Arrange
    agents = [Agent(name, "host-b", state="stopped") for name in ("old", "older")]
    # Act
    text = page(*agents)
    # Assert
    assert re.search(r"<summary><b>host-b</b> 2 stopped</summary>.*old, older", text)


def test_a_silent_host_is_named_without_the_error_text():
    # Arrange
    silent = {"host-c": "ssh exit 255: some long text"}
    # Act
    text = page(silent=silent)
    # Assert
    assert ("<b>host-c</b> no answer" in text, "255" in text) == (True, False)


def test_agents_defined_elsewhere_are_one_folded_line():
    # Arrange
    record = Agent("record", "host-c", note="not asked")
    # Act
    text = page(elsewhere=[record])
    # Assert
    assert re.search(r"<summary>1 defined elsewhere, not asked</summary>.*record", text)
