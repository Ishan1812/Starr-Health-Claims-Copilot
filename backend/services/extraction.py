import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from .hindi import has_devanagari, translate_labels, transliterate
from .identity import names_differ
from .policies import non_payable_items
from .types import ExtractedLine, ExtractionOutput, OcrDocument, OcrPage, PageText, Row


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- text normalisation


def normalize_ocr_text(text: str) -> str:
    value = text.replace("\r", "")
    value = re.sub(r"</tr\s*>", "\n", value, flags=re.IGNORECASE)
    value = re.sub(r"</t[dh]\s*>", " | ", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", " ", value)
    value = value.replace("\u00a0", " ").replace("\u2007", " ").replace("\u202f", " ").replace("₹", "Rs ")
    value = re.sub(r"[|│]", " | ", value)
    value = re.sub(r"[ \t]+", " ", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def page_rows(page: OcrPage) -> list[Row]:
    if page.rows:
        return [Row(translate_labels(normalize_ocr_text(row["text"])), row["text"], row.get("box")) for row in page.rows]
    lines = [line.strip() for line in normalize_ocr_text(page.text).split("\n")]
    return [Row(translate_labels(line), line) for line in lines if line]


def source_for(page: PageText, row: Row | str) -> dict[str, Any]:
    excerpt = row if isinstance(row, str) else row.original
    source = {"fileName": page.file_name, "pageNumber": page.page_number, "excerpt": excerpt.strip()[:500]}
    if isinstance(row, Row) and row.box:
        source["box"] = row.box
    return source


def parse_amount(value: str) -> int:
    cleaned = re.sub(r"[^\d.]", "", value.replace(",", "").replace(" ", ""))
    try:
        amount = float(cleaned)
    except ValueError:
        return 0
    return round(amount) if 0 <= amount < 100_000_000 else 0


MONTHS = {name: index for index, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}


def date_parts(value: str) -> tuple[int, int, int] | None:
    """Year, month and day as written, without checking that the date exists."""
    value = value.strip()
    match = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-/.,]*([A-Za-z]{3})[a-z]*[\s\-/.,]*((?:20|19)\d{2})\b", value)
    if match and match.group(2).lower() in MONTHS:
        year, month, day = int(match.group(3)), MONTHS[match.group(2).lower()], int(match.group(1))
    else:
        # Letters inside a numeric date are OCR confusions: 2O26-1l-05.
        numeric = re.sub(r"(?<=[\d\-/.])[Oo]|[Oo](?=[\d\-/.])", "0", value)
        numeric = re.sub(r"(?<=[\d\-/.])[lI|]|[lI|](?=[\d\-/.])", "1", numeric)
        match = re.search(r"((?:19|20)\d{2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})(?!\d)", numeric)
        if match:
            year, month, day = map(int, match.groups())
        else:
            match = re.search(r"(?<!\d)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*((?:19|20)\d{2})(?!\d)", numeric)
            if not match:
                # 21/11/26: day first, as Indian hospitals write it. "20 26-11-21" is a broken four-digit year, not this.
                match = re.search(r"(?<![\d\-/.])(?<!\d\s)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{2})(?![\d\-/.])", numeric)
            if not match:
                return None
            day, month, year = map(int, match.groups())
            if year < 100:
                year += 2000 if year <= 40 else 1900
    return year, month, day


def normalize_date(value: str) -> str:
    try:
        return date(*parts).isoformat() if (parts := date_parts(value)) else ""
    except ValueError:
        return ""


def impossible_calendar_date(value: str) -> bool:
    """30 February or 31 April. Day 38 or month 17 is a misread digit, not a claim someone wrote."""
    parts = date_parts(value)
    return bool(parts and 1 <= parts[1] <= 12 and 29 <= parts[2] <= 31 and not normalize_date(value))


def clean_name(value: str) -> str:
    if has_devanagari(value):
        value = transliterate(re.sub(r"[^\u0900-\u097F .]", " ", value))
    value = re.sub(r"[^A-Za-z .'-]", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .-'")
    return re.sub(r"\b(?:years?|age|policy|admitted|discharged|collected|sex|date|ip no|uhid)\b.*$", "", value, flags=re.IGNORECASE).strip()


def valid_name(value: str) -> bool:
    return (
        bool(re.fullmatch(r"[A-Za-z][A-Za-z .'-]{2,59}", value))
        and len(value.split()) >= 2
        and not re.search(r"^(?:date|policy|treating|medical|final bill|presented|was|is)\b", value, re.IGNORECASE)
    )


# --------------------------------------------------------------------------- page classification


def classify_document(text: str, file_name: str = "") -> str:
    value = translate_labels(text).lower()
    if re.search(r"final bill|bill\s*/\s*invoice|tax invoice|particulars[\s\S]{0,100}amount", value):
        return "bill"
    if re.search(r"discharge\s+(?:summary|card)|date of admission[\s\S]{0,200}diagnosis", value):
        return "discharge"
    if re.search(r"starr health insurance|sum insured|member\s*:", value) and re.search(r"policy\s*no|sum insured|dob", value):
        return "id"
    if re.search(r"aadhaar|unique identification|election commission|income tax department", value):
        return "id"
    if re.search(r"prescription|\brx\b|\b(?:tab|cap|syp|inj)\b[. ]", value):
        return "prescription"
    if re.search(r"haemoglobin|hemoglobin|platelets|creatinine|diagnostics lab|laboratory report", value):
        return "lab"
    if re.search(r"date of admission|date of discharge", value):
        return "discharge"
    if re.search(r"\btotal\s*[\d,]", value) and len(re.findall(r"\d[\d,]*\.\d{2}\b", value)) >= 3:
        return "bill"
    if re.search(r"\bmbbs\b|\bm\.?d\b.*\bdr\b", value):  # letterhead of a handwritten note whose body OCR could not read
        return "prescription"
    return "other"


def classify_pages(document: OcrDocument) -> None:
    """Classify every page, so one PDF holding a bill, a discharge summary and an ID is split correctly."""
    previous = ""
    for page in document.pages:
        kind = classify_document("\n".join(row.text for row in page_rows(page)) or page.text, document.file_name)
        amounts = len(re.findall(r"\d[\d,]*\.\d{2}\b", page.text))
        if kind == "other" and previous == "bill" and amounts >= 2:
            kind = "bill"  # continuation page of an itemised bill
        elif kind == "other" and previous == "discharge" and len(page.text.split()) > 15:
            kind = "discharge"
        page.document_type = kind
        previous = kind if kind != "other" else previous
    kinds = [page.document_type for page in document.pages if page.document_type != "other"]
    document.document_type = kinds[0] if kinds else "other"


# --------------------------------------------------------------------------- field lookup


def label_match(page: PageText, pattern: str) -> dict[str, Any] | None:
    """Value for a label, on the same row or, when the row holds only the label, on the next row."""
    for index, row in enumerate(page.rows):
        match = re.search(pattern + r"\s*[:;\-.]*\s*(.*)$", row.text, re.IGNORECASE)
        if not match:
            continue
        value = match.group(match.lastindex or 1).strip(" |:;")
        if value:
            return {"value": value, "source": source_for(page, row)}
        if index + 1 < len(page.rows) and not re.search(r":\s*$", page.rows[index + 1].text):
            return {"value": page.rows[index + 1].text.strip(" |:;"), "source": source_for(page, page.rows[index + 1])}
    return None


NAME_LABELS = {
    "bill": r"^\W*(?:Patient(?:'?s)?(?: Name)?|Name(?: of (?:the )?patient)?)\b",
    "discharge": r"^\W*(?:Patient(?:'?s)?(?: Name)?|Name(?: of (?:the )?patient)?)\b",
    "prescription": r"^\W*(?:Patient(?: Name)?|Name)\b",
    "lab": r"^\W*(?:Patient(?: Name)?|Name)\b",
}


def extract_names(pages: list[PageText]) -> list[dict[str, Any]]:
    names = []
    for page in pages:
        if page.document_type == "id":
            result = extract_id_value([page], "Member")
        elif page.document_type in NAME_LABELS:
            result = label_match(page, NAME_LABELS[page.document_type])
        else:
            continue
        if result:
            value = clean_name(result["value"])
            if valid_name(value):
                names.append(
                    {"value": value, "source": result["source"], "documentType": page.document_type, "confidence": page.confidence}
                )
    return names


def parse_age(value: str) -> int:
    for pattern in (
        r"(\d{1,3})\s*[/\\|]\s*-?\s*[MF]\b",
        r"\b(\d{2})7[MF]\b",  # "35/M" read as "357M"
        r"^\D{0,3}(\d{1,3})(?=\D|$)",
    ):
        match = re.search(pattern, value, re.IGNORECASE)
        if match and 0 <= int(match.group(1)) <= 110:
            return int(match.group(1))
    return -1


def extract_ages(pages: list[PageText]) -> list[dict[str, Any]]:
    ages = []
    for page in pages:
        if page.document_type not in {"bill", "discharge"}:
            continue
        result = label_match(page, r"^\W*(?:Age\s*/\s*Sex|Age)\b")
        value = parse_age(result["value"]) if result else -1
        if result and value >= 0:
            ages.append({"value": value, "source": result["source"], "documentType": page.document_type})
    return ages


ID_LABELS = ("Member", "Policy No", "Plan", "DOB", "Sum insured")


def extract_id_value(pages: Iterable[PageText], label: str) -> dict[str, Any] | None:
    any_label = r"^\W*(?:" + "|".join(ID_LABELS) + r")\s*[:;\-|.]*\s*\W*$"
    for page in pages:
        if page.document_type != "id":
            continue
        for row in page.rows:
            match = re.search(rf"^\W*{re.escape(label)}\s*[:;\-|.]*\s*[~|.\s]*([\w$].*)$", row.text, re.IGNORECASE)
            if match:
                return {"value": match.group(1).strip(), "source": source_for(page, row)}
        # Column-wise OCR: a run of labels followed by a run of values in the same order.
        labels = [row for row in page.rows if re.search(any_label, row.text, re.IGNORECASE)]
        position = next(
            (index for index, row in enumerate(labels) if re.search(rf"^\W*{re.escape(label)}\b", row.text, re.IGNORECASE)), None
        )
        if position is None:
            continue
        last = page.rows.index(labels[-1])
        values = [row for row in page.rows[last + 1 :] if re.search(r"\w", row.text)]
        if position < len(values):
            return {"value": values[position].text, "source": source_for(page, values[position])}
    return None


# --------------------------------------------------------------------------- itemised bill


def categorize_line(description: str) -> str:
    value = re.sub(r"[^a-z ]", " ", description.lower())
    value = re.sub(r"\s+", " ", value).strip()
    if any(item in value or item.rstrip("s") in value for item in non_payable_items()):
        return "non_payable"
    checks = [
        ("ot", r"\bot\b|operation theat|theatre"),
        ("room_rent", r"room rent|room charge|icu rent|icu charge|bed charge|ward charge"),
        ("nursing", r"nursing"),
        ("surgeon", r"surgeon|surgery fee|surgical fee"),
        ("anaesthetist", r"an(?:a?e)sth"),
        ("doctor", r"doctor|consult|visit charge|physician"),
        ("pharmacy", r"pharmacy|medicine|drugs"),
        ("implants", r"implant|stent|intraocular|\biol\b"),
        ("consumables", r"consumable"),
        ("diagnostics", r"diagnostic|laborator|lab charge|radiology|x ray|\bscan\b|investigation|patholog"),
    ]
    return next((category for category, pattern in checks if re.search(pattern, value)), "other")


SKIP_ROW = re.compile(
    r"^\W*(?:particulars|description|amount|sub\s*-?\s*total|total|grand total|net (?:payable|amount)|carried forward|brought forward|authori[sz]ed|bill no"
    r"|bill date|invoice|patient|name\b|policy no|admitted|admission(?!\s+kit)|discharged?\b|date|room\s*:|age\b|sex\b|ip no|gstin|page\b|phone)",
    re.IGNORECASE,
)
CHARGE = re.compile(
    r"^\W*(?:[A-Za-z]+\s+){0,3}?(?:charges(?: for attendant)?|fees|rent|kit|toiletries|gloves|pharmacy|diagnostics|consumables|implants)\b",
    re.IGNORECASE,
)
SERIAL = re.compile(r"^\W*\d{1,2}[.)]?\s+(?=[A-Za-z])")  # serial number column
AMOUNT = r"(?:Rs\.?\s*|INR\s*)?(\d[\d,]*(?:\.\d{1,3})?)"


def tidy_money(text: str) -> str:
    """Close the gaps OCR leaves inside an amount: "97, 400.00", "107 , 400.90", "18, 990, 00", "400. 00"."""
    text = re.sub(r"(?<=\d)\s?,\s?(?=\d{2,3}(?:\D|$))", ",", text)
    text = re.sub(r"(?<=\d)\.\s(?=\d{2}(?:\D|$))", ".", text)
    return re.sub(r"(?<=\d{3}),\s?(?=\d{2}\W*$)", ".", text)


def extract_bill_lines(page: PageText) -> tuple[list[ExtractedLine], list[tuple[str, Row]]]:
    """Return priced lines, plus known charges whose amount OCR could not read."""
    output: list[ExtractedLine] = []
    unread: list[tuple[str, Row]] = []
    pending: tuple[str, Row] | None = None
    orphan: tuple[int, Row] | None = None  # an amount printed a little higher than its own label

    def drop_pending() -> None:
        nonlocal pending
        if pending and categorize_line(pending[0]) != "other":
            unread.append(pending)
        pending = None

    for row in page.rows:
        line = tidy_money(SERIAL.sub("", row.text.strip(" |")))
        above, orphan = orphan, None
        if SKIP_ROW.search(line):
            drop_pending()
            continue
        amount_only = re.fullmatch(rf"\W*{AMOUNT}\W*", line, re.IGNORECASE)
        if amount_only and re.search(r"\d", line):
            amount = parse_amount(amount_only.group(1))
            if pending and amount > 0:
                source = source_for(page, row)
                output.append(ExtractedLine(pending[0], categorize_line(pending[0]), amount, source))
                pending = None
            elif amount > 0:
                orphan = (amount, row)
            continue
        if above and not re.search(r"\d", line) and categorize_line(line) != "other":
            drop_pending()
            description = re.sub(r"\s+", " ", line).strip(" .:;-©")
            output.append(ExtractedLine(description, categorize_line(description), above[0], source_for(page, above[1])))
            continue
        match = re.match(rf"^\W*(.+?)[\s|:;©]+{AMOUNT}\W*$", line, re.IGNORECASE)
        if match:
            description = re.sub(r"\s+", " ", re.sub(r"[|]+", " ", match.group(1))).strip(" .:;-©")
            amount = parse_amount(match.group(2))
            if amount < 10 and CHARGE.match(line):
                amount = 0  # "Cosmetic charges ORO 1 1": noise, not one rupee
            known = categorize_line(description) != "other"
            looks_like_money = bool(re.search(r"[.,]\d{2,3}\b", match.group(2))) or amount >= 100
            if (
                re.search(r"[A-Za-z]{2}", description)
                and amount > 0
                and (known or looks_like_money)
                and not re.search(r"/\s*day", line, re.I)
            ):
                drop_pending()
                output.append(ExtractedLine(description, categorize_line(description), amount, source_for(page, row)))
                continue
        drop_pending()
        if (label := CHARGE.match(line)) and re.search(r"\d", line):
            unread.append((label.group(0).strip(" .:;-©"), row))  # the charge is clear but its amount is not
            continue
        if re.fullmatch(r"\W*[A-Za-z][A-Za-z /()&'.-]{1,60}\W*", line) and not re.search(
            r"clinic|hospital|centre|center|nursing home", line, re.I
        ):
            pending = (line.strip(" .:;-©"), row)
    drop_pending()
    return output, unread


def extract_total(page: PageText) -> dict[str, Any] | None:
    best = None
    for index, row in enumerate(page.rows):
        match = re.search(
            rf"^\W*(GRAND\s+TOTAL|NET\s+(?:PAYABLE|AMOUNT)|TOTAL)\b[^\d]*{AMOUNT}", tidy_money(SERIAL.sub("", row.text)), re.IGNORECASE
        )
        found = {"value": parse_amount(match.group(2)), "source": source_for(page, row)} if match else None
        if not found and re.fullmatch(r"\W*(?:GRAND\s+)?TOTAL\W*", row.text, re.IGNORECASE) and index + 1 < len(page.rows):
            for near in (index + 1, index - 1):  # the figure can sit a little lower or higher than its label
                figure = re.fullmatch(rf"\W*{AMOUNT}\W*", tidy_money(page.rows[near].text)) if near >= 0 else None
                if figure:
                    found = {"value": parse_amount(figure.group(1)), "source": source_for(page, page.rows[near])}
                    break
        if found and found["value"]:
            best = found
    return best


def extract_room(page: PageText) -> dict[str, Any]:
    for row in page.rows:
        match = re.search(r"\bRoom\b(?!\s+rent)[^:;]*[:;]\s*(.+)$", row.text, re.IGNORECASE)
        if not match:
            continue
        value = match.group(1)
        rent = re.search(r"(?:Rs\.?|INR|@)\s*([\d,]+)(?:\.\d{2})?\s*(?:/|per)?\s*day", value, re.IGNORECASE)
        days = re.search(r"day[s]?\s*[x×*]\s*(\d{1,3})", value, re.IGNORECASE) or re.search(r"[x×]\s*(\d{1,3})", value, re.IGNORECASE)
        return {
            "rentPerDay": parse_amount(rent.group(1)) if rent else 0,
            "days": int(days.group(1)) if days else 0,
            "isIcu": bool(re.search(r"\bICU\b|intensive|\b[IL1]CU\b", value, re.IGNORECASE)),
        }
    return {"rentPerDay": 0, "days": 0, "isIcu": False}


def extract_bill_number(page: PageText) -> str:
    for row in page.rows:
        match = re.search(r"\b(?:Bill|Invoice)\s*(?:No|Number|#)\W*([A-Z0-9][A-Z0-9/\-]*\d[A-Z0-9/\-]*)", row.text, re.IGNORECASE)
        if match:
            return match.group(1).strip("/-").upper()
    return ""


def normalize_bill_number(value: str) -> str:
    """Stable form for matching: OCR reads the same number as SUN/2026/50119 or SUN-2O26-5O119."""
    return re.sub(r"[^A-Z0-9]", "", value.upper()).translate(str.maketrans("OIL", "011"))


def raw_amount(excerpt: str) -> str:
    match = re.search(rf"{AMOUNT}\W*$", tidy_money(excerpt))
    return match.group(1) if match else ""


def drop_stray_paise(lines: list[ExtractedLine], total: dict[str, Any] | None) -> None:
    """On a bill of whole rupees, "18,000.60" is a misread ".00", so it must not round up to 18,001."""
    raws = [raw_amount(line.source["excerpt"]) for line in lines]
    if len(lines) < 3 or sum(raw.endswith(".00") for raw in raws) < 0.6 * len(lines):
        return
    for line, raw in zip(lines, raws, strict=True):
        if re.search(r"\.\d\d$", raw) and parse_amount(raw) == line.amount:
            line.amount = parse_amount(raw[:-3])
    if total and re.search(r"\.\d\d$", raw := raw_amount(total["source"]["excerpt"])) and parse_amount(raw) == total["value"]:
        total["value"] = parse_amount(raw[:-3])


class Bill:
    """One invoice, possibly spread over several pages."""

    def __init__(self, pages: list[PageText]):
        self.pages = pages
        self.number = next((number for page in pages if (number := extract_bill_number(page))), "")
        self.lines: list[ExtractedLine] = []
        self.unread: list[tuple[str, PageText, Row]] = []
        for page in pages:
            lines, unread = extract_bill_lines(page)
            self.lines.extend(lines)
            self.unread.extend((description, page, row) for description, row in unread)
        self.total = next((total for page in reversed(pages) if (total := extract_total(page))), None)
        drop_stray_paise(self.lines, self.total)
        rooms = [extract_room(page) for page in pages]
        self.room = next((room for room in rooms if room["rentPerDay"] or room["days"]), rooms[0])

    @property
    def signature(self) -> tuple:
        return tuple(sorted((line.category, line.amount) for line in self.lines))


def group_bills(pages: list[PageText]) -> list[Bill]:
    groups: list[list[PageText]] = []
    for page in pages:
        if page.document_type != "bill":
            continue
        previous = groups[-1][-1] if groups else None
        number = extract_bill_number(page)
        running = next((n for item in groups[-1] if (n := extract_bill_number(item))), "") if groups else ""
        # A page belongs to the running invoice until that invoice has printed its total.
        continues = (
            previous is not None
            and previous.file_name == page.file_name
            and extract_total(previous) is None
            and (not number or not running or number == running)
        )
        if continues:
            groups[-1].append(page)
        else:
            groups.append([page])
    return [Bill(group) for group in groups]


def distinct_bills(bills: list[Bill]) -> list[Bill]:
    """Drop repeated copies of the same invoice inside one claim (a re-scan has a different file hash)."""
    output: list[Bill] = []
    for bill in bills:
        twin = next(
            (
                item
                for item in output
                if (bill.number and normalize_bill_number(bill.number) == normalize_bill_number(item.number))
                or (bill.lines and bill.signature == item.signature)
            ),
            None,
        )
        if twin is None:
            output.append(bill)
        elif reconciles(bill) and not reconciles(twin):
            output[output.index(twin)] = bill
    return output


def reconciles(bill: Bill) -> bool:
    return bool(bill.total and bill.lines and abs(bill.total["value"] - sum(line.amount for line in bill.lines)) <= 1)


# --------------------------------------------------------------------------- guarded OCR repair


def alternatives(raw: str) -> set[int]:
    """Other amounts the same glyphs could stand for when OCR confuses or drops a separator."""
    digits = re.sub(r"\D", "", raw)
    options = {parse_amount(raw)}
    for cut in (1, 2, 3):
        if len(digits) > cut + 1:
            options.add(round(int(digits) / 10**cut))
    last_comma = raw.rfind(",")
    if last_comma > 0:
        options.add(parse_amount(raw[:last_comma].replace(",", "") + "." + raw[last_comma + 1 :]))
    return {value for value in options if value > 0}


def is_noisy(line: ExtractedLine) -> bool:
    """Something unreadable stands between the label and the amount, so the front of the amount may be lost too."""
    label = CHARGE.match(line.description)
    return bool(label) and label.end() < len(line.description.rstrip(" .:;-"))


def is_smudged(line: ExtractedLine) -> bool:
    """Gaps inside the figure or stray paise: the digits next to them are doubtful as well."""
    return not re.search(r"(?<![\d,.] )(?<![\d,.])\d{1,3}(?:,\d{2,3})*\.00\W*$", line.source["excerpt"])


def misread(line: ExtractedLine, meant: int) -> bool:
    """18,990 for 18,000, or 200 for 1,200: the same figure with a few glyphs lost. 40,000 more is not a misreading."""
    a, b = str(line.amount), str(meant)
    if len(a) == len(b):
        return (is_noisy(line) or is_smudged(line)) and a[0] == b[0] and sum(x != y for x, y in zip(a, b, strict=True)) <= 2
    return is_noisy(line) and len(b) == len(a) + 1 and b.endswith(a)


def repair_amounts(bill: Bill, warnings: list[str]) -> None:
    """Fix one misread amount only when exactly one reading makes the lines equal the printed total.

    The printed total is independent evidence, so a repair is accepted only if it closes the gap to the rupee.
    A tampered total normally cannot be explained by a separator error and stays flagged.
    """
    if not bill.total or not bill.lines:
        return
    printed = bill.total["value"]
    gap = printed - sum(line.amount for line in bill.lines)
    if abs(gap) <= 1:
        return
    settled = set()  # already corrected once; a second correction would only be fitting the total
    for line in bill.lines:
        raw = re.search(rf"{AMOUNT}\W*$", line.source["excerpt"])
        # No single charge can exceed the whole bill: "6,000,006" is "6,000.00" with the point read as a comma.
        if line.amount > printed and raw and "," in raw.group(1):
            whole, _, decimals = raw.group(1).rpartition(",")
            repaired = parse_amount(f"{whole.replace(',', '')}.{decimals}")
            if 0 < repaired <= printed:
                warnings.append(
                    f"OCR amount for {line.description} read as {raw.group(1)}, more than the whole bill; ₹{repaired:,} was used."
                )
                line.amount = repaired
                settled.add(id(line))
    gap = printed - sum(line.amount for line in bill.lines)
    if abs(gap) <= 1:
        return
    fixes = []
    for line in bill.lines:
        match = re.search(rf"{AMOUNT}\W*$", line.source["excerpt"])
        raw = match.group(1) if match else str(line.amount)
        meant = line.amount + gap
        if meant > 0 and id(line) not in settled and misread(line, meant):
            fixes.append((line, meant, raw))
        elif not re.fullmatch(r"\d{1,3}(?:,\d{2,3})*\.00", raw) or line.amount > printed:
            fixes += [(line, value, raw) for value in alternatives(raw) if value != line.amount and abs(gap - (value - line.amount)) <= 1]
    rent = bill.room["rentPerDay"] * bill.room["days"]
    if not fixes:
        # The bill states the rent per day and the days, which is separate evidence for the room-rent line.
        fixes += [
            (line, rent, str(line.amount)) for line in bill.lines if line.category == "room_rent" and rent and line.amount + gap == rent
        ]
    if len(fixes) == 1:
        line, value, raw = fixes[0]
        warnings.append(f"OCR amount for {line.description} read as {raw}; ₹{value:,} is the only reading that matches the printed total.")
        line.amount = value
        return
    known = [item for item in bill.unread if categorize_line(item[0]) != "other"]
    if len(known) == 1 and 0 < gap and (categorize_line(known[0][0]) != "non_payable" or gap <= 2_000):
        description, page, row = known[0]
        bill.lines.append(ExtractedLine(description, categorize_line(description), gap, source_for(page, row)))
        warnings.append(f"Amount for {description} was unreadable; ₹{gap:,} was derived from the printed total. Confirm on the bill.")
        return
    options = [
        value for value in alternatives(re.sub(r"^.*?(?=\d)", "", bill.total["source"]["excerpt"])) if abs(value - (printed - gap)) <= 1
    ]
    if options:
        warnings.append(f"Printed total read as ₹{printed:,}; ₹{options[0]:,} matches the line items.")
        bill.total["value"] = options[0]


def repair_room(room: dict[str, Any], lines: list[ExtractedLine], stay_days: int, warnings: list[str]) -> dict[str, Any]:
    """Cross-check the per-day rent against the billed room-rent line, which decides the proportionate deduction."""
    room = dict(room)
    billed = sum(line.amount for line in lines if line.category == "room_rent")
    if not billed:
        return room
    rent, days = room["rentPerDay"], room["days"]
    if rent and days and rent * days == billed:
        return room
    if rent and billed % rent == 0 and 0 < billed // rent <= 365:
        room["days"] = billed // rent
        return room
    basis = days or stay_days
    if basis > 0:
        room["rentPerDay"], room["days"] = round(billed / basis), basis
        warnings.append(f"Room rent per day set to ₹{room['rentPerDay']:,} from the billed room rent over {basis} day(s).")
    return room


# --------------------------------------------------------------------------- claim assembly


def choose_patient(names: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The name most documents agree on, so one altered document cannot change the reported patient."""
    if not names:
        return None
    priority = {"discharge": 0, "bill": 1, "id": 2, "lab": 3, "prescription": 4}
    ordered = sorted(names, key=lambda item: priority.get(item.get("documentType", ""), 5))
    support = [sum(not names_differ(item["value"], other["value"], 1) for other in names) for item in ordered]
    return ordered[support.index(max(support))]


ADMISSION = r"(?:Date (?:& time )?of (?:admission|adm\b)|Admission date|Adm\.? date|Admitted(?: on)?|D\.?\s?O\.?\s?A\b)"
DISCHARGE = r"(?:Date (?:& time )?of (?:discharge|disch\b)|Discharge date|Disch\.? date|Discharged(?: on)?|D\.?\s?O\.?\s?D\b)"


def dated(pages: list[PageText], pattern: str) -> list[dict[str, Any]]:
    found = []
    for page in pages:
        match = label_match(page, rf"^\W*{pattern}")
        if not (match and date_parts(match["value"])):
            # Both dates on one row, "DOA: 21/11/26  DOD: 24/11/26", or a sentence above that starts with the label.
            later = (
                {"value": hit.group(1), "source": source_for(page, row)}
                for row in page.rows
                if (hit := re.search(rf"\b{pattern}[\s:;.\-]*(\d.*)$", row.text, re.IGNORECASE)) and date_parts(hit.group(1))
            )
            match = next(later, None)
        if match:
            value = normalize_date(match["value"])
            if value or impossible_calendar_date(match["value"]):
                found.append({**match, "value": value, "written": match["value"], "documentType": page.document_type})
    return found


def days_between(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def clean_diagnosis(value: str) -> str:
    value = re.sub(r"\s*[(\[{]\s*\w{0,2}[\d.]{2,6}\w?\s*[)\]}]\s*$", "", value)  # an ICD code, its letter sometimes lost
    value = re.sub(r"\s*[\(\[{]?\s*[A-Za-z$]\s?\d[\dOo][\d.OoXx]*\s*[\)\]}]?\s*$", "", value).strip(" .,:;-|")
    return re.sub(r"\s+", " ", value)


def extract_claim(documents: list[OcrDocument]) -> ExtractionOutput:
    pages: list[PageText] = []
    for document in documents:
        if any(not page.document_type for page in document.pages):
            classify_pages(document)
        pages.extend(
            PageText(document.file_name, page.page_number, page.text, page.document_type, page.confidence, page_rows(page))
            for page in document.pages
        )
    warnings: list[str] = []
    quality_flags: list[str] = []  # integrity signals, reported as fraud flags
    review_flags: list[str] = []  # incomplete or conflicting evidence, routed to an officer but not called fraud
    field_sources: dict[str, dict[str, Any]] = {}

    bills = distinct_bills(group_bills(pages))
    bill = max(bills, key=lambda item: (len(item.lines), bool(item.total)), default=None)
    if len(bills) > 1:
        warnings.append(f"{len(bills)} different bills found; the most detailed one ({bill.number or 'no number'}) was adjudicated.")
        review_flags.append("multiple_bills")
    if bill:
        repair_amounts(bill, warnings)
    lines = bill.lines if bill else []
    discharges = [page for page in pages if page.document_type == "discharge"]
    dated_pages = discharges + (bill.pages if bill else [])

    names, ages = extract_names(pages), extract_ages(pages)
    patient = choose_patient(names)
    if patient:
        field_sources["patient_name"] = patient["source"]

    admissions, discharged = dated(dated_pages, ADMISSION), dated(dated_pages, DISCHARGE)
    unreal = [item for item in admissions + discharged if not item["value"]]
    admissions, discharged = ([item for item in items if item["value"]] for items in (admissions, discharged))
    if unreal:
        quality_flags.append("impossible_dates")
        warnings.append(f"Impossible date '{unreal[0]['written'][:20]}' in {unreal[0]['source']['fileName']}: that day does not exist.")
    admission, discharge = next(iter(admissions), None), next(iter(discharged), None)
    billed_days = bill.room["days"] if bill else 0
    if len({item["value"] for item in admissions}) > 1 or len({item["value"] for item in discharged}) > 1:
        # Prefer the pair that agrees with the number of days the hospital billed.
        pairs = [(a, d) for a in admissions for d in discharged if billed_days and days_between(a["value"], d["value"]) == billed_days]
        if pairs:
            admission, discharge = pairs[0]
        review_flags.append("date_mismatch")
        warnings.append("Admission or discharge dates differ between the discharge summary and the bill.")
    if admission:
        field_sources["admission_date"] = admission["source"]
    if discharge:
        field_sources["discharge_date"] = discharge["source"]

    # A reversed pair on any single document is an integrity signal, whichever pair is reported.
    reversed_pair = any(
        a["source"]["fileName"] == d["source"]["fileName"] and d["value"] < a["value"] for a in admissions for d in discharged
    ) or bool(admission and discharge and discharge["value"] < admission["value"])
    if reversed_pair:
        quality_flags.append("impossible_dates")

    diagnosis_match = next((match for page in discharges if (match := label_match(page, r"^\W*(?:Final |Provisional )?Diagnosis\b"))), None)
    if not diagnosis_match:
        diagnosis_match = next((match for page in pages if (match := label_match(page, r"^\W*(?:Final |Provisional )?Diagnosis\b"))), None)
    diagnosis = clean_diagnosis(diagnosis_match["value"]) if diagnosis_match else ""
    if diagnosis_match:
        field_sources["diagnosis"] = diagnosis_match["source"]
    procedure_match = next((match for page in discharges if (match := label_match(page, r"^\W*Procedure\b"))), None)

    printed_total = bill.total["value"] if bill and bill.total else 0
    calculated_total = sum(line.amount for line in lines)
    total_mismatch = printed_total > 0 and calculated_total > 0 and abs(printed_total - calculated_total) > 1
    if total_mismatch:
        quality_flags.append("total_mismatch")
        warnings.append(f"Printed total ₹{printed_total:,} differs from line-item sum ₹{calculated_total:,}.")
    if bill and bill.total:
        field_sources["total_billed"] = bill.total["source"]
    elif lines:
        field_sources["total_billed"] = lines[-1].source
        warnings.append("No printed total was found; the billed total is the sum of the line items.")

    discharge_date = discharge["value"] if discharge else ""
    if admission and discharge_date and discharge_date < admission["value"]:
        discharge_date = (date.fromisoformat(admission["value"]) + timedelta(days=max(1, billed_days or 1))).isoformat()
        warnings.append(
            f"Impossible discharge date {discharge['value']} normalized provisionally to {discharge_date} from the billed stay; officer confirmation required."
        )
    stay = days_between(admission["value"], discharge_date) if admission and discharge_date else 0
    room = repair_room(bill.room, lines, stay, warnings) if bill else {"rentPerDay": 0, "days": 0, "isIcu": False}

    fields = {
        "patient_name": patient["value"] if patient else "",
        "admission_date": admission["value"] if admission else "",
        "discharge_date": discharge_date,
        "diagnosis": diagnosis,
        "total_billed": calculated_total if total_mismatch else (printed_total or calculated_total),
    }
    missing = [key for key, value in fields.items() if not value]
    warnings.extend(f"Missing required field: {key}" for key in missing)
    if not lines:
        warnings.append("No itemized bill lines could be extracted.")
    if missing or not lines:
        review_flags.append("missing_fields")
    for line in lines:
        if line.category == "other":
            warnings.append(f"'{line.description}' is not a known charge type; it was treated as payable. Confirm against the policy.")

    dob, sum_insured, plan = (extract_id_value(pages, label) for label in ("DOB", "Sum insured", "Plan"))
    id_text = "\n".join(row.text for page in pages if page.document_type == "id" for row in page.rows)
    plan_match = re.search(r"Starr\s+(?:Smart Health|Family Floater|Senior Care)", id_text, re.IGNORECASE)
    sum_match = re.search(r"(\d[\d,]{4,})", sum_insured["value"]) if sum_insured else None
    hospital = next(
        (row.text.strip(" |") for page in (bill.pages if bill else []) for row in page.rows[:3] if re.search(r"[A-Za-z]{3}", row.text)), ""
    )

    return ExtractionOutput(
        fields=fields,
        field_sources=field_sources,
        lines=lines,
        printed_total=printed_total,
        calculated_total=calculated_total,
        bill_number=bill.number if bill else "",
        room=room,
        quality_flags=list(dict.fromkeys(quality_flags)),
        review_flags=list(dict.fromkeys(review_flags)),
        warnings=warnings,
        names=names,
        ages=ages,
        date_of_birth=normalize_date(dob["value"]) if dob else "",
        plan_from_id=plan_match.group(0) if plan_match else (plan["value"] if plan else ""),
        sum_insured_from_id=parse_amount(sum_match.group(1)) if sum_match else 0,
        hospital=hospital,
        procedure=procedure_match["value"] if procedure_match else "",
    )


def average_confidence(pages: list[OcrPage]) -> int:
    return round(sum(page.confidence for page in pages) / len(pages)) if pages else 0


def document_type_counts(documents: list[OcrDocument]) -> dict[str, int]:
    return dict(Counter(page.document_type or document.document_type for document in documents for page in document.pages))
