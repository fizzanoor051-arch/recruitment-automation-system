"""Validation of AI-generated resume content against the verified source resume + candidate profile.

Anything that fails an integrity check is REJECTED (original text is kept), never silently accepted.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from document_processing.structure_extractor import DATE_RE
from services.skill_extractor import canonical, extract_skills
from services.text_utils import norm_ws, numbers_in

REQUIRED_KEYS = ("rewritten_summary", "rewritten_paragraphs", "rewritten_skills",
                 "matched_keywords", "missing_skills", "changes_summary")


class AIResponseError(Exception):
    """AI output is not usable (bad JSON / wrong schema)."""


@dataclass
class AIContent:
    rewritten_summary: str = ""
    rewritten_paragraphs: list[dict] = field(default_factory=list)   # [{"original": str, "rewritten": str}]
    rewritten_skills: list[str] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    changes_summary: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)                 # reasons for dropped rewrites

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (*REQUIRED_KEYS, "rejected")}


def parse_json_text(raw: str | dict) -> dict:
    if isinstance(raw, dict):
        return raw
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    raise AIResponseError("The AI provider did not return valid JSON.")


def _str_list(v) -> list[str]:
    if not isinstance(v, list):
        raise AIResponseError("Expected a list in AI response.")
    return [str(x).strip() for x in v if str(x).strip()]


def check_rewrite(original: str, rewritten: str, resume_text: str, allowed_skills: set[str],
                  extra_numbers: set[str] | None = None) -> str | None:
    """Return None if the rewrite is safe, otherwise the rejection reason."""
    if not rewritten.strip():
        return "empty rewrite"
    ratio = len(rewritten) / max(1, len(original))
    if ratio > 1.5 or ratio < 0.4:
        return f"length changed too much ({ratio:.1f}x)"
    allowed_numbers = numbers_in(resume_text) | (extra_numbers or set())
    new_nums = numbers_in(rewritten) - allowed_numbers
    if new_nums:
        return f"introduces numbers not in the resume: {sorted(new_nums)}"
    new_skills = [s for s in extract_skills(rewritten) if s.lower() not in allowed_skills]
    if new_skills:
        return f"introduces unverified technologies: {new_skills}"
    lost = {norm_ws(m.group(0)).lower() for m in DATE_RE.finditer(original)} - \
           {norm_ws(m.group(0)).lower() for m in DATE_RE.finditer(rewritten)}
    if lost:
        return f"drops dates: {sorted(lost)}"
    return None


def validate_ai_response(raw: str | dict, rewritable_texts: list[str], resume_text: str, verified_skills: list[str],
                         years_experience: float = 0, summary_original: str = "") -> AIContent:
    data = parse_json_text(raw)
    if not isinstance(data, dict):
        raise AIResponseError("AI response must be a JSON object.")
    missing = [k for k in REQUIRED_KEYS if k not in data]
    if missing:
        raise AIResponseError(f"AI response missing required fields: {', '.join(missing)}")
    if not isinstance(data["rewritten_summary"], str):
        raise AIResponseError("rewritten_summary must be a string.")

    allowed_skills = {s.lower() for s in extract_skills(resume_text)} | {canonical(s).lower() for s in verified_skills} \
        | {s.lower() for s in verified_skills}
    extra_nums = {str(int(years_experience)), f"{years_experience:g}"} if years_experience else set()
    out = AIContent()

    summ = data["rewritten_summary"].strip()
    if summ:
        reason = check_rewrite(summary_original or summ, summ, resume_text, allowed_skills, extra_nums) if summary_original else None
        if reason:
            out.rejected.append(f"summary rejected: {reason}")
        else:
            out.rewritten_summary = summ

    originals = {norm_ws(t): t for t in rewritable_texts}
    paras = data["rewritten_paragraphs"]
    if not isinstance(paras, list):
        raise AIResponseError("rewritten_paragraphs must be a list.")
    for item in paras:
        if not isinstance(item, dict) or "original" not in item or "rewritten" not in item:
            out.rejected.append("paragraph rewrite skipped: wrong shape (need {original, rewritten})")
            continue
        key = norm_ws(str(item["original"]))
        if key not in originals:
            out.rejected.append(f"paragraph rewrite skipped: original text not found in resume ('{key[:40]}...')")
            continue
        new = str(item["rewritten"]).strip()
        reason = check_rewrite(originals[key], new, resume_text, allowed_skills, extra_nums)
        if reason:
            out.rejected.append(f"paragraph rejected ('{key[:40]}...'): {reason}")
        else:
            out.rewritten_paragraphs.append({"original": originals[key], "rewritten": new})

    skills = []
    for s in _str_list(data["rewritten_skills"]):
        if s.lower() in allowed_skills or canonical(s).lower() in allowed_skills:
            skills.append(s)
        else:
            out.rejected.append(f"skill '{s}' ignored: not verified for this candidate")
    out.rewritten_skills = skills
    verified_l = {s.lower() for s in verified_skills}
    out.matched_keywords = [k for k in _str_list(data["matched_keywords"]) if k.lower() in allowed_skills]
    out.missing_skills = [k for k in _str_list(data["missing_skills"]) if k.lower() not in verified_l]
    out.changes_summary = _str_list(data["changes_summary"])
    return out
