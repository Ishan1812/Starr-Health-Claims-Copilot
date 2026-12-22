import csv
import io
import ipaddress
import math
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from statistics import median
from urllib.parse import unquote, urljoin, urlparse

import httpx

from ..config import get_settings
from .extraction import average_confidence, classify_pages, normalize_ocr_text, sha256
from .images import is_pdf, page_count, pdf_part, render_page, upright
from .layout import build_rows
from .types import ClaimFile, OcrDocument, OcrPage

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".txt": "text/plain",
}
MAX_FILE_BYTES = 25 * 1024 * 1024
RETRY_STATUS = {408, 429, 500, 502, 503, 504}


def content_type_for(file_name: str, fallback: str = "") -> str:
    if fallback and fallback not in {"application/octet-stream", "binary/octet-stream"}:
        return fallback
    return CONTENT_TYPES.get(Path(file_name).suffix.lower(), "application/octet-stream")


def _wait(response: httpx.Response, attempt: int) -> float:
    try:
        return min(20.0, float(response.headers.get("retry-after", "")))
    except ValueError:
        return min(20.0, 1.5 * 2**attempt)


def _azure_request(client: httpx.Client, method: str, url: str, attempts: int = 6, **options) -> httpx.Response:
    """The free and small tiers throttle at a few calls per second, so honour Retry-After instead of failing."""
    for attempt in range(attempts):
        try:
            response = client.request(method, url, **options)
        except httpx.TransportError:
            if attempt == attempts - 1:
                raise
            time.sleep(1.5 * 2**attempt)
            continue
        if response.status_code not in RETRY_STATUS or attempt == attempts - 1:
            return response
        time.sleep(_wait(response, attempt))
    raise RuntimeError("Document Intelligence did not respond")


def azure_pages(analysis: dict) -> list[OcrPage]:
    content = analysis.get("content", "")
    pages = []
    for index, page in enumerate(analysis.get("pages", []), start=1):
        fragments = [
            {"text": line.get("content", ""), "polygon": line.get("polygon") or []} for line in page.get("lines", []) if line.get("content")
        ]
        rows = build_rows(fragments, float(page.get("width") or 0), float(page.get("height") or 0))
        if rows:
            text = "\n".join(row["text"] for row in rows)
        else:
            text = "\n".join(
                content[span.get("offset", 0) : span.get("offset", 0) + span.get("length", 0)] for span in page.get("spans", [])
            )
        scores = [word["confidence"] for word in page.get("words", []) if isinstance(word.get("confidence"), int | float)]
        confidence = round(sum(scores) / len(scores) * 100) if scores else (90 if text else 0)
        pages.append(OcrPage(page.get("pageNumber", index), normalize_ocr_text(text), confidence, rows))
    if not pages and content:
        pages.append(OcrPage(1, normalize_ocr_text(content), 90))
    return pages


def azure_analyze(file: ClaimFile) -> tuple[list[OcrPage], str]:
    if not get_settings().azure_ocr_configured or file.data is None:
        raise RuntimeError("Azure Document Intelligence requires endpoint, key and document bytes")
    data, content_type = file.data, content_type_for(file.file_name, file.content_type)
    if is_pdf(data):
        content_type = "application/pdf"
    elif content_type.startswith("image/"):
        buffer, image = io.BytesIO(), upright(data)
        image.thumbnail((3600, 3600))  # keeps large phone photos under the 4 MB free-tier limit
        image.save(buffer, "JPEG", quality=88)
        data, content_type = buffer.getvalue(), "image/jpeg"
    pages = _azure_read(data, content_type)
    # The free tier silently reads only the first two pages, so send whatever came back missing in parts.
    expected = page_count(file.data)
    while pages and len(pages) < expected:
        first = len(pages) + 1
        part = _azure_read(pdf_part(file.data, first, min(expected, first + 1)), "application/pdf")
        if not part:
            raise RuntimeError(f"Document Intelligence returned no text for page {first} of {file.file_name}")
        for offset, page in enumerate(part):
            page.page_number = first + offset
        pages += part
    return pages, "azure-document-intelligence"


def _azure_read(data: bytes, content_type: str) -> list[OcrPage]:
    settings = get_settings()
    url = f"{settings.azure_di_endpoint.rstrip('/')}/documentintelligence/documentModels/{settings.azure_di_model}:analyze"
    headers = {"Ocp-Apim-Subscription-Key": settings.azure_di_key}
    with httpx.Client(timeout=45) as client:
        response = _azure_request(
            client,
            "POST",
            url,
            params={"api-version": settings.azure_di_api_version},
            headers={**headers, "Content-Type": content_type},
            content=data,
        )
        if response.status_code != 202:
            raise RuntimeError(f"Document Intelligence submission failed ({response.status_code}): {response.text[:400]}")
        operation = response.headers.get("Operation-Location")
        if not operation:
            raise RuntimeError("Document Intelligence did not return Operation-Location")
        deadline = time.monotonic() + settings.ocr_timeout_ms / 1000
        while time.monotonic() < deadline:
            time.sleep(1)
            polled = _azure_request(client, "GET", operation, headers=headers)
            if polled.status_code >= 400:
                raise RuntimeError(f"Document Intelligence polling failed ({polled.status_code})")
            result = polled.json()
            if result.get("status") == "succeeded":
                return azure_pages(result.get("analyzeResult", {}))
            if result.get("status") == "failed":
                raise RuntimeError(result.get("error", {}).get("message", "Document Intelligence analysis failed"))
    raise RuntimeError("Document Intelligence analysis timed out")


def _tesseract_page(image_path: Path, width: int, height: int, number: int, languages: str) -> OcrPage:
    result = subprocess.run(
        ["tesseract", str(image_path), "stdout", "-l", languages, "--psm", "4", "tsv"],
        capture_output=True,
        timeout=120,
        check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # documents already run in parallel; nested threads thrash the CPU
    )
    lines: dict[tuple, dict] = {}
    scores = []
    for item in csv.DictReader(io.StringIO(result.stdout.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE):
        word = (item.get("text") or "").strip()
        if not word or float(item["conf"]) < 0:
            continue
        left, top, wide, high = (int(item[key]) for key in ("left", "top", "width", "height"))
        scores.append(float(item["conf"]))
        key = (item["block_num"], item["par_num"], item["line_num"])
        line = lines.setdefault(key, {"words": [], "centres": [], "box": [left, top, left + wide, top + high]})
        line["words"].append(word)
        line["centres"].append((left + wide / 2, top + high / 2))
        box = line["box"]
        line["box"] = [min(box[0], left), min(box[1], top), max(box[2], left + wide), max(box[3], top + high)]
    # Tesseract reports upright boxes even on a tilted photo, so the tilt comes from how its words climb along a line.
    slopes = [
        (line["centres"][-1][1] - line["centres"][0][1]) / run
        for line in lines.values()
        if (run := line["centres"][-1][0] - line["centres"][0][0]) > width * 0.12
    ]
    slope = median(slopes) if len(slopes) >= 3 else 0.0
    fragments = []
    for line in lines.values():
        x0, y0, x1, y1 = line["box"]
        rise = min(abs(slope) * (x1 - x0), (y1 - y0) * 0.6)
        left_top, right_top = (y0, y0 + rise) if slope >= 0 else (y0 + rise, y0)
        left_bottom, right_bottom = (y1 - rise, y1) if slope >= 0 else (y1, y1 - rise)
        polygon = [x0, left_top, x1, right_top, x1, right_bottom, x0, left_bottom]
        fragments.append({"text": " ".join(line["words"]), "polygon": polygon})
    rows = build_rows(fragments, width, height, math.atan(slope))
    return OcrPage(
        number, normalize_ocr_text("\n".join(row["text"] for row in rows)), round(sum(scores) / len(scores)) if scores else 0, rows
    )


def local_available() -> bool:
    return shutil.which("tesseract") is not None


def local_analyze(file: ClaimFile) -> tuple[list[OcrPage], str]:
    if file.data is None:
        raise RuntimeError("Local OCR requires document bytes")
    if content_type_for(file.file_name, file.content_type) == "text/plain":
        return [OcrPage(1, normalize_ocr_text(file.data.decode("utf-8", errors="replace")), 100)], "local-tesseract"
    if not local_available():
        raise RuntimeError("OCR is not configured: set the Azure Document Intelligence endpoint and key, or install Tesseract")
    pages = []
    with tempfile.TemporaryDirectory(prefix="starr-ocr-") as directory:
        for number in range(1, page_count(file.data) + 1):
            image = render_page(file.data, number, 2200)
            if max(image.size) < 1600:
                scale = 1600 / max(image.size)
                image = image.resize((round(image.width * scale), round(image.height * scale)))
            path = Path(directory) / f"page-{number}.png"
            image.save(path)
            pages.append(_tesseract_page(path, image.width, image.height, number, get_settings().ocr_languages))
    return pages, "local-tesseract"


def analyze_document(file: ClaimFile) -> OcrDocument:
    if not file.data:
        raise RuntimeError(f"{file.file_name} is empty (400)")
    if get_settings().azure_ocr_configured:
        try:
            pages, provider = azure_analyze(file)
        except Exception:
            if not local_available():
                raise
            pages, provider = local_analyze(file)
    else:
        pages, provider = local_analyze(file)
    document = OcrDocument(
        file_name=file.file_name,
        source_url=file.source_url,
        storage_key=file.storage_key,
        content_type="application/pdf" if is_pdf(file.data) else content_type_for(file.file_name, file.content_type),
        sha256=sha256(file.data),
        pages=pages,
        document_type="other",
        provider=provider,
    )
    classify_pages(document)
    return document


# --------------------------------------------------------------------------- downloads


def assert_public_host(hostname: str) -> None:
    """Block server-side requests to internal addresses, including public names that resolve to private ones."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(hostname, None)}
    except socket.gaierror as error:
        raise RuntimeError(f"Document host {hostname} could not be resolved") from error
    if any(not ipaddress.ip_address(address.split("%")[0]).is_global for address in addresses):
        raise RuntimeError("Private document hosts are blocked")


def download_document(url: str, index: int) -> ClaimFile:
    settings = get_settings()
    current = url
    with httpx.Client(follow_redirects=False, timeout=45) as client:
        for _ in range(6):
            parsed = urlparse(current)
            trusted = settings.allow_local_files and parsed.hostname in {"localhost", "127.0.0.1", "host.docker.internal"}
            if parsed.scheme not in ({"http", "https"} if trusted else {"https"}):
                raise RuntimeError("Only public HTTPS document URLs are accepted")
            if not trusted:
                assert_public_host(parsed.hostname or "")
            with client.stream("GET", current) as response:
                if response.is_redirect:
                    current = urljoin(current, response.headers["location"])
                    continue
                if response.status_code >= 400:
                    raise RuntimeError(f"Document download failed ({response.status_code}) for {parsed.hostname}")
                data = bytearray()
                for block in response.iter_bytes():
                    data += block
                    if len(data) > MAX_FILE_BYTES:
                        raise RuntimeError("Document exceeds the 25 MB limit (413)")
                content_type = response.headers.get("content-type", "").split(";")[0]
            file_name = re.sub(r"[\x00-\x1f]", "", unquote(Path(urlparse(url).path).name)) or f"document-{index + 1}.pdf"
            return ClaimFile(file_name=file_name, source_url=url, content_type=content_type_for(file_name, content_type), data=bytes(data))
    raise RuntimeError("Too many redirects while downloading the document")


def document_confidence(document: OcrDocument) -> int:
    return average_confidence(document.pages)
