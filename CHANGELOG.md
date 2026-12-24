# Changelog

## 2026-12-24, submission check

### Added
- README: a note on test logins and an AI usage log.
- `ARCHITECTURE.md`: a summary of the trade-offs.

### Changed
- The change request (M7) is marked as not shipped yet.
- The residency notes say that the language model moved to a second Azure account, and that its region is not confirmed.

## 2026-12-22, original scans

Tested on the original files of the claims pack for the first time, with local Tesseract. Gold claims fully correct went from 12 to 20 of 20. These fixes were made while looking at those claims, so this is not a prediction for unseen ones. Stored-text gold (20/20) and stress (574/574) results are unchanged.

### Fixed
- Clauses 4.2 and 5.1 were quoted in shortened form. Every cited clause now matches the policy PDFs word for word, checked with `scripts/verify_citations.py`.
- The tilt of a photographed page is measured from its words, so amounts stay on the row of their charge.
- Gaps inside a figure, stray paise, and amounts printed slightly above their label are read correctly.
- A misread amount is corrected once at most, and only by a small change in its digits. A raised total cannot be explained away by correcting a charge.
- One misread last digit of an age is ignored when another page agrees with the core.
- An ICD code whose letter was lost is removed from the diagnosis.

### Changed
- OCR reads English and Hindi by default. English alone missed a charge on one gold bill.
- `run_evals.py --pack` reads three claims at a time.

## 2026-12-22, documentation

### Changed
- README rewritten with screenshots, an architecture diagram and a table of requirements.
- Design decisions, evaluation method, contributing guide and MIT licence added.
- `ARCHITECTURE.md` moved to the top level, with the data model, claim states, failure handling, API and deployment added.
- Corrected the architecture page: a field located by the language model can influence a result, although the model never sets an amount or decision.

## 2026-12-22, audit fixes

Gold set: 20/20 before and after. The stress set grew from 412 to 574 cases. On the larger set, the previous version got 482 fully correct and this one 574. The new cases were written with the fixes, so they show the faults are closed, not how unseen claims will score.

### Fixed
- Waiting-period treatments written another way were approved: renal or ureteric stone, urolithiasis, TKR, "hernia - inguinal" and others. The ICD code on the diagnosis row now counts too.
- Two hospitals using the same short bill number, such as INV-00123, were treated as one bill.
- Dates labelled D.O.A. and D.O.D., two-digit years, and both dates on one row are now read.
- A date that does not exist, such as 31 November, is now flagged as `impossible_dates`.
- A changed date of birth on the ID card is now flagged as `name_age_mismatch`.
- The Vercel deployment built but could not start, because Vercel read `pyproject.toml` and skipped `requirements.txt`. Lint settings now live in `ruff.toml`, and `.python-version` pins 3.12.

### Added
- `scripts/reset_claims.py` empties the database after testing. The same bill under a new claim ID is still reported as a duplicate, because that is what a planted duplicate looks like. Demo claims no longer count as earlier copies.

## 2026-12-22.v3 — 22 December 2026

Gold set: 20/20 before and after. On the 412 stress cases, fully correct results went from 272 to 412.

### Fixed
- Several documents in one PDF were treated as a single document. Pages are now classified one by one.
- Bills running over two pages lost their charges.
- `network: false` skipped the core lookup, and with it the waiting periods. It now only describes the hospital.
- A claim with an unreachable core could be approved without checking waiting periods. It is now retried, then queried.
- Two people sharing a surname (Anita and Kavita Joshi) were accepted as the same person.
- An original claim could be flagged as a duplicate of its own copy. Only the later claim is flagged now.
- A bill reused with a new bill number was missed.
- Sending a claim ID again with new files returned the old result.
- A claim whose worker crashed stayed in "processing" for ever.
- SOAP retries multiplied inside each other. They are now limited to four attempts.
- Changing the remarks created a second core submission for the same decision.
- The web server could be asked for files outside the site folder.
- Document links could reach private addresses through a redirect or a DNS name.
- Parallel local OCR overloaded the processor and could take minutes.

### Changed
- Job leases last 45 seconds and are renewed while the worker is alive, so an interrupted claim recovers sooner. On Vercel the next poll finishes it.
- `POSTGRES_URL` works as the database address, and passwords may contain `@` or `/`.
- `/api/health` names any connection that is missing or mistyped.
- Row security is on for every PostgreSQL table, so Supabase's public web API cannot read claims.

### Added
- Highlights on the original page image for every field and charge.
- A step-by-step calculation from billed to payable.
- Printed Hindi bills and discharge summaries.
- Rules as versioned files with effective dates.
- Stress evaluation, a mock SOAP core, fictitious sample claims and continuous integration.
- Audit events linked by hash, officer turnaround, and a comparison with the core.
- PostgreSQL and SQLite support. Originals are stored in the database, so any instance can process or show them.

- Clause interpretation and officer chat checked against a live gpt-4.1 deployment. The endpoint can be pasted exactly as the Azure portal shows it.

### Removed
- A claim in the README that Azure reads handwritten Hindi. It does not.

## 2026-12-22.v2-python — 22 December 2026

### Changed
- Rewrote the complete backend in **Python** while preserving the verified behavior and database schema.
- Replaced Hono/tRPC with **FastAPI + Pydantic + SQLAlchemy + PyMySQL**.
- Replaced TypeScript OCR, adjudication, SOAP, Foundry, queue and evaluation services with Python modules.
- Replaced the frontend's tRPC transport with REST calls through React Query.
- Added automatic FastAPI OpenAPI documentation at `/api/docs`.
- Rebuilt Docker around Python/Uvicorn and configured Vercel's Python function entry at `api/index.py`.

### Verified
- Python regression suite: 11/11 tests passing.
- Python gold evaluation: 20/20 decisions, 20/20 exact payable amounts, 100% field-level F1.
- Python evaluator URL claim completed with the expected approve decision and ₹84,400 payable amount.
- Python multipart upload processed asynchronously and correctly queried an incomplete pack.
- Python SOAP submission and status reconciliation verified.
- React/FastAPI desktop and mobile workbench verified with zero console errors.

## 2026-12-22.v1 — 22 December 2026

### Added
- Asynchronous URL and multi-file ingestion with retries, progress, page classification, hashes and exact-page deduplication.
- Azure Document Intelligence and local Tesseract OCR adapters with sourced fields and itemized charges.
- Deterministic, versioned Smart, Family and Senior rules: non-payables, room caps, proportionate deductions, waiting periods, cataract sub-limits, co-pay and sum-insured cap.
- Cross-document fraud and quality signals, including cross-claim hash and bill-number duplicate checks.
- Officer queue, source highlighting, line-level reasons, mandatory-reason overrides, audit history and grounded claim chat.
- SOAP login/session renewal, transient retries, stable RequestId submission and read-back reconciliation.
- Exact evaluator hook, reproducible 20-claim evaluation, per-step latency and configurable cost estimates.
- Vercel configuration, installable PWA and Docker Compose on-prem demo.

### Change-request readiness
- New claim types and co-pay rules belong in `backend/services/policies.py` with a new rules version.
- Add positive/negative fixtures, run `pytest -q` and `npm run eval`, and document expected metric deltas here.
- The locked future change request is not represented as complete before its actual contents are available.
