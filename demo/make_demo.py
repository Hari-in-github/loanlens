"""Makes the sample loans: for each, a Key Fact Statement and a statement with planted errors.

home      A home loan linked to the RBI policy repo rate, 2025. RBI cut the repo rate on 7 Feb (6.25%),
          9 Apr (6.00%) and 6 Jun 2025 (5.50%); the bank never passed the cuts on and printed no notice.
          Only a check of RBI's published rates finds it.
personal  A fixed-rate personal loan, 2025. The agreement says interest on the actual days / 365; the bank
          used a 360-day year. The processing fee is charged twice, and an "account maintenance charge"
          the agreement does not allow is added.

The bank, borrowers and accounts are invented. The RBI repo rate changes are the real 2025 decisions.

Run:  python demo/make_demo.py
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = os.path.dirname(os.path.abspath(__file__))
BANK = "Ganga Valley Bank Ltd."
P = Decimal("0.01")


def money(x: Decimal) -> Decimal:
    return x.quantize(P, rounding=ROUND_HALF_UP)


def emi(principal: Decimal, annual_pct: Decimal, months: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40
        r = annual_pct / Decimal(1200)
        f = (1 + r) ** months
        value = principal * r * f / (f - 1)
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def monthly_dates(first: date, count: int) -> list[date]:
    out, y, m = [], first.year, first.month
    for _ in range(count):
        out.append(date(y, m, first.day))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


@dataclass
class Charge:
    on: date
    description: str
    amount: Decimal
    allowed: Decimal  # what the agreement allows for this line
    reason: str


@dataclass
class Sample:
    key: str
    title: str
    product: str
    borrower: str
    account: str
    principal: Decimal
    tenure: int
    disbursed: date
    first_due: date
    count: int
    base_rate: Decimal
    emi: Decimal = Decimal("0")
    charges: list[Charge] = field(default_factory=list)

    @property
    def dues(self) -> list[date]:
        return monthly_dates(self.first_due, self.count)

    @property
    def kfs_file(self) -> str:
        return f"{self.key}_key_fact_statement.pdf"

    @property
    def statement_file(self) -> str:
        return f"{self.key}_loan_statement.pdf"


# ---------------------------------------------------------------- the home loan: repo-linked, 2025
REPO_CHANGES = [(date(2025, 2, 7), Decimal("6.25")), (date(2025, 4, 9), Decimal("6.00")), (date(2025, 6, 6), Decimal("5.50"))]
REPO_AT_START = Decimal("6.50")
SPREAD = Decimal("2.75")

HOME = Sample(key="home", title="Home loan · RBI rate cuts", product="Home loan (floating, repo-linked)",
              borrower="Priya Raman", account="HL-2024-118204", principal=Decimal("5000000.00"), tenure=240,
              disbursed=date(2024, 12, 5), first_due=date(2025, 1, 5), count=11, base_rate=REPO_AT_START + SPREAD)
HOME.emi = emi(HOME.principal, HOME.base_rate, HOME.tenure)


def first_of_next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def home_rate(due: date, correct: bool) -> Decimal:
    if not correct:
        return HOME.base_rate  # the planted error: the bank never moved the rate
    repo = REPO_AT_START
    for announced, new in REPO_CHANGES:
        if due >= first_of_next_month(announced):
            repo = new
    return repo + SPREAD


# ---------------------------------------------------------------- the personal loan: fixed, actual/365
PERSONAL = Sample(key="personal", title="Personal loan · day count and fees", product="Personal loan (fixed rate)",
                  borrower="Arjun Mehta", account="PL-2025-004521", principal=Decimal("500000.00"), tenure=36,
                  disbursed=date(2025, 1, 10), first_due=date(2025, 2, 10), count=8, base_rate=Decimal("13.50"))
PERSONAL.emi = emi(PERSONAL.principal, PERSONAL.base_rate, PERSONAL.tenure)
FEE = money(PERSONAL.principal * Decimal("0.02"))
FEE_WITH_GST = money(FEE * Decimal("1.18"))
PERSONAL.charges = [
    Charge(date(2025, 1, 10), "Processing fee (incl. GST)", FEE_WITH_GST, FEE_WITH_GST,
           "2% of the loan amount plus 18% GST, once at disbursement"),
    Charge(date(2025, 4, 10), "Processing fee (incl. GST)", FEE_WITH_GST, Decimal("0.00"),
           "The processing fee is charged once, at disbursement; it was already charged on 10-Jan-2025"),
    Charge(date(2025, 6, 10), "Account maintenance charge", Decimal("590.00"), Decimal("0.00"),
           "The agreement says no other fees or charges are payable"),
]


# ---------------------------------------------------------------- the car loan: a bank ledger, a part-prepayment
CAR = Sample(key="car", title="Car loan · prepayment", product="Car loan (fixed rate)",
             borrower="Meera Iyer", account="CL-2025-077310", principal=Decimal("800000.00"), tenure=60,
             disbursed=date(2025, 1, 15), first_due=date(2025, 2, 15), count=8, base_rate=Decimal("9.50"))
CAR.emi = emi(CAR.principal, CAR.base_rate, CAR.tenure)
PREPAID_ON = date(2025, 5, 20)
PREPAID = Decimal("100000.00")


def car_schedule(correct: bool) -> list[dict]:
    """The car loan's payments in date order, the part-prepayment as a row of its own (kind "prepayment").

    Interest accrues daily (actual days / 365). A part-prepayment reduces the principal from the day it is
    received; the planted error: the bank charged that period's interest on the balance before the prepayment.
    """
    rows, balance, previous = [], CAR.principal, CAR.disbursed
    for due in CAR.dues:
        if previous < PREPAID_ON <= due:
            if correct:
                exact = (balance * CAR.base_rate / 100 * Decimal((PREPAID_ON - previous).days)
                         + (balance - PREPAID) * CAR.base_rate / 100 * Decimal((due - PREPAID_ON).days)) / Decimal(365)
            else:
                exact = balance * CAR.base_rate / 100 * Decimal((due - previous).days) / Decimal(365)
            balance -= PREPAID
            rows.append({"kind": "prepayment", "due": PREPAID_ON, "paid": PREPAID, "rate": CAR.base_rate,
                         "interest": Decimal("0.00"), "principal": PREPAID, "balance": balance})
        else:
            exact = balance * CAR.base_rate / 100 * Decimal((due - previous).days) / Decimal(365)
        interest = money(exact)
        principal = CAR.emi - interest
        balance -= principal
        rows.append({"kind": "instalment", "due": due, "paid": CAR.emi, "rate": CAR.base_rate, "interest": interest,
                     "principal": principal, "balance": balance})
        previous = due
    for n, row in enumerate(rows, start=1):
        row["n"] = n
    return rows


def schedule(sample: Sample, correct: bool) -> list[dict]:
    """Rows as the terms require (correct=True) or as the faulty bank system produced them."""
    if sample is CAR:
        return car_schedule(correct)
    rows, balance, previous = [], sample.principal, sample.disbursed
    for n, due in enumerate(sample.dues, start=1):
        if sample is HOME:
            rate = home_rate(due, correct)
            interest = money(balance * rate / Decimal(1200))
        else:
            rate = sample.base_rate
            year = Decimal(365 if correct else 360)  # the planted error: a 360-day year
            interest = money(balance * rate / 100 * Decimal((due - previous).days) / year)
        principal = sample.emi - interest
        balance -= principal
        rows.append({"n": n, "due": due, "rate": rate, "interest": interest, "principal": principal, "balance": balance})
        previous = due
    return rows


SAMPLES = {s.key: s for s in (HOME, PERSONAL, CAR)}


# ---------------------------------------------------------------- PDFs
def inr(value: Decimal) -> str:
    v = money(value)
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
    return [Paragraph(BANK, H1), Paragraph("SAMPLE DOCUMENT - the bank, borrower and loan are invented", SMALL),
            Spacer(1, 4 * mm), Paragraph(title, H2)]


def build(path: str, story: list, title: str) -> None:
    SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                      bottomMargin=16 * mm, title=title).build(story)


def key_fact_statement(s: Sample) -> None:
    rows = [["#", "Parameter", "Details"],
            ["1", "Loan account number", s.account],
            ["2", "Name of borrower", s.borrower],
            ["3", "Type of loan", s.product],
            ["4", "Sanctioned loan amount", f"Rs. {inr(s.principal)}"],
            ["5", "Amount disbursed and date", f"Rs. {inr(s.principal)} on {d(s.disbursed)}"],
            ["6", "Loan term", f"{s.tenure} monthly instalments"]]
    if s is HOME:
        rows += [
            ["7", "Type of interest rate", "Floating, linked to the External Benchmark: RBI policy repo rate"],
            ["8", "Rate of interest", f"RBI policy repo rate + spread of {SPREAD}% p.a. On the date of this KFS: "
                                      f"{REPO_AT_START}% + {SPREAD}% = {s.base_rate}% p.a."],
            ["9", "Equated monthly instalment (EMI)", f"Rs. {inr(s.emi)}, payable on the 5th of each month; first EMI on {d(s.first_due)}"],
            ["10", "Method of computing interest", Paragraph(
                "Interest for each instalment = principal outstanding after the previous instalment x annual rate "
                "of interest / 12, rounded to the nearest paisa. The rest of the EMI repays principal.", BODY)],
            ["11", "Reset of interest rate", Paragraph(
                "The rate of interest moves with the RBI policy repo rate; the spread stays fixed for the life of the "
                "loan. When the repo rate changes, the new rate of interest applies from the first day of the month "
                "after the change, to every instalment falling due on or after that day. The EMI stays the same and "
                "the number of instalments is adjusted.", BODY)],
            ["12", "Fees and charges", "Processing fee 0.50% of the loan amount (maximum Rs. 10,000.00) plus GST, once at disbursement"],
        ]
    elif s is CAR:
        rows += [
            ["7", "Type of interest rate", "Fixed for the life of the loan"],
            ["8", "Rate of interest", f"{s.base_rate}% p.a."],
            ["9", "Equated monthly instalment (EMI)", f"Rs. {inr(s.emi)}, payable on the 15th of each month; first EMI on {d(s.first_due)}"],
            ["10", "Method of computing interest", Paragraph(
                "Interest accrues daily on the principal outstanding, at the annual rate of interest / 365, for the "
                "actual number of days, and is charged on each instalment date for the period since the previous "
                "instalment (since disbursement for the first), rounded to the nearest paisa.", BODY)],
            ["11", "Part-prepayment", Paragraph(
                "Allowed at any time, without charge. A part-prepayment reduces the principal outstanding from the "
                "day it is received, and interest from that day is charged on the reduced principal. The EMI stays "
                "the same and the number of instalments is reduced.", BODY)],
            ["12", "Fees and charges", "Processing fee Rs. 4,000.00 plus GST, once at disbursement. No other charges."],
        ]
    else:
        rows += [
            ["7", "Type of interest rate", "Fixed for the life of the loan"],
            ["8", "Rate of interest", f"{s.base_rate}% p.a."],
            ["9", "Equated monthly instalment (EMI)", f"Rs. {inr(s.emi)}, payable on the 10th of each month; first EMI on {d(s.first_due)}"],
            ["10", "Method of computing interest", Paragraph(
                "Interest accrues daily on the principal outstanding, at the annual rate of interest / 365, for the "
                "actual number of days from the previous instalment date (from the date of disbursement for the "
                "first instalment), rounded to the nearest paisa. The rest of the EMI repays principal.", BODY)],
            ["11", "Processing fee", "2.00% of the loan amount plus GST at 18%, charged once, at disbursement"],
            ["12", "Bounce charge", "Rs. 500.00 for each instalment not honoured on its due date"],
            ["13", "Other fees and charges", "None. No fee or charge other than those listed above is payable."],
        ]
    table = Table(rows, colWidths=[10 * mm, 55 * mm, 105 * mm])
    table.setStyle(GRID)
    story = header(f"Key Fact Statement - {s.product}") + [
        Paragraph(f"Date: {d(s.disbursed)}", BODY), Spacer(1, 3 * mm), table, Spacer(1, 6 * mm),
        Paragraph("The borrower confirms having read and understood the terms above.", BODY)]
    build(os.path.join(HERE, s.kfs_file), story, "Key Fact Statement")


def ledger_statement(s: Sample) -> None:
    """The car loan as most Indian banks print it: one dated ledger of debits and credits with a running balance,
    no instalment numbers and no principal column."""
    bank_rows = schedule(s, correct=False)
    details = Table([
        ["Account", s.account, "Borrower", s.borrower],
        ["Statement period", f"{d(s.disbursed)} to {d(bank_rows[-1]['due'])}", "EMI", f"Rs. {inr(s.emi)}"],
        ["Product", s.product, "Rate", f"{s.base_rate}% p.a. (fixed)"],
    ], colWidths=[30 * mm, 60 * mm, 20 * mm, 60 * mm])
    details.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TEXTCOLOR", (0, 0), (0, -1), colors.grey),
                                 ("TEXTCOLOR", (2, 0), (2, -1), colors.grey)]))
    lines = [["Date", "Particulars", "Debit (Rs.)", "Credit (Rs.)", "Balance (Rs.)"],
             [d(s.disbursed), "Loan disbursed", inr(s.principal), "", f"{inr(s.principal)} Dr"]]
    balance, previous = s.principal, s.disbursed
    for r in bank_rows:
        if r["kind"] == "prepayment":
            balance -= r["paid"]
            lines.append([d(r["due"]), "Part-prepayment received - NEFT", "", inr(r["paid"]), f"{inr(balance)} Dr"])
            continue
        balance += r["interest"]
        lines.append([d(r["due"]), f"Interest {previous.strftime('%d-%b')} to {r['due'].strftime('%d-%b-%Y')}",
                      inr(r["interest"]), "", f"{inr(balance)} Dr"])
        balance -= r["paid"]
        lines.append([d(r["due"]), "EMI received - ECS", "", inr(r["paid"]), f"{inr(balance)} Dr"])
        previous = r["due"]
    table = Table(lines, colWidths=[24 * mm, 66 * mm, 26 * mm, 26 * mm, 32 * mm], repeatRows=1)
    table.setStyle(GRID)
    table.setStyle(TableStyle([("ALIGN", (2, 1), (-1, -1), "RIGHT")]))
    story = header("Loan Account Statement") + [details, Spacer(1, 5 * mm), table, Spacer(1, 4 * mm),
                                               Paragraph("This is a computer-generated statement.", SMALL)]
    build(os.path.join(HERE, s.statement_file), story, "Loan Account Statement")


def loan_statement(s: Sample) -> None:
    if s is CAR:
        ledger_statement(s)
        return
    bank_rows = schedule(s, correct=False)
    last = bank_rows[-1]["due"]
    details = Table([
        ["Account", s.account, "Borrower", s.borrower],
        ["Statement period", f"{d(s.disbursed if s is PERSONAL else date(s.first_due.year, 1, 1))} to {d(last)}",
         "EMI", f"Rs. {inr(s.emi)}"],
        ["Opening principal", f"Rs. {inr(s.principal)} ({d(s.disbursed)})", "Product", s.product],
    ], colWidths=[30 * mm, 60 * mm, 20 * mm, 60 * mm])
    details.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TEXTCOLOR", (0, 0), (0, -1), colors.grey),
                                 ("TEXTCOLOR", (2, 0), (2, -1), colors.grey)]))
    rows = [["No.", "Due date", "Paid on", "EMI paid (Rs.)", "ROI %", "Interest (Rs.)", "Principal (Rs.)", "Closing principal (Rs.)"]]
    for r in bank_rows:
        rows.append([str(r["n"]), d(r["due"]), d(r["due"]), inr(s.emi), f"{r['rate']:.2f}", inr(r["interest"]),
                     inr(r["principal"]), inr(r["balance"])])
    table = Table(rows, colWidths=[10 * mm, 22 * mm, 22 * mm, 22 * mm, 13 * mm, 24 * mm, 24 * mm, 33 * mm], repeatRows=1)
    table.setStyle(GRID)
    table.setStyle(TableStyle([("ALIGN", (3, 1), (-1, -1), "RIGHT")]))
    story = header("Loan Account Statement") + [details, Spacer(1, 5 * mm), Paragraph("Instalments", H2), table]
    if s.charges:
        fees = [["Date", "Description", "Amount (Rs.)"]] + [[d(c.on), c.description, inr(c.amount)] for c in s.charges]
        ftable = Table(fees, colWidths=[30 * mm, 100 * mm, 40 * mm])
        ftable.setStyle(GRID)
        ftable.setStyle(TableStyle([("ALIGN", (2, 1), (2, -1), "RIGHT")]))
        story += [Spacer(1, 5 * mm), Paragraph("Fees and charges debited", H2), ftable]
    story += [Spacer(1, 4 * mm), Paragraph("All EMIs received on their due dates. This is a computer-generated statement.", SMALL)]
    build(os.path.join(HERE, s.statement_file), story, "Loan Account Statement")


if __name__ == "__main__":
    for s in SAMPLES.values():
        key_fact_statement(s)
        loan_statement(s)
        right, wrong = schedule(s, True), schedule(s, False)
        extra = sum((w["interest"] - r["interest"] for r, w in zip(right, wrong)), Decimal("0"))
        fees = sum((c.amount - c.allowed for c in s.charges), Decimal("0"))
        print(f"{s.key}: EMI Rs. {inr(s.emi)}; extra interest Rs. {inr(extra)}; charges not allowed Rs. {inr(fees)}; "
              f"balance overstated by Rs. {inr(wrong[-1]['balance'] - right[-1]['balance'])}")
