"""Customizer for 'Safi'-style resumes: a two-column table layout (narrow sidebar + main column).

Why the default fails: sections would run on across cell boundaries (the sidebar's last section would absorb
the first lines of the main column). This customizer treats every table cell as its own section scope.
"""
from __future__ import annotations

from docx.table import Table

from customizers.default_customizer import DefaultResumeCustomizer
from customizers.registry import registry
from document_processing.docx_parser import (
    _unique_cells,
    flatten_paragraphs,
    iter_block_items,
)
from document_processing.structure_extractor import Section, extract_sections


class SafiResumeCustomizer(DefaultResumeCustomizer):
    key = "safi"
    description = "Two-column sidebar/main table layout; sections are scoped per table cell"

    @classmethod
    def detect_score(cls, document) -> float:
        tables = [b for b in iter_block_items(document) if isinstance(b, Table)]
        for t in tables:
            cells = _unique_cells(t.rows[0]) if t.rows else []
            if len(cells) >= 2:
                with_headings = 0
                from document_processing.structure_extractor import heading_name
                for c in cells:
                    if any(heading_name(p.text) for p in c.paragraphs):
                        with_headings += 1
                if with_headings >= 2:
                    return 0.9
        return 0.0

    def extract_sections(self, document) -> dict[str, Section]:
        return extract_sections(flatten_paragraphs(document), reset_on_cell_change=True)


registry.register("safi", SafiResumeCustomizer, template_ids=("safi_two_column",))
