"""LoanLens as a Google ADK multi-agent workflow.

    loanlens (SequentialAgent)
      read         LoopAgent  at most twice, until instalment rows are read
        reader     LlmAgent   Gemini reads the documents; every value copied as printed, with its page
        read_check BaseAgent  code: ends the loop once rows were read
      reader_b     LlmAgent   photos and scans only: a second, independent reading of the files alone
      prepare      BaseAgent  code: reconciles the two readings, checks values against the files' text,
                              checks the statement adds up, removes the bank's figures
      rate_search  LlmAgent   if the rate follows a published benchmark, finds its history (Google Search)
      rate_record  LlmAgent   turns that note into data (a schema; no tools)
      rates        BaseAgent  code: keeps the history only if the search returned sources; hands over
      recalculate  ParallelAgent
        calc_a     LlmAgent   writes and runs its own program (Gemini code execution)
        calc_b     LlmAgent   an independent auditor, its own program, never sees calc_a
      compare      BaseAgent  code: takes figures only from what the programs printed, compares exactly
      explainer    LlmAgent   explains the result in the borrower's language, drafts a letter

`root_agent` is what `adk web` and `adk run` pick up.
"""

from __future__ import annotations

import json
from typing import Any, AsyncGenerator

from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, ParallelAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.code_executors.built_in_code_executor import BuiltInCodeExecutor
from google.adk.events import Event, EventActions
from google.adk.models.base_llm import BaseLlm
from google.adk.tools import google_search
from google.genai import types

from . import calculate, compare, consistency, explain, extract, rates, settings
from .money import rupees
from .settings import LoanLensError

FIELD_NAMES = {"rate_pct": "Interest rate (%)", "interest": "Interest", "principal": "Principal repaid",
               "closing_balance": "Closing balance"}
CALC_AGENTS = {"calc_a": "A", "calc_b": "B"}


def _thinking(level: str) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_level=level))


def _model_name(model: str | BaseLlm) -> str:
    return model if isinstance(model, str) else model.model


def documents_from(content: types.Content | None) -> list[extract.Document]:
    """The files in the user's message; a 'File: <name>' line before a file names it."""
    docs: list[extract.Document] = []
    name = None
    for part in (content.parts if content else None) or []:
        if part.text and part.text.startswith("File: "):
            name = part.text[len("File: "):].strip()
        elif part.inline_data and part.inline_data.data:
            docs.append(extract.Document(name=name or f"document {len(docs) + 1}",
                                         mime_type=part.inline_data.mime_type or "", data=part.inline_data.data))
            name = None
    return docs


def message(documents: list[extract.Document]) -> types.Content:
    """The user's files. A photo or a scan (no text of its own) is sent at high resolution: every digit
    is read from the pixels, so the model gets the sharpest view of them."""
    parts: list[types.Part] = []
    for doc in documents:
        parts.append(types.Part(text=f"File: {doc.name}"))
        sharp = doc.mime_type.startswith("image/") or extract.text_layer(doc) is None
        parts.append(types.Part.from_bytes(data=doc.data, mime_type=doc.mime_type,
                                           media_resolution="MEDIA_RESOLUTION_HIGH" if sharp else None))
    parts.append(types.Part(text=extract.TASK))
    return types.Content(role="user", parts=parts)


class ReadCheck(BaseAgent):
    """Code, not a model: ends the reading loop once instalment rows were read; otherwise asks once more."""

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        try:
            rows = settings.parse_json(ctx.session.state.get("read_raw"), "read the documents").get("instalments")
        except LoanLensError:
            rows = None
        if rows:
            yield Event(author=self.name, invocation_id=ctx.invocation_id, branch=ctx.branch,
                        actions=EventActions(escalate=True))
            return
        yield _say(self, ctx, "No instalment rows were read. Read the files again: copy every row of the "
                              "statement's table, or every payment of its ledger.", {"read_retried": True})


def skip_unless_photo_or_scan(callback_context: Any) -> types.Content | None:
    """The second reading runs only for photos and scans; a file with its own text is checked against it."""
    if extract.needs_second_reading(documents_from(callback_context.user_content)):
        return None
    # the step has a schema, so even its "not needed" answer is a reading of that shape (an empty one)
    empty = {"loan_terms": [], "notices": [], "instalments": [], "charges": [],
             "unreadable": ["Not needed: every file has its own text."]}
    return types.Content(role="model", parts=[types.Part(text=json.dumps(empty))])


def only_the_files(callback_context: Any, llm_request: Any) -> None:
    """The second reader is shown the user's files alone: never the first reading, so it stays independent."""
    llm_request.contents = [callback_context.user_content]
    return None


def _say(agent: BaseAgent, ctx: InvocationContext, text: str, state: dict[str, Any]) -> Event:
    return Event(author=agent.name, invocation_id=ctx.invocation_id, branch=ctx.branch,
                 content=types.Content(role="model", parts=[types.Part(text=text)]),
                 actions=EventActions(state_delta=state))


class Prepare(BaseAgent):
    """Code, not a model: checks the reading and hands the calculations only what they may see."""

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        data = settings.parse_json(ctx.session.state.get("read_raw"), "read the documents")
        if not data.get("instalments"):
            unreadable = "; ".join(data.get("unreadable") or []) or "none given"
            raise LoanLensError(
                f"The reader found no instalment rows ({len(data.get('loan_terms') or [])} terms, "
                f"{len(data.get('notices') or [])} notices; what it could not read: {unreadable}). Upload the "
                "repayment statement together with the loan terms.")
        extract.number_rows(data)
        documents = documents_from(ctx.user_content)
        second = ctx.session.state.get("read_raw_b")
        if second and extract.needs_second_reading(documents):
            second = settings.parse_json(second, "the second reading")
            extract.number_rows(second)
            extract.reconcile(data, second)
        extract.verify(data, documents)
        calc_input = extract.calculation_input(data)
        handed_over = json.dumps(calc_input, ensure_ascii=False, indent=1)
        yield _say(self, ctx, handed_over, {
            "read": data, "calc_input": calc_input, "bank_figures": extract.bank_figures(data, handed_over),
            "consistency": consistency.check(data)})


class Rates(BaseAgent):
    """Code, not a model: decides whether the published rate history may be used, then hands over."""

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        record = settings.parse_json(ctx.session.state.get("rate_record") or "{}", "published rates")
        events = [ev for ev in ctx.session.events if ev.invocation_id == ctx.invocation_id]
        sources, queries = rates.sources_from(events)
        view = rates.settle(record, sources)
        view["queries"] = queries
        calc_input = dict(ctx.session.state["calc_input"], public_benchmark=rates.for_calculation(view))
        handed_over = json.dumps(calc_input, ensure_ascii=False, indent=1)
        read = ctx.session.state["read"]
        yield _say(self, ctx, handed_over, {"rates": view, "calc_input": calc_input,
                                            "bank_figures": extract.bank_figures(read, handed_over)})


def guard_calculation_input(callback_context: Any, llm_request: Any) -> None:
    """Refuse a calculation request that would carry a document or any of the bank's figures."""
    banned = callback_context.state.get("bank_figures") or []
    for content in llm_request.contents or []:
        for part in content.parts or []:
            if part.inline_data or part.file_data:
                raise LoanLensError("Refused: a document would have reached a calculation.")
            if part.text and any(b in part.text for b in banned):
                raise LoanLensError("Refused: one of the bank's figures would have reached a calculation.")
    return None


class Compare(BaseAgent):
    """Code, not a model: reads what each program printed and compares it with the bank's figures."""

    model_a: str = ""
    model_b: str = ""

    def _runs(self, ctx: InvocationContext) -> tuple[dict[str, list[calculate.CodeRun]], dict[str, str]]:
        runs: dict[str, list[calculate.CodeRun]] = {a: [] for a in CALC_AGENTS}
        words: dict[str, str] = {a: "" for a in CALC_AGENTS}
        pending: dict[str, str] = {a: "" for a in CALC_AGENTS}
        for ev in ctx.session.events:
            if ev.author not in CALC_AGENTS or ev.invocation_id != ctx.invocation_id or not ev.content:
                continue
            for part in ev.content.parts or []:
                if part.executable_code:
                    pending[ev.author] = part.executable_code.code or ""
                elif part.code_execution_result:
                    result = part.code_execution_result
                    runs[ev.author].append(calculate.CodeRun(
                        code=pending[ev.author], output=result.output or "",
                        is_error=result.outcome != types.Outcome.OUTCOME_OK))
                elif part.text and not part.thought:
                    words[ev.author] += part.text
        return runs, words

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        read = ctx.session.state["read"]
        runs, words = self._runs(ctx)
        calc_a = calculate.build("A", self.model_a, runs["calc_a"], words["calc_a"])
        calc_b = calculate.build("B", self.model_b, runs["calc_b"], words["calc_b"])
        rows = compare.compare(read["instalments"], calc_a.rows, calc_b.rows)
        charges = compare.compare_charges(read.get("charges") or [], calc_a.charges, calc_b.charges)
        summ = compare.summary(rows, charges)
        findings = _findings(rows, charges, summ)
        findings["statement_does_not_add_up"] = ctx.session.state.get("consistency") or []
        findings["read_two_different_ways"] = (read.get("second_reading") or {}).get("disputes") or []
        if summ["counts"][compare.UNCONFIRMED]:
            # where the two calculations disagree, what each assumed, so the explanation can say why
            findings["not_confirmed"] = [
                {"instalment": r.n, "figure": FIELD_NAMES[f], "first_calculation": _fmt(f, c.a), "second_calculation": _fmt(f, c.b)}
                for r in rows for f, c in r.cells.items() if c.status == compare.UNCONFIRMED][:12]
            findings["first_calculation_assumed"] = calc_a.assumptions
            findings["second_calculation_assumed"] = calc_b.assumptions
        state = {
            "calculations": [_calc_view(calc_a), _calc_view(calc_b)],
            "comparison": {"rows": _rows_view(rows), "charges": _charges_view(charges), "summary": _summary_view(summ)},
            "findings": findings,
        }
        calc_input = ctx.session.state["calc_input"]
        payload = {"loan_terms": calc_input["loan_terms"], "notices": calc_input["notices"],
                   "published_benchmark_used": calc_input.get("public_benchmark"), "result": findings}
        yield _say(self, ctx, json.dumps(payload, ensure_ascii=False, indent=1), state)


def _fmt(field: str, value: Any) -> str | None:
    if value is None:
        return None
    return f"{value:.2f}" if field == "rate_pct" else rupees(value)


def _rows_view(rows: list[compare.Row]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        cells = {}
        for f, c in row.cells.items():
            cell = {"status": c.status, "bank": _fmt(f, c.bank), "ours": _fmt(f, c.ours), "gap": _fmt(f, c.gap)}
            if c.status == compare.UNCONFIRMED:
                cell["first"] = _fmt(f, c.a)
                cell["second"] = _fmt(f, c.b)
            cells[f] = cell
        out.append({"n": row.n, "due_date": row.due_date, "kind": row.kind, "description": row.description,
                    "cells": cells})
    return out


def _charges_view(charges: list[compare.ChargeRow]) -> list[dict[str, Any]]:
    out = []
    for c in charges:
        view = {"k": c.k, "date": c.date, "description": c.description, "status": c.cell.status,
                "bank": rupees(c.cell.bank) if c.cell.bank is not None else None,
                "allowed": rupees(c.cell.ours) if c.cell.ours is not None else None,
                "gap": rupees(c.cell.gap) if c.cell.gap is not None else None, "reason": c.reason}
        out.append(view)
    return out


def _summary_view(summ: dict[str, Any]) -> dict[str, Any]:
    return {"verdict": summ["verdict"], "counts": summ["counts"],
            "rows_with_difference": summ["rows_with_difference"],
            "prepayments_with_difference": summ["prepayments_with_difference"],
            "charges_with_difference": summ["charges_with_difference"],
            "first_difference_date": summ["first_difference_date"],
            "extra_interest": rupees(summ["extra_interest"]),
            "interest_direction": summ["interest_direction"],
            "charges_over": rupees(summ["charges_over"]),
            "total_over": rupees(summ["total_over"]),
            "balance_gap": rupees(summ["balance_gap"]) if summ["balance_gap"] else None,
            "balance_status": summ["balance_status"]}


def _findings(rows: list[compare.Row], charges: list[compare.ChargeRow], summ: dict[str, Any]) -> dict[str, Any]:
    differing = []
    for row in rows:
        for f, c in row.cells.items():
            if c.status == compare.DIFFERENCE:
                differing.append({"instalment": row.n, "due_date": row.due_date, "figure": FIELD_NAMES[f],
                                  "bank": _fmt(f, c.bank), "correct": _fmt(f, c.ours),
                                  "bank_minus_correct": _fmt(f, c.gap)})
    charges_differing = [{"date": c.date, "charge": c.description, "bank_charged": rupees(c.cell.bank),
                          "terms_allow": rupees(c.cell.ours), "why": c.reason}
                         for c in charges if c.cell.status == compare.DIFFERENCE]
    return {
        "charges_not_matching_terms": charges_differing,
        "charges_charged_above_terms_rupees": rupees(summ["charges_over"]),
        "total_paid_above_terms_rupees": rupees(summ["total_over"]),
        "verdict": summ["verdict"],
        "instalments_checked": len(rows),
        "instalments_with_difference": summ["rows_with_difference"],
        # Signed, bank minus correct: positive means the bank charged / shows more than the terms allow.
        "interest_charged_bank_minus_correct_rupees": rupees(summ["extra_interest"]),
        "interest_charged": {"over": "more than the terms allow", "under": "less than the terms say",
                             "none": "as the terms say"}[summ["interest_direction"]],
        "closing_balance_bank_minus_correct_rupees": rupees(summ["balance_gap"]) if summ["balance_gap"] else None,
        "closing_balance_checked": summ["balance_status"] in (compare.MATCH, compare.DIFFERENCE),
        "differences": differing,
        "figures_not_confirmed": summ["counts"][compare.UNCONFIRMED],
    }


def _calc_view(c: calculate.Calculation) -> dict[str, Any]:
    return {"label": c.label, "model": c.model, "method": c.method, "assumptions": c.assumptions,
            "missing": c.missing, "code": c.code, "runs": len(c.runs)}


def build_root_agent(model: str | BaseLlm | None = None, check_model: str | BaseLlm | None = None
                     ) -> SequentialAgent:
    model = model or settings.MODEL
    check_model = check_model or settings.CHECK_MODEL

    reader = LlmAgent(
        name="reader",
        description="Reads the loan documents and copies every term and instalment as printed.",
        model=model,
        instruction=lambda ctx: extract.SYSTEM,
        output_schema=extract.SCHEMA,
        output_key="read_raw",
        generate_content_config=_thinking("MEDIUM"),
    )

    # the same reading as `reader`, by a separate call that sees only the files: run for photos and scans
    second_reader = LlmAgent(
        name="reader_b",
        description="Reads photos and scans a second time, independently, to catch misread digits.",
        model=check_model,
        instruction=lambda ctx: extract.SECOND_READER,
        output_schema=extract.SCHEMA,
        output_key="read_raw_b",
        before_agent_callback=skip_unless_photo_or_scan,
        before_model_callback=only_the_files,
        generate_content_config=_thinking("MEDIUM"),
    )

    def calc_agent(name: str, system: str, m: str | BaseLlm) -> LlmAgent:
        return LlmAgent(
            name=name,
            description="Recalculates every instalment with its own program.",
            model=m,
            instruction=lambda ctx: system,
            include_contents="none",  # its turn starts at prepare's hand-over, not at the user's files
            code_executor=BuiltInCodeExecutor(),
            before_model_callback=guard_calculation_input,
            generate_content_config=_thinking("HIGH"),
        )

    rate_search = LlmAgent(
        name="rate_search",
        description="Finds the published history of the benchmark the loan's rate follows, with Google Search.",
        model=model,
        instruction=lambda ctx: rates.SEARCH_SYSTEM,
        include_contents="none",  # its turn starts at prepare's hand-over: terms and dates, no bank figures
        tools=[google_search],
        generate_content_config=_thinking("MEDIUM"),
    )
    rate_record = LlmAgent(
        name="rate_record",
        description="Turns the published-rate note into data.",
        model=model,
        instruction=lambda ctx: rates.RECORD_SYSTEM,
        include_contents="none",  # it sees only rate_search's note
        output_schema=rates.RECORD_SCHEMA,
        output_key="rate_record",
        generate_content_config=_thinking("LOW"),
    )

    explainer = LlmAgent(
        name="explainer",
        description="Explains the result in the borrower's language and drafts a letter.",
        model=model,
        instruction=lambda ctx: (f"{explain.SYSTEM}\nWrite the headline, the explanation and the next steps in "
                                 f"{ctx.state.get('language') or 'English'}. Write the letter in English."),
        include_contents="none",  # it sees only compare's result
        output_schema=explain.SCHEMA,
        output_key="explanation",
        generate_content_config=_thinking("LOW"),
    )

    return SequentialAgent(
        name="loanlens",
        description="Checks a bank's loan statement against the loan's own terms.",
        sub_agents=[
            # read; if no instalment rows came back, read once more (the loop ends as soon as rows are read)
            LoopAgent(name="read", max_iterations=2, sub_agents=[
                reader, ReadCheck(name="read_check", description="Ends the reading once rows were read.")]),
            second_reader,
            Prepare(name="prepare", description="Checks the reading; removes the bank's figures."),
            rate_search,
            rate_record,
            Rates(name="rates", description="Keeps the published rates only when the search returned sources."),
            ParallelAgent(name="recalculate", sub_agents=[
                calc_agent("calc_a", calculate.SYSTEM_A, model),
                calc_agent("calc_b", calculate.SYSTEM_B, check_model),
            ]),
            Compare(name="compare", description="Compares the figures exactly.",
                    model_a=_model_name(model), model_b=_model_name(check_model)),
            explainer,
        ],
    )


root_agent = build_root_agent()
