"""Ledgers and part-prepayments, the reading retry, the second reading of photos, the time limit."""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal

import fake_gemini
from loanlens import agent, compare, consistency, extract, pipeline, settings
from loanlens.money import rupees

md = fake_gemini.md
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64  # a stand-in photo: no text of its own


def _docs(sample: str, photo: bool = False) -> list[extract.Document]:
    s = md.SAMPLES[sample]
    out = []
    for name in (s.kfs_file, s.statement_file):
        if photo and name == s.statement_file:
            out.append(extract.Document(name.replace(".pdf", ".png"), "image/png", PNG))
            continue
        with open(os.path.join(fake_gemini.ROOT, "demo", name), "rb") as fh:
            out.append(extract.Document(name, "application/pdf", fh.read()))
    return out


def _run(monkeypatch, fake, sample="home", photo=False):
    monkeypatch.setattr(pipeline, "make_agent", lambda documents: agent.build_root_agent(fake, fake))

    async def collect():
        return [e async for e in pipeline.run(_docs(sample, photo), "Tamil")]

    events = asyncio.run(collect())
    return {e["stage"]: e for e in events if e["status"] != "running"}, events


def _overcharge(sample: str) -> Decimal:
    s = md.SAMPLES[sample]
    right, wrong = md.schedule(s, True), md.schedule(s, False)
    return sum((w["interest"] - r["interest"] for r, w in zip(right, wrong)), Decimal("0"))


# ---------------------------------------------------------------- the car loan: a ledger with a prepayment

def test_the_car_sample_carries_a_late_applied_prepayment():
    right, wrong = md.schedule(md.CAR, True), md.schedule(md.CAR, False)
    assert [r["kind"] for r in right].count("prepayment") == 1
    differing = [r["n"] for r, w in zip(right, wrong) if r["interest"] != w["interest"]]
    assert differing[0] == 6  # the June instalment, the first after the 20 May prepayment
    assert _overcharge("car") > 0


def test_a_ledger_is_compared_on_what_it_prints(monkeypatch):
    events, _ = _run(monkeypatch, fake_gemini.FakeLlm(sample="car"), "car")
    assert "error" not in events, events.get("error")
    data = events["compare"]["data"]
    rows = {r["n"]: r for r in data["rows"]}
    assert all("principal" not in r["cells"] for r in data["rows"])  # a ledger prints no principal
    prepay = next(r for r in data["rows"] if r["kind"] == "prepayment")
    assert set(prepay["cells"]) == {"closing_balance"}  # it prints only the balance after it
    assert rows[6]["cells"]["interest"]["status"] == "difference"
    s = data["summary"]
    assert s["total_over"] == rupees(_overcharge("car"))
    assert s["rows_with_difference"][0] == 6
    assert events["read"]["data"]["numbered_by_app"]  # the ledger prints no numbers
    assert events["read"]["data"]["consistency"] == []  # the ledger adds up on its own figures


def test_a_ledger_balance_that_does_not_follow_is_caught():
    read = fake_gemini.read_reply("car")
    extract.number_rows(read)
    read["instalments"][2]["closing_balance"]["value"] = "7,78,707.53 Dr"
    issues = consistency.check(read)
    assert issues and issues[0]["n"] == 3 and "+ interest" in issues[0]["says"]


# ---------------------------------------------------------------- reading again when nothing was read

def test_an_empty_reading_is_read_once_more(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home", empty_first_read=True)
    events, stream = _run(monkeypatch, fake)
    assert "error" not in events, events.get("error")
    assert fake.reads == 2 and any(e.get("retry") for e in stream)
    assert events["compare"]["data"]["summary"]["total_over"] == rupees(_overcharge("home"))


def test_a_reading_is_not_repeated_when_rows_were_read(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home")
    _run(monkeypatch, fake)
    assert fake.reads == 1


# ---------------------------------------------------------------- photos and scans: read twice

def test_files_with_their_own_text_are_read_once(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home")
    events, _ = _run(monkeypatch, fake)
    assert "reader_b" not in fake.requests
    assert events["read"]["data"]["second_reading"] is None


def test_a_photo_is_read_twice_independently_and_at_high_resolution(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home")
    events, _ = _run(monkeypatch, fake, photo=True)
    assert "error" not in events, events.get("error")
    second = fake.requests["reader_b"][0]
    assert fake_gemini.request_has_files(second)
    assert '"loan_terms"' not in fake_gemini.request_text(second)  # never shown the first reading
    image = next(p for c in second.contents for p in c.parts if p.inline_data and p.inline_data.mime_type == "image/png")
    assert image.media_resolution and "HIGH" in str(image.media_resolution.level)
    assert events["read"]["data"]["second_reading"] == {"matched": True, "disputes": []}


def test_figures_read_two_ways_are_shown_and_not_used(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home", second_differs_row=4)
    events, _ = _run(monkeypatch, fake, photo=True)
    disputes = events["read"]["data"]["second_reading"]["disputes"]
    assert disputes == [{"where": "Instalment 4", "figure": "interest",
                         "first": md.inr(md.schedule(md.HOME, False)[3]["interest"]), "second": "1,234.56"}]
    row4 = events["compare"]["data"]["rows"][3]["cells"]["interest"]
    assert row4["status"] == "unreadable"  # neither value is compared as if it were known
    assert "1,234.56" not in fake_gemini.request_text(fake.requests["calc_a"][0])
    assert "read_two_different_ways" in fake_gemini.request_text(fake.requests["explainer"][0])


def test_values_read_from_a_photo_are_never_marked_not_found():
    docs = _docs("home", photo=True)
    read = fake_gemini.read_reply("home")
    read["loan_terms"].append({"name": "Opening principal", "value": "Rs. 50,00,000.00", "page": 1,
                               "document": docs[1].name})
    extract.verify(read, docs)
    found = {t["name"]: t["found_in_file"] for t in read["loan_terms"]}
    assert found["Opening principal"] is None  # from the photo: compare by eye
    assert found["Sanctioned loan amount"] is True  # from the PDF: found in its text
    assert read["instalments"][0]["interest"]["found_in_file"] is None
    assert read["text_layer"] is False


def test_reconcile_says_when_the_readings_found_different_rows():
    first, second = fake_gemini.read_reply("home"), fake_gemini.read_reply("home")
    second["instalments"].pop()
    assert extract.reconcile(first, second)["second_reading"]["matched"] is False


# ---------------------------------------------------------------- the time limit

def test_a_check_past_its_time_limit_is_stopped_and_said(monkeypatch):
    monkeypatch.setattr(settings, "CHECK_SECONDS", 1)
    events, _ = _run(monkeypatch, fake_gemini.FakeLlm(sample="home", delay=0.6))
    assert events["error"]["timeout"] and "longer than 1 seconds" in events["error"]["message"]


def test_compare_skips_columns_a_statement_does_not_print():
    inst = [{"n": 1, "kind": "instalment", "due_date": {"value": "15-Feb-2025"}, "interest": {"value": "6,454.79"},
             "closing_balance": {"value": "7,89,653.79 Dr"}}]
    ours = {1: {"interest": "6454.79", "principal": "10346.21", "closing_balance": "789653.79", "rate_pct": "9.50"}}
    row = compare.compare(inst, ours, ours)[0]
    assert set(row.cells) == {"interest", "closing_balance"}
    assert all(c.status == compare.MATCH for c in row.cells.values())
