from __future__ import annotations

import asyncio
import json
import os
from decimal import Decimal
from types import SimpleNamespace

import pytest
from google.genai import types

import fake_gemini
from loanlens import agent, calculate, compare, extract, pipeline, rates
from loanlens.money import parse_amount, rupees
from loanlens.settings import LoanLensError

md = fake_gemini.md
DEMO = os.path.join(fake_gemini.ROOT, "demo")


def docs(sample: str = "home") -> list[extract.Document]:
    s = md.SAMPLES[sample]
    out = []
    for name in (s.kfs_file, s.statement_file):
        with open(os.path.join(DEMO, name), "rb") as fh:
            out.append(extract.Document(name, "application/pdf", fh.read()))
    return out


def overcharge(sample: str) -> Decimal:
    s = md.SAMPLES[sample]
    return sum((w["interest"] - r["interest"] for r, w in zip(md.schedule(s, True), md.schedule(s, False))), Decimal("0"))


# ---------------------------------------------------------------- the pieces

@pytest.mark.parametrize("text,expected", [
    ("Rs. 30,00,000.00", Decimal("3000000.00")),
    ("₹ 26,992", Decimal("26992")),
    ("9.00 %", Decimal("9.00")),
    ("8.50% p.a.", Decimal("8.50")),
    ("(1,250.50)", Decimal("-1250.50")),
    ("about five", None),
    ("", None),
    (None, None),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


def test_rupees_indian_grouping():
    assert rupees(Decimal("2953533.23")) == "29,53,533.23"
    assert rupees(Decimal("6271.285")) == "6,271.29"
    assert rupees(Decimal("512")) == "512.00"


def test_the_samples_carry_the_planted_errors():
    home_right, home_wrong = md.schedule(md.HOME, True), md.schedule(md.HOME, False)
    assert [r["rate"] for r in home_right] == [Decimal(x) for x in
                                              ("9.25", "9.25", "9.00", "9.00", "8.75", "8.75", "8.25", "8.25", "8.25", "8.25", "8.25")]
    assert all(w["rate"] == Decimal("9.25") for w in home_wrong)  # the cuts were never passed on
    pr, pw = md.schedule(md.PERSONAL, True), md.schedule(md.PERSONAL, False)
    assert all(w["interest"] > r["interest"] for r, w in zip(pr, pw))  # a 360-day year every month
    assert [c.allowed for c in md.PERSONAL.charges] == [md.FEE_WITH_GST, Decimal("0.00"), Decimal("0.00")]


def test_calculation_input_leaves_out_the_bank_figures():
    read = fake_gemini.read_reply("personal")
    extract.number_rows(read)
    data = extract.calculation_input(read)
    text = json.dumps(data)
    for figure in extract.bank_figures(read):
        assert figure not in text
    assert set(data["instalments"][0]) == {"n", "kind", "description", "due_date", "paid_on", "amount_paid"}
    assert data["charges"][1] == {"k": 2, "date": "10-Apr-2025", "description": "Processing fee (incl. GST)"}
    assert "11,800.00" in extract.bank_figures(read)  # what the bank charged is withheld too


def test_figures_come_from_the_last_good_run_only():
    runs = [calculate.CodeRun("a", '{"instalments": [{"n": 1}]}', is_error=False),
            calculate.CodeRun("b", '{"instalments": [{"n": 2}]}', is_error=True)]
    obj, run = calculate.figures_from_runs(runs)
    assert run.code == "a" and obj["instalments"][0]["n"] == 1
    assert calculate.figures_from_runs([calculate.CodeRun("c", "no json here", False)]) is None
    with pytest.raises(LoanLensError, match="ran no program"):
        calculate.build("A", "m", [], "")


def test_compare_statuses():
    inst = [{"n": 1, "due_date": {"value": "05-Jul-2026"}, "interest": {"value": "22,329.00"},
             "principal": {"value": "4,663.00"}, "closing_balance": {"value": "29,72,537.57"}}]
    a = {1: {"interest": "21088.50", "principal": "4663.00", "closing_balance": "2972537.57"}}
    b = {1: {"interest": "21088.50", "principal": "4663.01", "closing_balance": "2972537.57"}}
    row = compare.compare(inst, a, b)[0]
    assert row.cells["interest"].status == compare.DIFFERENCE
    assert row.cells["interest"].gap == Decimal("1240.50")
    assert row.cells["principal"].status == compare.MATCH  # within one paisa
    assert "rate_pct" not in row.cells  # not printed on this statement
    b[1]["closing_balance"] = "1.00"
    row = compare.compare(inst, a, b)[0]
    assert row.cells["closing_balance"].status == compare.UNCONFIRMED


def test_values_are_checked_against_the_text_layer():
    data = extract.verify(fake_gemini.read_reply("home"), docs("home"))
    found = {t["name"]: t["found_in_file"] for t in data["loan_terms"]}
    assert found["Sanctioned loan amount"] is True
    assert found["Invented term"] is False
    assert data["instalments"][-1]["closing_balance"]["found_in_file"] is True


def test_the_guard_refuses_files_and_bank_figures():
    ctx = SimpleNamespace(state={"bank_figures": ["22,329.00"]})
    ok = SimpleNamespace(contents=[types.Content(role="user", parts=[types.Part(text='{"n": 6}')])])
    assert agent.guard_calculation_input(ctx, ok) is None
    leak = SimpleNamespace(contents=[types.Content(role="user", parts=[types.Part(text="interest 22,329.00")])])
    with pytest.raises(LoanLensError, match="bank's figures"):
        agent.guard_calculation_input(ctx, leak)
    pdf = SimpleNamespace(contents=[types.Content(role="user", parts=[
        types.Part.from_bytes(data=b"%PDF", mime_type="application/pdf")])])
    with pytest.raises(LoanLensError, match="document"):
        agent.guard_calculation_input(ctx, pdf)


def test_published_rates_are_used_only_with_sources_and_clean_values():
    record = fake_gemini.rate_record("home")
    used = rates.settle(record, [{"title": "rbi.org.in", "uri": "https://rbi.org.in/x"}])
    assert used["used"] and [c["new_rate"] for c in used["changes"]] == ["6.25", "6.00", "5.50"]
    assert rates.for_calculation(used)["benchmark"] == "RBI policy repo rate"
    unsourced = rates.settle(record, [])
    assert not unsourced["used"] and "couldn’t confirm" in unsourced["reason"]
    assert rates.for_calculation(unsourced) is None
    bad = dict(record, changes=record["changes"] + [{"announced_on": "June 2025", "new_rate": "5.5"}])
    assert not rates.settle(bad, [{"title": "x", "uri": "u"}])["used"]
    assert not rates.settle(fake_gemini.rate_record("personal"), [])["applies"]


# ---------------------------------------------------------------- the whole agent, with the fake model

def run_agent(monkeypatch, fake: fake_gemini.FakeLlm, sample: str = "home") -> dict[str, dict]:
    monkeypatch.setattr(pipeline, "make_agent", lambda documents: agent.build_root_agent(fake, fake))

    async def collect():
        return [e async for e in pipeline.run(docs(sample), "Hindi")]

    return {e["stage"]: e for e in asyncio.run(collect()) if e["status"] != "running"}


def test_the_agent_finds_the_unannounced_rate_cuts(monkeypatch):
    events = run_agent(monkeypatch, fake_gemini.FakeLlm(sample="home"))
    assert "error" not in events, events.get("error")
    r = events["rates"]["data"]
    assert r["applies"] and r["used"] and r["sources"][0]["uri"] == "https://rbi.org.in/x"
    s = events["compare"]["data"]["summary"]
    assert s["verdict"] == "differences" and s["interest_direction"] == "over"
    assert s["rows_with_difference"] == list(range(3, 12))  # from the March instalment
    assert s["extra_interest"] == rupees(overcharge("home"))
    assert s["total_over"] == rupees(overcharge("home")) and s["charges_over"] == "0.00"
    assert [c["job"] for c in events["done"]["data"]["calls"]] == ["reader", "rate_search", "rate_record",
                                                                  "calc_a", "calc_b", "explainer"]
    shown = events["read"]["data"]["statement"]
    assert len(shown) == 11 and shown[0]["interest"] == md.inr(md.schedule(md.HOME, False)[0]["interest"])


def test_the_agent_finds_the_day_count_and_the_charges(monkeypatch):
    events = run_agent(monkeypatch, fake_gemini.FakeLlm(sample="personal"), "personal")
    assert "error" not in events, events.get("error")
    assert not events["rates"]["data"]["applies"]
    s = events["compare"]["data"]["summary"]
    assert s["rows_with_difference"] == list(range(1, 9))
    assert s["charges_with_difference"] == [2, 3]
    assert s["charges_over"] == "12,390.00"
    assert s["total_over"] == rupees(overcharge("personal") + Decimal("12390.00"))
    charges = events["compare"]["data"]["charges"]
    assert [c["status"] for c in charges] == ["match", "difference", "difference"]
    assert charges[1]["allowed"] == "0.00" and "once" in charges[1]["reason"]
    assert len(events["read"]["data"]["charges"]) == 3


def test_what_each_agent_was_shown(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home")
    run_agent(monkeypatch, fake)
    read = fake_gemini.read_reply("home")
    banned = extract.bank_figures(read)
    assert fake_gemini.request_has_files(fake.requests["reader"][0])
    for job in ("rate_search", "calc_a", "calc_b"):
        req = fake.requests[job][0]
        text = fake_gemini.request_text(req)
        assert not fake_gemini.request_has_files(req)
        assert not any(b in text for b in banned)
        assert "05-Mar-2025" in text  # it does get the instalments' dates
    for job in ("calc_a", "calc_b"):
        text = fake_gemini.request_text(fake.requests[job][0])
        assert '"RBI policy repo rate"' in text and '"2025-06-06"' in text  # the published history, sourced
        assert "Worked out each instalment" not in text  # never the other calculation's work
    explainer = fake.requests["explainer"][0]
    assert not fake_gemini.request_has_files(explainer)
    assert rupees(overcharge("home")) in fake_gemini.request_text(explainer)
    system = fake_gemini._system(explainer)
    assert "next steps in Hindi" in system and "Write the letter in English." in system


def test_an_unsourced_search_is_not_used(monkeypatch):
    fake = fake_gemini.FakeLlm(sample="home", searched=False)
    events = run_agent(monkeypatch, fake)
    assert events["rates"]["data"]["applies"] and not events["rates"]["data"]["used"]
    assert '"public_benchmark": null' in fake_gemini.request_text(fake.requests["calc_a"][0])


def test_a_disagreement_between_calculations_is_not_settled(monkeypatch):
    events = run_agent(monkeypatch, fake_gemini.FakeLlm(sample="home", disagree_on=7))
    row7 = events["compare"]["data"]["rows"][6]["cells"]["interest"]
    assert row7["status"] == "unconfirmed" and row7["ours"] is None
    assert row7["first"] != row7["second"]
    summary = events["compare"]["data"]["summary"]
    assert summary["counts"]["unconfirmed"] == 1
    right, wrong = md.schedule(md.HOME, True), md.schedule(md.HOME, False)
    expected = sum((w["interest"] - r["interest"] for r, w in zip(right, wrong) if r["n"] != 7), Decimal("0"))
    assert summary["extra_interest"] == rupees(expected)  # row 7's interest is left out, not settled


def test_a_failed_model_call_is_reported_not_hidden(monkeypatch):
    class Broken(fake_gemini.FakeLlm):
        async def generate_content_async(self, llm_request, stream=False):
            raise RuntimeError("quota exceeded")
            yield  # pragma: no cover

    events = run_agent(monkeypatch, Broken())
    assert "quota exceeded" in events["error"]["message"]
    assert events["error"]["failed"] == "read"
