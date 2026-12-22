"""Versioned policy rules.

Each file in `backend/rules/` is a complete rule set. A change request is a new file, not new code: add a claim type,
a co-pay rule or a sub-limit, give it an `effective_from` date, and claims admitted from that date use it.
Older claims keep the rules that applied when the patient was admitted.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


@lru_cache
def rule_books() -> list[dict[str, Any]]:
    books = [json.loads(path.read_text(encoding="utf-8")) for path in RULES_DIR.glob("*.json")]
    if not books:
        raise RuntimeError(f"No policy rules found in {RULES_DIR}")
    return sorted(books, key=lambda book: (book["effective_from"], book["version"]))


def rule_book(admission_date: str = "") -> dict[str, Any]:
    books = rule_books()
    if not admission_date:
        return books[-1]
    return next((book for book in reversed(books) if book["effective_from"] <= admission_date), books[0])


RULES_VERSION: str = rule_book()["version"]


def non_payable_items() -> list[str]:
    return rule_book()["non_payable_items"]


def _letters(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalpha())


def resolve_plan(book: dict[str, Any], name: str) -> dict[str, Any] | None:
    wanted = _letters(name)
    if not wanted:
        return None
    return next((plan for plan in book["plans"] if wanted == _letters(plan["plan"])), None) or next(
        (plan for plan in book["plans"] if any(_letters(alias) in wanted for alias in plan["aliases"])), None
    )


def room_limit(plan: dict[str, Any], is_icu: bool, sum_insured: int) -> int:
    limit = plan["room_limit"]["icu" if is_icu else "normal"]
    return int(limit["amount"]) if limit["kind"] == "fixed" else round(sum_insured * limit["percent"] / 100)


def detect_claim_type(book: dict[str, Any], text: str) -> dict[str, Any]:
    for item in book["claim_types"]:
        if item.get("match") and re.search(item["match"], text, re.IGNORECASE):
            return item
    return next(item for item in book["claim_types"] if item.get("default"))


def applies(when: dict[str, Any], facts: dict[str, Any]) -> bool:
    """Evaluate a rule condition. Unknown keys raise, so a typo in a rule file cannot silently switch a rule off."""
    checks = {
        "min_age": lambda value: facts["age"] >= value,
        "max_age": lambda value: 0 < facts["age"] <= value,
        "claim_types": lambda value: facts["claim_type"] in value,
        "network": lambda value: facts["network"] is value,
        "is_icu": lambda value: facts["is_icu"] is value,
        "min_billed": lambda value: facts["total_billed"] >= value,
        "diagnosis": lambda value: bool(re.search(value, facts["diagnosis"], re.IGNORECASE)),
        "hospital": lambda value: bool(re.search(value, facts["hospital"], re.IGNORECASE)),
    }
    unknown = set(when) - set(checks)
    if unknown:
        raise ValueError(f"Unknown rule condition(s): {', '.join(sorted(unknown))}")
    return all(checks[key](value) for key, value in when.items())


def policy_clause(book: dict[str, Any], plan: dict[str, Any], clause_id: str) -> dict[str, Any] | None:
    base = book["clauses"].get(clause_id)
    if not base:
        return None
    return {
        "clauseId": clause_id,
        "title": base["title"],
        "text": plan.get("clauses", {}).get(clause_id, base["text"]),
        "plan": plan["plan"],
    }
