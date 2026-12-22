# Evaluation

```bash
npm run eval                                   # gold and stress cases; no keys, database or claims pack
python scripts/run_evals.py --pack DIR         # read the original gold files with the configured OCR and core
python scripts/verify_citations.py DIR         # check cited clauses word for word against the policy PDFs
```

The evaluation calls the same `evaluate` function as the live worker, so it tests the code that handles real claims. It also runs on every push. Results go to [`evals/latest-results.json`](../evals/latest-results.json) and the workbench's Evaluations page.

## Results for rules 2026-12-22.v3

The gold column was read from the original scans with local Tesseract (`--pack`). Runs from the stored text give the same score. The stress cases always use stored text.

| | 20 gold claims | 574 stress cases |
|---|---|---|
| Fully correct | 20 | 574 |
| Decision accuracy | 100% | 100% |
| Exact payable amount | 100% | 100% |
| Mean amount error | ₹0 | ₹0 |
| Field F1 (name, dates, diagnosis, total) | 1.000 | 1.000 |
| Fraud precision / recall | 100% / 100% | 100% / 100% |

| Stress group | Cases | What changes |
|---|---|---|
| Layout | 178 | The same facts in a different page arrangement or date style |
| OCR damage | 54 | Characters misread or lost |
| Fraud | 180 | One planted fault |
| False alarm | 54 | Unrelated earlier claims, or two hospitals sharing a short bill number, which must not count as duplicates |
| Waiting period | 36 | Policies that started 10 days or one year before admission |
| Waiting wording | 72 | The same treatments in other words, such as "TKR", and near misses such as "gall stone disease" |

| Fraud signal in the stress cases | Caught | Missed | False alarms |
|---|---|---|---|
| Duplicate bill | 72 | 0 | 0 |
| Impossible dates | 44 | 0 | 0 |
| Total mismatch | 44 | 0 | 0 |
| Name or age mismatch | 36 | 0 | 0 |

The gold set itself holds only two flagged claims, so its fraud score says little alone.

The set grew from 412 to 574 cases after an audit found missed waiting-period wordings and false duplicate alarms. On the larger set, the version before those fixes got 482 fully correct. The [changelog](../CHANGELOG.md) lists the faults.

## What these figures do not show

- **OCR quality on new scans.** The first run on the original scans got 12 of 20 claims fully correct. The bill reader was then corrected on those same claims until all 20 passed.
- **The other 40 claims in the pack.** They have no published answers. Local OCR still misreads two of the hardest photos, CLM022 (a date) and CLM057 (an amount), and sends both to an officer as queries. Azure reads both correctly.
- **Accuracy on unseen hospitals.** The stress cases come from the gold claims and were written with the code. A perfect score means known problems are covered, not that new ones are.
- **LLM quality.** The default run does not call the model.

## Cost and time

The gold claims average 4.6 pages, or ₹0.69 of OCR per claim at an assumed ₹0.15 a page.

One local run of the five sample claims (22 December 2026, three pages each, local Tesseract, live `gpt-4.1`, mock core with short delays):

| Step | Range |
|---|---|
| OCR and page types | 0.8 to 1.7 s |
| Field extraction | 5 to 13 ms |
| Policy lookup in the mock core | 0.2 to 2.6 s |
| Rules and fraud checks | 1 to 4 ms |
| Clause interpretation (four claims) | 3.1 to 5.0 s |
| **Whole claim** | **3.1 to 7.4 s** |

The estimated cost was ₹0.45 to ₹0.72 a claim, using the prices in `.env.example`. Five claims are too few for a benchmark, and the hosted core takes 2 to 6 seconds a call. Each processed claim records its own steps, pages, tokens and cost.
