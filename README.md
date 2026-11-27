<div align="center">

# 🔍 LoanLens

### Is your bank charging the interest your loan agreement promised?

LoanLens reads your loan agreement and your statement, works out every instalment and fee on its own,<br>
and shows you, to the paisa, where your bank got it wrong: in your language, with a letter to send.

![Gemini 4](https://img.shields.io/badge/Gemini_4-hydrogen-4285F4?logo=googlegemini&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-multi--agent-34A853?logo=google&logoColor=white)
![Google Search](https://img.shields.io/badge/Grounding-Google_Search-FBBC05?logo=google&logoColor=white)
![Cloud Run](https://img.shields.io/badge/Deploy-Cloud_Run-4285F4?logo=googlecloud&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/tests-59_passing-2ea44f)

**Gemini 4 Sprint · Finance theme · AI for India**

<img src="docs/images/result.png" alt="A LoanLens result: the bank charged ₹27,356.86 more than the loan terms allow, after not passing on three RBI repo rate cuts" width="900">

</div>

---

## 💡 The problem

Every borrower in India gets a **Key Fact Statement** when they take a loan, and a **statement** afterwards.
Nobody checks one against the other. When the bank doesn't pass on an RBI rate cut, counts a year as 360 days,
or charges a fee twice, the borrower simply pays it.

## ✅ What LoanLens catches

| | Error | How LoanLens finds it |
|---|---|---|
| 📉 | **A rate cut never passed on**, even with no notice | Looks up every RBI repo rate change for the period with **Google Search** (rbi.org.in first) and applies it the way your agreement's reset clause says |
| 📅 | **The wrong day count** | Works out interest on exactly the days and year your agreement states (actual/365, monthly, ...) |
| 🧾 | **Fees that shouldn't be there** | Checks every fee against the charges your KFS allows: one charged twice, or one it never mentions |
| 💸 | **A part-prepayment applied late** | Reduces your principal from the day the money reached the bank, as most agreements require |

And it tells you when your **statement doesn't add up on its own figures**.

## 📸 See it in action

<table>
<tr>
<td width="50%"><img src="docs/images/new-check.png" alt="Upload your documents or try an example"><br><b>Upload</b> a PDF, a password-protected PDF or a phone photo, or try one of three example loans.</td>
<td width="50%"><img src="docs/images/building-up.png" alt="The result builds up step by step"><br><b>Watch it build up:</b> your loan, RBI's published rates and the bank's own figures appear while the check runs.</td>
</tr>
<tr>
<td><img src="docs/images/charges.png" alt="Fees checked against what the agreement allows"><br><b>Every fee</b> against what your agreement allows, with the reason.</td>
<td><img src="docs/images/report.png" alt="A report to save as PDF"><br><b>A report to save as PDF</b>, with a letter to your bank's grievance officer.</td>
</tr>
</table>

### Try the three example loans

| Example | The bank's mistake | LoanLens finds |
|---|---|---|
| 🏠 **Home loan**, ₹50 lakh, RBI repo + 2.75% | Never passed on RBI's real 2025 cuts (7 Feb, 9 Apr, 6 Jun) and sent no notice | **₹27,356.86** overcharged on 9 of 11 instalments |
| 👤 **Personal loan**, ₹5 lakh, fixed 13.50% | Used a 360-day year; charged the processing fee twice; added a charge the KFS doesn't allow | **₹12,987.11** (₹597.11 interest + ₹12,390 fees) |
| 🚗 **Car loan**, ₹8 lakh, fixed 9.50%, on a bank-style debit/credit ledger | Charged June's interest without the ₹1 lakh part-prepayment of 20 May | **₹693.04** overcharged on 4 of 8 instalments |

Every figure above is what the live app returns on Gemini 4. The banks and borrowers are invented; the RBI rate
changes are real.

## 🛡️ Why you can trust the numbers

- 🔢 **No figure comes from the AI's words.** Every value is copied from your file and looked up in its text.
  Every calculated figure is printed by a program that actually ran. The comparison is plain code, to the paisa.
- 🙈 **The calculations never see the bank's figures**, so they can't copy them. A guard refuses any request that
  would carry one, and the tests check what each step was shown.
- ✌️ **Everything is worked out twice, independently.** A figure counts as wrong only when both calculations agree;
  otherwise you're told "couldn't confirm", never a guess.
- 🔗 **Published rates come with sources.** RBI's history is used only when Google Search returned pages for it.
- 📷 **Photos are read twice.** Phone photos and scans are read at high resolution by two independent readings.
  A figure they disagree on is shown to you and never used.

## 🧠 How it works

Built with the **Google Agent Development Kit** on **Gemini 4**, served on **Cloud Run**.

```mermaid
flowchart TD
    U(["Loan terms + statement<br/>PDF, locked PDF or photo"])
    U --> R

    subgraph READ["1 · Read"]
      R["read: LoopAgent<br/>reads again if nothing came back"]
      R --> RB["reader_b: photos only<br/>a second, independent reading"]
      RB --> P["prepare: code<br/>checks values in the text, checks the<br/>statement adds up, removes the bank's figures"]
    end

    subgraph RATES["2 · Published rates"]
      S["rate_search: Google Search<br/>RBI repo rate history"]
      S --> RR["rate_record"]
      RR --> RT["rates: code<br/>used only with sources"]
    end

    subgraph CALC["3 · Work out, twice"]
      A["calc_a<br/>writes and runs Python"]
      B["calc_b<br/>independent auditor"]
    end

    P --> S
    RT --> A
    RT --> B
    A --> C["4 · compare: code<br/>to the paisa"]
    B --> C
    C --> E["5 · explainer<br/>your language, letter in English"]
    E --> O(["Verdict, instalments, fees,<br/>RBI rates and a PDF report"])
```

<details>
<summary><b>The agents, one by one</b></summary>

| Agent | Kind | What it does | Gemini / ADK feature |
|---|---|---|---|
| `read` → `reader`, `read_check` | `LoopAgent` (at most 2) | Copies every term, notice, instalment or ledger payment, fee and the opening balance exactly as printed, with its page; reads once more if no rows came back | PDF and image input (images at high media resolution), `output_schema`, `escalate` |
| `reader_b` | `LlmAgent` | Photos and scans only: a second, independent reading of the files alone | `before_agent_callback` (skip), `before_model_callback` (shown only the files) |
| `prepare` | `BaseAgent` (code) | Reconciles the two readings; looks each value up in its document's text; checks the statement adds up; hands over terms, dates and payments only | Custom agent, session state |
| `rate_search` | `LlmAgent` | If the rate follows a published benchmark, finds every change in the period; otherwise says so without searching | `google_search` built-in tool, grounding metadata |
| `rate_record` | `LlmAgent` | Turns the search note into data (kept apart from the search tool, which the Gemini API doesn't combine with a schema) | `output_schema` |
| `rates` | `BaseAgent` (code) | Uses the history only if the search returned sources and every value is a real date and rate | Reads grounding sources from events |
| `calc_a`, `calc_b` | `LlmAgent` × 2 in a `ParallelAgent` | Each writes and runs its own Python program with `Decimal`: every instalment, day counts, rate changes, prepayments, what each fee may be | `BuiltInCodeExecutor`, `include_contents="none"`, `before_model_callback` guard |
| `compare` | `BaseAgent` (code) | Takes figures only from what the programs printed; compares only what the statement prints | Reads the agents' events |
| `explainer` | `LlmAgent` | Explains the result in English, हिन्दी, தமிழ், తెలుగు, ಕನ್ನಡ, മലയാളം, मराठी, বাংলা or ગુજરાતી, with a letter to the bank in English | Multilingual generation, `output_schema` |

</details>

## 🚀 Quick start

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # then put your GEMINI_API_KEY in .env
.venv\Scripts\python.exe -m uvicorn app:app --port 8080
```

Open **http://localhost:8080** and check one of the example loans. A check takes about one and a half to two
minutes.

| | |
|---|---|
| 🧪 Tests (never call the API) | `.venv\Scripts\python.exe -m pip install pytest reportlab` then `.venv\Scripts\python.exe -m pytest` |
| 🎭 The app without a key or cost | `.venv\Scripts\python.exe tests\fake_server.py` → http://localhost:8081 |
| 🛰️ An example through real Gemini | `.venv\Scripts\python.exe tests\live_demo.py home` (or `personal`, `car`) |
| 🧰 ADK's developer UI | `.venv\Scripts\adk.exe web`, then pick `loanlens` |

## ☁️ Deploy to Cloud Run

```powershell
.\deploy.ps1 -Project <your-project-id>
```

It enables the APIs, stores your API key in **Secret Manager** (never on the command line or in the image), and
runs `gcloud run deploy --source .`.

<details>
<summary><b>Settings</b></summary>

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` | | Your Gemini API key |
| `LOANLENS_MODEL` | `gemini-4-hydrogen` | Model for reading, the first calculation and the explanation |
| `LOANLENS_CHECK_MODEL` | same | Model for the second reading and calculation (`gemini-4-neon` makes the check more independent) |
| `LOANLENS_MAX_CHECKS` | `3` | Checks at once (each makes several paid model calls) |
| `LOANLENS_CHECK_SECONDS` | `300` | A check is stopped, and the borrower told, after this long |

</details>

## 📁 Project layout

<details>
<summary>Show</summary>

```
app.py                  FastAPI: upload (with PDF password), examples, progress stream, limits
loanlens/agent.py       the ADK agents (root_agent), the guard, the code agents
loanlens/pipeline.py    runs the agent; events into progress for the screen; the time limit
loanlens/extract.py     reading: schema, text check, numbering, locked PDFs, the second reading
loanlens/rates.py       published benchmark rates: search, record, sources, when to use them
loanlens/calculate.py   the calculations' instructions; figures from executed program output
loanlens/compare.py     exact comparison of instalments and fees (only what the statement prints)
loanlens/consistency.py does the statement add up on its own figures (tables and ledgers)
loanlens/explain.py     the explanation and the letter
loanlens/money.py       amounts as Indian statements print them (Rs., ₹, lakh grouping, Dr/Cr, /-)
static/                 the web app (HTML, CSS, JS)
demo/                   the three example loans and their generator
tests/                  59 tests with a fake ADK model; fake_server.py; live_demo.py
docs/images/            the screenshots above
```

</details>

## 🔭 What's next

- 🎙️ Ask questions by voice in your language ("Why didn't my EMI change?")
- 💳 More products: credit cards, gold loans, education loans with a moratorium, BNPL
- 📐 APR check against the KFS, and RBI's rules on penal charges
- 🏛️ Other benchmarks: a bank's MCLR or T-bill-linked rates
- 🧭 The escalation path: the bank's nodal officer and the RBI Ombudsman

## ⚠️ Good to know

LoanLens checks arithmetic against the documents you give it and the rates RBI publishes. A calculation that
read a term the same wrong way as the bank would agree with it, so every term used is shown for you to read. The
statement's opening balance is taken as given, since nothing before the statement can be checked from it.
**It is not financial or legal advice.**

<div align="center">
<sub>Built for the Gemini 4 Sprint with Gemini 4, Google ADK, Google Search grounding and Cloud Run.</sub>
</div>
