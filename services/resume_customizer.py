"""customize_resume(): the single dispatcher for the resume customization pipeline."""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config.logging_config import get_logger
from customizers.customizer_registry import registry, select_customizer
from document_processing.docx_parser import InvalidResumeError, document_text, load_docx
from document_processing.document_converter import docx_to_pdf, pdf_to_docx
from document_processing.pdf_parser import pdf_page_count, read_pdf
from document_processing.resume_validator import ValidationReport
from document_processing.structure_extractor import is_protected
from integrations.ai_manager import AIManager
from services.ai_validation import AIContent, validate_ai_response
from services.skill_extractor import canonical, extract_skills

log = get_logger(__name__)

SYSTEM_PROMPT = """You are an expert resume editor. You ONLY improve wording and relevance of EXISTING resume text for a target job.
ABSOLUTE RULES:
- Never invent employers, job titles, projects, certifications, degrees, dates, metrics, numbers or achievements.
- Never add a technology/skill that is not in `verified_skills` or already present in the original text.
- Keep every number, date and proper noun exactly as in the original. Do not change meaning.
- Only rewrite paragraphs from `rewritable_paragraphs`; copy the `original` text exactly.
- Keep each rewrite similar in length (max +30%).
Return ONLY a JSON object with exactly these keys:
{"rewritten_summary": "", "rewritten_paragraphs": [{"original": "", "rewritten": ""}], "rewritten_skills": [],
 "matched_keywords": [], "missing_skills": [], "changes_summary": []}
`rewritten_skills` = verified skills ordered by relevance to the job. `missing_skills` = job keywords the candidate does NOT have."""


@dataclass
class CustomizationResult:
    docx_path: str
    pdf_path: str
    customizer_key: str
    selection_reason: str
    ai_provider: str
    content: AIContent
    report: ValidationReport
    applied_changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    requires_approval: bool = True          # ALWAYS true: a human must approve before external use

    @property
    def blocked(self) -> bool:
        """True when validation found integrity/structure errors; such a resume must not be approved."""
        return not self.report.ok


def _g(obj: Any, key: str, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _prepare_source_docx(source: Path, work_dir: Path, warnings: list[str]) -> tuple[Path, Path | None]:
    """Detect format. Returns (docx_path, original_pdf_path_or_None)."""
    ext = source.suffix.lower()
    if ext == ".docx":
        return source, None
    if ext == ".pdf":
        read_pdf(source)  # raises InvalidResumeError for scanned/corrupt files
        converted = work_dir / f"{source.stem}_converted.docx"
        res = pdf_to_docx(source, converted)
        if res.degraded:
            warnings.append(res.message)
        return converted, source
    raise InvalidResumeError("Unsupported resume format. Use DOCX or PDF.")


def _build_prompt(job: Any, keywords: list[str], verified: list[str], rewritable: list[str], summary: str) -> str:
    return json.dumps({
        "job": {"title": _g(job, "title", ""), "company": _g(job, "company", ""),
                "description": (_g(job, "description", "") or "")[:6000], "keywords": keywords},
        "verified_skills": verified,
        "current_summary": summary,
        "rewritable_paragraphs": rewritable[:40],
    }, ensure_ascii=False)


def _deterministic_content(keywords: list[str], verified: list[str]) -> AIContent:
    """No-AI mode: only reorders verified skills by job relevance. Zero risk of fabrication."""
    vset = {canonical(v).lower() for v in verified}
    matched = [k for k in keywords if k.lower() in vset]
    rest = [v for v in verified if canonical(v).lower() not in {m.lower() for m in matched}]
    return AIContent(rewritten_skills=matched + rest, matched_keywords=matched,
                     missing_skills=[k for k in keywords if k.lower() not in vset],
                     changes_summary=["Skills reordered to put job-relevant verified skills first (no-AI mode)"])


def customize_resume(source_path: str | Path, output_dir: str | Path, candidate: Any, job: Any,
                     ai_manager: AIManager | None = None, template_id: str = "", preferred_provider: str | None = None,
                     export_pdf: bool = True, use_ai: bool = True, output_stem: str | None = None) -> CustomizationResult:
    """Pipeline: detect format -> extract structure -> select customizer -> keywords/match -> AI (JSON) -> validate AI
    -> rewrite in place on a COPY -> validate vs original -> export DOCX+PDF. Output always requires human approval."""
    source, out_dir = Path(source_path), Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    original_docx_path, original_pdf = _prepare_source_docx(source, out_dir, warnings)
    original = load_docx(original_docx_path)
    modified_path = out_dir / f"{output_stem or (source.stem + '_customized')}.docx"
    shutil.copyfile(original_docx_path, modified_path)
    modified = load_docx(modified_path)

    customizer, reason = select_customizer(candidate_id=_g(candidate, "id"), customizer_key=_g(candidate, "customizer_key", "auto") or "auto",
                                           template_id=template_id, document=original)
    sections = customizer.extract_sections(original)
    if not sections:
        from customizers.registry import UnsupportedLayoutError
        raise UnsupportedLayoutError(
            "No resume sections (Summary, Experience, Skills...) could be detected. The layout may use text boxes or an "
            "unusual design. Create a dedicated customizer (see README: 'Adding a customizer') and register it.")

    job_text = f"{_g(job, 'title', '')}\n{_g(job, 'description', '')}"
    keywords = list(dict.fromkeys(list(_g(job, "required_skills", []) or []) + extract_skills(job_text)))
    verified = list(_g(candidate, "skills", []) or [])
    resume_text = document_text(original)

    rewritable = customizer.rewritable_paragraphs(sections)
    rewritable_texts = [r.text for r in rewritable]
    summary_sec = sections.get("Professional Summary")
    summary_targets = [r for r in (summary_sec.paragraphs if summary_sec else []) if not is_protected(r.text)]
    summary_text = summary_targets[0].text if len(summary_targets) == 1 else ""

    provider = "none (no-AI mode)"
    if use_ai and ai_manager is not None:
        ai = ai_manager.generate_json(SYSTEM_PROMPT, _build_prompt(job, keywords, verified, rewritable_texts, summary_text), preferred_provider)
        provider = ai.provider
        content = validate_ai_response(ai.data, rewritable_texts, resume_text, verified,
                                       float(_g(candidate, "years_experience", 0) or 0), summary_text)
    else:
        content = _deterministic_content(keywords, verified)
    # authoritative keyword accounting from verified data (not from the model)
    vset = {canonical(v).lower() for v in verified} | {v.lower() for v in verified}
    content.matched_keywords = [k for k in keywords if k.lower() in vset]
    content.missing_skills = [k for k in keywords if k.lower() not in vset]

    result = customizer.rewrite_sections(modified, content)
    warnings.extend(result.skipped)
    modified.save(str(modified_path))

    pdf_path = ""
    mod_pdf = None
    orig_pages = pdf_page_count(original_pdf) if original_pdf else None
    if export_pdf:
        pdf_target = modified_path.with_suffix(".pdf")
        conv = docx_to_pdf(modified_path, pdf_target)
        if conv.ok:
            pdf_path, mod_pdf = str(pdf_target), pdf_target
            if conv.degraded:
                warnings.append(conv.message)
        else:
            warnings.append(conv.message or "PDF export unavailable")
        if orig_pages is None and conv.ok and not conv.degraded:
            probe = out_dir / "_orig_probe.pdf"
            if docx_to_pdf(original_docx_path, probe, allow_degraded=False).ok:
                orig_pages = pdf_page_count(probe)
                probe.unlink(missing_ok=True)
    mod_pages = pdf_page_count(mod_pdf) if mod_pdf and not any("WITHOUT original layout" in w for w in warnings) else None

    report = customizer.validate_document(load_docx(modified_path), original=load_docx(original_docx_path),
                                          verified_skills=verified, original_pages=orig_pages, modified_pages=mod_pages)
    if not report.ok:
        log.error("Customized resume failed validation: %s", report.errors)
    log.info("Resume customized with %s; %d changes; validation ok=%s", customizer.key, len(result.applied), report.ok)
    return CustomizationResult(
        docx_path=str(modified_path), pdf_path=pdf_path, customizer_key=customizer.key, selection_reason=reason,
        ai_provider=provider, content=content, report=report, applied_changes=result.applied, warnings=warnings,
        matched_keywords=content.matched_keywords, missing_skills=content.missing_skills)


def compare_documents(original_docx: str | Path, customized_docx: str | Path) -> list[dict]:
    """Paragraph-level before/after diff for the preview UI."""
    from document_processing.docx_parser import flatten_paragraphs
    a = [r.text for r in flatten_paragraphs(load_docx(original_docx)) if r.text.strip()]
    b = [r.text for r in flatten_paragraphs(load_docx(customized_docx)) if r.text.strip()]
    return [{"before": x, "after": y} for x, y in zip(a, b) if x != y]
