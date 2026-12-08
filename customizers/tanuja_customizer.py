"""Customizer for 'Tanuja'-style resumes: decorative banner headings.

Headings sit in shaded one-cell tables and/or use letter-spacing and decoration, e.g.
'▌ P R O F E S S I O N A L   S U M M A R Y' - which the default heading matcher does not recognise.
"""
from __future__ import annotations

import re

from customizers.default_customizer import DefaultResumeCustomizer
from customizers.registry import registry
from document_processing.docx_parser import flatten_paragraphs
from document_processing.structure_extractor import (
    Section,
    extract_sections,
    heading_name,
)


def decorated_heading_name(text: str):
    t = re.sub(r"[^\w&\s]", " ", text or "")          # strip ▌ ■ ═ ● etc.
    tokens = t.split()
    if len(tokens) >= 4 and sum(len(x) == 1 for x in tokens) / len(tokens) >= 0.6:
        # letter-spaced: words separated by 2+ spaces, letters by single spaces
        words = re.split(r"\s{2,}", re.sub(r"[^\w&\s]", " ", text).strip())
        t = " ".join(w.replace(" ", "") for w in words)
    return heading_name(t)


class TanujaResumeCustomizer(DefaultResumeCustomizer):
    key = "tanuja"
    description = "Decorative / letter-spaced banner headings (often in single-cell tables)"

    @classmethod
    def detect_score(cls, document) -> float:
        refs = [r for r in flatten_paragraphs(document) if r.text.strip()]
        hits = sum(1 for r in refs if decorated_heading_name(r.text) and not heading_name(r.text))
        return 0.9 if hits >= 2 else 0.0

    def extract_sections(self, document) -> dict[str, Section]:
        return extract_sections(flatten_paragraphs(document), heading_fn=decorated_heading_name)


registry.register("tanuja", TanujaResumeCustomizer, template_ids=("tanuja_banner",))
