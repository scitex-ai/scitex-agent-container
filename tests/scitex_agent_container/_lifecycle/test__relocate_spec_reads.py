"""Which store address a spec declares, and which one wins when it declares several."""

from __future__ import annotations

import pytest

from scitex_agent_container._lifecycle._relocate_spec_reads import (
    card_store_url_from_spec,
)

NEW = "postgresql://new.example:55432/scitex"
OLD = "postgresql://old.example:55432/cards"


@pytest.mark.parametrize(
    "body",
    [
        {"apptainer": {"env": {"SCITEX_STORE_DSN": NEW}}},
        {"env": {"SCITEX_STORE_DSN": NEW}},
        {"apptainer": {"raw_args": ["--env", f"SCITEX_STORE_DSN={NEW}"]}},
    ],
    ids=["apptainer.env", "spec.env", "raw_args"],
)
def test_the_store_dsn_is_found_in_every_place_a_spec_may_declare_it(body) -> None:
    # Arrange
    spec = {"spec": body}
    # Act
    url = card_store_url_from_spec(spec)
    # Assert
    assert url == NEW


def test_the_store_dsn_wins_over_the_older_name() -> None:
    # Arrange: the older name sits in the place that is read first.
    spec = {
        "spec": {
            "env": {"SCITEX_STORE_DSN": NEW},
            "apptainer": {"raw_args": ["--env", f"SCITEX_CARDS_DB={OLD}"]},
        }
    }
    # Act
    url = card_store_url_from_spec(spec)
    # Assert
    assert url == NEW


def test_the_older_name_still_counts() -> None:
    # Arrange
    spec = {"spec": {"apptainer": {"env": {"SCITEX_CARDS_DB": OLD}}}}
    # Act
    url = card_store_url_from_spec(spec)
    # Assert
    assert url == OLD


def test_a_raw_env_argument_wins_as_it_does_at_launch() -> None:
    # Arrange
    spec = {
        "spec": {
            "apptainer": {
                "env": {"SCITEX_STORE_DSN": OLD},
                "raw_args": ["--env", f"SCITEX_STORE_DSN={NEW}"],
            }
        }
    }
    # Act
    url = card_store_url_from_spec(spec)
    # Assert
    assert url == NEW


def test_a_spec_that_declares_no_store_yields_nothing() -> None:
    # Arrange
    spec = {"spec": {"apptainer": {"env": None, "raw_args": None}, "env": None}}
    # Act
    url = card_store_url_from_spec(spec)
    # Assert
    assert url == ""
