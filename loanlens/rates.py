"""Published benchmark rates, found with Google Search.

A floating-rate loan follows a published benchmark (in India usually the RBI policy repo rate). A bank that
does not pass a change on, and prints no notice, can only be caught by checking the published history.

Two agents do it, because ADK on the Gemini API does not combine a search tool with a JSON schema in one
agent: `rate_search` searches (Google Search) and writes a short note; `rate_record` turns the note into
data. Code then keeps the history only when the search really ran and returned sources; otherwise it is not
used, and the screen says so. The values found are shown with their sources: they come from published pages
read by a model, which is said with the result.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .money import parse_amount

SEARCH_SYSTEM = """You check whether a loan's interest rate is tied to a published benchmark rate and, if it
is, find that benchmark's published history with Google Search.
The message holds the loan's terms and its instalment dates.
- If the terms do not tie the rate to a published benchmark (for example a fixed rate), reply only:
  NOT APPLICABLE: <one sentence saying why>. Do not search.
- Otherwise search, preferring the publisher's own website (for the RBI policy repo rate: rbi.org.in), and
  report the benchmark's name, its value in force three months before the first instalment date, and every
  change announced from then until the last instalment date, each with its announcement date and new value.
Report only what the sources say; never fill a gap from memory."""

RECORD_SYSTEM = """Turn the research note in the message into JSON. Copy only what the note states: never add,
correct or guess a value. If the note says NOT APPLICABLE, set "applies" to false and give its reason. Write
dates as YYYY-MM-DD and rates as plain numbers in percent (for example "6.25")."""

RECORD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "applies": {"type": "boolean"},
        "reason": {"type": "string"},
        "benchmark": {"type": "string"},
        "value_at_start": {
            "type": "object",
            "properties": {"date": {"type": "string"}, "rate": {"type": "string"}},
        },
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"announced_on": {"type": "string"}, "new_rate": {"type": "string"}},
                "required": ["announced_on", "new_rate"],
            },
        },
    },
    "required": ["applies", "reason", "changes"],
}


def _iso(value: Any) -> str | None:
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        return None


def _rate(value: Any) -> str | None:
    r = parse_amount(value)
    return f"{r:.2f}" if r is not None and 0 <= r < 100 else None


def sources_from(events: list[Any], author: str = "rate_search") -> tuple[list[dict[str, str]], list[str]]:
    """The web pages the search returned (title, link) and the queries it ran, from the events' grounding."""
    seen: dict[str, dict[str, str]] = {}
    queries: list[str] = []
    for ev in events:
        if getattr(ev, "author", None) != author or not getattr(ev, "grounding_metadata", None):
            continue
        g = ev.grounding_metadata
        queries += list(g.web_search_queries or [])
        for chunk in g.grounding_chunks or []:
            web = getattr(chunk, "web", None)
            if web and web.uri and web.uri not in seen:
                seen[web.uri] = {"title": web.title or web.domain or "source", "uri": web.uri}
    return list(seen.values())[:8], queries


def settle(record: dict[str, Any], sources: list[dict[str, str]]) -> dict[str, Any]:
    """Decide what the calculations may use, and what the screen shows.

    The history is used only when the loan follows a benchmark, the search returned sources, and every
    value is a real date and rate. Anything else is reported and not used: never defaulted.
    """
    view: dict[str, Any] = {"applies": bool(record.get("applies")), "benchmark": record.get("benchmark") or "",
                            "reason": record.get("reason") or "", "sources": sources, "used": False}
    if not view["applies"]:
        return view
    start = record.get("value_at_start") or {}
    changes, dropped = [], 0
    for c in record.get("changes") or []:
        when, rate = _iso(c.get("announced_on")), _rate(c.get("new_rate"))
        if when and rate:
            changes.append({"announced_on": when, "new_rate": rate})
        else:
            dropped += 1
    changes.sort(key=lambda c: c["announced_on"])
    view.update(value_at_start={"date": _iso(start.get("date")), "rate": _rate(start.get("rate"))}, changes=changes)
    if not sources:
        view["reason"] = "We couldn’t confirm the published rates with a search, so they were not used."
    elif dropped:
        view["reason"] = f"{dropped} published change(s) could not be read clearly, so the history was not used."
    else:
        view["used"] = True
    return view


def for_calculation(view: dict[str, Any]) -> dict[str, Any] | None:
    """The published history as the calculations receive it, or None when it is not to be used."""
    if not view.get("used"):
        return None
    return {
        "benchmark": view["benchmark"],
        "value_at_start": view["value_at_start"],
        "changes": view["changes"],
        "note": "Published values found with Google Search. Apply them exactly as the loan terms' reset rule "
                "says, whether or not the statement printed a notice.",
    }
