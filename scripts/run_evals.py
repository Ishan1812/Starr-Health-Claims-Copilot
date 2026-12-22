"""Reproducible evaluation. Runs without keys, a database or the claims pack.

  python scripts/run_evals.py                        gold + stress cases from the stored OCR text
  python scripts/run_evals.py --pack DIR             read the original gold files with the configured OCR and core

Both modes call the same `evaluate` function as the live worker.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from backend.config import get_settings
from backend.services.adjudicator import FRAUD_FLAGS
from backend.services.core_client import get_core_client
from backend.services.ocr import analyze_document
from backend.services.policies import RULES_VERSION
from backend.services.processor import evaluate
from backend.services.types import ClaimFile, OcrDocument
from scripts.eval_cases import Case, load_gold, stress_cases, to_documents

FIELDS = ("patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed")
TODAY = "2026-12-22"


class History:
    """In-memory stand-in for the fingerprint table."""

    def __init__(self) -> None:
        self.seen: dict[tuple[str, str], str] = {}

    def find(self, prints: list[tuple[str, str]]) -> str:
        return next((self.seen[item] for item in prints if item in self.seen), "")

    def add(self, prints: list[tuple[str, str]], claim_id: str) -> None:
        for item in prints:
            self.seen.setdefault(item, claim_id)


def run_case(case: Case, history: History, steps: dict[str, list[float]]) -> dict:
    for index, documents in enumerate(case.earlier):
        _, _, prints, _ = evaluate(to_documents(documents), lambda _: (case.policy, []), lambda _: "", now=TODAY)
        history.add(prints, f"EARLIER-{index + 1}")
    clock = [time.perf_counter()]

    def mark(name: str) -> None:
        steps[name].append((time.perf_counter() - clock[0]) * 1000)
        clock[0] = time.perf_counter()

    result, _, prints, _ = evaluate(to_documents(case.documents), lambda _: (case.policy, []), history.find, case.network, TODAY, mark)
    history.add(prints, case.claim_id)
    return result


def normalized(value: object) -> str:
    return "".join(character for character in str(value or "").lower() if character.isalnum())


def score(pairs: list[tuple[Case, dict]]) -> dict:
    counts = {name: [0, 0, 0] for name in FIELDS}
    flags = {name: [0, 0, 0] for name in FRAUD_FLAGS}
    rows, errors = [], []
    for case, result in pairs:
        correct = 0
        for name in FIELDS:
            truth, actual = normalized(case.expected["fields"].get(name)), normalized(result["fields"].get(name))
            hit = bool(truth) and truth == actual
            correct += hit
            counts[name][0] += hit
            counts[name][1] += bool(actual) and not hit
            counts[name][2] += bool(truth) and not hit
        for name in FRAUD_FLAGS:
            wanted, raised = name in case.expected["fraud_flags"], name in result["fraud_flags"]
            flags[name][0] += wanted and raised
            flags[name][1] += raised and not wanted
            flags[name][2] += wanted and not raised
        error = abs(result["payable_amount"] - case.expected["payable_amount"])
        errors.append(error)
        rows.append(
            {
                "claimId": case.claim_id,
                "case": case.name,
                "group": case.group,
                "expectedDecision": case.expected["decision"],
                "actualDecision": result["decision"],
                "expectedAmount": case.expected["payable_amount"],
                "actualAmount": result["payable_amount"],
                "amountError": error,
                "fieldsCorrect": correct,
                "fieldsTotal": len(FIELDS),
                "expectedFlags": case.expected["fraud_flags"],
                "actualFlags": result["fraud_flags"],
                "passed": error == 0
                and correct == len(FIELDS)
                and result["decision"] == case.expected["decision"]
                and set(result["fraud_flags"]) == set(case.expected["fraud_flags"]),
            }
        )

    def f1(triple: list[int]) -> float:
        hit, extra, missed = triple
        return round(2 * hit / (2 * hit + extra + missed), 4) if hit + extra + missed else 1.0

    totals = [sum(values[index] for values in counts.values()) for index in range(3)]
    raised = [sum(values[index] for values in flags.values()) for index in range(3)]
    size = len(pairs)
    return {
        "claims": size,
        "passed": sum(row["passed"] for row in rows),
        "decisionAccuracy": sum(row["expectedDecision"] == row["actualDecision"] for row in rows) / size,
        "exactAmountRate": sum(error == 0 for error in errors) / size,
        "meanAbsoluteAmountError": round(sum(errors) / size, 2),
        "fieldF1": f1(totals),
        "fieldF1ByField": {name: f1(values) for name, values in counts.items()},
        "fraudPrecision": round(raised[0] / (raised[0] + raised[1]), 4) if raised[0] + raised[1] else 1.0,
        "fraudRecall": round(raised[0] / (raised[0] + raised[2]), 4) if raised[0] + raised[2] else 1.0,
        "fraudByFlag": {name: {"caught": values[0], "falseAlarms": values[1], "missed": values[2]} for name, values in flags.items()},
        "results": rows,
    }


def read_pack(gold: list[Case], pack: Path, steps: dict[str, list[float]]) -> tuple[list[Case], int, str]:
    """Replace stored OCR text with a fresh read of the original files, and stored policy facts with the live core."""
    index = {row["claim_id"]: row for row in json.loads((pack / "claims_index.json").read_text(encoding="utf-8"))}
    truth = {row["claim_id"]: row for row in json.loads((pack / "gold_set_20.json").read_text(encoding="utf-8"))}
    core = get_core_client() if get_settings().core_configured else None
    pages, provider = 0, ""

    def read(case: Case) -> tuple[list[OcrDocument], float]:
        started = time.perf_counter()
        folder = pack / "claims" / case.claim_id
        files = [ClaimFile(name, "application/octet-stream", data=(folder / name).read_bytes()) for name in index[case.claim_id]["files"]]
        return [analyze_document(file) for file in files], (time.perf_counter() - started) * 1000

    with ThreadPoolExecutor(3) as pool:
        readings = list(pool.map(read, gold))
    for case, (documents, elapsed) in zip(gold, readings, strict=True):
        steps["ocr_and_classification"].append(elapsed)
        pages += sum(len(document.pages) for document in documents)
        provider = documents[0].provider
        case.documents = [
            {
                "file_name": document.file_name,
                "content_type": document.content_type,
                "sha256": document.sha256,
                "pages": [{"page_number": page.page_number, "text": page.text, "confidence": page.confidence} for page in document.pages],
            }
            for document in documents
        ]
        case.expected.update({"decision": truth[case.claim_id]["decision"], "payable_amount": truth[case.claim_id]["payable_amount"]})
        case.expected["fields"] = {name: truth[case.claim_id].get(name) for name in FIELDS}
        if core:
            started = time.perf_counter()
            case.policy = core.get_policy(index[case.claim_id]["policy_number"])
            steps["soap_policy_lookup"].append((time.perf_counter() - started) * 1000)
        print(f"read {case.claim_id}", flush=True)
    return gold, pages, provider


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pack", type=Path, default=os.environ.get("CLAIMS_PACK_DIR"), help="folder of the unpacked claims pack")
    options = parser.parse_args()
    steps: dict[str, list[float]] = defaultdict(list)
    gold = load_gold()
    pages, provider = sum(len(document["pages"]) for case in gold for document in case.documents), "stored OCR text (Tesseract)"
    if options.pack:
        gold, pages, provider = read_pack(gold, Path(options.pack), steps)
    history = History()
    gold_report = score([(case, run_case(case, history, steps)) for case in gold])
    # Each stress case has its own history, so one variant is never a duplicate of another.
    stress_report = score([(case, run_case(case, History(), steps)) for case in stress_cases(load_gold())])
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in stress_report["results"]:
        groups[row["group"]][0] += row["passed"]
        groups[row["group"]][1] += 1
    settings = get_settings()
    report = {
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "rulesVersion": RULES_VERSION,
        "source": provider,
        "originalFilesRead": bool(options.pack),
        **gold_report,
        "estimatedCostPerClaimInr": round(pages * settings.ocr_cost_per_page_inr / len(gold), 2),
        "pagesPerClaim": round(pages / len(gold), 1),
        "ocrCostPerPageInr": settings.ocr_cost_per_page_inr,
        "stepLatencyMs": {name: round(median(values), 1) for name, values in steps.items()},
        "stress": {
            **{key: value for key, value in stress_report.items() if key != "results"},
            "groups": groups,
            "failures": [row for row in stress_report["results"] if not row["passed"]],
        },
    }
    for target in (ROOT / "evals" / "latest-results.json", ROOT / "public" / "eval-report.json"):
        target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for label, item in (("gold", gold_report), ("stress", stress_report)):
        print(
            f"{label}: {item['passed']}/{item['claims']} fully correct | decision {item['decisionAccuracy']:.1%} | exact amount {item['exactAmountRate']:.1%} "
            f"| MAE ₹{item['meanAbsoluteAmountError']} | field F1 {item['fieldF1']:.3f} | fraud precision {item['fraudPrecision']:.1%} recall {item['fraudRecall']:.1%}"
        )
    for name, (passed, total) in groups.items():
        print(f"  {name}: {passed}/{total}")
    for row in report["stress"]["failures"]:
        print(
            "  FAIL",
            {
                key: row[key]
                for key in (
                    "claimId",
                    "case",
                    "expectedDecision",
                    "actualDecision",
                    "expectedAmount",
                    "actualAmount",
                    "fieldsCorrect",
                    "expectedFlags",
                    "actualFlags",
                )
            },
        )
    return 0 if gold_report["passed"] == gold_report["claims"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
