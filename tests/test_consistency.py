"""The statement's own arithmetic, and the balance card that must never say ₹0.00 when it doesn't know."""

from __future__ import annotations

import asyncio
import os

import fake_gemini
from loanlens import agent, compare, consistency, extract, pipeline

md = fake_gemini.md


def test_a_consistent_statement_has_no_issues():
    for sample in ("home", "personal"):
        assert consistency.check(fake_gemini.read_reply(sample)) == []


def test_a_balance_that_does_not_follow_is_reported_on_both_rows_it_touches():
    read = fake_gemini.read_reply("home")
    read["instalments"][4]["closing_balance"]["value"] = "49,99,999.00"
    issues = consistency.check(read)
    assert [(i["n"], i["kind"]) for i in issues] == [(5, "balance"), (6, "balance")]
    assert "but the balance shown is 49,99,999.00" in issues[0]["says"]


def test_a_payment_that_does_not_add_up_is_reported():
    read = fake_gemini.read_reply("personal")
    read["instalments"][2]["amount_paid"]["value"] = "17,000.00"
    issues = consistency.check(read)
    assert [(i["n"], i["kind"]) for i in issues] == [(3, "payment")]


def test_figures_printed_in_the_file_make_it_the_statements_inconsistency_not_a_misread():
    read = fake_gemini.read_reply("home")
    read["instalments"][0]["closing_balance"]["value"] = "1.00"
    for row in read["instalments"]:
        for cell in row.values():
            if isinstance(cell, dict):
                cell["found_in_file"] = True
    read["statement_opening_balance"]["found_in_file"] = True
    assert all(i["verified"] for i in consistency.check(read))
    read["instalments"][0]["closing_balance"]["found_in_file"] = None  # a photo: nothing to check against
    assert not consistency.check(read)[0]["verified"]


def test_the_last_balance_status_is_reported_as_it_is():
    inst = [{"n": 1, "due_date": {"value": "05-Jul-2026"}, "interest": {"value": "100.00"},
             "principal": {"value": "900.00"}, "closing_balance": {"value": "9,100.00"}}]
    same = {1: {"interest": "100.00", "principal": "900.00", "closing_balance": "9100.00"}}
    other = {1: {"interest": "100.00", "principal": "900.00", "closing_balance": "9000.00"}}
    s = compare.summary(compare.compare(inst, same, other))
    assert s["balance_status"] == compare.UNCONFIRMED and s["balance_gap"] is None
    inst[0]["closing_balance"]["value"] = "illegible"
    assert compare.summary(compare.compare(inst, same, same))["balance_status"] == compare.UNREADABLE
    inst[0]["closing_balance"]["value"] = "9,100.00"
    assert compare.summary(compare.compare(inst, same, same))["balance_status"] == compare.MATCH


def _run(fake, sample="home"):
    s = md.SAMPLES[sample]
    docs = []
    for name in (s.kfs_file, s.statement_file):
        with open(os.path.join(fake_gemini.ROOT, "demo", name), "rb") as fh:
            docs.append(extract.Document(name, "application/pdf", fh.read()))
    pipeline.make_agent = lambda documents: agent.build_root_agent(fake, fake)

    async def collect():
        return [e async for e in pipeline.run(docs, "English")]

    return {e["stage"]: e for e in asyncio.run(collect()) if e["status"] != "running"}


def test_a_misread_figure_is_caught_and_told_to_the_borrower_and_the_explainer(monkeypatch):
    monkeypatch.setattr(pipeline, "make_agent", pipeline.make_agent)  # restored after the test
    fake = fake_gemini.FakeLlm(sample="home", misread_row=4)
    events = _run(fake)
    issues = events["read"]["data"]["consistency"]
    assert [(i["n"], i["kind"]) for i in issues] == [(4, "balance"), (5, "balance")]
    assert not issues[0]["verified"]  # the misread value is not in the PDF's text
    assert "statement_does_not_add_up" in fake_gemini.request_text(fake.requests["explainer"][0])


def test_disagreements_reach_the_explainer_with_both_assumptions(monkeypatch):
    monkeypatch.setattr(pipeline, "make_agent", pipeline.make_agent)
    fake = fake_gemini.FakeLlm(sample="home", disagree_on=7)
    _run(fake)
    text = fake_gemini.request_text(fake.requests["explainer"][0])
    assert '"not_confirmed"' in text and '"first_calculation_assumed"' in text
