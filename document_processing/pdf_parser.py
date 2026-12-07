"""PDF text extraction (pypdf) for detection/analysis. Layout-preserving edits require PDF->DOCX conversion."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from document_processing.docx_parser import InvalidResumeError


@dataclass
class PdfContent:
    pages: list[str] = field(default_factory=list)
    page_count: int = 0

    @property
    def text(self) -> str:
        return "\n".join(self.pages)

    @property
    def lines(self) -> list[str]:
        return [ln.strip() for ln in self.text.splitlines() if ln.strip()]


def read_pdf(path: str | Path) -> PdfContent:
    p = Path(path)
    if not p.exists():
        raise InvalidResumeError("Resume file not found.")
    try:
        reader = PdfReader(str(p))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise InvalidResumeError("The PDF is password-protected.")
            except Exception as exc:  # noqa: BLE001
                raise InvalidResumeError("The PDF is password-protected.") from exc
        pages = [(pg.extract_text() or "") for pg in reader.pages]
    except InvalidResumeError:
        raise
    except (PdfReadError, ValueError, OSError) as exc:
        raise InvalidResumeError("Could not read the PDF file. It may be corrupted.") from exc
    content = PdfContent(pages=pages, page_count=len(pages))
    if not content.text.strip():
        raise InvalidResumeError(
            "No selectable text found in this PDF (it looks scanned/image-based). Please upload a DOCX or a text-based PDF.")
    return content


def pdf_page_count(path: str | Path) -> int:
    try:
        return len(PdfReader(str(path)).pages)
    except Exception:  # noqa: BLE001
        return 0
