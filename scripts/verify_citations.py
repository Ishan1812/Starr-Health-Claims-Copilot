"""Check that every policy clause we cite appears word for word in the insurer's policy PDFs.

python scripts/verify_citations.py DIR_WITH_POLICY_PDFS
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pypdfium2 as pdfium

from backend.services.policies import policy_clause, rule_book


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9%]", "", text.lower())


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    texts = {}
    for path in sorted(Path(sys.argv[1]).rglob("*.pdf")):
        document = pdfium.PdfDocument(path)
        texts[path.name] = "\n".join(page.get_textpage().get_text_bounded() for page in document)
    book, failures = rule_book(), 0
    for plan in book["plans"]:
        wording = next(((name, text) for name, text in texts.items() if squash(plan["plan"]) in squash(text)), None)
        if wording is None:
            print(f"{plan['plan']}: no policy PDF found")
            failures += 1
            continue
        for clause_id in book["clauses"]:
            clause = policy_clause(book, plan, clause_id)
            if squash(clause["text"]) not in squash(wording[1]):
                failures += 1
                print(f"{plan['plan']} clause {clause_id} is not verbatim in {wording[0]}: {clause['text']}")
    print("All cited clauses are verbatim." if not failures else f"{failures} clause(s) to correct in backend/rules/")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
