"""A stand-in ADK model that answers the way Gemini would on the sample loans, and records every request.

Used by the tests and by `python tests/fake_server.py` to look at the screen without an API key.
It never calls the network.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any, AsyncGenerator

from pydantic import Field

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "demo"))

import make_demo as md  # noqa: E402
from google.adk.models.base_llm import BaseLlm  # noqa: E402
from google.adk.models.llm_request import LlmRequest  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.genai import types  # noqa: E402


def _cell(v: str) -> dict:
    return {"value": v, "page": 1}


def _terms(s: md.Sample) -> list[dict]:
    doc = s.kfs_file
    t = lambda name, value: {"name": name, "value": value, "page": 1, "document": doc}  # noqa: E731
    common = [t("Lender", md.BANK), t("Loan account number", s.account), t("Name of borrower", s.borrower),
              t("Sanctioned loan amount", f"Rs. {md.inr(s.principal)}"),
              t("Loan term", f"{s.tenure} monthly instalments")]
    if s is md.CAR:
        return common + [
            t("Rate of interest", f"{s.base_rate}% p.a."),
            t("Method of computing interest", "Interest accrues daily on the principal outstanding, at the annual rate "
                                              "of interest / 365, for the actual number of days"),
            t("Part-prepayment", "A part-prepayment reduces the principal outstanding from the day it is received"),
        ]
    if s is md.HOME:
        return common + [
            t("Rate of interest", f"RBI policy repo rate + spread of {md.SPREAD}% p.a. On the date of this KFS: "
                                  f"{md.REPO_AT_START}% + {md.SPREAD}% = {s.base_rate}% p.a."),
            t("Equated monthly instalment (EMI)", f"Rs. {md.inr(s.emi)}"),
            t("Reset of interest rate", "When the repo rate changes, the new rate of interest applies from the first "
                                        "day of the month after the change"),
            t("Invented term", "Rs. 99,99,999.00"),
        ]
    return common + [
        t("Rate of interest", f"{s.base_rate}% p.a."),
        t("Method of computing interest", "Interest accrues daily on the principal outstanding, at the annual rate "
                                          "of interest / 365, for the actual number of days"),
        t("Processing fee", "2.00% of the loan amount plus GST at 18%, charged once, at disbursement"),
        t("Other fees and charges", "None. No fee or charge other than those listed above is payable."),
    ]


def _ledger_rows() -> list[dict]:
    """The car loan's ledger as the reader maps it: one entry per payment, no numbers, no principal column."""
    rows = []
    for r in md.schedule(md.CAR, correct=False):
        if r["kind"] == "prepayment":
            rows.append({"kind": "prepayment", "description": _cell("Part-prepayment received - NEFT"),
                         "due_date": _cell(md.d(r["due"])), "amount_paid": _cell(md.inr(r["paid"])),
                         "closing_balance": _cell(f"{md.inr(r['balance'])} Dr")})
        else:
            rows.append({"kind": "instalment", "description": _cell("EMI received - ECS"),
                         "due_date": _cell(md.d(r["due"])), "amount_paid": _cell(md.inr(r["paid"])),
                         "interest": _cell(md.inr(r["interest"])), "closing_balance": _cell(f"{md.inr(r['balance'])} Dr")})
    return rows


def read_reply(sample: str = "home") -> dict:
    s = md.SAMPLES[sample]
    if s is md.CAR:
        return {"loan_terms": _terms(s), "notices": [], "instalments": _ledger_rows(), "charges": [], "unreadable": []}
    rows = []
    for r in md.schedule(s, correct=False):
        rows.append({
            "n": r["n"], "kind": "instalment", "due_date": _cell(md.d(r["due"])), "paid_on": _cell(md.d(r["due"])),
            "amount_paid": _cell(md.inr(s.emi)), "rate_pct": _cell(f"{r['rate']:.2f}"),
            "interest": _cell(md.inr(r["interest"])), "principal": _cell(md.inr(r["principal"])),
            "closing_balance": _cell(md.inr(r["balance"])),
        })
    charges = [{"date": _cell(md.d(c.on)), "description": _cell(c.description), "amount": _cell(md.inr(c.amount))}
               for c in s.charges]
    return {"loan_terms": _terms(s), "notices": [],
            "statement_opening_balance": {"value": f"Rs. {md.inr(s.principal)}", "page": 1},
            "instalments": rows, "charges": charges, "unreadable": []}


def calc_output(sample: str = "home", disagree_on: int | None = None) -> str:
    s = md.SAMPLES[sample]
    items = []
    for r in md.schedule(s, correct=True):  # the car loan's prepayment is a row of its own, numbered in order
        interest = r["interest"] + (1 if r["n"] == disagree_on else 0)
        items.append({"n": r["n"], "rate_pct": f"{r['rate']:.2f}", "interest": f"{interest:.2f}",
                      "principal": f"{r['principal']:.2f}", "closing_balance": f"{r['balance']:.2f}"})
    charges = [{"k": k, "allowed": f"{c.allowed:.2f}", "reason": c.reason} for k, c in enumerate(s.charges, start=1)]
    return "working...\n" + json.dumps({"instalments": items, "charges": charges,
                                        "assumptions": ["Interest for each period as the terms say."], "missing": []})


def rate_note(sample: str) -> str:
    if sample != "home":
        return "NOT APPLICABLE: the loan has a fixed rate."
    lines = [f"RBI policy repo rate: {md.REPO_AT_START}% in force on 2024-10-05."]
    lines += [f"{when.isoformat()}: cut to {rate}%." for when, rate in md.REPO_CHANGES]
    return "\n".join(lines)


def rate_record(sample: str) -> dict:
    if sample != "home":
        return {"applies": False, "reason": "The loan has a fixed rate.", "changes": []}
    return {"applies": True, "reason": "", "benchmark": "RBI policy repo rate",
            "value_at_start": {"date": "2024-10-05", "rate": f"{md.REPO_AT_START}"},
            "changes": [{"announced_on": when.isoformat(), "new_rate": f"{rate}"} for when, rate in md.REPO_CHANGES]}


def _system(req: LlmRequest) -> str:
    si = req.config.system_instruction if req.config else None
    if isinstance(si, types.Content):
        return "".join(p.text or "" for p in si.parts or [])
    return str(si or "")


def _code(code: str) -> types.Part:
    return types.Part(executable_code=types.ExecutableCode(code=code, language=types.Language.PYTHON))


def _result(output: str, ok: bool = True) -> types.Part:
    return types.Part(code_execution_result=types.CodeExecutionResult(
        outcome=types.Outcome.OUTCOME_OK if ok else types.Outcome.OUTCOME_FAILED, output=output))


GROUNDING = types.GroundingMetadata(
    web_search_queries=["RBI policy repo rate changes 2025 site:rbi.org.in"],
    grounding_chunks=[types.GroundingChunk(web=types.GroundingChunkWeb(title="rbi.org.in", uri="https://rbi.org.in/x"))],
)


class FakeLlm(BaseLlm):
    model: str = "gemini-fake"
    sample: str = "home"
    disagree_on: int | None = None
    searched: bool = True  # False: the search returns no sources
    misread_row: int | None = None  # the reader gets this row's closing balance wrong by one digit
    empty_first_read: bool = False  # the first reading comes back with no rows (the loop must read again)
    second_differs_row: int | None = None  # the second reader reads this row's interest differently
    reads: int = 0
    delay: float = 0  # seconds per call, so the fake server shows the screen building up
    requests: dict[str, list[Any]] = Field(default_factory=dict)

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False
                                     ) -> AsyncGenerator[LlmResponse, None]:
        if self.delay:
            await asyncio.sleep(self.delay)
        system = _system(llm_request)
        grounding = None
        if "second, independent reader" in system:
            reply = read_reply(self.sample)
            if self.second_differs_row:
                reply["instalments"][self.second_differs_row - 1]["interest"]["value"] = "1,234.56"
            job, parts = "reader_b", [types.Part(text=json.dumps(reply))]
        elif "You read loan documents" in system:
            self.reads += 1
            reply = read_reply(self.sample)
            if self.empty_first_read and self.reads == 1:
                reply = dict(reply, instalments=[])
            if self.misread_row:
                cell = reply["instalments"][self.misread_row - 1]["closing_balance"]
                cell["value"] = cell["value"][:-4] + str((int(cell["value"][-4]) + 1) % 10) + cell["value"][-3:]
            job, parts = "reader", [types.Part(text=json.dumps(reply))]
        elif "published benchmark rate" in system:
            job, parts = "rate_search", [types.Part(text=rate_note(self.sample))]
            grounding = GROUNDING if self.searched and self.sample == "home" else None
        elif "Turn the research note" in system:
            job, parts = "rate_record", [types.Part(text=json.dumps(rate_record(self.sample)))]
        elif "independent auditor" in system or "You recalculate" in system:
            job = "calc_b" if "independent auditor" in system else "calc_a"
            disagree = self.disagree_on if job == "calc_b" else None
            parts = [_code("print('first try')"), _result("Traceback ...", ok=False),
                     _code("# the program\nfrom decimal import Decimal"), _result(calc_output(self.sample, disagree)),
                     types.Part(text="Worked out each instalment from the terms.")]
        elif "You explain the result" in system:
            job, parts = "explainer", [types.Part(text=json.dumps({
                "headline": "Your bank charged more than your loan terms allow.",
                "explanation": "The bank did not follow the terms of your loan.",
                "next_steps": ["Write to the bank's grievance officer."],
                "letter": "To the Grievance Officer,\n\n...\n\n[Your name]"}))]
        else:
            raise AssertionError(f"unexpected request: {system[:80]}")
        self.requests.setdefault(job, []).append(llm_request)
        yield LlmResponse(content=types.Content(role="model", parts=parts), model_version=self.model,
                          grounding_metadata=grounding,
                          usage_metadata=types.GenerateContentResponseUsageMetadata(
                              prompt_token_count=10, candidates_token_count=5, thoughts_token_count=1))


def request_text(req: LlmRequest) -> str:
    return "\n".join(p.text or "" for c in req.contents or [] for p in c.parts or [])


def request_has_files(req: LlmRequest) -> bool:
    return any(p.inline_data or p.file_data for c in req.contents or [] for p in c.parts or [])
