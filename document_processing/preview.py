"""Visual page previews (PNG) for the review UI. Uses pypdfium2 to rasterise a PDF."""
from __future__ import annotations

import hashlib
from pathlib import Path

from config.logging_config import get_logger
from document_processing.document_converter import docx_to_pdf

log = get_logger(__name__)


def render_pdf_pages(pdf_path: str | Path, max_pages: int = 3, scale: float = 1.4) -> list[bytes]:
    """Return PNG bytes for the first pages of a PDF. Empty list if the renderer is unavailable."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        log.info("pypdfium2 not installed; visual preview unavailable")
        return []
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        out = []
        import io
        for i in range(min(len(pdf), max_pages)):
            img = pdf[i].render(scale=scale).to_pil()
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            out.append(buf.getvalue())
        return out
    finally:
        pdf.close()


def preview_docx(docx_path: str | Path, cache_dir: str | Path, max_pages: int = 3) -> tuple[list[bytes], str]:
    """Render a DOCX to page images (via PDF conversion). Returns (images, note)."""
    docx_path, cache_dir = Path(docx_path), Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{docx_path.resolve()}{docx_path.stat().st_mtime_ns}".encode()).hexdigest()[:12]
    pdf = cache_dir / f"preview_{key}.pdf"
    if not pdf.exists():
        res = docx_to_pdf(docx_path, pdf, allow_degraded=False)
        if not res.ok:
            return [], "Visual preview needs Microsoft Word or LibreOffice installed."
    imgs = render_pdf_pages(pdf, max_pages)
    return imgs, "" if imgs else "Visual preview needs the pypdfium2 package."
