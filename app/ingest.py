import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

MAX_CHARS = 20_000
SUPPORTED = {".pdf", ".docx", ".txt"}


class IngestError(ValueError):
    """Raised for unsupported, empty, or oversized documents."""


def _read_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _read_docx(path: Path) -> str:
    return "\n".join(p.text for p in Document(str(path)).paragraphs)


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def load_document(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise IngestError(f"Unsupported file type: {suffix}")

    if suffix == ".pdf":
        raw = _read_pdf(path)
    elif suffix == ".docx":
        raw = _read_docx(path)
    else:
        raw = path.read_text(encoding="utf-8", errors="ignore")

    text = _normalize(raw)
    if not text:
        raise IngestError("No extractable text (scanned PDF?)")
    if len(text) > MAX_CHARS:
        raise IngestError(f"Document too long: {len(text)} chars (max {MAX_CHARS})")
    return text