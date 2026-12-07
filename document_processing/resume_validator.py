"""Validation of a customized resume against the original: structure, integrity and layout checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from document_processing.docx_parser import (count_tables, document_text, flatten_paragraphs, header_footer_text,
                                              load_docx)
from document_processing.pdf_parser import pdf_page_count
from document_processing.structure_extractor import DATE_RE, extract_sections, split_skill_line
from document_processing.style_preserver import compare_formatting
from services.skill_extractor import extract_skills
from services.text_utils import norm_ws, numbers_in


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings, "info": self.info}


def _dates(text: str) -> set[str]:
    return {norm_ws(m.group(0)).lower() for m in DATE_RE.finditer(text)}


def validate_documents(original, modified, verified_skills: list[str] | None = None,
                       original_pages: int | None = None, modified_pages: int | None = None,
                       check_formatting: bool = True) -> ValidationReport:
    """original/modified are python-docx Documents."""
    rep = ValidationReport()
    o_refs, m_refs = flatten_paragraphs(original), flatten_paragraphs(modified)
    o_text, m_text = document_text(original), document_text(modified)

    # structure
    if len(o_refs) != len(m_refs):
        rep.errors.append(f"Missing/extra paragraphs: {len(o_refs)} originally vs {len(m_refs)} now")
    if count_tables(original) != count_tables(modified):
        rep.errors.append("Table count changed")
    if header_footer_text(original) != header_footer_text(modified):
        rep.errors.append("Header/footer content changed")

    # empty sections / missing content
    o_secs, m_secs = extract_sections(o_refs), extract_sections(m_refs)
    for name in o_secs:
        if name not in m_secs:
            rep.errors.append(f"Section heading missing after customization: {name}")
        elif m_secs[name].is_empty and not o_secs[name].is_empty:
            rep.errors.append(f"Section became empty: {name}")
    if len(m_text) < 0.7 * len(o_text):
        rep.errors.append("Document lost more than 30% of its text")

    # integrity
    lost_dates = _dates(o_text) - _dates(m_text)
    if lost_dates:
        rep.errors.append(f"Dates altered or removed: {', '.join(sorted(lost_dates))}")
    new_numbers = numbers_in(m_text) - numbers_in(o_text)
    if new_numbers:
        rep.errors.append(f"New numeric claims not present in the original: {', '.join(sorted(new_numbers))}")
    allowed = {s.lower() for s in extract_skills(o_text)} | {s.lower() for s in (verified_skills or [])}
    invented = [s for s in extract_skills(m_text) if s.lower() not in allowed]
    if invented:
        rep.errors.append(f"Technologies not verified for this candidate were introduced: {', '.join(invented)}")
    # employers/titles live in short protected lines: they must be untouched
    # skills lines may be REORDERED but never gain/lose items; they are excluded from the exact short-line check
    o_skill_refs = o_secs["Technical Skills"].paragraphs if "Technical Skills" in o_secs else []
    m_skill_refs = m_secs["Technical Skills"].paragraphs if "Technical Skills" in m_secs else []
    skill_texts = {norm_ws(r.text) for r in o_skill_refs}
    if len(o_skill_refs) == len(m_skill_refs):
        for ro, rm in zip(o_skill_refs, m_skill_refs):
            _, a, _ = split_skill_line(ro.text)
            _, b, _ = split_skill_line(rm.text)
            if sorted(x.lower() for x in a) != sorted(x.lower() for x in b):
                rep.errors.append(f"Skills line items added/removed: '{ro.text[:50]}'")
    o_lines = {norm_ws(r.text) for r in o_refs if r.text.strip() and len(r.text.strip()) < 60} - skill_texts
    m_lines = {norm_ws(r.text) for r in m_refs if r.text.strip()}
    lost_lines = [l for l in o_lines if l not in m_lines]
    if lost_lines:
        rep.errors.append(f"Short factual lines (titles/employers/headings) were changed: {lost_lines[:3]}")

    # growth / overflow
    growth = len(m_text) / max(1, len(o_text))
    rep.info["text_growth"] = round(growth, 3)
    if growth > 1.12:
        rep.warnings.append(f"Text grew by {int((growth - 1) * 100)}%: risk of page overflow")

    # page count
    if original_pages and modified_pages:
        rep.info["pages"] = (original_pages, modified_pages)
        if modified_pages != original_pages:
            rep.warnings.append(f"Page count changed: {original_pages} -> {modified_pages}")

    # formatting
    if check_formatting:
        fmt = compare_formatting(original, modified)
        rep.info["formatting_differences"] = len(fmt)
        for issue in fmt[:10]:
            rep.warnings.append(f"Formatting: {issue}")
    return rep


def validate_files(original_docx: str | Path, modified_docx: str | Path, verified_skills=None,
                   original_pdf: str | Path | None = None, modified_pdf: str | Path | None = None) -> ValidationReport:
    return validate_documents(load_docx(original_docx), load_docx(modified_docx), verified_skills,
                              pdf_page_count(original_pdf) if original_pdf else None,
                              pdf_page_count(modified_pdf) if modified_pdf else None)
