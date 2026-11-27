"""A stand-in ADK model that answers the way Gemini would on the demo loan, and records every request.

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


def read_reply() -> dict:
    rows = []
    for r in md.schedule(apply_rate_change=False):
        rows.append({
            "n": r["n"], "due_date": _cell(md.d(r["due"])), "paid_on": _cell(md.d(r["due"])),
            "amount_paid": _cell(md.inr(md.EMI)), "rate_pct": _cell(f"{r['rate']:.2f}"),
            "interest": _cell(md.inr(r["interest"])), "principal": _cell(md.inr(r["principal"])),
            "closing_balance": _cell(md.inr(r["balance"])),
        })
    doc = "key_fact_statement.pdf"
    return {
        "loan_terms": [
            {"name": "Sanctioned loan amount", "value": f"Rs. {md.inr(md.PRINCIPAL)}", "page": 1, "document": doc},
            {"name": "Rate of interest", "value": "Repo Rate 5.50% + Spread 3.50% = 9.00% p.a.", "page": 1, "document": doc},
            {"name": "Equated monthly instalment (EMI)", "value": f"Rs. {md.inr(md.EMI)}", "page": 1, "document": doc},
            {"name": "Reset of interest rate", "value": "A revised rate applies to every instalment falling due "
             "on or after the date the revision takes effect.", "page": 1, "document": doc},
            {"name": "Invented term", "value": "Rs. 99,99,999.00", "page": 1, "document": doc},
        ],
        "notices": [{"text": "The rate of interest on your loan stands revised to 8.50% p.a. with effect from "
                     "01-Jul-2026.", "page": 1, "document": "loan_statement.pdf"}],
        "instalments": rows,
        "unreadable": [],
    }


def calc_output(disagree_on: int | None = None) -> str:
    items = []
    for r in md.schedule(apply_rate_change=True):
        interest = r["interest"] + (1 if r["n"] == disagree_on else 0)
        items.append({"n": r["n"], "rate_pct": f"{r['rate']:.2f}", "interest": f"{interest:.2f}",
                      "principal": f"{r['principal']:.2f}", "closing_balance": f"{r['balance']:.2f}"})
    return "working...\n" + json.dumps({"instalments": items, "assumptions": ["Interest for a full month."],
                                        "missing": []})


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


class FakeLlm(BaseLlm):
    model: str = "gemini-fake"
    disagree_on: int | None = None
    delay: float = 0  # seconds per call, so the fake server shows the screen building up
    requests: dict[str, list[Any]] = Field(default_factory=dict)

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False
                                     ) -> AsyncGenerator[LlmResponse, None]:
        if self.delay:
            await asyncio.sleep(self.delay)
        system = _system(llm_request)
        if "You read loan documents" in system:
            job, parts = "reader", [types.Part(text=json.dumps(read_reply()))]
        elif "independent auditor" in system or "You recalculate" in system:
            job = "calc_b" if "independent auditor" in system else "calc_a"
            disagree = self.disagree_on if job == "calc_b" else None
            parts = [_code("print('first try')"), _result("Traceback ...", ok=False),
                     _code("# the program\nfrom decimal import Decimal"), _result(calc_output(disagree)),
                     types.Part(text="Monthly reducing balance; rate revised from July.")]
        elif "You explain the result" in system:
            job, parts = "explainer", [types.Part(text=json.dumps({
                "headline": "Your bank did not apply the July rate cut.",
                "explanation": "From the July instalment the bank kept charging 9.00% instead of 8.50%.",
                "next_steps": ["Write to the bank's grievance officer."],
                "letter": "To the Grievance Officer,\n...\n[Your name]"}))]
        else:
            raise AssertionError(f"unexpected request: {system[:80]}")
        self.requests.setdefault(job, []).append(llm_request)
        yield LlmResponse(content=types.Content(role="model", parts=parts), model_version=self.model,
                          usage_metadata=types.GenerateContentResponseUsageMetadata(
                              prompt_token_count=10, candidates_token_count=5, thoughts_token_count=1))


def request_text(req: LlmRequest) -> str:
    return "\n".join(p.text or "" for c in req.contents or [] for p in c.parts or [])


def request_has_files(req: LlmRequest) -> bool:
    return any(p.inline_data or p.file_data for c in req.contents or [] for p in c.parts or [])
