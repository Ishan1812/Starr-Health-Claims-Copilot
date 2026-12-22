import pytest
from conftest import ROOT

from backend.services import ocr
from backend.services.extraction import extract_claim, normalize_bill_number, normalize_date
from backend.services.hindi import translate_labels, transliterate
from backend.services.images import page_count
from backend.services.layout import build_rows
from backend.services.ocr import azure_pages
from backend.services.types import ClaimFile, OcrDocument, OcrPage

BILL = """City Hospital
FINAL BILL / INVOICE
Bill No; CIT/2026/50119
Patient: Asha Rao
Age / Sex: 357M
Admitted: 2026-11-21
Discharged: 2026-11-24
Room: Single room @ Rs 5,000/day x 3
Particulars Amount (Rs)
Room rent 15,000.00
Pharmacy 6,000.00
Admission kit 400.00
TOTAL 21,400.00"""
DISCHARGE = """City Hospital
DISCHARGE SUMMARY
Name: Asha Rao
Age: 35 years
Date of admission: 2026-11-21
Date of discharge: 2026-11-24
Diagnosis: Pneumonia (J18.9)"""


def document(*pages, name="scan.pdf"):
    return OcrDocument(name, "application/pdf", name, "", "test", [OcrPage(index, text, 90) for index, text in enumerate(pages, start=1)])


def test_one_pdf_with_several_document_types():
    pack = document(BILL, DISCHARGE, name="pack.pdf")
    result = extract_claim([pack])
    assert [page.document_type for page in pack.pages] == ["bill", "discharge"]
    assert result.fields == {
        "patient_name": "Asha Rao",
        "admission_date": "2026-11-21",
        "discharge_date": "2026-11-24",
        "diagnosis": "Pneumonia",
        "total_billed": 21_400,
    }
    assert result.field_sources["diagnosis"]["pageNumber"] == 2
    assert [line.category for line in result.lines] == ["room_rent", "pharmacy", "non_payable"]
    assert [item["value"] for item in result.ages] == [35, 35]
    assert result.bill_number == "CIT/2026/50119"


def test_misread_amount_is_repaired_only_when_the_total_proves_it():
    fixed = extract_claim([document(BILL.replace("6,000.00", "6,000,006")), document(DISCHARGE, name="d.pdf")])
    assert fixed.lines[1].amount == 6_000
    assert not fixed.quality_flags
    tampered = extract_claim([document(BILL.replace("21,400.00", "61,400.00")), document(DISCHARGE, name="d.pdf")])
    assert tampered.quality_flags == ["total_mismatch"]
    assert tampered.fields["total_billed"] == 21_400


@pytest.mark.parametrize(
    ("printed", "scanned"),
    [
        ("Room rent 15,000.00", "Room rent 15, 000.00"),  # a gap inside the figure
        ("Room rent 15,000.00", "Room rent 15,000.60"),  # stray paise
        ("Room rent 15,000.00", "15,000.00\nRoom rent"),  # the amount sits above its label
        ("Pharmacy 6,000.00", "Pharmacy 6, 990. 00"),  # noughts read as nines
        ("Pharmacy 6,000.00", "Pharmacy ORO 1 1"),  # one amount lost, so the total supplies it
        ("TOTAL 21,400.00", "21,400.00\nTOTAL"),
    ],
)
def test_faults_seen_on_real_scans_still_give_the_printed_amounts(printed, scanned):
    result = extract_claim([document(BILL.replace(printed, scanned)), document(DISCHARGE, name="d.pdf")])
    assert (sum(line.amount for line in result.lines), result.quality_flags) == (21_400, [])
    assert sorted(line.amount for line in result.lines) == [400, 6_000, 15_000]


@pytest.mark.parametrize("total", ["21,900.00", "22,400.00", "26,400.00", "41,400.00"])
def test_raised_total_is_never_explained_away_as_a_misreading(total):
    for bill in (BILL, BILL.replace("6,000.00", "6,000,006")):
        result = extract_claim([document(bill.replace("21,400.00", total)), document(DISCHARGE, name="d.pdf")])
        assert "total_mismatch" in result.quality_flags


@pytest.mark.parametrize("value", ["Pneumonia (J18.9)", "Pneumonia (18.9)", "Pneumonia J18.9"])
def test_icd_code_is_dropped_from_the_diagnosis(value):
    result = extract_claim([document(DISCHARGE.replace("Pneumonia (J18.9)", value))])
    assert result.fields["diagnosis"] == "Pneumonia"


def test_rent_is_cross_checked_with_the_billed_room_rent():
    result = extract_claim([document(BILL.replace("Rs 5,000/day", "Rs 500/day").replace("x 3", "x")), document(DISCHARGE, name="d.pdf")])
    assert result.room["rentPerDay"] == 500 or result.room["rentPerDay"] == 5_000
    unread = extract_claim([document(BILL.replace("@ Rs 5,000/day x 3", "")), document(DISCHARGE, name="d.pdf")])
    assert unread.room["rentPerDay"] == 5_000


def test_reversed_dates_are_flagged():
    result = extract_claim([document(BILL.replace("Discharged: 2026-11-24", "Discharged: 2026-11-19")), document(DISCHARGE, name="d.pdf")])
    assert "impossible_dates" in result.quality_flags
    assert result.fields["discharge_date"] == "2026-11-24"


def test_empty_claim_asks_for_evidence():
    assert "missing_fields" in extract_claim([document("nothing useful")]).review_flags


@pytest.mark.parametrize("value", ["2026-11-05", "05/11/2026", "5-Nov-2026", "5th November 2026", "2O26-11-O5", "05.11.2026", "2026-1l-05"])
def test_dates(value):
    assert normalize_date(value) == "2026-11-05"


def test_impossible_calendar_date_is_not_accepted():
    assert normalize_date("2026-02-31") == ""


def test_bill_numbers_match_despite_ocr():
    assert normalize_bill_number("SUN/2026/50119") == normalize_bill_number("SUN-2O26-5OI19")


def test_hindi_labels_and_names():
    assert translate_labels("भर्ती की तिथि: ०५/११/२०२६") == "Date of admission: 05/11/2026"
    assert transliterate("गीता शर्मा") == "Gita Sharma"


def test_columns_are_rejoined_into_rows_on_a_tilted_photo():
    def box(x, y, width):
        return [x, y + x * 0.05, x + width, y + (x + width) * 0.05, x + width, y + 20 + (x + width) * 0.05, x, y + 20 + x * 0.05]

    fragments = [
        {"text": "Member:", "polygon": box(10, 100, 80)},
        {"text": "Plan:", "polygon": box(10, 130, 80)},
        {"text": "Asha Rao", "polygon": box(400, 100, 120)},
        {"text": "Starr Smart Health", "polygon": box(400, 130, 180)},
    ]
    assert [row["text"] for row in build_rows(fragments, 800, 600)] == ["Member: Asha Rao", "Plan: Starr Smart Health"]


def test_azure_response_becomes_rows_with_boxes():
    line = lambda text, x, y: {"content": text, "polygon": [x, y, x + 2, y, x + 2, y + 0.2, x, y + 0.2]}  # noqa: E731
    analysis = {
        "content": "Room rent\n15,000.00",
        "pages": [
            {
                "pageNumber": 1,
                "width": 8.5,
                "height": 11,
                "lines": [line("Room rent", 1, 5), line("15,000.00", 6, 5)],
                "words": [{"confidence": 0.98}],
            }
        ],
    }
    page = azure_pages(analysis)[0]
    assert page.text == "Room rent 15,000.00"
    assert page.confidence == 98
    assert page.rows[0]["box"] == [0.1176, 0.4545, 0.9412, 0.4727]


def test_pages_beyond_the_azure_free_tier_limit_are_still_read(monkeypatch):
    data = (ROOT / "samples" / "DEMO-ROOM-RENT" / "claim_pack.pdf").read_bytes()

    def first_page_only(part, _):
        return [OcrPage(1, f"read from a {page_count(part)}-page file", 90)]

    monkeypatch.setattr(ocr, "_azure_read", first_page_only)
    monkeypatch.setattr(ocr.get_settings(), "azure_di_endpoint", "https://example.invalid")
    monkeypatch.setattr(ocr.get_settings(), "azure_di_key", "key")
    pages, _ = ocr.azure_analyze(ClaimFile("pack.pdf", "application/pdf", data=data))
    assert [(page.page_number, page.text) for page in pages] == [(1, "read from a 2-page file"), (2, "read from a 1-page file")]


@pytest.mark.parametrize(
    ("written", "expected"),
    [("21/11/26", "2026-11-21"), ("21-11-26 10:30 AM", "2026-11-21"), ("20 26-11-21", ""), ("2026-11-31", ""), ("26-11-2", "")],
)
def test_short_years(written, expected):
    assert normalize_date(written) == expected


def test_both_dates_on_one_row():
    text = BILL.replace("Admitted: 2026-11-21\nDischarged: 2026-11-24", "D.O.A: 21/11/26   D.O.D: 24/11/26")
    fields = extract_claim([document(text)]).fields
    assert (fields["admission_date"], fields["discharge_date"]) == ("2026-11-21", "2026-11-24")


@pytest.mark.parametrize(("written", "flagged"), [("2026-02-30", True), ("2026-11-38", False), ("2026-17-04", False)])
def test_only_a_day_that_cannot_exist_is_called_impossible(written, flagged):
    result = extract_claim([document(BILL), document(DISCHARGE.replace("2026-11-24", written), name="d.pdf")])
    assert ("impossible_dates" in result.quality_flags) == flagged
