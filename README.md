# Starr Health Claims Copilot

[![checks](https://github.com/Ishan1812/Starr-Health-Claims-Copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/Ishan1812/Starr-Health-Claims-Copilot/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![React 19](https://img.shields.io/badge/UI-React%2019-149ECA)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Reads a hospital claim pack, applies the policy rules, flags fraud, and gives a claims officer a payable amount with a reason and a source for every line.** The officer decides, and the decision goes to the insurer's SOAP core.

**[Open the live app](https://starr-health-claims-copilot.vercel.app)**

![A claim in the workbench, its calculation, a fraud case, an override and the audit trail](docs/images/walkthrough.gif)

*Real screens from the app, running on the fictitious claims in [`samples/`](samples).*

**Contents:** [Problem](#the-problem) · [Results](#results) · [Quick start](#quick-start) · [Test logins](#test-logins) · [Architecture](#architecture) · [What the LLM may not decide](#what-the-llm-may-not-decide) · [Trusting a number](#how-an-officer-can-trust-a-number) · [Requirements](#requirements-and-where-they-are-met) · [Data residency](#data-residency) · [Configuration](#configuration) · [Deploy](#deploy-to-vercel) · [AI usage log](#ai-usage-log) · [Known limits](#known-limits)

## The problem

Starr Health processes 40,000 claims a month. For each one, an officer reads 10 to 40 pages, applies policy rules, looks for fraud and decides. It takes 4 days, and the regulator wants it faster. The core system is a legacy SOAP service, data must stay in India, and the scope will change mid-week.

The copilot does the reading, the arithmetic and the cross-checking. The judgement stays with the officer.

## Results

| Evaluation | Fully correct | Exact amount | Field F1 | Fraud precision / recall |
|---|---|---|---|---|
| 20 gold claims, read from the original scans | 20/20 | 100% | 1.000 | 100% / 100% |
| 574 stress cases | 574/574 | 100% | 1.000 | 100% / 100% |

"Fully correct" means the decision, the amount, all five fields and the fraud flags all match.

**Read these with care.** The gold run reads the original photos and PDFs with local Tesseract, but the bill reader was corrected on those same claims (it began at 12/20). The stress cases use stored OCR text and were written alongside the code. Neither result predicts accuracy on unseen hospitals. [How the evaluation works](docs/EVALUATION.md).

## Quick start

**Docker.** With no Azure keys set, no claim data leaves your machine. MySQL, local OCR and a mock SOAP core are included.

```bash
docker compose up --build
docker compose exec app python scripts/seed_demo.py    # five fictitious claims, run through the real pipeline
```

Open http://localhost:3000.

**Without Docker.** You need Python 3.12+, Node 22, and `tesseract-ocr` with `tesseract-ocr-hin`.

```bash
cp .env.example .env
pip install -r requirements.txt && npm ci
npm run db:seed
npm run dev                  # workbench on :3000, API docs on :8000/api/docs
```

To send decisions to a core, run `npm run mock-core` in another terminal and set `CORE_URL=http://127.0.0.1:8090` in `.env`, with any username and password.

**Check it.** These need no keys, database server or claims pack.

```bash
pytest -q                    # 86 tests, including scanned files in and a core decision out
npm run eval                 # gold and stress evaluation
npm run lint && npm run check && npm run build
```

## Test logins

**None are needed.** The [live app](https://starr-health-claims-copilot.vercel.app) and a local install both open straight on the workbench. The **Officer** box at the top right starts as "Pilot officer 1". Type any name there, and it is recorded in the audit trail with each decision.

The test hook needs no login either. The username and password for the SOAP core are server settings and are never shown in the browser. This suits judging only: see [known limits](#known-limits).

## What the officer sees

| | |
|---|---|
| ![A nursing charge highlighted on the scanned bill](docs/images/workbench.png) | ![Every charge with its sum, its clause and the policy wording](docs/images/calculation-and-citations.png) |
| **Source highlights.** Select a field or charge to see where it was read on the original page. | **Calculation and citations.** Every line shows its sum and its clause. The language model's explanation sits beside the policy wording. |
| ![A bill whose printed total does not match its lines](docs/images/fraud-signals.png) | ![An override form with a written reason](docs/images/override.png) |
| **Fraud signals.** The printed total is ₹38,500 but the lines add up to ₹23,500, and the discharge summary names someone else. | **Override.** A decision, an amount and a written reason, all logged. |
| ![Audit trail with nine linked events](docs/images/audit-trail.png) | ![A Hindi discharge summary with the patient name highlighted](docs/images/hindi.png) |
| **Audit trail.** Automated and human events in one chain, from intake to the check against the core. | **Printed Hindi.** Read, transliterated and still linked to the page. |

There is also an [officer chat](docs/images/officer-chat.png) that answers from one claim's documents, and an [evaluation page](docs/images/evaluations.png).

## Architecture

```mermaid
flowchart LR
    subgraph read["1 · Read"]
        direction TB
        I["Upload or eval hook"] --> Q["Database queue<br/>leases and retries"] --> O["OCR<br/>Azure or Tesseract"] --> X["Fields and bill lines<br/>with page positions"]
    end
    subgraph decide["2 · Recommend, in code"]
        direction TB
        P["Rules file<br/>versioned by date"] --> R["Rules engine<br/>amount and decision"]
        F["Fraud and<br/>quality checks"] --> R
    end
    subgraph act["3 · Explain and confirm"]
        direction TB
        L["LLM explains clauses<br/>quotes are checked"] --> W["Officer workbench<br/>confirm or override"] --> S["SOAP adapter<br/>sessions, RequestId"]
    end
    C[("SOAP core")]
    A[("Audit trail<br/>linked by hash")]
    read --> decide --> act
    C -- "policy facts" --> decide
    S -- "decision" --> C
    act --> A
```

| Where | What |
|---|---|
| [`backend/services/processor.py`](backend/services/processor.py) | The queue (leases, retries, progress) and the pipeline |
| [`backend/services/ocr.py`](backend/services/ocr.py), [`layout.py`](backend/services/layout.py) | OCR, and rebuilding rows with their position on the page |
| [`backend/services/extraction.py`](backend/services/extraction.py) | Page types, fields, bill lines, guarded OCR repair |
| [`backend/services/adjudicator.py`](backend/services/adjudicator.py) | Every amount and decision |
| [`backend/rules/`](backend/rules) | Policy rules, versioned by effective date |
| [`backend/services/foundry.py`](backend/services/foundry.py) | Every use of the language model |
| [`backend/services/core_client.py`](backend/services/core_client.py) | SOAP sessions, retries, idempotency |
| [`src/`](src) | React workbench |
| [`scripts/run_evals.py`](scripts/run_evals.py) | Evaluation, using the same `evaluate` function as the live worker |

## What the LLM may not decide

| Kept out of the LLM | Why |
|---|---|
| Every rupee: room limits, proportionate deductions, sub-limits, co-pay | The same claim must always give the same answer, and an auditor must be able to repeat the sum |
| Approve, partial, reject or query | A decision must trace to a rule version and a clause, not to a prompt |
| Waiting periods and date checks | Exact boundaries. One day changes the outcome |
| Fraud signals | An accusation needs evidence that can be shown |
| Writing to the core | Only an officer's confirmation sends a decision |

The LLM has three jobs, and each one is checked:

1. **Explain how a clause applies.** This runs after the amount is fixed. A quote that is not in the clause text is removed.
2. **Find a field the parser missed.** The value is used only if its quote is on the cited page, and a date is parsed again from that quote. The claim is marked as assisted. This is the one way the model can influence a result: it can supply a missing name, date or diagnosis, which the rules then use.
3. **Answer an officer's question** about one claim. Page citations are checked against that claim's documents.

Without an LLM configured, the calculation, fraud checks and workbench still work. More reasoning in [design decisions](docs/DECISIONS.md).

## How an officer can trust a number

Take the sample claim `DEMO-ROOM-RENT`: ₹39,700 billed, with a room at ₹8,000 a day. The plan allows 1% of the ₹4,00,000 sum insured, which is ₹4,000 a day.

| Step | Amount | Clause |
|---|---:|---|
| Total billed on line items | ₹39,700 | |
| Toiletries, a non-payable item | −₹400 | 5.1 |
| Room, nursing and doctor charges paid at 4,000 ÷ 8,000 = 50% | −₹15,000 | 4.1, 4.2 |
| **Payable** | **₹24,300** | |

- **It has a source.** Each field and charge opens the original page with the text highlighted.
- **It adds up.** The payable lines always sum to the payable total, to the rupee.
- **It can be repeated.** The result records the rules version that produced it.
- **It does not guess.** Missing or conflicting evidence becomes a query for an officer. An OCR misreading is repaired only when one reading alone matches the printed total, and the repair is shown.
- **Its history is protected.** Each audit event includes a hash of the one before it, so an edited event is visible.

## Requirements and where they are met

| | Requirement | Status | Where |
|---|---|---|---|
| **M1** | Discovery, architecture, rollout | Done | [Pilot plan, measures and risks](docs/ROLLOUT.md), [architecture and residency](ARCHITECTURE.md) |
| **M2** | Ingestion pipeline | Done | Upload of up to 40 files, page-by-page classification, extraction, async queue with leases, retries and progress |
| **M3** | Adjudication | Done | Rules engine, a reason on every line, policy wording cited, LLM interpretation with checked quotes |
| **M4** | Fraud and quality signals | Done | Duplicate bills (by file, bill number or content), impossible dates, total mismatch, name or age mismatch |
| **M5** | Officer workbench | Done | Queue, source highlights, override with a reason, turnaround metrics |
| **M6** | Core integration | Done, checked against the hosted sandbox | Session renewal, bounded retries, fixed `RequestId`, status check against the core |
| **M7** | Change request | Not shipped yet | The [route for it](docs/CHANGE_REQUESTS.md), one new rules file, is ready and rehearsed by a test |
| **G1** | Reproducible evals | Done | `npm run eval`: F1, amount error, decision accuracy, OCR cost per claim and latency per step. Live claims also record LLM cost |
| **G2** | Audit trail | Done | Automated and officer events, linked by hash |
| **Bonus** | On-prem install | Done | [Docker Compose](docker-compose.yml) with local OCR. The five sample claims and a core decision ran through it |
| **Bonus** | Officer chat on one claim | Done | Answers in the language of the question, with page citations |
| **Bonus** | Handwritten Hindi | Not supported | Printed Hindi is. See [known limits](#known-limits) |

## Data residency

> **Current status: not fully met.** The Azure OCR resource used for the hackathon is in **Korea Central**. The language model moved to a second Azure account on 24 December, and its region has not been confirmed. Only fictitious or hackathon data should go through them. Moving to India needs new endpoints and keys, not a code change.

| Data | Design for real claims |
|---|---|
| Application | Vercel, pinned to Mumbai (`bom1`) in [`vercel.json`](vercel.json), or the insurer's own servers |
| Files, OCR text, results, audit | One database in an India region |
| OCR | Azure Document Intelligence in an India region, or Tesseract on the same machine |
| Language model | A deployment that processes in India. "Global" and "Data Zone" types may process elsewhere |

The on-prem install with local OCR and no model sends no claim data outside. Checks to make before using real data are in [architecture](ARCHITECTURE.md#india-data-residency).

## Automated test hook

Set `EVAL_HOOK_ENABLED=true`.

```bash
curl -X POST https://HOST/api/eval/claims -H 'Content-Type: application/json' \
  -d '{"claim_id":"C1","policy_number":"STH2400074","files":["https://…/bill.pdf"],"network":true}'
# {"status_url":"https://HOST/api/eval/claims/C1"}

curl https://HOST/api/eval/claims/C1
```

```json
{
  "status": "ready",
  "result": {
    "decision": "partial",
    "payable_amount": 24300,
    "fields": { "patient_name": "…", "admission_date": "…", "discharge_date": "…", "diagnosis": "…", "total_billed": 39700 },
    "fraud_flags": []
  }
}
```

`network` means "treated at a network hospital" and is available to co-pay rules. The core lookup happens either way. The other endpoints are listed at `/api/docs`.

## Configuration

Copy [`.env.example`](.env.example) to `.env`. Everything has a local default, so nothing is required for a first run.

| Variable | Purpose | If empty |
|---|---|---|
| `DATABASE_URL` | MySQL, TiDB, PostgreSQL or SQLite. `POSTGRES_URL` also works | A local SQLite file |
| `EVAL_HOOK_ENABLED` | Turns on the automated test hook | Off in production, on in development |
| `PUBLIC_BASE_URL` | Host used in `status_url` | Taken from the request |
| `AZURE_DI_ENDPOINT`, `AZURE_DI_KEY` | Azure Document Intelligence | Local Tesseract |
| `FOUNDRY_BASE_URL`, `FOUNDRY_API_KEY`, `FOUNDRY_MODEL_DEPLOYMENT` | Language model | No clause explanations; chat uses rule-based answers |
| `CORE_URL`, `CORE_USERNAME`, `CORE_PASSWORD` | SOAP core | Plan is read from the member card, and decisions are recorded locally |
| `NON_PAYABLE_PARTIAL_THRESHOLD_PERCENT` | Share of non-payable items that makes a claim "partial" | 5 |
| `OCR_COST_PER_PAGE_INR`, `LLM_INPUT_COST_PER_1K_INR`, `LLM_OUTPUT_COST_PER_1K_INR` | Cost estimates | 0.15 for OCR, 0 for the model |
| `OCR_LANGUAGES` | Tesseract languages | `eng+hin` |

## Deploy to Vercel

1. In Vercel, choose **Add New > Project** and import this repository. Keep the settings it detects.
2. Create a PostgreSQL or MySQL database in an India region. Use its pooled connection address as `DATABASE_URL`.
3. Add the variables above for Production. The Azure OCR pair is required, because Tesseract is not available on Vercel.
4. Deploy, then open `/api/health`. It names anything missing or mistyped. `"database": "ok"` means the tables are ready; they are created on first use.
5. Send one claim through the hook, using the production address.

A variable changed later takes effect after a redeploy. On Azure's free tier only the first two pages of a request are read, so longer PDFs are sent in parts automatically.

## AI usage log

**In the product.** A language model explains clauses, looks for a missing field and answers officer questions. It never sets an amount or a decision. See [what the LLM may not decide](#what-the-llm-may-not-decide).

**In building it.** Claude Code was used throughout this repository. Commits it helped with carry a `Co-Authored-By: Claude` line. The prototype written before the first commit is not covered here.

| Date | AI was used for | Problem found in the work | How it was found |
|---|---|---|---|
| 22 Dec | Extraction, rules and queue | Several documents in one PDF were read as one, and two-page bills lost charges | Stress cases: 272 of 412 correct, then 412 |
| 22 Dec | Audit of the rules against the brief | Treatments worded another way, such as "renal stone", skipped their waiting period | A larger stress set: 482 of 574 correct, then 574 |
| 22 Dec | Reading the original scans | Amounts landed on the wrong row of tilted photos | Gold claims from the scans: 12 of 20 correct, then 20 |
| 22 Dec | Policy citations | Clauses 4.2 and 5.1 were quoted in shortened form | `scripts/verify_citations.py`, which compares each clause with the policy PDFs |
| 22 Dec | Deployment | The Vercel build passed but the API could not start | Checking the deployment, then `/api/health` |
| 22 Dec | README, architecture and decision documents | The architecture page said the model could not influence a result. It can, by finding a missing field | Reading the page against the code |
| 24 Dec | Pre-submission check of the repository and live link | This log, the login note and the trade-offs summary were missing | The submission checklist |

Each fix is in the [changelog](CHANGELOG.md). Tests, type checks and lint run on every push.

## Known limits

- **Data residency.** Azure OCR runs in Korea Central, and the language model's region is not confirmed. See [above](#data-residency).
- **SOAP core.** All 60 policies in the claims pack were read from the hosted sandbox, and sending one decision twice created no duplicate. Expired sessions and lost answers are tested on the bundled mock core.
- **Handwritten Hindi** is not supported. [Azure's OCR reads handwriting in a limited set of languages, and Hindi is not one of them](https://learn.microsoft.com/en-us/azure/ai-services/computer-vision/language-support).
- **No sign-in.** The workbench is open so that judges can use it, and the officer types a name. Production needs the insurer's single sign-on.
- **Cost per claim** uses assumed prices. Set your own from your Azure bill.
- **The approve/partial cut-off** (non-payable items above 5% of the bill) is inferred. The gold set approves claims with up to 1.5% and marks one with 9% as partial.

## Documentation

| | |
|---|---|
| [Architecture](ARCHITECTURE.md) | Components, claim lifecycle, data model, failure handling, trade-offs, residency, security |
| [Design decisions](docs/DECISIONS.md) | What was chosen, what was given up, and why |
| [Evaluation](docs/EVALUATION.md) | Method, results, what they do and do not show |
| [Rollout plan](docs/ROLLOUT.md) | Five-day pilot with five officers, success measures, risks |
| [Change requests](docs/CHANGE_REQUESTS.md) | Adding a claim type or co-pay rule |
| [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) | |

## License

The code is under the [MIT License](LICENSE). The gold claims and policy wording come from the hackathon claims pack and belong to its organisers. The claims in `samples/` are fictitious.
