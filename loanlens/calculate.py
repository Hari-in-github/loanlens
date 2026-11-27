"""Step 2: two independent calculations, each a program a Gemini agent writes and runs.

The figures are taken only from what the program printed when it ran (the code execution
result), never from the model's text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .settings import LoanLensError

CONTRACT = """Your program must use decimal.Decimal for every amount and rate (never float), apply the
rounding the terms state, and finish by printing exactly one JSON object of this shape:
{"instalments": [{"n": <instalment number>, "rate_pct": "<rate applied>", "interest": "<amount>",
  "principal": "<amount>", "closing_balance": "<amount>"}, ...],
 "assumptions": ["each assumption you made because the terms do not say it"],
 "missing": ["any term the calculation needs that the documents do not give"]}
All numbers are strings of plain digits with a decimal point (no commas, no currency). Give one entry for
every instalment listed, with the same "n". After running it, reply in two or three sentences describing
your method."""

SYSTEM_A = f"""You recalculate a loan's repayment schedule from its written terms, for a borrower
checking their bank. The message you receive holds the loan terms, any notices that change them (such as
a rate revision) and the list of instalments with their due dates and the amount paid. You are NOT given
the bank's figures. Write one Python program that computes, for every instalment, the interest rate that
applies, the interest, the principal repaid and the closing balance, and run it with your code execution
tool. Follow the terms exactly as written; apply each notice from the date it says.
{CONTRACT}"""

SYSTEM_B = f"""You are an independent auditor. Another analyst works on this loan separately; you never
see their work. From the loan terms, notices and instalment list in the message alone, build your own
month-by-month amortisation from first principles: start from the amount disbursed, work out which rate
applies to each instalment from the terms and notices, then the interest for the period, the part of the
payment that reduces principal, and the outstanding balance. Write your own Python program for it and run
it with your code execution tool. Where the terms are silent, choose the reading a bank in India would
normally apply and list it as an assumption.
{CONTRACT}"""


@dataclass
class CodeRun:
    """One program the agent wrote and the model's code execution tool ran."""

    code: str
    output: str
    is_error: bool


@dataclass
class Calculation:
    label: str
    model: str
    rows: dict[int, dict[str, str]]
    assumptions: list[str]
    missing: list[str]
    method: str
    code: str
    runs: list[CodeRun] = field(default_factory=list)


def _last_json_with_instalments(output: str) -> dict[str, Any] | None:
    decoder = json.JSONDecoder()
    found = None
    i = output.find("{")
    while i != -1:
        try:
            obj, end = decoder.raw_decode(output, i)
        except json.JSONDecodeError:
            i = output.find("{", i + 1)
            continue
        if isinstance(obj, dict) and isinstance(obj.get("instalments"), list):
            found = obj
        i = output.find("{", end)
    return found


def figures_from_runs(runs: list[CodeRun]) -> tuple[dict[str, Any], CodeRun] | None:
    """The last successful run that printed the result object."""
    for run in reversed(runs):
        if run.is_error:
            continue
        obj = _last_json_with_instalments(run.output)
        if obj is not None:
            return obj, run
    return None


def build(label: str, model: str, runs: list[CodeRun], method: str) -> Calculation:
    got = figures_from_runs(runs)
    if got is None:
        detail = "it ran no program" if not runs else "no run printed the result object"
        raise LoanLensError(f"calculation {label} gave no figures: {detail}")
    obj, program = got
    rows: dict[int, dict[str, str]] = {}
    for item in obj["instalments"]:
        try:
            n = int(item["n"])
        except (KeyError, TypeError, ValueError):
            continue
        rows[n] = {k: str(item[k]) for k in ("rate_pct", "interest", "principal", "closing_balance") if k in item}
    return Calculation(
        label=label,
        model=model,
        rows=rows,
        assumptions=[str(a) for a in obj.get("assumptions", [])],
        missing=[str(m) for m in obj.get("missing", [])],
        method=method.strip(),
        code=program.code,
        runs=runs,
    )
