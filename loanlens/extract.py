"""Step 1: what the reader agent is told and given back, and the code that checks its reading.

Every value is copied as printed, with its page. Where a file has a text layer, code
then checks that each copied value really is printed in it.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

from pypdf import PdfReader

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
        "instalments": {
            "type": "array",
            "description": "Every instalment row of the repayment statement, in order.",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer", "description": "instalment number as printed"},
                    "due_date": _VALUE,
                    "paid_on": _VALUE,
                    "amount_paid": _VALUE,
                    "rate_pct": _VALUE,
                    "interest": _VALUE,
                    "principal": _VALUE,
                    "closing_balance": _VALUE,
                },
                "required": ["n", "due_date", "amount_paid", "interest", "principal", "closing_balance"],
            },
        },
        "unreadable": {
            "type": "array",
            "description": "Anything you could not read with certainty. Never guess a figure.",
            "items": {"type": "string"},
        },
    },
    "required": ["loan_terms", "notices", "instalments", "unreadable"],
}

SYSTEM = """You read loan documents for a borrower who wants to check their bank's calculations.
Copy every value exactly as it is printed (same digits, commas, currency marks and date format) and give
the page it is on. Among the loan terms, include who the parties are (the lender's name as printed on the
documents, the borrower's name) and the loan account number. A repayment statement lists its instalments
as rows of a table: copy every row, each as one entry of "instalments", with each column's value. Do not calculate, correct, convert or summarise any figure. If a value cannot be read
with certainty, leave it out and say so under "unreadable"."""

# The statement's own computed figures. They are the bank's results, so they are kept away from the
# calculation and only compared afterwards.
BANK_FIGURES = ("rate_pct", "interest", "principal", "closing_balance")


@dataclass
class Document:
    name: str
    mime_type: str
    data: bytes


def text_layer(doc: Document) -> str | None:
    """The PDF's own text, or None for a picture or a scan without one."""
    if doc.mime_type != "application/pdf":
        return None
    try:
        reader = PdfReader(io.BytesIO(doc.data))
        text = "".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return None
    return text if text.strip() else None


def _squash(s: str) -> str:
    return "".join(s.split())


def _found(value: str, layers: list[str]) -> bool | None:
    if not layers:
        return None  # nothing to check against: a photo or a scan
    needle = _squash(value)
    return bool(needle) and any(needle in layer for layer in layers)


TASK = ("Read these loan documents: the loan terms (agreement / Key Fact Statement), any notices that change "
        "them, and every instalment row of the repayment statement.")


def verify(data: dict[str, Any], documents: list[Document]) -> dict[str, Any]:
    """Mark each copied value as found (or not) in the files' own text. Changes nothing else."""
    layers = [_squash(t) for t in (text_layer(d) for d in documents) if t]
    for term in data.get("loan_terms", []):
        term["found_in_file"] = _found(term.get("value", ""), layers)
    for row in data.get("instalments", []):
        for cell in row.values():
            if isinstance(cell, dict) and "value" in cell:
                cell["found_in_file"] = _found(cell["value"], layers)
    data["text_layer"] = bool(layers)
    return data


def bank_figures(data: dict[str, Any]) -> list[str]:
    """The bank's computed amounts as printed. None of them may reach a calculation."""
    out = set()
    for row in data.get("instalments", []):
        for key in ("interest", "principal", "closing_balance"):
            value = (row.get(key) or {}).get("value")
            if value and len(value.strip()) >= 4:
                out.add(value.strip())
    return sorted(out)


def calculation_input(read_data: dict[str, Any]) -> dict[str, Any]:
    """What the calculations are given: the terms, the notices, and each instalment's dates and payment.

    The bank's own results (rate applied, interest, principal, balance) are left out, so neither
    calculation can copy or tune to them.
    """
    rows = []
    for row in read_data.get("instalments", []):
        rows.append(
            {
                "n": row.get("n"),
                "due_date": (row.get("due_date") or {}).get("value"),
                "paid_on": (row.get("paid_on") or {}).get("value"),
                "amount_paid": (row.get("amount_paid") or {}).get("value"),
            }
        )
    return {
        "loan_terms": [{"name": t["name"], "value": t["value"]} for t in read_data.get("loan_terms", [])],
        "notices": [n["text"] for n in read_data.get("notices", [])],
        "instalments": rows,
    }
