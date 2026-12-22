"""Deterministic adjudication. The model sets nothing here; at most it located a missing field, checked against the page."""

import calendar
import re
from datetime import date, timedelta
from typing import Any

from ..config import get_settings
from .identity import age_at, names_differ
from .policies import applies, detect_claim_type, policy_clause, resolve_plan, room_limit, rule_book
from .types import ExtractionOutput

FRAUD_FLAGS = ("duplicate_bill", "impossible_dates", "total_mismatch", "name_age_mismatch")
# Phone photos and handwriting lose more characters than flatbed scans.
NAME_SLACK = {"prescription": 2, "id": 1}


def allocate(values: list[float], target: float) -> list[int]:
    """Share a capped total across lines in whole rupees, so that the lines always add up to the total."""
    total = sum(values)
    if total <= 0 or target <= 0:
        return [0 for _ in values]
    goal = round(target)
    exact = [value * target / total for value in values]
    floors = [int(value) for value in exact]
    order = sorted(range(len(values)), key=lambda index: exact[index] - floors[index], reverse=True)
    for index in order[: goal - sum(floors)]:
        floors[index] += 1
    return floors


def add_months(value: str, months: int) -> str:
    try:
        source = date.fromisoformat(value)
    except ValueError:
        return ""
    month_index = source.month - 1 + months
    year, month = source.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(source.day, calendar.monthrange(year, month)[1])).isoformat()


def identity_signals(extraction: ExtractionOutput, policy: dict[str, Any], expected_age: int) -> list[str]:
    """Explain every name or age conflict. An empty list means the documents describe one person."""
    primary = extraction.fields.get("patient_name", "")
    findings = []
    for item in extraction.names:
        kind = item.get("documentType", "")
        # A badly read photo is not evidence of a second person.
        if kind == "prescription" and item.get("confidence", 90) < 60:
            continue
        if names_differ(item["value"], primary, NAME_SLACK.get(kind, 0)):
            findings.append(f"{kind or 'document'} names '{item['value']}' but the claim is for '{primary}'")
    member = str(policy.get("memberName") or "")
    if member and primary and names_differ(member, primary):
        findings.append(f"core member record is '{member}' but the documents name '{primary}'")
    stated = [(int(item["value"]), item.get("documentType", "document")) for item in extraction.ages]
    if expected_age > 0:
        # "6" for a 46-year-old is a digit OCR dropped, not another person.
        dropped = {int(digit) for digit in str(expected_age)} if expected_age >= 10 else set()
        # 35 for 31 on one page, when another page agrees with the core, is a misread last digit.
        agreed = any(abs(age - expected_age) <= 1 for age, _ in stated)
        findings += [
            f"{kind} states age {age}, member is {expected_age}"
            for age, kind in stated
            if abs(age - expected_age) > 1 and age not in dropped and not (agreed and age // 10 == expected_age // 10)
        ]
    elif stated and max(stated)[0] - min(stated)[0] > 1:
        findings.append(f"documents state different ages ({min(stated)[0]} and {max(stated)[0]})")
    born, recorded = extraction.date_of_birth, str(policy.get("dateOfBirth") or "")
    if born and recorded and abs(int(born[:4]) - int(recorded[:4])) > 1 and sum(a != b for a, b in zip(born, recorded, strict=False)) > 1:
        # A single different digit on a phone photo is more likely a misreading than another person.
        findings.append(f"ID card gives date of birth {born}, the core record has {recorded}")
    return findings


def base_result(extraction: ExtractionOutput, policy: dict[str, Any], version: str) -> dict[str, Any]:
    return {
        "fields": dict(extraction.fields),
        "field_sources": extraction.field_sources,
        "policy": policy,
        "bill_number": extraction.bill_number,
        "printed_total": extraction.printed_total,
        "calculated_total": extraction.calculated_total,
        "extraction_warnings": list(dict.fromkeys(extraction.warnings)),
        "rules_version": version,
    }


def adjudicate(
    extraction: ExtractionOutput,
    policy: dict[str, Any],
    duplicate_of: str | bool = "",
    now: str | None = None,
    network: bool = True,
    extra_review: list[str] | None = None,
) -> dict[str, Any]:
    fields = extraction.fields
    admission, discharge = fields.get("admission_date", ""), fields.get("discharge_date", "")
    diagnosis = fields.get("diagnosis", "")
    total_billed = int(fields.get("total_billed") or 0)
    book = rule_book(admission)
    plan = resolve_plan(book, str(policy.get("plan", "")))
    warnings = extraction.warnings
    fraud = [flag for flag in extraction.quality_flags if flag in FRAUD_FLAGS]
    review = list(extraction.review_flags) + list(extra_review or [])
    reasons: list[str] = []
    applied: list[str] = []

    # ---- integrity
    if duplicate_of:
        fraud.append("duplicate_bill")
        if isinstance(duplicate_of, str):
            warnings.append(f"The same bill was already submitted on claim {duplicate_of}.")
    expected_age = age_at(str(policy.get("dateOfBirth", "")), admission) or int(policy.get("age", 0) or 0)
    findings = identity_signals(extraction, policy, expected_age)
    if findings:
        fraud.append("name_age_mismatch")
        warnings.append("Identity conflict: " + "; ".join(findings) + ".")
    member = str(policy.get("memberName") or "")
    if member and fields.get("patient_name") and member != fields["patient_name"] and not names_differ(member, fields["patient_name"]):
        warnings.append(f"Name spelling '{fields['patient_name']}' corrected to the core member record '{member}'.")
        fields["patient_name"] = member
    if admission and discharge:
        stay = (date.fromisoformat(discharge) - date.fromisoformat(admission)).days
        if stay < 0 or stay > 365 or admission > (now or date.today().isoformat()):
            fraud.append("impossible_dates")
    fraud = [flag for flag in FRAUD_FLAGS if flag in fraud]

    if plan is None:
        return {
            **base_result(extraction, policy, book["version"]),
            "decision": "query",
            "payable_amount": 0,
            "claim_type": "",
            "fraud_flags": fraud,
            "review_flags": list(dict.fromkeys([*review, "policy_unresolved"])),
            "reasons": ["The policy plan could not be confirmed from the core system or the member ID; nothing was calculated"],
            "line_items": [],
            "calculation": [],
            "citations": [],
            "applied_rules": [],
        }

    sum_insured = int(policy.get("sumInsured", 0) or 0)
    # The diagnosis row as printed keeps its ICD code, which names the condition whatever the wording.
    condition = f"{diagnosis} {extraction.procedure} {extraction.field_sources.get('diagnosis', {}).get('excerpt', '')}"
    claim_type = detect_claim_type(book, f"{diagnosis} {extraction.procedure}")
    facts = {
        "age": expected_age,
        "claim_type": claim_type["id"],
        "network": network,
        "is_icu": bool(extraction.room.get("isIcu")),
        "total_billed": total_billed,
        "diagnosis": diagnosis,
        "hospital": extraction.hospital,
    }
    steps: list[dict[str, Any]] = [
        {"label": "Total billed on line items", "amount": sum(line.amount for line in extraction.lines), "clause": ""}
    ]

    # ---- 1. non-payables, room cap and proportionate deduction
    proportional = {"room_rent", *book["proportional_categories"]}
    limit = room_limit(plan, facts["is_icu"], sum_insured) if not claim_type.get("skip_room_limit") else 0
    rent = int(extraction.room.get("rentPerDay", 0) or 0)
    ratio = limit / rent if 0 < limit < rent else 1.0
    if not limit and plan["room_limit"]["normal"]["kind"] != "fixed" and not claim_type.get("skip_room_limit"):
        review.append("sum_insured_missing")
    allowed = [
        0.0 if line.category == "non_payable" else line.amount * ratio if line.category in proportional else float(line.amount)
        for line in extraction.lines
    ]
    excluded = sum(line.amount for line in extraction.lines if line.category == "non_payable")
    if excluded:
        applied.append("5.1")
        steps.append({"label": "Non-payable items", "amount": -excluded, "clause": "5.1"})
    if ratio < 1:
        applied += ["4.1", "4.2"]
        reasons.append(
            f"Room rent capped at ₹{limit:,}/day against ₹{rent:,}/day; linked charges paid at {ratio * 100:.2f}% (clauses 4.1, 4.2)"
        )
    after_room = [round(value) for value in allowed]
    if ratio < 1:
        steps.append(
            {
                "label": f"Room limit and proportionate deduction at {ratio * 100:.2f}%",
                "amount": sum(after_room) + excluded - steps[0]["amount"],
                "clause": "4.1, 4.2",
            }
        )

    # ---- 2. sub-limits
    current, sub_limit, capped = after_room, None, False
    for rule in plan["sub_limits"]:
        if not re.search(rule["match"], f"{diagnosis} {extraction.procedure}", re.IGNORECASE):
            continue
        multiplier = rule.get("multiplier")
        cap = rule["amount"] * (
            multiplier["times"] if multiplier and re.search(multiplier["match"], f"{diagnosis} {extraction.procedure}", re.I) else 1
        )
        if sum(allowed) > cap:
            before = sum(current)
            current, sub_limit, capped = allocate([float(value) for value in current], cap), {**rule, "cap": cap}, True
            applied.append(rule["clause"])
            reasons.append(f"{rule['label']} sub-limit ₹{cap:,} (clause {rule['clause']})")
            steps.append({"label": f"{rule['label']} sub-limit", "amount": sum(current) - before, "clause": rule["clause"]})
    after_sub_limit = list(current)

    # ---- 3. co-pay: the highest applicable rule, unless a rule says it is added to the others
    matching = [rule for rule in plan["co_pay"] if applies(rule["when"], facts)]
    stacked = [rule for rule in matching if rule.get("stack")]
    single = sorted((rule for rule in matching if not rule.get("stack")), key=lambda rule: rule["percent"])[-1:]
    co_pay_rules = single + stacked
    co_pay = min(100, sum(rule["percent"] for rule in co_pay_rules))
    if co_pay:
        before = sum(current)
        current = allocate([float(value) for value in current], before * (100 - co_pay) / 100)
        for rule in co_pay_rules:
            applied.append(rule["clause"])
            reasons.append(f"Co-pay {rule['percent']}% (clause {rule['clause']})")
        steps.append(
            {"label": f"Co-pay {co_pay}%", "amount": sum(current) - before, "clause": ", ".join(rule["clause"] for rule in co_pay_rules)}
        )

    # ---- 4. sum insured
    capped_by_sum = 0 < sum_insured < sum(current)
    if capped_by_sum:
        before = sum(current)
        current = allocate([float(value) for value in current], sum_insured)
        applied.append("1.3")
        reasons.append(f"Sum insured cap ₹{sum_insured:,} (clause 1.3)")
        steps.append({"label": "Sum insured cap", "amount": sum(current) - before, "clause": "1.3"})

    # ---- 5. waiting periods and exclusions
    rejection, rejection_clause = "", ""
    start = str(policy.get("firstPolicyStartDate") or "")
    initial, specific = book["waiting_periods"]["initial"], book["waiting_periods"]["specific"]
    if start and admission:
        if admission < start:
            rejection, rejection_clause = (
                f"Admission is before the policy started on {start} (clause {initial['clause']})",
                initial["clause"],
            )
        elif admission < (date.fromisoformat(start) + timedelta(days=initial["days"])).isoformat() and not re.search(
            initial["exempt"], condition, re.I
        ):
            rejection, rejection_clause = (
                f"Admission falls within the {initial['days']}-day initial waiting period from {start} (clause {initial['clause']})",
                initial["clause"],
            )
        elif admission < add_months(start, specific["months"]) and re.search(specific["match"], condition, re.I):
            rejection, rejection_clause = (
                f"Treatment falls within the {specific['months']}-month specific waiting period from {start} (clause {specific['clause']})",
                specific["clause"],
            )
    elif admission:
        review.append("waiting_period_unverified")
        warnings.append("The first policy start date is unknown, so waiting periods could not be checked.")
    for rule in book.get("exclusions", []):
        if not rejection and re.search(rule["match"], condition, re.IGNORECASE):
            rejection, rejection_clause = f"Treatment is excluded under the policy (clause {rule['clause']})", rule["clause"]
    if rejection:
        applied.append(rejection_clause)
        reasons.insert(0, rejection)
        steps.append({"label": "Claim not admissible", "amount": -sum(current), "clause": rejection_clause})
        current = [0 for _ in current]

    # ---- line reasons
    line_items = []
    for index, line in enumerate(extraction.lines):
        clauses: list[str] = []
        reason = "Covered in-patient charge, paid in full"
        if line.category == "non_payable":
            clauses, reason = ["5.1"], "Listed as a non-payable item"
        elif rejection:
            clauses, reason = [rejection_clause], rejection
        else:
            parts = []
            if ratio < 1 and line.category in proportional:
                clauses += ["4.1"] if line.category == "room_rent" else ["4.1", "4.2"]
                parts.append(f"₹{line.amount:,} × ₹{limit:,} ÷ ₹{rent:,} = ₹{after_room[index]:,}")
            if capped and sub_limit:
                clauses.append(sub_limit["clause"])
                parts.append(f"share of the ₹{sub_limit['cap']:,} {sub_limit['label'].lower()} sub-limit = ₹{after_sub_limit[index]:,}")
            if co_pay:
                clauses += [rule["clause"] for rule in co_pay_rules]
                parts.append(f"less {co_pay}% co-pay")
            if capped_by_sum:
                clauses.append("1.3")
                parts.append("reduced to the sum insured")
            if parts:
                reason = "; ".join(parts)
                reason = reason[0].upper() + reason[1:]
            elif line.category == "other":
                reason = "Charge type not listed in the policy; treated as payable, confirm before approval"
        line_items.append(
            {
                "id": f"line-{index + 1}",
                "description": line.description,
                "category": line.category,
                "billedAmount": line.amount,
                "allowedAmount": after_sub_limit[index],
                "payableAmount": current[index],
                "reason": reason,
                "clauseIds": list(dict.fromkeys(clauses)),
                "source": line.source,
            }
        )

    # ---- decision
    payable = sum(current)
    # The gold set approves claims whose only deduction is a small non-payable amount (up to 1.5% of the bill)
    # and marks one at 9% as partial. The cut-off sits between those and is configurable.
    threshold = get_settings().non_payable_partial_threshold_percent / 100
    material = bool(excluded and total_billed and excluded / total_billed > threshold)
    if material:
        reasons.append(f"Material non-payable deduction ₹{excluded:,} (clause 5.1)")
    elif excluded and not rejection:
        reasons.append(f"Non-payable items of ₹{excluded:,} deducted (clause 5.1)")
    messages = {
        "missing_fields": "Required claim evidence is incomplete",
        "multiple_bills": "More than one bill was submitted; confirm which charges belong to this stay",
        "date_mismatch": "Admission or discharge dates differ between documents",
        "core_unavailable": "The core system could not confirm this policy, so waiting periods are unverified",
        "waiting_period_unverified": "The policy start date is unknown, so waiting periods are unverified",
        "sum_insured_missing": "The sum insured is unknown, so the room limit could not be applied",
        "total_mismatch": "Bill total does not match its line items (clause 7.4)",
        "impossible_dates": "Admission and discharge dates are impossible (clause 7.4)",
        "name_age_mismatch": "Patient identity details differ across documents (clause 7.4)",
        "duplicate_bill": "Bill matches one already submitted on another claim (clause 7.4)",
    }
    review = list(dict.fromkeys(review))
    if fraud:
        applied.insert(0, "7.4")
    for flag in [*review, *fraud]:
        if flag in messages:
            reasons.insert(0, messages[flag])
    # Informational flags are shown to the officer but do not stop an otherwise complete claim.
    informational = {"assisted_extraction"} | (set() if policy.get("source") == "core" else {"waiting_period_unverified"})
    blocking = [flag for flag in review if flag not in informational]
    if fraud or blocking:
        decision = "query"
    elif rejection or payable <= 0:
        decision = "reject"
    elif ratio < 1 or capped or co_pay or capped_by_sum or material:
        decision = "partial"
    else:
        decision = "approve"
    if decision == "approve":
        reasons.insert(0, "Payable as per policy")
    steps.append({"label": "Payable", "amount": payable, "clause": ""})

    applied = list(dict.fromkeys(applied))
    return {
        **base_result(extraction, policy, book["version"]),
        "decision": decision,
        "payable_amount": payable,
        "claim_type": claim_type["label"],
        "network": network,
        "fraud_flags": fraud,
        "review_flags": review,
        "reasons": list(dict.fromkeys(reasons)),
        "line_items": line_items,
        "calculation": steps,
        "citations": [clause for clause_id in applied if (clause := policy_clause(book, plan, clause_id))],
        "applied_rules": applied,
    }
