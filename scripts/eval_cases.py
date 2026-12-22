"""Evaluation cases: the supplied gold claims, and stress variants derived from them.

A stress variant changes how a gold claim *looks* (layout, date format, OCR noise) or plants one known fault. The
payable amount comes from the gold set, never from this code base, so the expected answers stay independent.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from backend.services.types import OcrDocument, OcrPage

FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "fixtures" / "gold_claims.json"


@dataclass
class Case:
    name: str
    group: str
    claim_id: str
    documents: list[dict[str, Any]]
    policy: dict[str, Any]
    expected: dict[str, Any]
    earlier: list[list[dict[str, Any]]] = field(default_factory=list)  # claims processed before this one
    network: bool = True

    @property
    def hospital(self) -> str:
        texts = (page["text"] for document in self.documents for page in document["pages"])
        return next((text.strip().split("\n")[0] for text in texts if is_bill(text)), "")


def load_gold() -> list[Case]:
    rows = json.loads(FIXTURES.read_text(encoding="utf-8"))
    return [Case("gold", "gold", row["claim_id"], row["documents"], row["policy"], row["expected"]) for row in rows]


def to_documents(items: list[dict[str, Any]]) -> list[OcrDocument]:
    return [
        OcrDocument(
            item["file_name"],
            item["content_type"],
            item["sha256"],
            "",
            "fixture",
            [OcrPage(page["page_number"], page["text"], page["confidence"]) for page in item["pages"]],
        )
        for item in items
    ]


# ---- helpers that edit OCR text


def is_bill(text: str) -> bool:
    return "FINAL BILL" in text


def is_discharge(text: str) -> bool:
    return "DISCHARGE SUMMARY" in text


def edit(documents: list[dict], change: Callable[[str], str], only: Callable[[str], bool] = lambda text: True) -> list[dict]:
    output = copy.deepcopy(documents)
    for document in output:
        for page in document["pages"]:
            if only(page["text"]):
                page["text"] = change(page["text"])
        document["sha256"] = hashlib.sha256(("edited" + "".join(page["text"] for page in document["pages"])).encode()).hexdigest()
    return output


def sub(pattern: str, replacement: Any, count: int = 0) -> Callable[[str], str]:
    return lambda text: re.sub(pattern, replacement, text, count=count, flags=re.MULTILINE)


def one_file(documents: list[dict]) -> list[dict]:
    pages = [
        {**page, "page_number": index} for index, page in enumerate((page for document in documents for page in document["pages"]), start=1)
    ]
    return [{"file_name": "claim_pack.pdf", "content_type": "application/pdf", "sha256": "merged", "pages": pages}]


def two_page_bill(documents: list[dict]) -> list[dict]:
    output = copy.deepcopy(documents)
    for document in output:
        text = document["pages"][0]["text"]
        if is_bill(text):
            lines = text.split("\n")
            cut = next(index for index, line in enumerate(lines) if re.match(r"\s*Pharmacy", line))
            document["pages"] = [
                {"page_number": 1, "text": "\n".join(lines[:cut]), "confidence": 82},
                {"page_number": 2, "text": "Page 2\n" + "\n".join(lines[cut:]), "confidence": 82},
            ]
    return output


def split_columns(text: str) -> str:
    """Azure can return table cells one per line."""
    return re.sub(r"^((?:[A-Za-z][A-Za-z ]+))\s+[;:©]?\s*(\d[\d,]*\.\d{2})\s*\.?$", r"\1\n\2", text, flags=re.MULTILINE)


def day_first(text: str) -> str:
    return re.sub(r"\b(20\d\d)-(\d\d)-(\d\d)\b", r"\3/\2/\1", text)


def short_dates(text: str) -> str:
    text = re.sub(r"^(\W*)(?:Date of admission|Admitted)\b", r"\1D.O.A.", text, flags=re.MULTILINE)
    text = re.sub(r"^(\W*)(?:Date of discharge|Discharged)(?=\W+\d)", r"\1D.O.D.", text, flags=re.MULTILINE)
    return re.sub(r"\b20(\d\d)-(\d\d)-(\d\d)\b", r"\3/\2/\1", text) if "DOB" not in text else text


def month_name(text: str) -> str:
    return re.sub(r"\b(20\d\d-\d\d-\d\d)\b", lambda match: _iso(match.group(1)), text)


def _iso(value: str) -> str:
    try:
        return date.fromisoformat(value).strftime("%d-%b-%Y")
    except ValueError:
        return value


def rename(documents: list[dict], only: Callable[[str], bool], name: str) -> list[dict]:
    return edit(documents, sub(r"^(\W*(?:Patient|Name)\s*:\s*)[A-Za-z]+ [A-Za-z]+", rf"\g<1>{name}"), only)


def stress_cases(gold: list[Case]) -> list[Case]:
    cases: list[Case] = []
    clean = [case for case in gold if not case.expected["fraud_flags"]]

    def add(case: Case, name: str, group: str, documents: list[dict] | None = None, flags: list[str] | None = None, **changes: Any) -> None:
        expected = copy.deepcopy(case.expected)
        if flags:
            expected["decision"], expected["fraud_flags"] = "query", flags
        expected.update(changes.pop("expected", {}))
        cases.append(
            Case(name, group, case.claim_id, documents or case.documents, {**case.policy, **changes.pop("policy", {})}, expected, **changes)
        )

    for case in gold:
        docs = case.documents
        # ---- appearance: the answer must not change
        add(case, "all documents in one PDF", "layout", one_file(docs))
        add(case, "files in reverse order", "layout", docs[::-1])
        add(case, "bill split over two pages", "layout", two_page_bill(docs))
        add(case, "table cells on separate lines", "layout", edit(docs, split_columns, is_bill))
        add(case, "dates as DD/MM/YYYY", "layout", edit(docs, day_first))
        add(case, "dates as DD-Mon-YYYY", "layout", edit(docs, month_name))
        add(
            case,
            "re-scanned copy of the bill in the same claim",
            "layout",
            docs + edit([d for d in docs if is_bill(d["pages"][0]["text"])][:1], lambda text: text + "\n."),
        )
        add(
            case,
            "rupee signs and a serial number column",
            "layout",
            edit(docs, sub(r"^([A-Z][A-Za-z ]+?) (\d[\d,]*\.\d{2})$", r"1. \1 ₹ \2"), is_bill),
        )
    for index, case in enumerate(clean):
        docs = case.documents
        fields = case.expected["fields"]
        # ---- OCR damage that independent evidence can repair
        add(
            case,
            "decimal point lost in one amount",
            "ocr damage",
            edit(docs, sub(r"^(Pharmacy) (\d+),(\d+)\.00$", r"\1 \2,\g<3>00"), is_bill),
        )
        add(case, "one amount unreadable", "ocr damage", edit(docs, sub(r"^(Diagnostics)\W+[\d,.]+$", r"\1"), is_bill))
        add(case, "one letter wrong in the bill name", "ocr damage", rename(docs, is_bill, fields["patient_name"].replace("a", "o", 1)))
        add(case, "two-digit years and D.O.A. labels", "layout", edit(docs, short_dates))
        # ---- planted faults
        add(case, "discharged on 31 November", "fraud", edit(docs, lambda text, was=fields["discharge_date"]: re.sub(rf"^(\W*(?:Date of discharge|Discharged)\W+){was}", r"\g<1>2026-11-31", text, flags=re.MULTILINE), is_discharge), ["impossible_dates"])  # fmt: skip
        add(case, "printed total raised", "fraud", edit(docs, sub(r"^TOTAL [\d,.]+$", f"TOTAL {fields['total_billed'] + 20_000:,}.00"), is_bill), ["total_mismatch"])  # fmt: skip
        add(case, "printed total raised slightly", "fraud", edit(docs, sub(r"^TOTAL [\d,.]+$", f"TOTAL {fields['total_billed'] + 900:,}.00"), is_bill), ["total_mismatch"])  # fmt: skip
        other = (
            "Kiran Deshmukh"
            if index % 2
            else f"{'Sunita' if fields['patient_name'][0] != 'S' else 'Ramesh'} {fields['patient_name'].split()[-1]}"
        )
        add(case, "another person on the bill", "fraud", rename(docs, is_bill, other), ["name_age_mismatch"])
        add(case, "age on the discharge summary is 12 years off", "fraud", edit(docs, lambda text, case=case: re.sub(r"^Age:.*$", f"Age: {case.policy['age'] - 12} years", text, flags=re.MULTILINE), is_discharge), ["name_age_mismatch"])  # fmt: skip
        reversed_date = (date.fromisoformat(fields["admission_date"]) - timedelta(days=2)).isoformat()
        add(case, "discharge before admission", "fraud", edit(docs, lambda text, was=fields["discharge_date"], now=reversed_date: re.sub(rf"^(\W*(?:Date of discharge|Discharged)\W+){was}", rf"\g<1>{now}", text, flags=re.MULTILINE)), ["impossible_dates"])  # fmt: skip
        add(case, "bill already used on an earlier claim", "fraud", None, ["duplicate_bill"], earlier=[docs])
        add(case, "bill re-scanned for a second claim", "fraud", None, ["duplicate_bill"], earlier=[edit(docs, lambda text: text + "\n.")])
        add(
            case,
            "bill reused with a new bill number",
            "fraud",
            None,
            ["duplicate_bill"],
            earlier=[edit(docs, sub(r"^(Bill No\W+)\S+$", r"\1ZZZ/2026/00001"))],
        )
        # ---- must stay quiet
        neighbour = clean[(index + 1) % len(clean)]
        add(case, "unrelated earlier claims", "false alarm", None, earlier=[neighbour.documents])
        # ---- waiting periods, from dates only
        admitted = date.fromisoformat(fields["admission_date"])
        nothing = {"decision": "reject", "payable_amount": 0}
        accident = "racture" in fields["diagnosis"]
        early = (admitted - timedelta(days=10)).isoformat()
        add(
            case,
            "admitted 10 days after the policy started",
            "waiting period",
            None,
            policy={"firstPolicyStartDate": early},
            expected={} if accident else nothing,
        )
        a_year = (admitted - timedelta(days=365)).isoformat()
        add(
            case,
            "admitted one year after the policy started",
            "waiting period",
            None,
            policy={"firstPolicyStartDate": a_year},
            expected=nothing if fields["diagnosis"] == "Cataract" else {},
        )
        # ---- the same treatments in other words, and near misses that the clause does not name
        if fields["diagnosis"] in {"Cataract", "Fracture of radius"}:
            continue
        for wording in WAITING[index % 3 :: 3]:
            add(case, f"waiting treatment written as '{wording}'", "waiting wording", diagnose(docs, wording), policy={"firstPolicyStartDate": a_year}, expected={**nothing, "fields": {**fields, "diagnosis": wording}})  # fmt: skip
        for wording in NOT_WAITING[index % 3 :: 3]:
            add(case, f"not a waiting treatment: '{wording}'", "waiting wording", diagnose(docs, wording), policy={"firstPolicyStartDate": a_year}, expected={"fields": {**fields, "diagnosis": wording}})  # fmt: skip
    add_history_cases(clean, add)
    return cases


WAITING = (
    "Renal stone", "Ureteric stone", "Urolithiasis", "TKR", "Hernia - inguinal", "Left renal calculus", "Calculus of kidney",
    "Total knee arthroplasty", "Right inguinal hernia", "Bilateral TKR", "Total abdominal hysterectomy", "VUJ calculus",
)  # fmt: skip
NOT_WAITING = (
    "Gall stone disease",
    "Umbilical hernia",
    "Knee ligament injury",
    "Renal failure",
    "Urinary tract infection",
    "Hiatus hernia",
)


def diagnose(documents: list[dict], wording: str) -> list[dict]:
    """Change the diagnosis and leave a neutral procedure, so only the wording can trigger the rule."""
    changed = edit(documents, sub(r"^(\W*Diagnosis\W+).*$", rf"\g<1>{wording}"), is_discharge)
    return edit(changed, sub(r"^(\W*Procedure\W+).*$", r"\g<1>As advised"), is_discharge)


def add_history_cases(clean: list[Case], add: Callable) -> None:
    """Distinct claims must stay quiet however many came before, and however alike two hospitals' bill numbers are."""
    number = sub(r"^(Bill No\W+)\S+$", r"\g<1>INV-00123")
    for index, case in enumerate(clean):
        others = [other.documents for other in clean if other is not case]
        add(case, "every other gold claim came first", "false alarm", None, earlier=others)
        hospital = case.documents and case.hospital
        neighbour = next((other for other in clean[index + 1 :] + clean[:index] if other.hospital != hospital), None)
        if neighbour:
            add(case, "same short bill number at another hospital", "false alarm", edit(case.documents, number, is_bill), earlier=[edit(neighbour.documents, number, is_bill)])  # fmt: skip
        add(case, "same short bill number and hospital", "fraud", edit(case.documents, number, is_bill), ["duplicate_bill"], earlier=[edit(case.documents, number, is_bill)])  # fmt: skip
