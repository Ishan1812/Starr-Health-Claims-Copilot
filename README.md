# Starr Health Claims Copilot

Reads a hospital claim pack, applies the policy rules, flags fraud and gives the officer a payable amount with a reason and a source for every line. The officer decides, and the decision goes to the insurer's SOAP core.

React workbench · FastAPI · Azure AI Document Intelligence or local Tesseract · MySQL, PostgreSQL or SQLite

## Results

| Evaluation | Fully correct | Exact amount | Field F1 | Fraud precision / recall |
|---|---|---|---|---|
| 20 gold claims | 20/20 | 100% | 1.000 | 100% / 100% |
| 412 stress cases | 412/412 | 100% | 1.000 | 100% / 100% |

"Fully correct" means the decision, amount, all five fields and the fraud flags all match.

These figures come from stored OCR text of the gold files, so they measure extraction, rules and fraud checks but not OCR. The stress cases were written alongside the code and are derived from the gold claims: a changed layout, OCR damage or one planted fault. Neither result predicts accuracy on unseen hospitals. To include OCR, run `python scripts/run_evals.py --pack DIR`.

## Try it

Docker (nothing leaves your machine):

```bash
docker compose up --build
docker compose exec app python scripts/seed_demo.py
```

Open http://localhost:3000. The five demo claims are fictitious and run through the real pipeline.

Without Docker (Python 3.12+, Node 22, and `tesseract-ocr tesseract-ocr-hin` for local OCR):

```bash
cp .env.example .env
pip install -r requirements.txt && npm ci
npm run mock-core &          # optional stand-in for the SOAP core: set CORE_URL=http://127.0.0.1:8090 and any username and password
npm run db:seed
npm run dev                  # workbench on :3000, API docs on :8000/api/docs
```

## Check it

```bash
pytest -q          # 60+ tests, including scanned files in and a core decision out
npm run eval       # gold and stress evaluation; no keys, database or claims pack needed
npm run lint && npm run check && npm run build
python scripts/verify_citations.py DIR   # cited clauses are word for word in the policy PDFs
```

## How it works

```
upload / eval hook → database queue → OCR (parallel) → page types → fields and lines
   → SOAP policy lookup → rules and fraud checks → clause interpretation → officer → SOAP core
```

| Where | What |
|---|---|
| `backend/services/processor.py` | The queue (leases, retries, progress) and the pipeline |
| `backend/services/ocr.py`, `layout.py` | OCR, and rebuilding rows with their position on the page |
| `backend/services/extraction.py` | Page types, fields, bill lines, guarded OCR repair |
| `backend/services/adjudicator.py` | Every amount and decision |
| `backend/rules/*.json` | The policy rules, versioned by effective date |
| `backend/services/core_client.py` | SOAP sessions, retries, idempotency |
| `scripts/run_evals.py`, `eval_cases.py` | Evaluation |

More in [architecture](docs/ARCHITECTURE.md), [rollout plan](docs/ROLLOUT.md), [handling a change request](docs/CHANGE_REQUESTS.md) and the [changelog](CHANGELOG.md).

## Automated test hook

Set `EVAL_HOOK_ENABLED=true`.

```bash
curl -X POST https://HOST/api/eval/claims -H 'Content-Type: application/json' \
  -d '{"claim_id":"C1","policy_number":"STH2400074","files":["https://…/bill.pdf"],"network":true}'
# {"status_url":"https://HOST/api/eval/claims/C1"}
```

`network` is read as "treated at a network hospital" and is available to co-pay rules. The core lookup happens either way.

## Deploy to Vercel

1. In Vercel, choose **Add New > Project** and import this repository. Keep the settings it detects; `vercel.json` builds the workbench and pins the API to Mumbai (`bom1`).
2. Add a PostgreSQL or MySQL database in an India region. Set `DATABASE_URL`, or let a database added in the Vercel dashboard set `POSTGRES_URL`. Use the pooled connection address.
3. Add the other variables, for Production:

   | Variable | Value |
   |---|---|
   | `EVAL_HOOK_ENABLED` | `true` |
   | `AZURE_DI_ENDPOINT`, `AZURE_DI_KEY` | Document Intelligence. Required, because Tesseract is not available on Vercel |
   | `FOUNDRY_BASE_URL`, `FOUNDRY_API_KEY`, `FOUNDRY_MODEL_DEPLOYMENT` | The language model |
   | `CORE_URL`, `CORE_USERNAME`, `CORE_PASSWORD` | The SOAP core |
   | `LLM_INPUT_COST_PER_1K_INR`, `LLM_OUTPUT_COST_PER_1K_INR` | See `.env.example` |

4. Deploy, then open `/api/health`. It names anything missing or mistyped. `"database": "ok"` means the tables are ready; they are created on first use.
5. Send one claim through the hook, using the production address.

A variable changed later takes effect after a redeploy. On Azure's free tier only the first two pages of a request are read, so longer PDFs are sent in parts automatically; the standard tier is faster.

## Known limits

- **Handwritten Hindi** is not supported. Printed Hindi is. [Azure's OCR reads handwriting in nine languages, and Hindi is not one of them](https://learn.microsoft.com/en-us/azure/ai-services/computer-vision/language-support).
- **Data residency.** The Azure resources used for the hackathon are in Korea Central. Real claims need India-region resources, or the on-prem install with local OCR and no model.
- **No sign-in.** The workbench is open so that judges can use it, and the officer types a name. Production needs the insurer's single sign-on.
- **Cost per claim** uses an assumed OCR price. Set `OCR_COST_PER_PAGE_INR` from your own bill.
- **The approve/partial cut-off** for small non-payable items (5% of the bill) is inferred. The gold set approves claims with up to 1.5% and marks one with 9% as partial.
