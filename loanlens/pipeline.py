"""Runs the ADK agent for one check and turns its events into progress for the screen."""

from __future__ import annotations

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
LLM_AGENTS = ("reader", "calc_a", "calc_b", "explainer")

# Replaced by the fake server and the tests.
make_agent: Callable[[], BaseAgent] = loan_agent.build_root_agent


def _printed_row(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": row.get("n")}
    for key in ("due_date", "rate_pct", "interest", "principal", "closing_balance"):
        cell = row.get(key)
        out[key] = cell.get("value") if isinstance(cell, dict) else None
    return out


async def run(documents: list[extract.Document], language: str) -> AsyncIterator[dict[str, Any]]:
    service = InMemorySessionService()
    runner = Runner(app_name=APP, agent=make_agent(), session_service=service)
    session = await service.create_session(app_name=APP, user_id="borrower", session_id=uuid.uuid4().hex,
                                           state={"language": language})

    usage: dict[str, Any] = {}
    started = {"reader": time.monotonic()}
    finished: dict[str, float] = {}
    stage = "read"

    def calls() -> list[dict[str, Any]]:
        out = []
        for name in LLM_AGENTS:
            if name not in usage:
                continue
            u, model = usage[name]
            begin = started.get(name) or started.get("calc_a")
            seconds = round(finished.get(name, time.monotonic()) - begin, 1) if begin else None
            out.append({"job": name, "model": model, "seconds": seconds,
                        "input_tokens": u.prompt_token_count, "output_tokens": u.candidates_token_count,
                        "thought_tokens": u.thoughts_token_count})
        return out

    yield {"stage": "read", "status": "running", "message": f"The reader agent is reading {len(documents)} document(s)"}
    try:
        async for ev in runner.run_async(user_id="borrower", session_id=session.id,
                                         new_message=loan_agent.message(documents)):
            now = time.monotonic()
            if ev.author in LLM_AGENTS:
                finished[ev.author] = now
                if ev.usage_metadata:
                    usage[ev.author] = (ev.usage_metadata, ev.model_version or settings.MODEL)
            delta = ev.actions.state_delta if ev.actions else {}
            if ev.author == "prepare":
                data = delta["read"]
                yield {"stage": "read", "status": "done", "data": {
                    "loan_terms": data["loan_terms"], "notices": data["notices"],
                    "instalments": len(data["instalments"]), "unreadable": data.get("unreadable", []),
                    "text_layer": data["text_layer"],
                    # the statement as printed, for the screen only: the calculations never receive these
                    "statement": [_printed_row(r) for r in data["instalments"]]}}
                started["calc_a"] = started["calc_b"] = now
                stage = "calculate"
                yield {"stage": "calculate", "status": "running",
                       "message": "Two agents, in parallel, are writing and running their own programs"}
            elif ev.author == "compare":
                yield {"stage": "calculate", "status": "done", "data": {"calculations": delta["calculations"]}}
                yield {"stage": "compare", "status": "done", "data": delta["comparison"]}
                started["explainer"] = now
                stage = "explain"
                yield {"stage": "explain", "status": "running",
                       "message": f"The explainer agent is writing in {language}"}
            elif ev.author == "explainer" and ev.is_final_response() and ev.content and ev.content.parts:
                text = "".join(p.text or "" for p in ev.content.parts if not p.thought)
                yield {"stage": "explain", "status": "done", "data": settings.parse_json(text, "explain")}
        yield {"stage": "done", "status": "done", "data": {"calls": calls()}}
    except LoanLensError as exc:
        yield {"stage": "error", "status": "error", "message": str(exc), "failed": stage, "data": {"calls": calls()}}
    except Exception as exc:  # a model or network failure: say it, never hide it
        yield {"stage": "error", "status": "error", "message": f"{stage}: {type(exc).__name__}: {exc}",
               "failed": stage, "data": {"calls": calls()}}
