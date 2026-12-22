# Five-day pilot with five officers

## What we need to learn first

| Question | Ask | Why it matters |
|---|---|---|
| Where do the four days go? | Claims head, two officers | If claims wait in a queue, faster reading alone will not fix turnaround |
| When does a small deduction make a claim "partial"? | Claims head | We inferred 5% from the gold set |
| Who may override, and up to what amount? | Claims head, compliance | Sets roles and second approval |
| Which regions and vendors are approved? | Security, legal | Decides cloud or on-prem |
| What happens in the core if a decision is sent twice? | Core team | Confirms the RequestId behaviour |

## Plan

| Day | Work | Go on if |
|---|---|---|
| **1 · Baseline** | Sit with officers, time 20 claims done by hand, confirm regions, replay the gold set | Residency is signed off and the gold set is fully correct |
| **2 · Shadow** | Officers decide as usual, and the copilot runs beside them unseen | Field F1 is at least 0.95 and fewer than 2% of claims fail to process |
| **3 · Assisted** | Officers see the recommendation and confirm or override. The core is updated by hand. The change request ships behind a new rules version | Decisions agree on at least 90% and every override has been reviewed |
| **4 · Supervised writes** | Confirmed decisions go to the core and each is read back. Rehearse a core outage and a rollback | Every write reconciles, with no duplicates |
| **5 · Review** | Compare with the baseline and decide with the claims head | See below |

## Success measures

| Measure | Baseline | Pilot target |
|---|---|---|
| Time from receipt to decision, median | 4 days | Under 4 hours |
| Officer minutes per claim | Measured on day 1 | Halved |
| Payable amount exactly right (double-checked sample) | Measured on day 1 | At least 95% |
| Planted fraud cases caught | – | At least 95%, with false alarms on under 5% of clean claims |
| Core writes reconciled | – | 100% |

Stop and return to shadow mode if a wrong payment reaches the core, claim data leaves India, or officers override more than 20% in a day.

## Risks

| Risk | Early sign | Response |
|---|---|---|
| Officers approve without looking | Confirmed within seconds, sources never opened | Hidden test claims each day; a reason is required when a signal is open |
| Poor photos and handwriting | Low reading confidence, more queries | Ask for a rescan and keep the manual route |
| Rules differ from how officers apply the policy | Repeated overrides with the same reason | Review overrides daily and correct the rules file with a test |
| Fraud alarms ignored because too many are wrong | Queries closed with no action | Track precision for each signal and tune or switch off weak ones |
| Core outage | Failed submissions | Decisions are saved and can be sent again safely |
| Scope change mid-week | – | New rules version, evaluated before release |

**Rollback:** remove `CORE_URL` to stop core writes, or stop the app. Officers return to the current process, and nothing in the core needs undoing.

## After the pilot

Weeks 2 to 4: sign-in and roles, object storage, managed queue, 25 officers. Months 2 to 3: all officers, one plan at a time. Automatic approval of clean, low-value claims is a separate decision for the claims head and the regulator, based on pilot data.
