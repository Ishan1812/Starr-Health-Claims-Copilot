import copy

import pytest

from backend.services import policies
from backend.services.adjudicator import add_months, adjudicate, allocate
from backend.services.identity import age_at, names_differ
from backend.services.policies import applies, rule_book
from backend.services.types import ExtractedLine, ExtractionOutput

SOURCE = {"fileName": "bill.pdf", "pageNumber": 1, "excerpt": "row"}
POLICY = {
    "plan": "SMART",
    "memberName": "Asha Rao",
    "dateOfBirth": "1981-01-01",
    "sumInsured": 1_000_000,
    "firstPolicyStartDate": "2022-01-01",
    "source": "core",
}


def claim(lines=None, diagnosis="Dengue fever", rent=5_000, icu=False, **changes):
    lines = lines or [("Room rent", "room_rent", 30_000), ("Nursing charges", "nursing", 4_800), ("Pharmacy", "pharmacy", 11_100)]
    items = [ExtractedLine(name, category, amount, SOURCE) for name, category, amount in lines]
    fields = {
        "patient_name": "Asha Rao",
        "admission_date": "2026-11-21",
        "discharge_date": "2026-11-27",
        "diagnosis": diagnosis,
        "total_billed": sum(line.amount for line in items),
    }
    fields.update(changes.pop("fields", {}))
    return ExtractionOutput(fields=fields, lines=items, room={"rentPerDay": rent, "days": 6, "isIcu": icu}, **changes)


def run(value, now="2026-12-22", **policy):
    return adjudicate(value, {**POLICY, **policy}, now=now)


def test_full_payment():
    result = run(claim())
    assert (result["decision"], result["payable_amount"]) == ("approve", 45_900)


def test_room_limit_reduces_linked_charges_but_not_pharmacy():
    result = run(claim(rent=20_000))
    assert result["payable_amount"] == 15_000 + 2_400 + 11_100
    assert result["decision"] == "partial"
    assert {"4.1", "4.2"} <= set(result["applied_rules"])


def test_icu_uses_its_own_limit():
    assert run(claim(rent=20_000, icu=True))["decision"] == "approve"


@pytest.mark.parametrize(("dob", "co_pay"), [("1965-11-21", True), ("1965-11-22", False)])
def test_senior_co_pay_starts_on_the_61st_birthday(dob, co_pay):
    result = run(claim(), dateOfBirth=dob)
    assert ("6.1" in result["applied_rules"]) is co_pay


def test_cataract_cap_comes_before_co_pay():
    result = run(claim([("Surgeon fees", "surgeon", 100_000)], "Cataract", 1_000), plan="SENIOR")
    assert result["payable_amount"] == 24_000
    assert [step["clause"] for step in result["calculation"]][1:3] == ["4.3", "6.1"]


@pytest.mark.parametrize(("start", "decision"), [("2026-10-23", "reject"), ("2026-10-22", "approve")])
def test_initial_waiting_period_boundary(start, decision):
    assert run(claim(), firstPolicyStartDate=start)["decision"] == decision


@pytest.mark.parametrize(("start", "decision"), [("2024-11-22", "reject"), ("2024-11-21", "partial")])
def test_specific_waiting_period_boundary(start, decision):
    assert run(claim([("Surgeon fees", "surgeon", 90_000)], "Cataract", 1_000), firstPolicyStartDate=start)["decision"] == decision


def test_accident_is_exempt_from_the_initial_wait():
    assert run(claim(diagnosis="Fracture of radius"), firstPolicyStartDate="2026-11-15")["decision"] == "approve"


def test_admission_before_the_policy_started_is_rejected():
    assert run(claim(diagnosis="Fracture of radius"), firstPolicyStartDate="2026-12-01")["payable_amount"] == 0


def test_only_non_payable_items_means_nothing_to_pay():
    assert run(claim([("Toiletries", "non_payable", 900)]))["decision"] == "reject"


def test_integrity_signal_sends_to_officer_and_keeps_the_calculation():
    result = run(claim(quality_flags=["total_mismatch"]))
    assert (result["decision"], result["payable_amount"]) == ("query", 45_900)


def test_review_flags_are_not_reported_as_fraud():
    result = run(claim(review_flags=["date_mismatch"]))
    assert result["decision"] == "query"
    assert result["fraud_flags"] == []


def test_unknown_plan_is_queried_not_guessed():
    assert run(claim(), plan="")["decision"] == "query"


def test_every_line_has_a_reason_and_lines_add_up():
    result = run(claim(rent=18_000), plan="SENIOR")
    assert all(line["reason"] for line in result["line_items"])
    assert sum(line["payableAmount"] for line in result["line_items"]) == result["payable_amount"]
    assert sum(step["amount"] for step in result["calculation"][:-1]) == result["payable_amount"]


def test_allocate_is_exact():
    assert sum(allocate([1, 1, 1], 100)) == 100
    assert allocate([0, 5], 3) == [0, 3]


def test_dates():
    assert add_months("2024-02-29", 24) == "2026-02-28"
    assert age_at("1965-12-31", "2026-12-30") == 60


@pytest.mark.parametrize(
    ("left", "right", "differ"),
    [
        ("Anita Iyer", "Anita lyer", False),
        ("Geeta Menon", "Geeta Menom", False),
        ("Geeta Menon", "G. Menon", False),
        ("Geeta Menon", "Mrs Geeta Menon", False),
        ("गीता शर्मा", "Geeta Sharma", False),
        ("Anita Joshi", "Kavita Joshi", True),
        ("Anita Joshi", "Anita Das", True),
        ("गीता शर्मा", "Sunita Verma", True),
    ],
)
def test_name_comparison(left, right, differ):
    assert names_differ(left, right) is differ


def test_rule_conditions_reject_typos():
    facts = {"age": 70, "claim_type": "daycare", "network": False, "is_icu": False, "total_billed": 1, "diagnosis": "", "hospital": ""}
    assert applies({"claim_types": ["daycare"], "network": False}, facts)
    assert not applies({"network": True}, facts)
    with pytest.raises(ValueError, match="minimum_age"):
        applies({"minimum_age": 60}, facts)


def test_old_claims_keep_old_rules():
    assert rule_book("2001-01-01")["effective_from"] <= "2001-01-01"


def test_a_change_request_is_one_new_rules_file(monkeypatch):
    """A rehearsal of the mid-week change: a claim type and a co-pay rule, from a date, with no code change."""
    old = rule_book()
    new = copy.deepcopy(old)
    new.update(version="rehearsal", effective_from="2026-11-01")
    new["claim_types"].insert(0, {"id": "daycare", "label": "Day care", "match": "dialysis", "skip_room_limit": True})
    new["clauses"]["6.2"] = {"title": "Day-care co-payment", "text": "Rehearsal clause."}
    for plan in new["plans"]:
        plan["co_pay"].append({"id": "daycare", "clause": "6.2", "percent": 15, "when": {"claim_types": ["daycare"], "network": False}})
    monkeypatch.setattr(policies, "rule_books", lambda: [old, new])
    lines = [("Pharmacy", "pharmacy", 10_000)]

    def pay(network=True, **changes):
        return adjudicate(claim(lines, "Dialysis", **changes), POLICY, now="2026-12-22", network=network)

    changed = pay(network=False)
    assert (changed["claim_type"], changed["payable_amount"], changed["applied_rules"]) == ("Day care", 8_500, ["6.2"])
    assert pay(network=True)["payable_amount"] == 10_000
    assert pay(network=False, fields={"admission_date": "2026-10-31"})["payable_amount"] == 10_000


def test_a_changed_birth_date_on_the_id_card_is_reported():
    def flags(born):
        result = claim([("Pharmacy", "pharmacy", 10_000)])
        result.date_of_birth = born
        return adjudicate(result, {**POLICY, "dateOfBirth": "1974-03-09", "age": 52}, now="2026-12-22")["fraud_flags"]

    assert flags("1991-03-09") == ["name_age_mismatch"]
    assert flags("1974-03-09") == flags("1914-03-09") == []  # one different digit is a misreading


def test_misread_last_digit_of_an_age_is_not_an_identity_conflict():
    def flags(*ages):
        stated = [{"value": age, "kind": kind} for age, kind in zip(ages, ("bill", "discharge"), strict=True)]
        return adjudicate(claim(ages=stated), {**POLICY, "age": 45}, now="2026-12-22")["fraud_flags"]

    assert flags(45, 48) == []
    assert flags(48, 48) == ["name_age_mismatch"]
    assert flags(45, 61) == ["name_age_mismatch"]
