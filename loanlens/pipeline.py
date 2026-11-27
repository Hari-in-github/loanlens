"""Runs the ADK agent for one check and turns its events into progress for the screen.

Stages, in order: read, rates (published benchmark rates), calculate, compare, explain. A check has a time
limit (LOANLENS_CHECK_SECONDS); past it, the check stops and says so.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, AsyncIterator, Callable

from google.adk.agents import BaseAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from . import agent as loan_agent
from . import extract, settings
from .settings import LoanLensError

APP = "loanlens"
LLM_AGENTS = ("reader", "reader_b", "rate_search", "rate_record", "calc_a", "calc_b", "explainer")

# Replaced by the fake server and the tests (which choose their stand-in model by the documents given).
make_agent: Callable[[list[extract.Document]], BaseAgent] = lambda documents: loan_agent.build_root_agent()


def _value(cell: Any) -> Any:
    return cell.get("value") if isinstance(cell, dict) else None


def _printed_row(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": row.get("n"), "kind": row.get("kind") or "instalment"}
    for key in ("description", "due_date", "rate_pct", "interest", "principal", "closing_balance"):
        out[key] = _value(row.get(key))
    return out


def _printed_charge(charge: dict[str, Any]) -> dict[str, Any]:
    return {"k": charge.get("k"), "date": _value(charge.get("date")),
            "description": _value(charge.get("description")), "amount": _value(charge.get("amount"))}


def _read_view(data: dict[str, Any], consistency: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "loan_terms": data["loan_terms"], "notices": data["notices"],
        "instalments": len(data["instalments"]), "unreadable": data.get("unreadable", []),
        "text_layer": data["text_layer"], "numbered_by_app": bool(data.get("numbered_by_app")),
        # the statement as printed, for the screen only: the calculations never receive these
        "statement": [_printed_row(r) for r in data["instalments"]],
        "charges": [_printed_charge(c) for c in data.get("charges") or []],
        # rows where the statement does not add up on its own figures (code; see consistency.py)
        "consistency": consistency,
        # for photos and scans: the figures two independent readings disagree on
        "second_reading": data.get("second_reading"),
    }


async def run(documents: list[extract.Document], language: str) -> AsyncIterator[dict[str, Any]]:
    service = InMemorySessionService()
    runner = Runner(app_name=APP, agent=make_agent(documents), session_service=service)
    session = await service.create_session(app_name=APP, user_id="borrower", session_id=uuid.uuid4().hex,
                                           state={"language": language})

    usage: dict[str, Any] = {}
    started = {"reader": time.monotonic()}
    finished: dict[str, float] = {}
    stage = "read"

    def calls() -> list[dict[str, Any]]:
        """Every model call, for the server's record (the screen does not show it)."""
        out = []
        for name in LLM_AGENTS:
            if name not in usage:
                continue
            u, model = usage[name]
            begin = started.get(name)
            seconds = round(finished.get(name, time.monotonic()) - begin, 1) if begin else None
            out.append({"job": name, "model": model, "seconds": seconds,
                        "input_tokens": u.prompt_token_count, "output_tokens": u.candidates_token_count,
                        "thought_tokens": u.thoughts_token_count})
        return out

    yield {"stage": "read", "status": "running"}
    try:
        async with asyncio.timeout(settings.CHECK_SECONDS):
            async for ev in runner.run_async(user_id="borrower", session_id=session.id,
                                             new_message=loan_agent.message(documents)):
                now = time.monotonic()
                if ev.author in LLM_AGENTS:
                    started.setdefault(ev.author, now)
                    finished[ev.author] = now
                    if ev.usage_metadata:
                        usage[ev.author] = (ev.usage_metadata, ev.model_version or settings.MODEL)
                delta = ev.actions.state_delta if ev.actions else {}
                if ev.author == "read_check" and delta.get("read_retried"):
                    yield {"stage": "read", "status": "running", "retry": True}
                elif ev.author == "prepare":
                    yield {"stage": "read", "status": "done", "data": _read_view(delta["read"], delta.get("consistency", []))}
                    started["rate_search"] = now
                    stage = "rates"
                    yield {"stage": "rates", "status": "running"}
                elif ev.author == "rates":
                    yield {"stage": "rates", "status": "done", "data": delta["rates"]}
                    started["calc_a"] = started["calc_b"] = now
                    stage = "calculate"
                    yield {"stage": "calculate", "status": "running"}
                elif ev.author == "compare":
                    yield {"stage": "calculate", "status": "done", "data": {"calculations": delta["calculations"]}}
                    yield {"stage": "compare", "status": "done", "data": delta["comparison"]}
                    started["explainer"] = now
                    stage = "explain"
                    yield {"stage": "explain", "status": "running"}
                elif ev.author == "explainer" and ev.is_final_response() and ev.content and ev.content.parts:
                    text = "".join(p.text or "" for p in ev.content.parts if not p.thought)
                    yield {"stage": "explain", "status": "done", "data": settings.parse_json(text, "explain")}
        yield {"stage": "done", "status": "done", "data": {"calls": calls()}}
    except TimeoutError:
        yield {"stage": "error", "status": "error", "failed": stage, "timeout": True, "data": {"calls": calls()},
               "message": f"The check took longer than {settings.CHECK_SECONDS} seconds and was stopped."}
    except LoanLensError as exc:
        yield {"stage": "error", "status": "error", "message": str(exc), "failed": stage, "data": {"calls": calls()}}
    except Exception as exc:  # a model or network failure: say it, never hide it
        yield {"stage": "error", "status": "error", "message": f"{stage}: {type(exc).__name__}: {exc}",
               "failed": stage, "data": {"calls": calls()}}
