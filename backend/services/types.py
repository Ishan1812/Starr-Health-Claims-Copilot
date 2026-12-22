from dataclasses import dataclass, field
from typing import Any, Literal

DocumentType = Literal["bill", "discharge", "prescription", "id", "lab", "other"]


@dataclass
class ClaimFile:
    file_name: str
    content_type: str
    source_url: str | None = None
    storage_key: str | None = None
    data: bytes | None = None


@dataclass
class OcrPage:
    page_number: int
    text: str
    confidence: int
    # Visual rows: {"text": str, "box": [x0, y0, x1, y1]} with coordinates normalised to the page (0..1).
    rows: list[dict[str, Any]] = field(default_factory=list)
    document_type: str = ""


@dataclass
class OcrDocument:
    file_name: str
    content_type: str
    sha256: str
    document_type: str
    provider: str
    pages: list[OcrPage]
    source_url: str | None = None
    storage_key: str | None = None


@dataclass
class Row:
    """One visual row. `text` is normalised for parsing, `original` is what the page says."""

    text: str
    original: str
    box: list[float] | None = None


@dataclass
class PageText:
    file_name: str
    page_number: int
    text: str
    document_type: str
    confidence: int = 90
    rows: list[Row] = field(default_factory=list)


@dataclass
class ExtractedLine:
    description: str
    category: str
    amount: int
    source: dict[str, Any]


@dataclass
class ExtractionOutput:
    fields: dict[str, Any]
    field_sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    lines: list[ExtractedLine] = field(default_factory=list)
    printed_total: int = 0
    calculated_total: int = 0
    bill_number: str = ""
    room: dict[str, Any] = field(default_factory=lambda: {"rentPerDay": 0, "days": 0, "isIcu": False})
    quality_flags: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    names: list[dict[str, Any]] = field(default_factory=list)
    ages: list[dict[str, Any]] = field(default_factory=list)
    date_of_birth: str = ""
    plan_from_id: str = ""
    sum_insured_from_id: int = 0
    hospital: str = ""
    procedure: str = ""
    review_flags: list[str] = field(default_factory=list)
    bill_page_shas: list[str] = field(default_factory=list)
