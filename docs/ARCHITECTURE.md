# Architecture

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
3. An OCR misreading is repaired only when one reading alone matches the printed total. The repair is shown.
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
2. **Lease.** A worker takes the row by writing a 45-second lease and keeps renewing it. If the worker dies or its host freezes it, the lease expires and the next poll, dashboard refresh or sweeper takes over. On Vercel that request finishes the job itself, because work left running after a response is not guaranteed there. A job gets three attempts, and a stale worker cannot overwrite a newer result.
3. **OCR.** Documents are read in parallel. Text fragments are rebuilt into rows from their positions after removing tilt, so labels stay with their values on phone photos.
4. **Pages.** Each page is classified, so one PDF can hold a bill, a discharge summary and an ID card.
5. **Policy facts.** The SOAP core supplies plan, date of birth, sum insured and start date. If it is down, the job is retried. After the last attempt the claim becomes a query, because waiting periods cannot be checked.
6. **Rules**, in this order: non-payables, room limit and proportionate deduction, sub-limit, co-pay, sum insured, waiting periods and exclusions.
7. **Fraud.**
   - Duplicate bill: same file, same bill number, or same patient, stay and amounts. Only the later claim is flagged.
   - Impossible dates, and a printed total that does not match its lines.
   - A different name or age between documents or against the core, tolerant of OCR slips and Hindi spelling.

## SOAP core

- One shared session, renewed before it expires and again if the core refuses it.
- Up to four attempts for busy faults, timeouts and dropped connections. Permanent faults are not retried.
- Each decision has a fixed `RequestId`, so a retry after a lost answer cannot create a second instruction. An override gives a new one.
- "Check against core" reads the claim back and reports any difference in amount, decision or reference.

## India data residency

| Data | Where |
|---|---|
| Application | Vercel `bom1` (Mumbai), or the insurer's own servers with Docker Compose |
| Originals, OCR text, results, audit | One database in an India region |
| OCR | Azure Document Intelligence in an India region, or Tesseract on the same machine |
| Language model | A deployment that processes in India. "Global" and "Data Zone" deployment types may process elsewhere, so they are not suitable |

**The hackathon Azure resources do not meet this yet.** Both report Korea Central as their region, so only fictitious or hackathon data should go through them. Moving to an India region needs new endpoint and key values, not a code change.

Check before real data is used: backups, log storage, support access and each subprocessor. The fallback is the on-prem install with local OCR and no model, which sends no claim data outside.

## Scale

40,000 claims a month is about 1,300 a day. Spread over ten hours that is roughly two a minute, or 10 to 90 pages a minute at 5 to 40 pages each. The database queue suits the pilot. Before full volume, move files to object storage and run `process_claim` from a managed queue; the leases and the API stay the same.

## Security

- Document links must be public HTTPS. Every redirect is checked, and names that resolve to private addresses are refused.
- Azure, model and core credentials stay on the server.
- The hook is off unless `EVAL_HOOK_ENABLED=true`.
- Not included in this build: sign-in, roles, rate limits and malware scanning. They are needed before real claimant data.
