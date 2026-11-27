from __future__ import annotations

import asyncio
import json
import os
from decimal import Decimal
from types import SimpleNamespace

import pytest
from google.genai import types

import fake_gemini
from loanlens import agent, calculate, compare, extract, pipeline
from loanlens.money import parse_amount, rupees
from loanlens.settings import LoanLensError

DEMO = os.path.join(fake_gemini.ROOT, "demo")


def demo_docs() -> list[extract.Document]:
    docs = []
    for name in ("key_fact_statement.pdf", "loan_statement.pdf"):
        with open(os.path.join(DEMO, name), "rb") as fh:
            docs.append(extract.Document(name, "application/pdf", fh.read()))
    return docs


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


def test_the_demo_has_one_planted_error():
    md = fake_gemini.md
    right, wrong = md.schedule(True), md.schedule(False)
    assert [r["interest"] for r in right[:5]] == [w["interest"] for w in wrong[:5]]
    assert all(w["interest"] > r["interest"] for r, w in zip(right[5:], wrong[5:]))


def test_calculation_input_leaves_out_the_bank_figures():
    data = extract.calculation_input(fake_gemini.read_reply())
    text = json.dumps(data)
    for figure in extract.bank_figures(fake_gemini.read_reply()):
        assert figure not in text
    assert set(data["instalments"][0]) == {"n", "due_date", "paid_on", "amount_paid"}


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
    data = extract.verify(fake_gemini.read_reply(), demo_docs())
    found = {t["name"]: t["found_in_file"] for t in data["loan_terms"]}
    assert found["Sanctioned loan amount"] is True
    assert found["Invented term"] is False
    assert data["instalments"][9]["closing_balance"]["found_in_file"] is True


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


def run_agent(monkeypatch, fake: fake_gemini.FakeLlm) -> dict[str, dict]:
    monkeypatch.setattr(pipeline, "make_agent", lambda: agent.build_root_agent(fake, fake))

    async def collect():
        return [e async for e in pipeline.run(demo_docs(), "Hindi")]

    return {e["stage"]: e for e in asyncio.run(collect()) if e["status"] != "running"}


def test_the_agent_finds_the_missed_rate_cut(monkeypatch):
    fake = fake_gemini.FakeLlm()
    events = run_agent(monkeypatch, fake)
    assert "error" not in events, events.get("error")
    s = events["compare"]["data"]["summary"]
    assert s["verdict"] == "differences"
    assert s["rows_with_difference"] == [6, 7, 8, 9, 10]
    assert s["first_difference_date"] == "05-Jul-2026"
    assert s["extra_interest"] == "6,271.29"
    assert s["balance_gap"] == "6,271.29"
    assert events["explain"]["data"]["headline"]
    shown = events["read"]["data"]["statement"]
    assert len(shown) == 10 and shown[5]["interest"] == "22,329.00"  # the bank's row, for the screen only
    assert [c["job"] for c in events["done"]["data"]["calls"]] == ["reader", "calc_a", "calc_b", "explainer"]
    calcs = events["calculate"]["data"]["calculations"]
    assert calcs[0]["code"].startswith("# the program") and calcs[0]["runs"] == 2


def test_what_each_agent_was_shown(monkeypatch):
    fake = fake_gemini.FakeLlm()
    run_agent(monkeypatch, fake)
    banned = extract.bank_figures(fake_gemini.read_reply())
    assert fake_gemini.request_has_files(fake.requests["reader"][0])
    for job in ("calc_a", "calc_b"):
        req = fake.requests[job][0]
        text = fake_gemini.request_text(req)
        assert not fake_gemini.request_has_files(req)
        assert not any(b in text for b in banned)
        assert "05-Jul-2026" in text  # it does get the instalments' dates
        assert "Monthly reducing balance" not in text  # never the other calculation's work
    explainer = fake.requests["explainer"][0]
    assert not fake_gemini.request_has_files(explainer)
    assert "6,271.29" in fake_gemini.request_text(explainer)
    assert "Write in Hindi." in fake_gemini._system(explainer)


def test_a_disagreement_between_calculations_is_not_settled(monkeypatch):
    events = run_agent(monkeypatch, fake_gemini.FakeLlm(disagree_on=7))
    row7 = events["compare"]["data"]["rows"][6]["cells"]["interest"]
    assert row7["status"] == "unconfirmed" and row7["ours"] is None
    assert row7["first"] != row7["second"]
    summary = events["compare"]["data"]["summary"]
    assert summary["counts"]["unconfirmed"] == 1
    md = fake_gemini.md
    right, wrong = md.schedule(True), md.schedule(False)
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
