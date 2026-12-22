"""Render one page of an original document for the officer's evidence viewer."""

import io
import threading

import pypdfium2 as pdfium
from PIL import Image, ImageOps

_pdf_lock = threading.Lock()  # PDFium is not thread safe
MAX_SIDE = 1600


def is_pdf(data: bytes) -> bool:
    return b"%PDF" in data[:1024]


def upright(data: bytes) -> Image.Image:
    """Open a photo with its EXIF rotation applied, so OCR boxes and the displayed image share one orientation."""
    return ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")


def page_count(data: bytes) -> int:
    if not is_pdf(data):
        return 1
    with _pdf_lock:
        document = pdfium.PdfDocument(data)
        try:
            return len(document)
        finally:
            document.close()


def pdf_part(data: bytes, first: int, last: int) -> bytes:
    """A smaller PDF holding pages first..last (1-based, inclusive)."""
    with _pdf_lock:
        source, target, output = pdfium.PdfDocument(data), pdfium.PdfDocument.new(), io.BytesIO()
        try:
            target.import_pages(source, list(range(first - 1, last)))
            target.save(output)
        finally:
            target.close()
            source.close()
    return output.getvalue()


def render_page(data: bytes, page_number: int, max_side: int = MAX_SIDE) -> Image.Image:
    if is_pdf(data):
        with _pdf_lock:
            document = pdfium.PdfDocument(data)
            try:
                page = document[page_number - 1]
                width, height = page.get_size()
                image = page.render(scale=max_side / max(width, height)).to_pil().convert("RGB")
            finally:
                document.close()
    else:
        image = upright(data)
    image.thumbnail((max_side, max_side))
    return image


def page_jpeg(data: bytes, page_number: int) -> bytes:
    output = io.BytesIO()
    render_page(data, page_number).save(output, "JPEG", quality=82)
    return output.getvalue()
