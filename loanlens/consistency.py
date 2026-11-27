"""Does the statement add up on its own figures? Code only; no model, no loan terms.

Two checks on every instalment row, in the order the rows were read:
- the payment: interest + principal repaid = the amount paid
- the balance: the previous balance - principal repaid = the new balance (the first row starts from the
  statement's opening balance, when it shows one)

A row that fails is reported with the three printed figures and what they would need to be. Where every figure
involved was found in the document's own text, the statement itself does not add up, which is a finding of its
own; where one was not (a photo or a scan), the row may simply have been misread, and the borrower is asked to
compare it with the paper. Nothing here changes a figure or decides anything about the loan terms.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .money import parse_amount, rupees

TOLERANCE = Decimal("0.01")


def _cell(row: dict[str, Any], key: str) -> tuple[Decimal | None, bool | None]:
    cell = row.get(key)
    if not isinstance(cell, dict) or cell.get("disputed"):
        return None, None  # a figure read two ways is shown to the borrower, not used here
    return parse_amount(cell.get("value")), cell.get("found_in_file")


def _verified(*flags: bool | None) -> bool:
    return all(f is True for f in flags)


def check(read: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    previous, previous_found = _cell(read, "statement_opening_balance")
    for row in read.get("instalments") or []:
        n, due = row.get("n"), (row.get("due_date") or {}).get("value")
        paid, paid_found = _cell(row, "amount_paid")
        interest, interest_found = _cell(row, "interest")
        principal, principal_found = _cell(row, "principal")
        closing, closing_found = _cell(row, "closing_balance")
        if paid is not None and interest is not None and principal is not None:
            if abs(interest + principal - paid) > TOLERANCE:
                issues.append({
                    "n": n, "due_date": due, "kind": "payment",
                    "says": f"interest {rupees(interest)} + principal {rupees(principal)} = {rupees(interest + principal)}, "
                            f"but the amount paid is {rupees(paid)}",
                    "verified": _verified(paid_found, interest_found, principal_found),
                })
        if previous is not None and principal is not None and closing is not None:
            if abs(previous - principal - closing) > TOLERANCE:
                issues.append({
                    "n": n, "due_date": due, "kind": "balance",
                    "says": f"{rupees(previous)} - principal {rupees(principal)} = {rupees(previous - principal)}, "
                            f"but the balance shown is {rupees(closing)}",
                    "verified": _verified(previous_found, principal_found, closing_found),
                })
        elif previous is not None and principal is None and paid is not None and closing is not None:
            # a ledger prints no principal: the payment reduces the balance by what is left after the interest
            charged = interest if interest is not None else Decimal("0")
            expected = previous + charged - paid
            if abs(expected - closing) > TOLERANCE:
                plus = f" + interest {rupees(charged)}" if interest is not None else ""
                issues.append({
                    "n": n, "due_date": due, "kind": "balance",
                    "says": f"{rupees(previous)}{plus} - payment {rupees(paid)} = {rupees(expected)}, "
                            f"but the balance shown is {rupees(closing)}",
                    "verified": _verified(previous_found, interest_found, paid_found, closing_found),
                })
        previous, previous_found = closing, closing_found
    return issues
