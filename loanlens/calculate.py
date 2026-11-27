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
 "charges": [{"k": <charge number>, "allowed": "<amount the terms allow for this charge>",
  "reason": "<one short sentence>"}, ...],
 "assumptions": ["each assumption you made because the terms do not say it"],
 "missing": ["any term the calculation needs that the documents do not give"]}
All numbers are strings of plain digits with a decimal point (no commas, no currency). Give one entry for
every instalment listed, with the same "n", and one for every charge listed, with the same "k" ("0.00" when
the terms do not allow it). After running it, reply in two or three sentences describing your method."""

START = """Start from "statement_opening_balance" when the message gives one (the statement may begin
part-way through the loan); otherwise start from the amount disbursed. Count days exactly as the terms say
interest is computed (for example the actual days between dates over a 365-day year). An entry of kind
"prepayment" is an extra payment on its date: apply it exactly as the terms say (for example it reduces the
principal from the day it is received, so the interest of the period it falls in is split at that day); give
it its own entry with interest "0.00", principal equal to the amount and the balance after it. If the message gives
"public_benchmark", it is the published history of the benchmark the terms refer to: apply its changes
exactly as the terms' reset rule says, whether or not the statement printed a notice. For each listed charge
you are told what was charged and when, not how much: work out the amount the terms allow for it (taxes
included where the terms add them), and "0.00" for a charge the terms do not allow or that was already
charged as many times as the terms allow."""

SYSTEM_A = f"""You recalculate a loan's repayment schedule from its written terms, for a borrower
checking their bank. The message you receive holds the loan terms, any notices that change them (such as
a rate revision) and the list of instalments with their due dates and the amount paid. You are NOT given
the bank's figures. Write one Python program that computes, for every instalment, the interest rate that
applies, the interest, the principal repaid and the closing balance, and run it with your code execution
tool. {START} Follow the terms exactly as written; apply each notice from the date it says.
{CONTRACT}"""

SYSTEM_B = f"""You are an independent auditor. Another analyst works on this loan separately; you never
see their work. From the loan terms, notices and instalment list in the message alone, build your own
amortisation from first principles: {START} Work out which rate applies to each instalment from the terms
and notices, then the interest for the period (in the way the terms say interest is computed), the part of
the payment that reduces principal, and the outstanding balance. Write your own Python program for it and run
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
    charges: dict[int, dict[str, str]]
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
    charges: dict[int, dict[str, str]] = {}
    for item in obj.get("charges") or []:
        try:
            charges[int(item["k"])] = {"allowed": str(item.get("allowed", "")), "reason": str(item.get("reason", ""))}
        except (KeyError, TypeError, ValueError):
            continue
    return Calculation(
        label=label,
        model=model,
        rows=rows,
        charges=charges,
        assumptions=[str(a) for a in obj.get("assumptions", [])],
        missing=[str(m) for m in obj.get("missing", [])],
        method=method.strip(),
        code=program.code,
        runs=runs,
    )
