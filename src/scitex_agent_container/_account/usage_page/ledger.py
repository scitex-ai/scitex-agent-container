"""Payments of the last three months from a CSV file that the caller names."""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

#: What a payment needs, and the column that holds it unless the caller says else.
COLUMNS = {"date": "date", "amount": "amount", "payee": "payee"}
MONTHS = 3
_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


class LedgerError(ValueError):
    """The file does not hold what was asked for. Names columns, never values."""


def read_payments(
    path: Path,
    *,
    category: str | None = None,
    only: dict[str, str] | None = None,
    columns: dict[str, str] | None = None,
    labels: dict[str, str] | None = None,
) -> dict:
    """Sum the payments per payee and month (``date`` starts with YYYY-MM).

    ``category`` keeps rows in which any cell is that word; ``only`` keeps rows
    whose named column has the named value. ``labels`` renames payees, so two
    spellings of one payee become one row.
    """
    names, only = {**COLUMNS, **(columns or {})}, only or {}
    months: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = {*names.values(), *only} - set(reader.fieldnames or ())
        if missing:
            raise LedgerError(f"no column {', '.join(sorted(missing))} in {path}")
        for row in reader:
            if category and category not in row.values():
                continue
            if any(row[column] != value for column, value in only.items()):
                continue
            payee = row[names["payee"]]
            payee = (labels or {}).get(payee, payee)
            try:
                amount = Decimal(row[names["amount"]].replace(",", ""))
            except (InvalidOperation, AttributeError):
                raise LedgerError(
                    f"line {reader.line_num} of {path}: "
                    f"column {names['amount']} holds no number"
                ) from None
            month = _MONTH.match(row[names["date"]] or "")
            if month is None:
                raise LedgerError(
                    f"line {reader.line_num} of {path}: "
                    f"column {names['date']} does not start with YYYY-MM"
                )
            months[month[0]][payee] += amount
    shown = sorted(months)[-MONTHS:]
    payees = {payee for month in shown for payee in months[month]}
    rows = [
        {"payee": payee, "amounts": [months[month].get(payee, 0) for month in shown]}
        for payee in payees
    ]
    rows.sort(key=lambda row: (-sum(row["amounts"]), row["payee"]))
    return {
        "months": shown,
        "payees": [{**row, "amounts": _plain(row["amounts"])} for row in rows],
        "total": _plain([sum(months[month].values()) for month in shown]),
    }


def _plain(amounts) -> list[int | float]:
    return [int(value) if value == int(value) else float(value) for value in amounts]


__all__ = ["COLUMNS", "LedgerError", "read_payments"]
