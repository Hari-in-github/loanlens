"""Exact amounts. Printed figures are parsed to Decimal; nothing here uses float."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_NOISE = ("Rs.", "Rs", "INR", "₹", ",", " ", " ", "p.a.", "%", "/-")
_SIDES = ("DR", "CR", "DR.", "CR.")


def parse_amount(text: object) -> Decimal | None:
    """'Rs. 30,00,000.00' -> Decimal('3000000.00'); '9.00 %' -> Decimal('9.00').

    Returns None for anything that is not a plain number once currency marks, grouping commas,
    spaces and the Indian '/-' ending are removed. A figure in brackets, or with a leading '-' or
    '−', is negative. A 'Dr' / 'Cr' side marker is dropped and the amount kept as printed: a loan's
    balance is what is owed, and both calculations work in the same amounts the statement prints.
    """
    if text is None:
        return None
    s = str(text).strip().replace("−", "-")
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    for side in _SIDES:
        if s.upper().endswith(side):
            s = s[: -len(side)]
        elif s.upper().startswith(side):
            s = s[len(side):]
    for token in _NOISE:
        s = s.replace(token, "")
    if not s:
        return None
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return -value if negative else value


def paise(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rupees(value: Decimal | None) -> str:
    """Indian grouping for display: 2934817.5 -> '29,34,817.50'."""
    if value is None:
        return ""
    v = paise(value)
    sign = "-" if v < 0 else ""
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac}"
