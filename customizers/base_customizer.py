"""Extensible base class for resume customizers.

To support a client with an unusual resume design (custom tables, columns, nested tables, special margins):
  1. Create customizers/<name>_customizer.py with a subclass of BaseResumeCustomizer (usually DefaultResumeCustomizer).
  2. Override extract_sections() (and anything else) for that structure.
  3. Call registry.register(...) at the bottom of the module (see safi_customizer.py).
The registry auto-discovers every *_customizer.py file - NO core code changes needed.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from document_processing.docx_parser import (ParagraphRef, column_layout_detected, flatten_paragraphs, max_table_depth)
from document_processing.resume_validator import ValidationReport, validate_documents
from document_processing.structure_extractor import Section
from document_processing.style_preserver import compare_formatting, snapshot_formatting
from services.ai_validation import AIContent


@dataclass
class RewriteResult:
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.applied)


class BaseResumeCustomizer(ABC):
    key = "base"
    description = "Abstract base"

    # ---- selection -------------------------------------------------
    @classmethod
    def detect_score(cls, document) -> float:
        """0..1 confidence that this customizer understands the document's structure (used for auto-selection)."""
        return 0.0

    # ---- required interface ----------------------------------------
    def detect_format(self, document) -> str:
        """Return a layout label: linear | tables | two_column | nested_tables."""
        depth = max_table_depth(document)
        if depth >= 2:
            return "nested_tables"
        if column_layout_detected(document):
            return "two_column"
        return "tables" if depth == 1 else "linear"

    @abstractmethod
    def extract_sections(self, document) -> dict[str, Section]:
        ...

    @abstractmethod
    def rewrite_sections(self, document, content: AIContent) -> RewriteResult:
        ...

    def preserve_formatting(self, original, modified) -> list[str]:
        """Return a list of formatting deviations between original and modified (empty = identical)."""
        return compare_formatting(original, modified)

    def validate_document(self, document, original=None, verified_skills=None, **kw) -> ValidationReport:
        """With `original` → full comparison; without → structural sanity checks only."""
        if original is not None:
            return validate_documents(original, document, verified_skills, **kw)
        rep = ValidationReport()
        secs = self.extract_sections(document)
        if not secs:
            rep.errors.append("No resume sections could be detected")
        for name, sec in secs.items():
            if sec.is_empty:
                rep.errors.append(f"Section is empty: {name}")
        if not [r for r in flatten_paragraphs(document) if r.text.strip()]:
            rep.errors.append("Document has no text")
        return rep
