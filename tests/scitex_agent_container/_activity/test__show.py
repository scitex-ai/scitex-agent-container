"""The short forms of the table and the page."""

from __future__ import annotations

from datetime import timezone

import pytest

from scitex_agent_container._activity import Activity, Agent
from scitex_agent_container._activity import _show as show

T0 = 1_700_000_000.0  # 2023-11-14 22:13 UTC


@pytest.mark.parametrize(
    ("model", "effort", "text"),
    [
        ("claude-example-5-20260101", "high", "example-5 high"),
        ("gpt-example", None, "gpt-example ?"),
        (None, None, "?"),
    ],
)
def test_the_model_is_short_and_says_what_is_unknown(model, effort, text):
    # Arrange
    agent = Agent("a", "host-a", model=model, effort=effort)
    # Act
    shown = show.model(agent)
    # Assert
    assert shown == text


@pytest.mark.parametrize(
    ("ago", "text"), [(60, "22:12"), (86400, "11-13 22:13"), (None, "?")]
)
def test_the_day_is_shown_only_when_it_is_not_today(ago, text):
    # Arrange
    last = None if ago is None else T0 - ago
    agent = Agent("a", "host-a", last_activity=last)
    # Act
    shown = show.clock(agent, T0, timezone.utc)
    # Assert
    assert shown == text


@pytest.mark.parametrize(
    ("labels", "shown"),
    [
        pytest.param(["jane-example-com"], ["jane"], id="a mail address"),
        pytest.param(["jane-doe-example-co-jp"], ["jane-doe"], id="a longer one"),
        pytest.param(["work-spare", "own login"], ["work-spare", "own login"], id="none"),
        pytest.param(
            ["jane-example-com", "jane-example-org", "joe-example-com"],
            ["jane-example-com", "jane-example-org", "joe"],
            id="two would look the same",
        ),
        pytest.param(
            ["jane-example-com", "jane"],
            ["jane-example-com", "jane"],
            id="the short one is another account",
        ),
    ],
)
def test_an_account_is_short_while_it_stays_different(labels, shown):
    # Arrange
    agents = [Agent("a", "host-a", account=label) for label in labels]
    # Act
    short = show.names(agents, {})
    # Assert
    assert [short[label] for label in labels] == shown


def test_records_of_other_hosts_are_counted_in_one_line():
    # Arrange
    notes = ["not asked", "not asked", "no answer"]
    records = [Agent(f"a{n}", "host-c", note=note) for n, note in enumerate(notes)]
    # Act
    text = show.elsewhere(Activity(T0, elsewhere=records))
    # Assert
    assert text == "2 defined elsewhere, not asked · 1 defined elsewhere, no answer"


def test_a_label_replaces_the_name_of_an_account():
    # Arrange
    agents = [Agent("a", "host-a", account="jane-example-com")]
    # Act
    names = show.names(agents, {"jane-example-com": "Jane"})
    # Assert
    assert names == {"jane-example-com": "Jane"}
