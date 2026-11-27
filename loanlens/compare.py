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
    kind: str = "instalment"
    description: str | None = None
    cells: dict[str, Cell] = field(default_factory=dict)


def _close(x: Decimal, y: Decimal, f: str) -> bool:
    return abs(x - y) <= TOLERANCE[f]


def _printed(cell: Any) -> bool:
    return isinstance(cell, dict) and bool((cell.get("value") or "").strip())


def compare(instalments: list[dict[str, Any]], a: dict[int, dict[str, str]],
            b: dict[int, dict[str, str]]) -> list[Row]:
    """Each figure the bank printed against the figure both calculations agree on.

    A column the statement does not print at all (a ledger has no principal column; many statements print no
    rate) is not compared, and neither is a figure a part-prepayment row does not print. A figure that is
    printed elsewhere but missing here, or that two readings of a photo disagree on, is "couldn't check".
    """
    printed = {f for f in FIELDS if any(_printed(i.get(f)) for i in instalments if (i.get("kind") or "instalment") == "instalment")}
    rows = []
    for inst in instalments:
        n = int(inst["n"])
        kind = inst.get("kind") or "instalment"
        row = Row(n=n, due_date=(inst.get("due_date") or {}).get("value"), kind=kind,
                  description=(inst.get("description") or {}).get("value"))
        for f in FIELDS:
            cell = inst.get(f) or {}
            if not _printed(cell) and (f not in printed or kind != "instalment"):
                continue  # not printed by this statement: nothing to compare
            disputed = bool(cell.get("disputed"))
            bank = None if disputed else parse_amount(cell.get("value"))
            va = parse_amount(a.get(n, {}).get(f))
            vb = parse_amount(b.get(n, {}).get(f))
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


@dataclass
class ChargeRow:
    k: int
    date: str | None
    description: str | None
    cell: Cell
    reason: str  # the first calculation's words, shown as its reason, never as a figure


def compare_charges(charges: list[dict[str, Any]], a: dict[int, dict[str, str]],
                    b: dict[int, dict[str, str]]) -> list[ChargeRow]:
    """Each charge the bank debited against the amount both calculations say the terms allow."""
    out = []
    for charge in charges:
        k = int(charge["k"])
        amount = charge.get("amount") or {}
        bank = None if amount.get("disputed") else parse_amount(amount.get("value"))
        va = parse_amount(a.get(k, {}).get("allowed"))
        vb = parse_amount(b.get(k, {}).get("allowed"))
        if bank is None or va is None or vb is None:
            status, ours = UNREADABLE, None
        elif not _close(va, vb, "interest"):
            status, ours = UNCONFIRMED, None
        else:
            ours = va
            status = MATCH if _close(bank, va, "interest") else DIFFERENCE
        out.append(ChargeRow(k=k, date=(charge.get("date") or {}).get("value"),
                             description=(charge.get("description") or {}).get("value"),
                             cell=Cell(field="amount", status=status, bank=bank, ours=ours, a=va, b=vb),
                             reason=a.get(k, {}).get("reason", "")))
    return out


def summary(rows: list[Row], charges: list[ChargeRow] | None = None) -> dict[str, Any]:
    charges = charges or []
    counts = {MATCH: 0, DIFFERENCE: 0, UNCONFIRMED: 0, UNREADABLE: 0}
    for row in rows:
        for cell in row.cells.values():
            counts[cell.status] += 1
    for charge in charges:
        counts[charge.cell.status] += 1
    extra_interest = interest_over = Decimal("0")
    for row in rows:
        cell = row.cells.get("interest")
        if cell and cell.status == DIFFERENCE and cell.gap is not None:
            extra_interest += cell.gap
            interest_over += max(cell.gap, Decimal("0"))
    charges_over = sum((max(c.cell.gap, Decimal("0")) for c in charges
                        if c.cell.status == DIFFERENCE and c.cell.gap is not None), Decimal("0"))
    first = next((r for r in rows if any(c.status == DIFFERENCE for c in r.cells.values())), None)
    # The balance after the last instalment. Its status is reported as it is: when it could not be read or the
    # two calculations disagree, the screen must say so, never show a gap of zero.
    last_balance = None
    balance_status = UNREADABLE
    if rows:
        cell = rows[-1].cells.get("closing_balance")
        if cell:
            balance_status = cell.status
            if cell.status in (MATCH, DIFFERENCE):
                last_balance = cell
    # Which way the bank's interest differs: a borrower is told "overcharged" only when it is more.
    direction = "over" if extra_interest > 0 else "under" if extra_interest < 0 else "none"
    return {
        "counts": counts,
        "rows_with_difference": [r.n for r in rows if r.kind == "instalment" and any(c.status == DIFFERENCE for c in r.cells.values())],
        "prepayments_with_difference": [r.n for r in rows if r.kind != "instalment" and any(c.status == DIFFERENCE for c in r.cells.values())],
        "charges_with_difference": [c.k for c in charges if c.cell.status == DIFFERENCE],
        "first_difference": first.n if first else None,
        "first_difference_date": first.due_date if first else None,
        "extra_interest": extra_interest,
        "interest_direction": direction,
        "charges_over": charges_over,
        # what the borrower paid above the terms: interest charged above them plus charges above them
        "total_over": interest_over + charges_over,
        "balance_gap": last_balance.gap if last_balance else None,
        "balance_status": balance_status,
        "verdict": (
            "differences" if counts[DIFFERENCE] else
            "unconfirmed" if counts[UNCONFIRMED] else
            "incomplete" if counts[UNREADABLE] else
            "all_match"
        ),
    }
