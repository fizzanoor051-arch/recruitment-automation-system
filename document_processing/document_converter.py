
"""DOCX <-> PDF conversion with safe optional backends.

DOCX-to-PDF avoids Microsoft Word COM automation because
COM automation can crash Python on some Windows environments.

LibreOffice is preferred. ReportLab provides a text-only fallback.
"""
from __future__ import annotations

import os
import shutil
import subprocess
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
    degraded: bool = False
    message: str = ""


def libreoffice_path() -> str | None:
    """Find LibreOffice executable."""
    for name in ("soffice", "libreoffice"):
        path = shutil.which(name)
        if path:
            return path

    possible_paths = (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    )

    for path in possible_paths:
        if os.path.exists(path):
            return path

    return None


def available_backends() -> dict[str, bool]:
    """Report the conversion backends actually supported by this module."""
    try:
        import pdf2docx  # noqa: F401
        pdf2docx_available = True
    except Exception:  # noqa: BLE001
        pdf2docx_available = False

    return {
        "word_com": False,
        "docx2pdf": False,
        "libreoffice": libreoffice_path() is not None,
        "pdf2docx": pdf2docx_available,
        "reportlab_fallback": True,
    }


def docx_to_pdf(
    docx_path: str | Path,
    pdf_path: str | Path,
    allow_degraded: bool = True,
) -> ConversionResult:
    """Convert DOCX to PDF without using Windows Word COM automation."""
    docx_path = Path(docx_path)
    pdf_path = Path(pdf_path)

    if not docx_path.exists():
        return ConversionResult(
            False,
            message="DOCX source file does not exist.",
        )

    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Preferred backend: LibreOffice headless.
    lo = libreoffice_path()

    if lo:
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                proc = subprocess.run(
                    [
                        lo,
                        "--headless",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        temp_dir,
                        str(docx_path.resolve()),
                    ],
                    capture_output=True,
                    timeout=120,
                    env={
                        **os.environ,
                        "HOME": os.environ.get("HOME", temp_dir),
                    },
                )

                produced_pdf = (
                    Path(temp_dir) / f"{docx_path.stem}.pdf"
                )

                if proc.returncode == 0 and produced_pdf.exists():
                    shutil.move(
                        str(produced_pdf),
                        str(pdf_path),
                    )

                    return ConversionResult(
                        True,
                        backend="libreoffice",
                        degraded=False,
                        message="DOCX converted using LibreOffice.",
                    )

                log.warning(
                    "LibreOffice conversion failed: %s",
                    proc.stderr[:300],
                )

        except (subprocess.SubprocessError, OSError) as exc:
            log.warning(
                "LibreOffice conversion error: %s",
                exc,
            )

    # 2. Text-only fallback using ReportLab.
    if not allow_degraded:
        return ConversionResult(
            False,
            message=(
                "No safe DOCX-to-PDF converter is available. "
                "Install LibreOffice to preserve document layout."
            ),
        )

    try:
        _text_pdf(docx_path, pdf_path)

        return ConversionResult(
            True,
            backend="reportlab_text",
            degraded=True,
            message=(
                "PDF generated without original DOCX layout. "
                "Install LibreOffice for better formatting preservation."
            ),
        )

    except Exception as exc:  # noqa: BLE001
        log.exception(
            "ReportLab PDF fallback failed: %s",
            exc,
        )

        return ConversionResult(
            False,
            message="PDF export failed.",
        )


def _text_pdf(
    docx_path: Path,
    pdf_path: Path,
) -> None:
    """Generate a text-only PDF from DOCX paragraphs."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )
    from xml.sax.saxutils import escape

    from document_processing.docx_parser import (
        flatten_paragraphs,
        load_docx,
    )

    document = load_docx(docx_path)
    styles = getSampleStyleSheet()

    story = []

    for paragraph in flatten_paragraphs(document):
        text = paragraph.text.strip()

        if text:
            safe_text = escape(text).replace("\n", "<br/>")
            story.append(
                Paragraph(
                    safe_text,
                    styles["BodyText"],
                )
            )
            story.append(Spacer(1, 4))
        else:
            story.append(Spacer(1, 6))

    if not story:
        story.append(
            Paragraph(" ", styles["BodyText"])
        )

    SimpleDocTemplate(
        str(pdf_path),
        pagesize=letter,
    ).build(story)


def pdf_to_docx(
    pdf_path: str | Path,
    docx_path: str | Path,
) -> ConversionResult:
    """Convert PDF to editable DOCX.

    pdf2docx is preferred. A plain-text fallback is used if
    pdf2docx is unavailable or conversion fails.
    """
    pdf_path = Path(pdf_path)
    docx_path = Path(docx_path)

    if not pdf_path.exists():
        return ConversionResult(
            False,
            message="PDF source file does not exist.",
        )

    docx_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Preferred backend: pdf2docx.
    try:
        from pdf2docx import Converter

        converter = Converter(str(pdf_path))

        try:
            converter.convert(str(docx_path))
        finally:
            converter.close()

        if docx_path.exists():
            return ConversionResult(
                True,
                backend="pdf2docx",
                degraded=False,
                message="PDF converted using pdf2docx.",
            )

    except ImportError:
        log.info(
            "pdf2docx is not installed; using text fallback."
        )

    except Exception as exc:  # noqa: BLE001
        log.warning(
            "pdf2docx conversion failed: %s",
            exc,
        )

    # 2. Plain-text fallback.
    try:
        from docx import Document

        from document_processing.structure_extractor import (
            heading_name,
        )

        content = read_pdf(pdf_path)
        document = Document()

        for line in content.lines:
            paragraph = document.add_paragraph()
            run = paragraph.add_run(line)

            if heading_name(line):
                run.bold = True

        document.save(str(docx_path))

        return ConversionResult(
            True,
            backend="text_fallback",
            degraded=True,
            message=(
                "PDF converted as plain text. "
                "Original visual layout could not be preserved."
            ),
        )

    except Exception as exc:  # noqa: BLE001
        log.exception(
            "PDF-to-DOCX fallback failed: %s",
            exc,
        )

        return ConversionResult(
            False,
            message="PDF-to-DOCX conversion failed.",
        )
