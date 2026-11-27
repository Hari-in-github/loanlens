"""Step 1: what the reader agent is told and given back, and the code that checks its reading.

Every value is copied as printed, with its page. Where a file has a text layer, code
then checks that each copied value really is printed in it.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

from pypdf import PdfReader, PdfWriter

_VALUE = {
    "type": "object",
    "properties": {
        "value": {"type": "string", "description": "exactly as printed"},
        "page": {"type": "integer"},
    },
    "required": ["value", "page"],
}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "loan_terms": {
            "type": "array",
            "description": "Every term the loan agreement / Key Fact Statement states that bears on the "
            "repayment calculation, named in the document's own words.",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "value": {"type": "string", "description": "exactly as printed"},
                    "page": {"type": "integer"},
                    "document": {"type": "string", "description": "file name it was read from"},
                },
                "required": ["name", "value", "page", "document"],
            },
        },
        "notices": {
            "type": "array",
            "description": "Messages in any document that change the terms over time, such as a rate revision, "
            "copied word for word.",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "page": {"type": "integer"},
                    "document": {"type": "string"},
                },
                "required": ["text", "page", "document"],
            },
        },
        "statement_opening_balance": {
            "type": "object",
            "description": "The principal outstanding at the start of the statement period, exactly as printed, "
            "if the statement shows it (a statement may start part-way through the loan).",
            "properties": _VALUE["properties"],
        },
        "instalments": {
            "type": "array",
            "description": "Every instalment row of the repayment statement, in order.",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer", "description": "instalment number as printed, if the statement prints one"},
                    "kind": {"type": "string", "enum": ["instalment", "prepayment"],
                             "description": "a regular instalment (EMI), or an extra part-prepayment"},
                    "description": _VALUE,
                    "due_date": _VALUE,
                    "paid_on": _VALUE,
                    "amount_paid": _VALUE,
                    "rate_pct": _VALUE,
                    "interest": _VALUE,
                    "principal": _VALUE,
                    "closing_balance": _VALUE,
                },
                "required": ["kind", "due_date", "amount_paid"],
            },
        },
        "charges": {
            "type": "array",
            "description": "Every fee or charge the statement shows as debited or recovered, other than the "
            "instalments themselves (processing fee, bounce charge, penal charge, maintenance charge ...).",
            "items": {
                "type": "object",
                "properties": {
                    "date": _VALUE,
                    "description": _VALUE,
                    "amount": _VALUE,
                },
                "required": ["date", "description", "amount"],
            },
        },
        "unreadable": {
            "type": "array",
            "description": "Anything you could not read with certainty. Never guess a figure.",
            "items": {"type": "string"},
        },
    },
    "required": ["loan_terms", "notices", "instalments", "charges", "unreadable"],
}

SYSTEM = """You read loan documents for a borrower who wants to check their bank's calculations.
Copy every value exactly as it is printed (same digits, commas, currency marks and date format) and give
the page it is on. Among the loan terms, include who the parties are (the lender's name as printed on the
documents, the borrower's name) and the loan account number.
A repayment statement comes in one of two shapes:
- a table of instalments: copy every row as one entry of "instalments", with each column's value;
- a dated ledger of debits and credits with a running balance: make one entry of "instalments" per payment
  received, in date order. For an EMI: its date, the amount credited, the interest debited for the period
  that EMI settles (as printed), and the balance printed after the EMI. For a part-prepayment: kind
  "prepayment", its date, the amount credited and the balance printed after it. Copy the particulars as
  "description". Leave out a column the statement does not print (a ledger has no principal column).
If the statement shows the principal outstanding when its period begins, copy it as "statement_opening_balance".
Copy every fee or charge the statement shows (anything debited other than the instalments) as an entry of
"charges", and every fee or charge the loan terms allow as a loan term. Do not calculate, correct, convert or summarise any figure. If a value cannot be read with certainty, leave
it out and say so under "unreadable"."""

# The statement's own computed figures. They are the bank's results, so they are kept away from the
# calculation and only compared afterwards.
BANK_FIGURES = ("rate_pct", "interest", "principal", "closing_balance")


@dataclass
class Document:
    name: str
    mime_type: str
    data: bytes


def _open_pdf(data: bytes) -> PdfReader | None:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            return None
        return reader
    except Exception:
        return None


def password_protected(data: bytes) -> bool:
    """A PDF that cannot be opened without a password (many Indian bank statements are)."""
    try:
        reader = PdfReader(io.BytesIO(data))
        return bool(reader.is_encrypted) and not reader.decrypt("")
    except Exception:
        return False


def unlock(data: bytes, password: str) -> bytes | None:
    """The PDF with its password removed, or None if the password does not open it.

    The open copy exists only in memory for this check; the password is never stored or logged.
    """
    try:
        reader = PdfReader(io.BytesIO(data))
        if not reader.decrypt(password):
            return None
        writer = PdfWriter(clone_from=reader)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:
        return None


def text_layer(doc: Document) -> str | None:
    """The PDF's own text, or None for a picture or a scan without one."""
    if doc.mime_type != "application/pdf":
        return None
    reader = _open_pdf(doc.data)
    if reader is None:
        return None
    try:
        text = "".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return None
    return text if text.strip() else None


def _squash(s: str) -> str:
    return "".join(s.split())


# A value this short (after spaces are removed) is found in almost any text, so finding it proves nothing.
_MIN_CHECKABLE = 3


def _found(value: str, layers: list[str]) -> bool | None:
    if not layers:
        return None  # nothing to check against: a photo or a scan
    needle = _squash(value)
    if len(needle) < _MIN_CHECKABLE:
        return None  # too short to prove anything: the person compares it
    return any(needle in layer for layer in layers)


TASK = ("Read these loan documents: the loan terms (agreement / Key Fact Statement), any notices that change "
        "them, and every instalment row of the repayment statement.")


def verify(data: dict[str, Any], documents: list[Document]) -> dict[str, Any]:
    """Mark each copied value as found (or not) in the text of the document it was read from.

    A term names its document, so it is looked for there only; an instalment row is looked for in any
    document with text. Changes nothing else.
    """
    by_name = {d.name: _squash(t) for d in documents if (t := text_layer(d))}
    every = list(by_name.values())
    without_text = {d.name for d in documents if d.name not in by_name}  # photos and scans
    for term in data.get("loan_terms", []):
        doc = term.get("document", "")
        own = by_name.get(doc)
        # a term read from a photo cannot be looked up anywhere: "please compare", never "not found"
        term["found_in_file"] = None if doc in without_text else _found(term.get("value", ""), [own] if own else every)
    lines = list(data.get("instalments", [])) + list(data.get("charges", []))
    cells = [c for row in lines for c in row.values() if isinstance(c, dict) and "value" in c]
    opening = data.get("statement_opening_balance")
    if isinstance(opening, dict) and opening.get("value"):
        cells.append(opening)
    for cell in cells:
        # the rows may come from a photo; then no file's text can confirm them, and none is searched
        cell["found_in_file"] = None if without_text else _found(cell["value"], every)
    data["text_layer"] = not without_text  # every file has text of its own
    return data


def number_rows(data: dict[str, Any]) -> dict[str, Any]:
    """Make every instalment's number usable as its key.

    A statement may print no instalment numbers (many are dated ledgers), or the same one twice. Then the
    rows are numbered 1, 2, 3 ... in the order they were read, and that is recorded, so nothing is matched
    to the wrong row and nothing crashes on a missing number.
    """
    rows = data.get("instalments") or []
    numbers = []
    for row in rows:
        try:
            numbers.append(int(row.get("n")))
        except (TypeError, ValueError):
            numbers.append(None)
    if None in numbers or len(set(numbers)) != len(numbers):
        for i, row in enumerate(rows, start=1):
            row["n"] = i
        data["numbered_by_app"] = True
    else:
        for row, n in zip(rows, numbers):
            row["n"] = n
    for k, charge in enumerate(data.get("charges") or [], start=1):
        charge["k"] = k  # charges have no printed number; the app numbers them in order
    return data


SECOND_READER = SYSTEM + """
You are the second, independent reader of these files, which are photos or scans: another reader has read
them too and you never see its work. Read every figure digit by digit from the image itself."""

_COMPARED = ("due_date", "amount_paid", "rate_pct", "interest", "principal", "closing_balance")


def needs_second_reading(documents: list[Document]) -> bool:
    """A photo or a scan has no text to check values against; there, a second reading is the check."""
    return any(text_layer(d) is None for d in documents)


def reconcile(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Compare two independent readings of the same photos or scans, figure by figure (code, no model).

    Rows are matched in the order read. Where the readings differ, the figure is marked "disputed" and both
    values are kept: it is neither compared with nor given to a calculation as if it were known, and the borrower
    is shown both. If the readings found a different number of rows, nothing can be matched and that is said.
    """
    disputes: list[dict[str, Any]] = []
    a_rows, b_rows = first.get("instalments") or [], second.get("instalments") or []
    if len(a_rows) != len(b_rows):
        first["second_reading"] = {"matched": False, "disputes": [],
                                   "note": f"The two readings found {len(a_rows)} and {len(b_rows)} rows."}
        return first
    pairs = [(f"Instalment {ra.get('n') or i}", ra, rb) for i, (ra, rb) in enumerate(zip(a_rows, b_rows), start=1)]
    a_ch, b_ch = first.get("charges") or [], second.get("charges") or []
    if len(a_ch) == len(b_ch):
        pairs += [(f"Charge {i}", ca, cb) for i, (ca, cb) in enumerate(zip(a_ch, b_ch), start=1)]
    opening_a, opening_b = first.get("statement_opening_balance"), second.get("statement_opening_balance")
    if isinstance(opening_a, dict) and isinstance(opening_b, dict):
        pairs.append(("Opening balance", {"amount": opening_a}, {"amount": opening_b}))
    for label, ra, rb in pairs:
        for key in _COMPARED + ("amount", "date"):
            ca, cb = ra.get(key), rb.get(key)
            va = _squash(ca.get("value") or "") if isinstance(ca, dict) else ""
            vb = _squash(cb.get("value") or "") if isinstance(cb, dict) else ""
            if not va and not vb:
                continue
            if va != vb:
                if isinstance(ca, dict):
                    ca["disputed"] = True
                    ca["second_value"] = cb.get("value") if isinstance(cb, dict) else None
                disputes.append({"where": label, "figure": key.replace("_", " "),
                                 "first": ca.get("value") if isinstance(ca, dict) else None,
                                 "second": cb.get("value") if isinstance(cb, dict) else None})
    first["second_reading"] = {"matched": True, "disputes": disputes}
    return first


def bank_figures(data: dict[str, Any], handed_over: str = "") -> list[str]:
    """The bank's computed amounts as printed, which no calculation may receive.

    A figure that also appears in what the calculations are legitimately handed (the terms, the notices,
    the dates and payments) is not on the list: it is there because the documents say it, and refusing it
    would refuse a clean check (a closing balance of "0.00" is inside "30,00,000.00").
    """
    cells = [row.get(key) or {} for row in data.get("instalments", []) for key in ("interest", "principal", "closing_balance")]
    cells += [c.get("amount") or {} for c in data.get("charges", [])]
    printed = [(cell.get(k) or "").strip() for cell in cells for k in ("value", "second_value")]  # both readings
    return sorted({v for v in printed if len(v) >= 4 and v not in handed_over})


def calculation_input(read_data: dict[str, Any]) -> dict[str, Any]:
    """What the calculations are given: the terms, the notices, and each instalment's dates and payment.

    The bank's own results (rate applied, interest, principal, balance) are left out, so neither
    calculation can copy or tune to them. The one bank figure they are given is the balance the statement
    opens with, when it shows one: what happened before the statement period cannot be checked from it, so
    that balance is taken as the starting point and the result says so.
    """
    def value(cell: Any) -> Any:  # a figure the two readings disagree on is not given as if it were known
        return cell.get("value") if isinstance(cell, dict) and not cell.get("disputed") else None

    opening_value = value(read_data.get("statement_opening_balance"))
    rows = []
    for row in read_data.get("instalments", []):
        rows.append(
            {
                "n": row.get("n"),
                "kind": row.get("kind") or "instalment",
                "description": value(row.get("description")),
                "due_date": value(row.get("due_date")),
                "paid_on": value(row.get("paid_on")),
                "amount_paid": value(row.get("amount_paid")),
            }
        )
    charges = [{"k": c.get("k"), "date": value(c.get("date")), "description": value(c.get("description"))}
               for c in read_data.get("charges", [])]
    return {
        "loan_terms": [{"name": t["name"], "value": t["value"]} for t in read_data.get("loan_terms", [])],
        "notices": [n["text"] for n in read_data.get("notices", [])],
        "statement_opening_balance": opening_value,
        "instalments": rows,
        # what was charged and when, but not how much: the amount is the bank's figure
        "charges": charges,
    }
