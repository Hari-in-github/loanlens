"""Step 3: code compares the bank's figures with the two calculations. No model is involved."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .money import parse_amount

FIELDS = ("rate_pct", "interest", "principal", "closing_balance")
TOLERANCE = {"rate_pct": Decimal("0.001"), "interest": Decimal("0.01"), "principal": Decimal("0.01"),
             "closing_balance": Decimal("0.01")}

MATCH = "match"            # the bank agrees with our figure
DIFFERENCE = "difference"  # both calculations agree with each other, and the bank differs
UNCONFIRMED = "unconfirmed"  # the two calculations disagree: shown with both, never settled by picking one
UNREADABLE = "unreadable"  # a figure is missing on one side


@dataclass
class Cell:
    field: str
    status: str
    bank: Decimal | None
    ours: Decimal | None  # the figure both calculations agree on
    a: Decimal | None
    b: Decimal | None

    @property
    def gap(self) -> Decimal | None:
        if self.bank is None or self.ours is None:
            return None
        return self.bank - self.ours


@dataclass
class Row:
    n: int
    due_date: str | None
    cells: dict[str, Cell] = field(default_factory=dict)


def _close(x: Decimal, y: Decimal, f: str) -> bool:
    return abs(x - y) <= TOLERANCE[f]


def compare(instalments: list[dict[str, Any]], a: dict[int, dict[str, str]],
            b: dict[int, dict[str, str]]) -> list[Row]:
    rows = []
    for inst in instalments:
        n = int(inst["n"])
        row = Row(n=n, due_date=(inst.get("due_date") or {}).get("value"))
        for f in FIELDS:
            bank = parse_amount((inst.get(f) or {}).get("value"))
            va = parse_amount(a.get(n, {}).get(f))
            vb = parse_amount(b.get(n, {}).get(f))
            if bank is None and f == "rate_pct":
                continue  # many statements do not print the rate per row
            if bank is None or va is None or vb is None:
                status, ours = UNREADABLE, None
            elif not _close(va, vb, f):
                status, ours = UNCONFIRMED, None
            else:
                ours = va
                status = MATCH if _close(bank, va, f) else DIFFERENCE
            row.cells[f] = Cell(field=f, status=status, bank=bank, ours=ours, a=va, b=vb)
        rows.append(row)
    return rows


def summary(rows: list[Row]) -> dict[str, Any]:
    counts = {MATCH: 0, DIFFERENCE: 0, UNCONFIRMED: 0, UNREADABLE: 0}
    for row in rows:
        for cell in row.cells.values():
            counts[cell.status] += 1
    extra_interest = Decimal("0")
    for row in rows:
        cell = row.cells.get("interest")
        if cell and cell.status == DIFFERENCE and cell.gap is not None:
            extra_interest += cell.gap
    first = next((r for r in rows if any(c.status == DIFFERENCE for c in r.cells.values())), None)
    last_balance = None
    if rows:
        cell = rows[-1].cells.get("closing_balance")
        if cell and cell.status in (MATCH, DIFFERENCE):
            last_balance = cell
    return {
        "counts": counts,
        "rows_with_difference": [r.n for r in rows if any(c.status == DIFFERENCE for c in r.cells.values())],
        "first_difference": first.n if first else None,
        "first_difference_date": first.due_date if first else None,
        "extra_interest": extra_interest,
        "balance_gap": last_balance.gap if last_balance else None,
        "verdict": (
            "differences" if counts[DIFFERENCE] else
            "unconfirmed" if counts[UNCONFIRMED] else
            "incomplete" if counts[UNREADABLE] else
            "all_match"
        ),
    }
