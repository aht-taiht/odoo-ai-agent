"""Extract plain text from non-image attachments (PDF, Excel, Word, CSV, text).

Vision models cannot read office/PDF binaries, so we extract text server-side
and feed it to the model as text. Heavy libraries are imported lazily inside
each handler so the Odoo module still loads on servers where they are absent —
a missing library degrades to a friendly notice instead of crashing the turn.

Images are NOT handled here; they go to the model inline via ``multimodal``.
"""

import csv
import io
import logging

_logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 20000  # cap extracted text per file to bound prompt size
OCR_LANG = "vie+eng"    # Vietnamese + English for scanned invoices

PDF_MIMETYPES = {"application/pdf"}
XLSX_MIMETYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
DOCX_MIMETYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
CSV_MIMETYPES = {"text/csv", "application/csv"}
TEXT_MIMETYPES = {"text/plain", "application/json", "text/json", "text/markdown"}


class MissingDependency(Exception):
    """A required extraction library is not installed on this server."""


def extract_text(att):
    """Return extracted text for a document attachment.

    - ``None`` if the format is not a handled document (e.g. an image or zip).
    - A notice string ``[Không đọc được <name>: ...]`` if handled but extraction
      failed (corrupt file or missing library) — never raises.
    - The extracted text (truncated to ``MAX_TEXT_CHARS``) on success.
    """
    raw = att.raw.content  # Odoo 20: raw content, `datas` (base64) is gone
    if not raw:
        return None
    handler = _route((att.mimetype or "").lower(), (att.name or "").lower())
    if handler is None:
        return None
    try:
        text = handler(raw)
    except MissingDependency as exc:
        _logger.warning("Cannot read %s: missing library %s", att.name, exc)
        return f"[Không đọc được {att.name}: máy chủ thiếu thư viện {exc}]"
    except Exception as exc:  # noqa: BLE001 — corrupt/unsupported content
        _logger.warning("Extraction failed for %s: %s", att.name, exc)
        return f"[Không đọc được {att.name}: {type(exc).__name__}]"
    return _truncate(text or "")


def _route(mimetype, name):
    if mimetype in PDF_MIMETYPES or name.endswith(".pdf"):
        return _extract_pdf
    if mimetype in XLSX_MIMETYPES or name.endswith(".xlsx"):
        return _extract_xlsx
    if mimetype in DOCX_MIMETYPES or name.endswith(".docx"):
        return _extract_docx
    if mimetype in CSV_MIMETYPES or name.endswith(".csv"):
        return _extract_csv
    if mimetype in TEXT_MIMETYPES or name.endswith((".txt", ".json", ".md")):
        return _extract_plain
    return None


def _truncate(text):
    if len(text) > MAX_TEXT_CHARS:
        return text[:MAX_TEXT_CHARS] + "\n…[nội dung bị cắt bớt]"
    return text


# -- per-format handlers (lazy imports) ---------------------------------------

def _extract_plain(raw):
    return raw.decode("utf-8", "replace")


def _extract_csv(raw):
    text = raw.decode("utf-8", "replace")
    # Normalise to pipe-separated rows so the model reads it as a table.
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return text
    return "\n".join(" | ".join(cell for cell in row) for row in rows)


def _extract_xlsx(raw):
    try:
        import openpyxl
    except ImportError:
        raise MissingDependency("openpyxl")
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        out.append(f"## Sheet: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c) for c in row]
            if any(cells):
                out.append(" | ".join(cells))
    return "\n".join(out)


def _extract_docx(raw):
    try:
        import docx
    except ImportError:
        raise MissingDependency("python-docx")
    document = docx.Document(io.BytesIO(raw))
    parts = [p.text for p in document.paragraphs if p.text]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _extract_pdf(raw):
    """Text-layer PDF via pdfplumber; fall back to OCR for scanned PDFs."""
    text = _pdf_text_layer(raw)
    if text and text.strip():
        return text
    return _pdf_ocr(raw)


def _pdf_text_layer(raw):
    try:
        import pdfplumber
    except ImportError:
        raise MissingDependency("pdfplumber")
    out = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            out.append(page.extract_text() or "")
    return "\n".join(out)


def _pdf_ocr(raw):
    try:
        import pytesseract
        from pdf2image import convert_from_bytes
    except ImportError as exc:
        raise MissingDependency(exc.name or "pytesseract/pdf2image")
    images = convert_from_bytes(raw, dpi=200)
    return "\n".join(
        pytesseract.image_to_string(im, lang=OCR_LANG) for im in images)
