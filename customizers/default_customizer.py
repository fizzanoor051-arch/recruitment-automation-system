"""Default customizer: linear resumes and simple table layouts."""
from __future__ import annotations

from document_processing.docx_parser import column_layout_detected, flatten_paragraphs, max_table_depth
from document_processing.structure_extractor import (Section, extract_sections, is_protected, split_skill_line)
from document_processing.style_preserver import set_paragraph_text
from services.ai_validation import AIContent
from services.text_utils import norm_ws

from customizers.base_customizer import BaseResumeCustomizer, RewriteResult

REWRITABLE_SECTIONS = ("Professional Summary", "Work Experience", "Project Experience")


class DefaultResumeCustomizer(BaseResumeCustomizer):
    key = "default"
    description = "Linear resumes and simple tables"

    @classmethod
    def detect_score(cls, document) -> float:
        return 0.5  # never beats a specialised customizer that scores >= 0.6

    # -- structure
    def extract_sections(self, document) -> dict[str, Section]:
        return extract_sections(flatten_paragraphs(document))

    def rewritable_paragraphs(self, sections: dict[str, Section]):
        out = []
        for name in REWRITABLE_SECTIONS:
            sec = sections.get(name)
            if sec:
                out.extend(r for r in sec.paragraphs if not is_protected(r.text))
        return out

    # -- writing
    def rewrite_sections(self, document, content: AIContent) -> RewriteResult:
        result = RewriteResult()
        sections = self.extract_sections(document)
        candidates = self.rewritable_paragraphs(sections)
        by_text = {norm_ws(r.text): r for r in candidates}

        # 1) summary
        summary = sections.get("Professional Summary")
        if content.rewritten_summary and summary:
            targets = [r for r in summary.paragraphs if not is_protected(r.text)]
            if len(targets) == 1:
                if set_paragraph_text(targets[0].paragraph, content.rewritten_summary):
                    result.applied.append("Professional Summary rewritten")
                    by_text.pop(norm_ws(targets[0].text), None)
                else:
                    result.skipped.append("Summary paragraph could not be edited safely (hyperlink/no runs)")
            else:
                result.skipped.append("Summary spans multiple paragraphs; use paragraph-level rewrites")

        # 2) paragraph / bullet rewrites
        for item in content.rewritten_paragraphs:
            ref = by_text.get(norm_ws(item["original"]))
            if ref is None:
                result.skipped.append(f"Paragraph not found or protected: {item['original'][:40]}...")
                continue
            if set_paragraph_text(ref.paragraph, item["rewritten"]):
                result.applied.append(f"Paragraph rewritten: {item['original'][:40]}...")
            else:
                result.skipped.append(f"Paragraph not editable: {item['original'][:40]}...")

        # 3) skills: reorder only, never add or drop an item
        skills = sections.get("Technical Skills")
        if skills and content.rewritten_skills:
            order = {s.lower(): i for i, s in enumerate(content.rewritten_skills)}
            for ref in skills.paragraphs:
                label, items, sep = split_skill_line(ref.text)
                if len(items) < 2:
                    continue
                new_items = sorted(items, key=lambda s: order.get(s.lower(), len(order) + items.index(s)))
                if new_items != items and sorted(new_items) == sorted(items):
                    if set_paragraph_text(ref.paragraph, label + sep.join(new_items)):
                        result.applied.append(f"Skills reordered: {label.strip() or 'skills line'}")
        return result


from customizers.registry import registry  # noqa: E402

registry.register("default", DefaultResumeCustomizer)
