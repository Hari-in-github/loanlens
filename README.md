# LoanLens: an agent that checks your bank's loan math

Gemini 4 Sprint · Finance theme · AI for India

Borrowers in India get a Key Fact Statement (KFS) when they take a loan, and a statement afterwards. They have
no practical way to check that every instalment's interest follows the terms: a floating-rate cut not passed
on, a wrong day count or a fee charged twice goes unnoticed. LoanLens reads both documents, rebuilds every
instalment independently and tells the borrower, in their own language, exactly where and by how much the
bank's figures differ, with a letter to send to the bank.

## How it works

LoanLens is a multi-agent workflow built with the **Google Agent Development Kit (ADK)** on **Gemini 4**
(`gemini-4-hydrogen` by default), served by FastAPI on **Cloud Run**.

```mermaid
flowchart LR
    U[Borrower: KFS + statement\nPDF or photo] --> R
    subgraph CR[Cloud Run: FastAPI + ADK Runner]
      subgraph AG[ADK SequentialAgent 'loanlens']
        R[reader · LlmAgent\nGemini 4 reads the files\noutput_schema JSON] --> P[prepare · BaseAgent, code\nchecks values against the PDF text\nremoves the bank's figures]
        subgraph PA[ParallelAgent 'recalculate']
          A[calc_a · LlmAgent\nBuiltInCodeExecutor\nwrites + runs its program]
          B[calc_b · LlmAgent\nindependent auditor\nits own program]
        end
        P --> A
        P --> B
        A --> C[compare · BaseAgent, code\nfigures only from program output\nDecimal, to the paisa]
        B --> C
        C --> E[explainer · LlmAgent\nGemini 4, chosen language\n+ complaint letter]
      end
    end
    E --> U2[Screen: verdict, instalment table,\nexplanation, the programs, every agent's call]
```

| Agent | Kind | What it does | Gemini 4 / ADK feature |
|---|---|---|---|
| `reader` | `LlmAgent` | Copies every term, notice and instalment row exactly as printed, with its page | Document and image input, `output_schema`, `output_key` |
| `prepare` | `BaseAgent` (code) | Looks for each copied value in the PDF's text layer; hands the calculations the terms, notices and dates only | Custom agent, session state |
| `calc_a`, `calc_b` | `LlmAgent` in a `ParallelAgent` | Each writes a Python program with `Decimal` and runs it; B is told to work as an independent auditor and never sees A | `BuiltInCodeExecutor` (Gemini code execution), `include_contents="none"`, `before_model_callback` guard, high thinking |
| `compare` | `BaseAgent` (code) | Takes the figures only from what each program printed and compares them with the bank's | Reads the agents' events |
| `explainer` | `LlmAgent` | Explains the confirmed differences in English, Hindi, Tamil, Telugu and more, and drafts a letter | Multilingual generation, `output_schema` |

The calculation agents start from `prepare`'s hand-over (`include_contents="none"`), not from the user's files,
and a `before_model_callback` refuses any request to them that would still carry a document or one of the bank's
figures. The tests check what each agent was actually sent.

### Why the numbers can be trusted

- **No figure comes from the model's words.** Every value is copied from the file (and checked against its
  text layer); every calculated figure is printed by a program that ran; the comparison is plain code.
- **The calculation never sees the bank's figures.** The interest, principal, balance and rate columns of the
  statement are removed before the calculations are called, so they cannot copy or tune to them.
- **A difference needs two independent calculations to agree.** Where calculations A and B disagree, the figure
  is shown as *not confirmed* with both values; nothing is settled by picking one.
- **Everything is visible:** the terms read (with page), both programs, their assumptions, and every Gemini call
  with its model, time and tokens.

What it gives up: it checks arithmetic against the documents given; a calculation that reads a term the same
wrong way as the bank would match it, so the terms it used are shown for the borrower to read.

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env    # then put your GEMINI_API_KEY in .env
.venv\Scripts\python.exe -m uvicorn app:app --port 8080
```

Open http://localhost:8080 and press **Try the demo loan**. A run takes about a minute (four Gemini calls).

ADK's own developer UI also works on the agent: `.venv\Scripts\adk.exe web` in this folder, then pick
`loanlens` and attach the two demo PDFs.

Tests (no API calls; a fake ADK model stands in for Gemini): `.venv\Scripts\python.exe -m pip install pytest
reportlab` then `.venv\Scripts\python.exe -m pytest`. To look at the screen without a key or cost:
`.venv\Scripts\python.exe tests\fake_server.py` (http://localhost:8081). `tests\live_demo.py` runs the demo
through real Gemini from the command line.

## Deploy to Cloud Run

```powershell
.\deploy.ps1 -Project <your-project-id>
```

It enables the APIs, stores the API key from `.env` in Secret Manager, and runs `gcloud run deploy --source .`
(Cloud Build builds the `Dockerfile`). Models are set with `LOANLENS_MODEL` and `LOANLENS_CHECK_MODEL`
(default `gemini-4-hydrogen`; using a different model for B, such as `gemini-4-neon`, makes the check more
independent).

## The demo loan

`demo/make_demo.py` makes a synthetic home loan (Ganga Valley Bank, invented): Rs. 30,00,000 at 9.00% for 240
months, EMI Rs. 26,992. The statement announces a rate cut to 8.50% from 01-Jul-2026, but keeps charging
9.00% on the July to November instalments: Rs. 6,271.29 of extra interest, and the outstanding balance
overstated by the same amount. No real person, bank or account is used.

## Layout

```
app.py                 FastAPI: /api/check (upload), /api/demo, streams progress as NDJSON
loanlens/agent.py      the ADK agents (root_agent), the guard, the two code agents
loanlens/pipeline.py   runs the agent with an ADK Runner; events into progress for the screen
loanlens/extract.py    the reader's schema and instructions; the text-layer check; what calculations see
loanlens/calculate.py  the calculation agents' instructions; figures from executed program output
loanlens/compare.py    exact comparison
loanlens/explain.py    the explainer's schema and instructions
loanlens/settings.py   models and the API key from the environment / .env
static/                the screen (HTML, CSS, JS)
demo/                  synthetic documents and their generator
tests/                 tests with a fake ADK model; fake_server.py; live_demo.py
```

Note: ADK 2 marks `SequentialAgent` and `ParallelAgent` as deprecated in favour of its new `Workflow`; they work
in ADK 2.15 and are used here because `Workflow` cannot yet hold `LlmAgent` sub-agents this way.
