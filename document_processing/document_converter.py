"""DOCX<->PDF conversion with optional backends. Nothing is assumed to be installed; each backend is probed."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from config.logging_config import get_logger
from document_processing.pdf_parser import read_pdf

log = get_logger(__name__)


@dataclass
class ConversionResult:
    ok: bool
    backend: str = ""
    degraded: bool = False       # True when layout fidelity is NOT preserved (text-only fallback)
    message: str = ""


def word_available() -> bool:
    """Microsoft Word COM backend (Windows only)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Word.Application"))
        return True
    except Exception:  # noqa: BLE001
        return False


def _word_com_convert(docx_path: Path, pdf_path: Path) -> bool:
    """Convert with Microsoft Word through COM (pywin32). Windows + Word only; fails safely otherwise."""
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        return False
    pythoncom.CoInitialize()
    word = doc = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(str(docx_path.resolve()), ReadOnly=True)
        doc.SaveAs2(str(pdf_path.resolve()), FileFormat=17)   # 17 = wdFormatPDF
        return pdf_path.exists()
    except Exception as exc:  # noqa: BLE001
        log.warning("Word COM conversion failed: %s", exc)
        return False
    finally:
        try:
            if doc is not None:
                doc.Close(False)
            if word is not None:
                word.Quit()
        except Exception:  # noqa: BLE001
            pass
        pythoncom.CoUninitialize()


def libreoffice_path() -> str | None:
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if os.path.exists(p):
            return p
    return None


def available_backends() -> dict[str, bool]:
    try:
        import docx2pdf  # noqa: F401
        d2p = sys.platform == "win32"
    except Exception:  # noqa: BLE001
        d2p = False
    try:
        import pdf2docx  # noqa: F401
        p2d = True
    except Exception:  # noqa: BLE001
        p2d = False
    return {"word_com": word_available(), "docx2pdf": d2p and word_available(), "libreoffice": libreoffice_path() is not None,
            "pdf2docx": p2d, "reportlab_fallback": True}


def docx_to_pdf(docx_path: str | Path, pdf_path: str | Path, allow_degraded: bool = True) -> ConversionResult:
    docx_path, pdf_path = Path(docx_path), Path(pdf_path)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    # 1) docx2pdf / Word COM (Windows with Word)
    if word_available():
        try:
            from docx2pdf import convert
            convert(str(docx_path), str(pdf_path))
            if pdf_path.exists():
                return ConversionResult(True, "docx2pdf(Word)")
        except Exception as exc:  # noqa: BLE001
            log.warning("docx2pdf failed: %s", exc)
    # 1b) Microsoft Word COM (optional backend)
    if word_available() and _word_com_convert(docx_path, pdf_path):
        return ConversionResult(True, "word_com")
    # 2) LibreOffice headless
    lo = libreoffice_path()
    if lo:
        try:
            with tempfile.TemporaryDirectory() as td:
                proc = subprocess.run([lo, "--headless", "--convert-to", "pdf", "--outdir", td, str(docx_path)],
                                      capture_output=True, timeout=120,
                                      env={**os.environ, "HOME": os.environ.get("HOME", td)})
                produced = Path(td) / (docx_path.stem + ".pdf")
                if proc.returncode == 0 and produced.exists():
                    shutil.move(str(produced), str(pdf_path))
                    return ConversionResult(True, "libreoffice")
                log.warning("LibreOffice conversion failed: %s", proc.stderr[:300])
        except (subprocess.SubprocessError, OSError) as exc:
            log.warning("LibreOffice error: %s", exc)
    # 3) degraded text-only PDF
    if not allow_degraded:
        return ConversionResult(False, message="No DOCX->PDF converter available (install Microsoft Word or LibreOffice).")
    try:
        _text_pdf(docx_path, pdf_path)
        return ConversionResult(True, "reportlab_text", degraded=True,
                                message="PDF generated WITHOUT original layout (install Word or LibreOffice for faithful PDFs).")
    except Exception as exc:  # noqa: BLE001
        log.error("Fallback PDF failed: %s", exc)
        return ConversionResult(False, message="PDF export failed.")


def _text_pdf(docx_path: Path, pdf_path: Path) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape
    from document_processing.docx_parser import flatten_paragraphs, load_docx
    doc = load_docx(docx_path)
    styles = getSampleStyleSheet()
    story = []
    for ref in flatten_paragraphs(doc):
        if ref.text.strip():
            story.append(Paragraph(escape(ref.text), styles["BodyText"]))
        else:
            story.append(Spacer(1, 6))
    SimpleDocTemplate(str(pdf_path), pagesize=letter).build(story or [Paragraph(" ", styles["BodyText"])])


def pdf_to_docx(pdf_path: str | Path, docx_path: str | Path) -> ConversionResult:
    """Convert a text-based PDF into an editable DOCX. pdf2docx preserves layout best; fallback is text-only."""
    pdf_path, docx_path = Path(pdf_path), Path(docx_path)
    docx_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from pdf2docx import Converter
        cv = Converter(str(pdf_path))
        try:
            cv.convert(str(docx_path))
        finally:
            cv.close()
        if docx_path.exists():
            return ConversionResult(True, "pdf2docx")
    except ImportError:
        log.info("pdf2docx not installed; using text fallback")
    except Exception as exc:  # noqa: BLE001
        log.warning("pdf2docx failed: %s", exc)
    from docx import Document
    from document_processing.structure_extractor import heading_name
    content = read_pdf(pdf_path)
    d = Document()
    for line in content.lines:
        p = d.add_paragraph()
        r = p.add_run(line)
        if heading_name(line):
            r.bold = True
    d.save(str(docx_path))
    return ConversionResult(True, "text_fallback", degraded=True,
                            message="PDF converted as plain text; original visual layout could not be preserved. "
                                    "Install pdf2docx or supply a DOCX for exact formatting.")
