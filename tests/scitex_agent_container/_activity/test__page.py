"""The page: one file, nothing left out, nothing run from a name."""

from __future__ import annotations

import re

import pytest

from scitex_agent_container._activity import Activity, Agent, render_page

NOW = 1_700_000_000.0


def page(*agents: Agent, problems: tuple[str, ...] = ()) -> str:
    return render_page(Activity(NOW, list(agents), list(problems)))


def test_the_page_loads_nothing_from_elsewhere():
    # Arrange
    agent = Agent("a", "host-a", state="idle", idle_minutes=5)
    # Act
    text = page(agent)
    # Assert
    assert re.findall(r"https?:|src=|href=|@import|url\(", text) == []


def test_a_name_is_shown_as_text():
    # Arrange
    agent = Agent("<b>x</b>", "host-a")
    # Act
    text = page(agent)
    # Assert
    assert "&lt;b&gt;x&lt;/b&gt;" in text


@pytest.mark.parametrize(
    ("used", "bar"),
    [
        (None, '<span class="bar no"></span><span>?</span>'),
        (40.0, '<span class="bar"><i style="width:60%"></i></span><span>60</span>'),
        (80.0, '<span class="bar low"><i style="width:20%"></i></span><span>20</span>'),
        (100.0, '<span class="bar none"><i style="width:0%"></i></span><span>0</span>'),
    ],
)
def test_a_bar_shows_what_is_left(used, bar):
    # Arrange
    agent = Agent("a", "host-a", used_7d=used)
    # Act
    text = page(agent)
    # Assert
    assert f"<span>7 d</span>{bar}" in text


def test_stopped_agents_and_problems_stand_below():
    # Arrange
    agent = Agent("a", "host-a", state="stopped")
    # Act
    text = page(agent, problems=("host-b: no answer",))
    # Assert
    assert re.search(r"</header><p.*>a <small>host-a<.*host-b: no answer<", text)


def test_without_a_quota_only_the_account_is_left_of_its_column():
    # Arrange
    agent = Agent("a", "host-a", vendor="Claude", account="jane-example-com")
    # Act
    text = render_page(Activity(NOW, [agent], quota=False))
    # Assert
    assert (">Account</th>" in text, ">Claude jane<" in text, "7 d" in text) == (
        True,
        True,
        False,
    )


def test_agents_defined_elsewhere_are_one_line_and_no_row():
    # Arrange
    record = Agent("record", "host-c", note="not asked")
    # Act
    text = render_page(Activity(NOW, elsewhere=[record]))
    # Assert
    assert ("1 defined elsewhere, not asked" in text, "record" in text) == (True, False)
