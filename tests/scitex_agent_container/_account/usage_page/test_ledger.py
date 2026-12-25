"""Payments from a CSV file with invented rows."""

from functools import partial

import pytest

from scitex_agent_container._account.usage_page.ledger import LedgerError, read_payments

HEAD = "date,amount,payee,kind,way\n"
ROWS = (
    "2026-01-05,100,Alpha,ai,out\n"
    "2026-02-05,\"1,000\",Alpha,ai,out\n"
    "2026-02-06,20,Alpha Inc,ai,out\n"
    "2026-02-07,7,Beta,ai,in\n"
    "2026-02-08,9,Gamma,rent,out\n"
)


@pytest.fixture
def ledger(tmp_path):
    path = tmp_path / "ledger.csv"
    path.write_text("\ufeff" + HEAD + ROWS, encoding="utf-8")
    return path


def test_only_the_wanted_rows_are_summed(ledger):
    # Arrange
    only = {"way": "out"}
    # Act
    paid = read_payments(ledger, category="ai", only=only, labels={"Alpha Inc": "Alpha"})
    # Assert
    assert paid == {
        "months": ["2026-01", "2026-02"],
        "payees": [{"payee": "Alpha", "amounts": [100, 1020]}],
        "total": [100, 1020],
    }


def test_without_filters_every_row_counts(ledger):
    # Arrange
    path = ledger
    # Act
    paid = read_payments(path)
    # Assert
    assert paid["total"] == [100, 1036]


def test_only_the_last_three_months_are_shown(tmp_path):
    # Arrange
    path = tmp_path / "ledger.csv"
    path.write_text("date,amount,payee\n" + "".join(f"2026-0{m}-01,{m},A\n" for m in range(1, 6)))
    # Act
    paid = read_payments(path)
    # Assert
    assert paid["months"] == ["2026-03", "2026-04", "2026-05"]


def test_cents_are_summed_exactly(tmp_path):
    # Arrange
    path = tmp_path / "ledger.csv"
    path.write_text("day,sum,to\n2026-01-01,0.1,A\n2026-01-02,0.2,A\n")
    columns = {"date": "day", "amount": "sum", "payee": "to"}
    # Act
    paid = read_payments(path, columns=columns)
    # Assert
    assert paid["total"] == [0.3]


def test_a_missing_column_is_named(ledger):
    # Arrange
    columns = {"amount": "amount_eur"}
    # Act
    read = partial(read_payments, ledger, columns=columns)
    # Assert
    with pytest.raises(LedgerError, match="no column amount_eur"):
        read()


@pytest.mark.parametrize("row", ["2026-01-01,much,A", "someday,5,A"])
def test_a_broken_row_is_refused_by_its_line(tmp_path, row):
    # Arrange
    path = tmp_path / "ledger.csv"
    path.write_text(f"date,amount,payee\n{row}\n")
    # Act
    read = partial(read_payments, path)
    # Assert
    with pytest.raises(LedgerError, match="line 2"):
        read()
