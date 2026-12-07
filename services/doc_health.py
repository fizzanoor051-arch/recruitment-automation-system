"""Real document-pipeline self-tests used by the Integrations page. Each test builds its own temporary
fixture, runs the real parser/converter and reports the actual outcome or error."""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass
class HealthResult:
    name: str
    ok: bool
    message: str
    warning: str = ""


def _sample_docx(path: Path) -> None:
    from docx import Document
    doc = Document()
    doc.add_heading("Health Check Resume", level=1)
    doc.add_paragraph("Professional Summary")
    doc.add_paragraph("Engineer with experience in Python and SQL.")
    doc.save(str(path))


def _sample_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawString(72, 720, "Health Check Resume")
    c.drawString(72, 700, "Engineer with experience in Python and SQL.")
    c.save()


def test_docx_parsing() -> HealthResult:
    try:
        from document_processing.docx_parser import document_text, load_docx
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.docx"
            _sample_docx(p)
            text = document_text(load_docx(p))
        return HealthResult("DOCX parsing", "Python" in text, f"Parsed {len(text)} characters." if "Python" in text
                            else "Parsed file but expected text was missing.")
    except Exception as exc:  # noqa: BLE001
        return HealthResult("DOCX parsing", False, f"{type(exc).__name__}: {exc}")


def test_pdf_parsing() -> HealthResult:
    try:
        from document_processing.pdf_parser import read_pdf
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.pdf"
            _sample_pdf(p)
            content = read_pdf(p)
        text = getattr(content, "text", "") or ""
        return HealthResult("PDF parsing", "Python" in text, f"Extracted {len(text)} characters." if "Python" in text
                            else "PDF opened but text extraction returned no expected text.")
    except Exception as exc:  # noqa: BLE001
        return HealthResult("PDF parsing", False, f"{type(exc).__name__}: {exc}")


def test_pdf_to_docx() -> HealthResult:
    try:
        from document_processing.document_converter import pdf_to_docx
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "t.pdf", Path(tmp) / "o.docx"
            _sample_pdf(src)
            res = pdf_to_docx(src, out)
            good = res.ok and out.is_file() and out.stat().st_size > 0
        return HealthResult("PDF to DOCX", good, res.message or ("Converted." if good else "Conversion failed."),
                            "Degraded fidelity (text-only fallback)." if res.degraded else "")
    except Exception as exc:  # noqa: BLE001
        return HealthResult("PDF to DOCX", False, f"{type(exc).__name__}: {exc}")


def test_docx_to_pdf() -> HealthResult:
    try:
        from document_processing.document_converter import docx_to_pdf
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "t.docx", Path(tmp) / "o.pdf"
            _sample_docx(src)
            res = docx_to_pdf(src, out)
            good = res.ok and out.is_file() and out.stat().st_size > 0
        return HealthResult("DOCX to PDF", good, res.message or ("Converted." if good else "Conversion failed."),
                            "Degraded fidelity (fallback renderer, layout may differ)." if res.degraded else "")
    except Exception as exc:  # noqa: BLE001
        return HealthResult("DOCX to PDF", False, f"{type(exc).__name__}: {exc}")


def library_status() -> dict[str, bool]:
    """Which libraries/tools are actually importable/installed right now."""
    import importlib.util
    import shutil
    status = {name: importlib.util.find_spec(mod) is not None for name, mod in
              (("python-docx", "docx"), ("pdf2docx", "pdf2docx"), ("docx2pdf", "docx2pdf"), ("pypdf", "pypdf"),
               ("reportlab", "reportlab"), ("pypdfium2", "pypdfium2"), ("pytesseract (OCR)", "pytesseract"))}
    status["tesseract binary (OCR)"] = shutil.which("tesseract") is not None
    status["LibreOffice"] = bool(shutil.which("soffice") or shutil.which("libreoffice"))
    return status
