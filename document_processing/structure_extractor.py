"""Section detection for resumes (works with body paragraphs, tables and nested tables)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from docx.text.paragraph import Paragraph

from document_processing.docx_parser import ParagraphRef

SECTION_ALIASES: dict[str, list[str]] = {
    "Professional Summary": ["professional summary", "summary", "profile", "professional profile", "career summary",
                             "objective", "career objective", "about me", "executive summary", "summary of qualifications"],
    "Work Experience": ["work experience", "professional experience", "experience", "employment history", "work history",
                        "employment", "career history", "relevant experience"],
    "Project Experience": ["project experience", "projects", "key projects", "academic projects", "personal projects"],
    "Technical Skills": ["technical skills", "skills", "core competencies", "technical expertise", "key skills",
                         "technologies", "skills summary", "technical proficiency", "technical summary"],
    "Education": ["education", "academic background", "educational qualifications", "academic qualifications"],
    "Certifications": ["certifications", "certificates", "licenses and certifications", "licenses & certifications",
                       "training & certifications", "training and certifications"],
    "Achievements": ["achievements", "awards", "accomplishments", "awards and achievements", "honors"],
}
_ALIAS_LOOKUP = {a: name for name, aliases in SECTION_ALIASES.items() for a in aliases}

DATE_RE = re.compile(
    r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4})|\b(19|20)\d{2}\b|\bpresent\b|\bcurrent\b|\b\d{1,2}/\d{4}\b",
    re.IGNORECASE)


def heading_name(text: str) -> Optional[str]:
    t = re.sub(r"[\s:\-–—•|*_#]+$", "", re.sub(r"^[\s\-–—•|*_#]+", "", (text or "").strip())).lower()
    t = re.sub(r"\s+", " ", t)
    if not t or len(t) > 45:
        return None
    return _ALIAS_LOOKUP.get(t)


def is_protected(text: str) -> bool:
    """Lines that must never be rewritten: dates/job headers, very short lines, contact lines."""
    t = (text or "").strip()
    if len(t) < 30:
        return True
    if re.search(r"@|https?://|linkedin\.com|\+?\d[\d\-\s().]{8,}\d", t) and len(t) < 120:
        return True
    if DATE_RE.search(t) and len(t) < 110:
        return True
    return False


@dataclass
class Section:
    name: str
    heading: Optional[Paragraph] = None
    paragraphs: list[ParagraphRef] = field(default_factory=list)
    implicit: bool = False

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs if p.text.strip())

    @property
    def is_empty(self) -> bool:
        return not any(p.text.strip() for p in self.paragraphs)


def extract_sections(refs: list[ParagraphRef], heading_fn=None, reset_on_cell_change: bool = False) -> dict[str, Section]:
    """Walk paragraphs in reading order; a heading starts a new section. Unmatched leading prose becomes an
    implicit Professional Summary if no explicit summary heading exists.

    heading_fn: custom heading recogniser (for unusual styles). reset_on_cell_change: sections never
    continue across table cells (sidebar / two-column layouts)."""
    heading_fn = heading_fn or heading_name
    sections: dict[str, Section] = {}
    current: Optional[Section] = None
    preamble: list[ParagraphRef] = []
    last_cell = None
    for ref in refs:
        text = ref.text.strip()
        if not text:
            continue
        if reset_on_cell_change:
            cell = ref.table_path[:3] if ref.table_depth else None
            if cell != last_cell:
                current = None
                last_cell = cell
        name = heading_fn(text)
        if name:
            if name in sections:  # repeated heading (e.g. two-column layouts): continue same section
                current = sections[name]
            else:
                current = Section(name=name, heading=ref.paragraph)
                sections[name] = current
            continue
        if current is None:
            preamble.append(ref)
        else:
            current.paragraphs.append(ref)
    if "Professional Summary" not in sections:
        long_pre = [r for r in preamble if len(r.text.strip()) >= 150]
        if long_pre:
            sections = {"Professional Summary": Section("Professional Summary", None, long_pre, implicit=True), **sections}
    return sections


def split_skill_line(text: str) -> tuple[str, list[str], str]:
    """'Languages: Python, Java' -> ('Languages: ', ['Python','Java'], ', ')"""
    label = ""
    body = text
    m = re.match(r"^([^:]{1,40}:\s*)(.*)$", text.strip())
    if m:
        label, body = m.group(1), m.group(2)
    sep = ", " if "," in body else "; " if ";" in body else " | " if "|" in body else ", "
    items = [i.strip() for i in re.split(r"[,;|]", body) if i.strip()]
    return label, items, sep
