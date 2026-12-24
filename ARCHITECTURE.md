# Architecture

How a claim pack becomes a decision in the insurer's core, what each part is responsible for, and what happens when a part fails.

**Contents:** [System](#system) · [Who decides what](#who-decides-what) · [Trust](#how-an-officer-can-trust-a-number) · [Claim lifecycle](#a-claim-from-start-to-finish) · [Pipeline](#pipeline) · [Queue](#queue-and-recovery) · [Data](#data-model) · [SOAP core](#soap-core) · [Failures](#when-something-fails) · [API](#api) · [Deployment](#deployment) · [Residency](#india-data-residency) · [Scale](#scale) · [Security](#security)

## System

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

| Part | Code | Responsible for |
|---|---|---|
| Workbench | [`src/`](src) | Queue, evidence, calculation, override, audit, chat |
| API | [`backend/main.py`](backend/main.py) | Uploads, test hook, officer actions, metrics, page images |
| Queue and pipeline | [`processor.py`](backend/services/processor.py) | Leases, retries, progress, order of the steps |
| OCR | [`ocr.py`](backend/services/ocr.py), [`layout.py`](backend/services/layout.py) | Safe downloads, Azure or Tesseract, rows with positions |
| Extraction | [`extraction.py`](backend/services/extraction.py), [`hindi.py`](backend/services/hindi.py) | Page types, fields, bill lines, OCR repair |
| Rules engine | [`adjudicator.py`](backend/services/adjudicator.py), [`policies.py`](backend/services/policies.py), [`identity.py`](backend/services/identity.py) | Amounts, decision, fraud signals, reasons |
| Rules | [`backend/rules/`](backend/rules) | Limits, co-pay, waiting periods and clause wording, one file per version |
| Language model | [`foundry.py`](backend/services/foundry.py) | Clause explanations, missing fields, officer chat |
| SOAP adapter | [`core_client.py`](backend/services/core_client.py) | Sessions, retries, idempotent writes |
| Storage | [`models.py`](backend/models.py), [`repository.py`](backend/repository.py), [`storage.py`](backend/services/storage.py) | Claims, original files, fingerprints, audit chain |

The live worker and the evaluation both call `evaluate()` in `processor.py`, so the tests measure the code that handles real claims.

## Who decides what

| | Owns | Why |
|---|---|---|
| **Code** | Every rupee, co-pay order, waiting periods, sub-limits, date and total checks, duplicates, the recommendation | The same claim must always give the same answer, and an auditor must be able to repeat the sum |
| **Language model** | Explaining how a clause applies, noting ambiguity, locating a field the parser missed, answering questions about one claim | These need reading, not arithmetic, and an officer can check them |
| **Officer** | Confirming, overriding with a reason, sending to the core | Accountability stays with a person |

The model is boxed in. Quotes that are not in the policy text are removed. A located field is used only if its quote is on the cited page, and dates are parsed again from that quote. Document text is passed as data. It never outputs an amount or a decision. The one way it can influence a result is a field it located, which the rules then use; that claim is marked as assisted. Without a model, that field stays missing and the claim becomes a query.

## How an officer can trust a number

1. Every field and charge links to a highlight on the original page.
2. The calculation tab walks from billed to payable, one clause per step, and the lines add up to the total.
3. An OCR misreading is repaired only when the bill itself gives a single answer, such as the one reading that matches the printed total. The repair is shown.
4. Missing or conflicting evidence goes to a person as a query. It is not guessed, and not called fraud.
5. Each audit event includes a hash of the one before it, so a changed event is visible.

## A claim from start to finish

```mermaid
sequenceDiagram
    participant S as Sender
    participant A as API and queue
    participant W as Worker
    participant C as SOAP core
    participant O as Officer
    S->>A: Files and policy number
    A-->>S: status_url, straight away
    W->>A: Take the claim (45-second lease)
    W->>W: OCR, page types, fields and lines
    W->>C: GetPolicy
    C-->>W: Plan, date of birth, sum insured, start date
    W->>W: Rules, fraud checks, clause explanation
    W->>A: Recommendation, sources, audit event
    O->>A: Confirm, or override with a reason
    A->>C: SubmitClaimDecision with RequestId
    C-->>A: Reference number
    O->>A: Check against core
    A->>C: GetClaimStatus
    C-->>A: Status, amount, decision
```

## Pipeline

1. **Intake.** The hook or an upload writes a row in `claims`. That row is the queue.
2. **Lease.** A worker takes the row. See [queue and recovery](#queue-and-recovery).
3. **OCR.** Documents are read in parallel. Text fragments are rebuilt into rows from their positions after removing tilt, so labels stay with their values on phone photos.
4. **Pages.** Each page is classified, so one PDF can hold a bill, a discharge summary and an ID card.
5. **Policy facts.** The SOAP core supplies plan, member name, date of birth, sum insured and start date. If it is down, the job is retried. After the last attempt the claim becomes a query, because waiting periods cannot be checked.
6. **Rules**, in this order: non-payables, room limit and proportionate deduction, sub-limit, co-pay, sum insured, waiting periods and exclusions.
7. **Fraud.**
   - Duplicate bill: same file, same bill number, or same patient, stay and amounts. Only the later claim is flagged.
   - Impossible dates, and a printed total that does not match its lines.
   - A different name or age between documents or against the core, tolerant of OCR slips and Hindi spelling.
8. **Decision.** Any fraud signal or missing evidence gives **query**. An exclusion, a waiting period or nothing left to pay gives **reject**. A material deduction gives **partial**. Otherwise **approve**.
9. **Clause explanation.** The language model runs last, with the amount and decision as fixed facts.

## Queue and recovery

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> processing: worker takes a lease
    processing --> ready: result saved
    processing --> queued: temporary failure, attempts left
    processing --> processing: lease expired, another worker takes over
    processing --> failed: permanent failure, or third attempt fails
    failed --> queued: officer retries, or sent again
    ready --> queued: sent again with different files or new rules
    ready --> [*]: officer decides
```

- A lease lasts 45 seconds and is renewed while the worker lives.
- If the worker dies or its host freezes it, the next status poll, dashboard refresh or sweep takes the claim over.
- Every save checks the lease token, so a stale worker cannot overwrite a newer result.
- On Vercel, the request that finds a stalled claim finishes the job itself, because work left running after a response is not guaranteed there.
- Sending the same claim twice is safe. If it is already queued, running or done, it is not processed again.

## Data model

```mermaid
erDiagram
    claims ||--o{ documents : "one row per page"
    claims ||--o{ audit_events : "hash chain"
    claims ||--o{ core_submissions : "one per RequestId"
    claims ||--o{ bill_fingerprints : "duplicate checks"
    documents }o--o{ file_chunks : "original file"
```

| Table | Holds |
|---|---|
| `claims` | Status, lease, result, decision, officer, timing and cost. It is also the queue |
| `documents` | Type, text, reading confidence and row positions of each page |
| `file_chunks` | Original files in parts, keyed by their SHA-256 hash |
| `bill_fingerprints` | File hash, bill number and content hash of each bill |
| `audit_events` | Actor, action, reason and data, each with the hash of the event before it |
| `core_submissions` | `RequestId`, the core's reference and its response |

Files are kept in the database because serverless instances do not share a disk. MySQL, PostgreSQL and SQLite all work, and tables are created on first use.

## SOAP core

- One shared session, renewed before it expires and again if the core refuses it.
- Up to four attempts for busy faults, timeouts and dropped connections. Permanent faults are not retried.
- Each decision has a fixed `RequestId`, so a retry after a lost answer cannot create a second instruction. An override gives a new one.
- "Check against core" reads the claim back and reports any difference in amount, decision or reference.

## When something fails

| Failure | What happens |
|---|---|
| Azure OCR throttles or times out | It retries and follows `Retry-After`. If it still fails, local Tesseract is used where installed |
| Worker crashes or is frozen | The lease expires and another request takes the claim over |
| Core is busy or slow | Up to four attempts per call, then up to three attempts for the whole claim |
| Core stays down | The claim becomes a query marked `core_unavailable`. It is never approved without its waiting periods checked |
| Core loses the answer to a decision | It is sent again with the same `RequestId` |
| Core refuses a decision | The officer's decision is saved and can be sent again |
| Language model is down | No clause explanation. Chat gives rule-based answers. The calculation is unaffected |
| A page cannot be read | Missing evidence sends the claim to an officer |

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/eval/claims`, `GET /api/eval/claims/{claim_id}` | Automated test hook |
| `POST /api/claims`, `PUT /api/uploads/{id}/{part}` | Upload from the browser, in parts |
| `POST /api/claims/upload` | Upload in one request, for scripts |
| `GET /api/workbench/claims`, `/claims/{id}`, `/metrics`, `/rules` | Queue, claim, turnaround and rules in force |
| `POST /api/workbench/claims/{id}/override` | Change a decision, with a reason |
| `POST /api/workbench/claims/{id}/submit-core`, `/reconcile` | Confirm and send; compare with the core |
| `POST /api/workbench/claims/{id}/chat` | Ask about one claim |
| `GET /api/documents/{id}/page.jpg` | Page image for the highlights |
| `GET /api/health` | What is connected |

The full schema is served at `/api/docs`.

## Deployment

| | Hosted | On-prem |
|---|---|---|
| Application | Vercel, functions in Mumbai (`bom1`) | One container |
| Database | PostgreSQL through a connection pooler | MySQL container |
| OCR | Azure Document Intelligence | Tesseract, English and Hindi |
| Language model | Azure Foundry | None, unless configured |
| Core | Starr's SOAP service | The same, or the bundled mock |
| Recovering stalled claims | Next poll or dashboard refresh | A sweep every 20 seconds, as well as polls |

Both run the same code. Only environment variables differ.

## India data residency

| Data | Where |
|---|---|
| Application | Vercel `bom1` (Mumbai), or the insurer's own servers with Docker Compose |
| Originals, OCR text, results, audit | One database in an India region |
| OCR | Azure Document Intelligence in an India region, or Tesseract on the same machine |
| Language model | A deployment that processes in India. "Global" and "Data Zone" deployment types may process elsewhere, so they are not suitable |

**The hackathon Azure resources do not meet this yet.** OCR runs in Korea Central. The language model moved to a second Azure account on 24 December, and its region has not been confirmed. Only fictitious or hackathon data should go through them. Moving to an India region needs new endpoint and key values, not a code change.

Check before real data is used: backups, log storage, support access and each subprocessor. The fallback is the on-prem install with local OCR and no model, which sends no claim data outside.

## Trade-offs

| We chose | Over | What we gain | What it costs |
|---|---|---|---|
| Code for every amount and decision | Letting the model decide | The same answer every time, and a sum an officer can repeat | A new kind of rule needs a rules file or code |
| One complete rules file per version | Editing rules in place | Older claims keep the rules they were admitted under | Unchanged rules are repeated in each file |
| A query when evidence is unclear | A best guess | Fewer wrong payments | More work for officers when scans are poor |
| Repairing an amount only with proof | Repairing freely | Tampered totals stay visible | Some honest misreadings become queries |
| The database as the queue | A message broker | Nothing extra to install on-prem or on Vercel | It suits a pilot, not full volume |
| A fixed `RequestId` for each core write | A new one for each attempt | A retry should not create a second decision | It relies on the core recognising a repeated ID |
| Matching bills by file, number and content | File hash alone | Rescanned or renumbered copies are caught | Two real, identical stays would be queried |
| Replaceable OCR and an optional model | One cloud provider | It can run fully on the insurer's servers | Local OCR is weaker on photos and handwriting |

The reasons are in [design decisions](docs/DECISIONS.md).

## Scale

40,000 claims a month is about 1,300 a day. Spread over ten hours that is roughly two a minute, or 10 to 90 pages a minute at 5 to 40 pages each. The database queue suits the pilot. Before full volume, move files to object storage and run `process_claim` from a managed queue; the leases and the API stay the same.

## Security

- Document links must be public HTTPS. Every redirect is checked, and names that resolve to private addresses are refused.
- Azure, model and core credentials stay on the server.
- The hook is off unless `EVAL_HOOK_ENABLED=true`.
- An officer's name is typed, not verified, so the audit trail records who they said they were.
- The audit chain shows an edited event. It does not stop someone with full database access from rebuilding the whole chain.
- Not included in this build: sign-in, roles, rate limits and malware scanning. They are needed before real claimant data.

More: [design decisions](docs/DECISIONS.md) · [evaluation](docs/EVALUATION.md) · [rollout plan](docs/ROLLOUT.md) · [change requests](docs/CHANGE_REQUESTS.md)
