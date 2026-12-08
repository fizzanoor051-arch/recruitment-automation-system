"""Format-preserving text replacement and formatting fingerprints (python-docx + raw XML)."""
from __future__ import annotations

import copy
from dataclasses import dataclass

from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from document_processing.docx_parser import flatten_paragraphs


def _has_hyperlink(p: Paragraph) -> bool:
    return p._p.find(qn("w:hyperlink")) is not None


def set_paragraph_text(p: Paragraph, new_text: str) -> bool:
    """Replace text while keeping paragraph properties and run formatting.

    - Bold label prefix ('Languages:') is kept as its own run when new text starts with it.
    - Otherwise the dominant (longest) run receives the text; other runs are emptied (not deleted) so
      paragraph structure, bookmarks, numbering and spacing stay intact.
    Returns False if the paragraph cannot be safely edited (hyperlinks / no runs).
    """
    if _has_hyperlink(p):
        return False
    runs = list(p.runs)
    if not runs:
        return False
    first = runs[0]
    if first.bold and len(runs) > 1 and first.text.strip() and new_text.startswith(first.text.strip()):
        rest = new_text[len(first.text):] if new_text.startswith(first.text) else new_text[len(first.text.strip()):]
        body_run = next((r for r in runs[1:] if r.text.strip() and not r.bold), None) or next((r for r in runs[1:] if r.text), None) or runs[1]
        body_run.text = rest
        for r in runs[1:]:
            if r is not body_run:
                r.text = ""
        return True
    dominant = max(runs, key=lambda r: len(r.text))
    dominant.text = new_text
    for r in runs:
        if r is not dominant:
            r.text = ""
    return True


@dataclass(frozen=True)
class ParaFingerprint:
    style: str
    alignment: str
    space_before: object
    space_after: object
    line_spacing: object
    left_indent: object
    runs: tuple   # (font, size, bold, italic, underline, color)


def _run_fp(r) -> tuple:
    color = None
    try:
        if r.font.color is not None and r.font.color.type is not None and r.font.color.rgb is not None:
            color = str(r.font.color.rgb)
    except Exception:  # noqa: BLE001
        color = None
    return (r.font.name, r.font.size.pt if r.font.size else None, bool(r.bold), bool(r.italic), bool(r.underline), color)


def paragraph_fingerprint(p: Paragraph) -> ParaFingerprint:
    pf = p.paragraph_format
    return ParaFingerprint(
        style=p.style.name if p.style is not None else "",
        alignment=str(p.alignment), space_before=pf.space_before, space_after=pf.space_after,
        line_spacing=pf.line_spacing, left_indent=pf.left_indent,
        runs=tuple(_run_fp(r) for r in p.runs if r.text.strip()))


def snapshot_formatting(doc) -> list[ParaFingerprint]:
    return [paragraph_fingerprint(r.paragraph) for r in flatten_paragraphs(doc)]


def page_setup(doc) -> list[tuple]:
    return [(s.page_width, s.page_height, s.left_margin, s.right_margin, s.top_margin, s.bottom_margin,
             s.orientation) for s in doc.sections]


def compare_formatting(original, modified) -> list[str]:
    """Return human-readable formatting differences between two documents with the same paragraph layout."""
    issues: list[str] = []
    if page_setup(original) != page_setup(modified):
        issues.append("Page size/margins/orientation changed")
    a, b = flatten_paragraphs(original), flatten_paragraphs(modified)
    if len(a) != len(b):
        issues.append(f"Paragraph count changed ({len(a)} -> {len(b)})")
        return issues
    for i, (ra, rb) in enumerate(zip(a, b)):
        fa, fb = paragraph_fingerprint(ra.paragraph), paragraph_fingerprint(rb.paragraph)
        if (fa.style, fa.alignment, fa.space_before, fa.space_after, fa.line_spacing, fa.left_indent) != \
           (fb.style, fb.alignment, fb.space_before, fb.space_after, fb.line_spacing, fb.left_indent):
            issues.append(f"Paragraph {i}: paragraph formatting changed")
        elif ra.text == rb.text and fa.runs != fb.runs:
            issues.append(f"Paragraph {i}: run formatting changed")
        elif (ra.text != rb.text and fa.runs and fb.runs
              and {(x[0], x[1], x[5]) for x in fa.runs} != {(x[0], x[1], x[5]) for x in fb.runs}):
            issues.append(f"Paragraph {i}: font/size/color of rewritten text differs from original")
    return issues


def copy_run_formatting(src_run, dst_run) -> None:
    """Copy rPr XML from one run to another."""
    src_rpr = src_run._r.rPr
    if src_rpr is None:
        return
    dst_run._r.remove(dst_run._r.rPr) if dst_run._r.rPr is not None else None
    dst_run._r.insert(0, copy.deepcopy(src_rpr))
