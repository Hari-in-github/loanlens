"""Makes the synthetic demo documents: a Key Fact Statement and a loan statement with one planted error.

The bank announces a rate cut from 9.00% to 8.50% from 01-Jul-2026, but its statement keeps charging
9.00% on the instalments from July. Everything here is invented; no real person, bank or account.

Run:  python demo/make_demo.py
"""

from __future__ import annotations

import os
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = os.path.dirname(os.path.abspath(__file__))

BANK = "Ganga Valley Bank Ltd."
BORROWER = "Priya Raman"
ACCOUNT = "HL-2026-004417"
PRINCIPAL = Decimal("3000000.00")
TENURE = 240
RATE = Decimal("9.00")
NEW_RATE = Decimal("8.50")
RATE_CHANGE = date(2026, 7, 1)
DISBURSED = date(2026, 1, 5)
INSTALMENTS = 10  # Feb to Nov 2026


def emi(principal: Decimal, annual_pct: Decimal, months: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40
        r = annual_pct / Decimal(1200)
        f = (1 + r) ** months
        value = principal * r * f / (f - 1)
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


EMI = emi(PRINCIPAL, RATE, TENURE)


def due_dates(count: int) -> list[date]:
    out = []
    y, m = 2026, 2
    for _ in range(count):
        out.append(date(y, m, 5))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def schedule(apply_rate_change: bool) -> list[dict]:
    """Rows as the terms require (True) or as the faulty bank system produced them (False)."""
    rows = []
    balance = PRINCIPAL
    for n, due in enumerate(due_dates(INSTALMENTS), start=1):
        rate = NEW_RATE if (apply_rate_change and due >= RATE_CHANGE) else RATE
        interest = (balance * rate / Decimal(1200)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        principal = EMI - interest
        balance = balance - principal
        rows.append({"n": n, "due": due, "rate": rate, "interest": interest, "principal": principal,
                     "balance": balance})
    return rows


def inr(value: Decimal) -> str:
    v = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, frac = f"{v:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{whole}.{frac}"


def d(x: date) -> str:
    return x.strftime("%d-%b-%Y")


styles = getSampleStyleSheet()
BODY = ParagraphStyle("body", parent=styles["BodyText"], fontSize=9, leading=12)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.5, textColor=colors.grey)
H1 = ParagraphStyle("h1", parent=styles["Heading1"], fontSize=15, spaceAfter=2)
H2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=11, spaceAfter=4)
GRID = TableStyle([
    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa5b1")),
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf3")),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
])


def header(title: str) -> list:
    return [
        Paragraph(BANK, H1),
        Paragraph("SYNTHETIC DEMO DOCUMENT - not a real bank, borrower or loan", SMALL),
        Spacer(1, 4 * mm),
        Paragraph(title, H2),
    ]


def key_fact_statement(path: str) -> None:
    first_emi = due_dates(1)[0]
    rows = [
        ["#", "Parameter", "Details"],
        ["1", "Loan account number", ACCOUNT],
        ["2", "Name of borrower", BORROWER],
        ["3", "Type of loan", "Home loan"],
        ["4", "Sanctioned loan amount", f"Rs. {inr(PRINCIPAL)}"],
        ["5", "Amount disbursed and date", f"Rs. {inr(PRINCIPAL)} on {d(DISBURSED)}"],
        ["6", "Loan term", f"{TENURE} monthly instalments"],
        ["7", "Type of interest rate", "Floating, linked to the External Benchmark (RBI Repo Rate)"],
        ["8", "Rate of interest", f"Repo Rate 5.50% + Spread 3.50% = {RATE}% p.a."],
        ["9", "Equated monthly instalment (EMI)",
         f"Rs. {inr(EMI)}, payable on the 5th of each month; first EMI on {d(first_emi)}"],
        ["10", "Method of computing interest",
         Paragraph("Interest for each instalment = principal outstanding after the previous instalment "
                   "x annual rate of interest / 12, rounded to the nearest paisa. The rest of the EMI "
                   "repays principal.", BODY)],
        ["11", "Reset of interest rate",
         Paragraph("The rate of interest moves with the RBI Repo Rate; the spread stays fixed for the life "
                   "of the loan. A revised rate applies to every instalment falling due on or after the "
                   "date the revision takes effect. On a revision the EMI remains unchanged and the number "
                   "of instalments is adjusted.", BODY)],
        ["12", "Processing fee", "0.50% of the loan amount, maximum Rs. 10,000.00 plus GST, once at disbursement"],
        ["13", "Penal charges", "Rs. 500.00 per instalment not paid by its due date"],
        ["14", "Foreclosure / prepayment charges", "Nil for floating rate loans to individuals"],
    ]
    table = Table(rows, colWidths=[10 * mm, 55 * mm, 105 * mm])
    table.setStyle(GRID)
    story = header("Key Fact Statement - Home Loan") + [
        Paragraph(f"Date: {d(date(2026, 1, 2))}", BODY), Spacer(1, 3 * mm), table, Spacer(1, 6 * mm),
        Paragraph("The borrower confirms having read and understood the terms above.", BODY),
    ]
    SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                      topMargin=16 * mm, bottomMargin=16 * mm, title="Key Fact Statement").build(story)


def loan_statement(path: str) -> None:
    bank_rows = schedule(apply_rate_change=False)  # the planted error: the July rate cut is never applied
    details = Table([
        ["Account", ACCOUNT, "Borrower", BORROWER],
        ["Statement period", f"01-Jan-2026 to 26-Nov-2026", "EMI", f"Rs. {inr(EMI)}"],
        ["Opening principal", f"Rs. {inr(PRINCIPAL)} ({d(DISBURSED)})", "Product", "Home loan - floating"],
    ], colWidths=[32 * mm, 58 * mm, 22 * mm, 58 * mm])
    details.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5),
                                 ("TEXTCOLOR", (0, 0), (0, -1), colors.grey),
                                 ("TEXTCOLOR", (2, 0), (2, -1), colors.grey)]))
    notice = Table([[Paragraph(
        "<b>Notice:</b> Consequent to the reduction in the RBI Repo Rate to 5.00%, the rate of interest on "
        f"your loan stands revised to {NEW_RATE}% p.a. with effect from {d(RATE_CHANGE)}. Your EMI remains "
        "unchanged and the tenure has been adjusted.", BODY)]], colWidths=[170 * mm])
    notice.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#c58a1a")),
                                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff7e6"))]))
    rows = [["No.", "Due date", "Paid on", "EMI paid (Rs.)", "ROI %", "Interest (Rs.)", "Principal (Rs.)",
             "Closing principal (Rs.)"]]
    for r in bank_rows:
        rows.append([str(r["n"]), d(r["due"]), d(r["due"]), inr(EMI), f"{r['rate']:.2f}", inr(r["interest"]),
                     inr(r["principal"]), inr(r["balance"])])
    table = Table(rows, colWidths=[10 * mm, 22 * mm, 22 * mm, 22 * mm, 13 * mm, 24 * mm, 24 * mm, 33 * mm],
                  repeatRows=1)
    table.setStyle(GRID)
    table.setStyle(TableStyle([("ALIGN", (3, 1), (-1, -1), "RIGHT")]))
    story = header("Loan Account Statement") + [details, Spacer(1, 4 * mm), notice, Spacer(1, 5 * mm), table,
                                               Spacer(1, 4 * mm),
                                               Paragraph("All EMIs received on their due dates. This is a "
                                                         "computer-generated statement.", SMALL)]
    SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                      topMargin=16 * mm, bottomMargin=16 * mm, title="Loan Account Statement").build(story)


if __name__ == "__main__":
    key_fact_statement(os.path.join(HERE, "key_fact_statement.pdf"))
    loan_statement(os.path.join(HERE, "loan_statement.pdf"))
    right, wrong = schedule(True), schedule(False)
    extra = sum((w["interest"] - r["interest"] for r, w in zip(right, wrong)), Decimal("0"))
    print(f"EMI Rs. {inr(EMI)}; extra interest charged Rs. {inr(extra)}; "
          f"balance overstated by Rs. {inr(wrong[-1]['balance'] - right[-1]['balance'])}")
