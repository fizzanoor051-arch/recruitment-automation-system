"""Transparent candidate-to-job compatibility scoring (0-100).

Weights: skills 45, title 15, experience 10, seniority 5, location 10, employment type 5,
work authorization 5, role/required-technology alignment 5.  A missing skill is NEVER credited.
"""
from __future__ import annotations

import re
from typing import Any

from backend.schemas import MatchResult
from config.role_config import role_keywords
from services.skill_extractor import canonical, extract_experience_years, extract_skills

WEIGHTS = {"skills": 45, "title": 15, "experience": 10, "seniority": 5, "location": 10,
           "employment_type": 5, "work_authorization": 5, "role_alignment": 5}


def _g(obj: Any, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _seniority(text: str) -> int:
    t = (text or "").lower()
    if re.search(r"\b(principal|staff|architect|director|lead)\b", t):
        return 4
    if re.search(r"\b(senior|sr\.?)\b", t):
        return 3
    if re.search(r"\b(junior|jr\.?|entry|associate|intern)\b", t):
        return 1
    return 2


def _candidate_seniority(years: float) -> int:
    return 1 if years < 2 else 2 if years < 5 else 3 if years < 9 else 4


def _recommend(score: int) -> str:
    if score >= 80:
        return "Strong Match"
    if score >= 60:
        return "Good Match"
    if score >= 40:
        return "Partial Match"
    return "Weak Match"


def match_candidate_to_job(candidate: Any, job: Any) -> MatchResult:
    reasons: list[str] = []
    breakdown: dict[str, float] = {}

    # ---- skills ----
    cand_skills = {canonical(s).lower(): canonical(s) for s in (_g(candidate, "skills", []) or [])}
    job_skills_raw = list(_g(job, "required_skills", []) or [])
    if not job_skills_raw:
        job_skills_raw = extract_skills(f"{_g(job, 'title', '')} {_g(job, 'description', '')}")
    job_skills = {canonical(s).lower(): canonical(s) for s in job_skills_raw}
    matched = [v for k, v in job_skills.items() if k in cand_skills]
    missing = [v for k, v in job_skills.items() if k not in cand_skills]
    if job_skills:
        skill_ratio = len(matched) / len(job_skills)
        breakdown["skills"] = round(WEIGHTS["skills"] * skill_ratio, 1)
        reasons.append(f"Skills: {len(matched)}/{len(job_skills)} required skills verified in candidate profile"
                       + (f" ({', '.join(matched)})" if matched else ""))
        if missing:
            reasons.append(f"Missing skills (not claimed): {', '.join(missing)}")
    else:
        breakdown["skills"] = round(WEIGHTS["skills"] * 0.4, 1)  # neutral-low: nothing to verify
        reasons.append("Skills: job lists no recognisable skills, partial neutral credit only")

    # ---- title ----
    title = (_g(job, "title", "") or "").lower()
    roles = [r for r in [_g(candidate, "primary_role", "")] + list(_g(candidate, "additional_roles", []) or []) if r]
    best_title, best_role = 0.0, ""
    for idx, role in enumerate(roles):
        kws = role_keywords(role)
        if role.lower() in title:
            val = 1.0
        elif any(k in title for k in kws):
            val = 0.8
        else:
            rw = {w for w in re.findall(r"[a-z+#.]+", role.lower()) if len(w) > 2}
            tw = set(re.findall(r"[a-z+#.]+", title))
            val = 0.5 * len(rw & tw) / len(rw) if rw else 0
        if idx > 0:
            val *= 0.9  # additional roles slightly lower weight
        if val > best_title:
            best_title, best_role = val, role
    breakdown["title"] = round(WEIGHTS["title"] * best_title, 1)
    reasons.append(f"Title relevance: {int(best_title * 100)}%" + (f" (via role '{best_role}')" if best_role else ""))

    # ---- experience ----
    years = float(_g(candidate, "years_experience", 0) or 0)
    req = extract_experience_years(_g(job, "experience_required", "") or "") or extract_experience_years(_g(job, "description", "") or "")
    if req is None:
        breakdown["experience"] = WEIGHTS["experience"] * 0.7
        reasons.append("Experience: no explicit requirement in job")
    else:
        ratio = min(1.0, years / req) if req else 1.0
        breakdown["experience"] = round(WEIGHTS["experience"] * ratio, 1)
        reasons.append(f"Experience: candidate {years:g} yrs vs required {req:g}+ yrs")

    # ---- seniority ----
    js, cs = _seniority(title), _candidate_seniority(years)
    diff = abs(js - cs)
    sen = 1.0 if diff == 0 else 0.5 if diff == 1 else 0.0
    breakdown["seniority"] = round(WEIGHTS["seniority"] * sen, 1)
    reasons.append("Seniority level " + ("aligned" if diff == 0 else "close" if diff == 1 else "mismatched"))

    # ---- location ----
    jl = (_g(job, "location", "") or "").lower()
    pref = [p.lower() for p in (_g(candidate, "preferred_locations", []) or [])]
    cur = (_g(candidate, "current_location", "") or "").lower()
    reloc = (_g(candidate, "relocation_preference", "") or "").lower()
    if not jl:
        loc = 0.6
        reasons.append("Location: not specified in job")
    elif "remote" in jl or any(p and (p in jl or jl in p) for p in pref) or (cur and cur in jl):
        loc = 1.0
        reasons.append("Location: compatible with candidate preference/current location or remote")
    elif reloc in ("yes", "open", "willing", "true"):
        loc = 0.7
        reasons.append("Location: differs but candidate is open to relocation")
    else:
        loc = 0.2
        reasons.append("Location: does not match candidate preferences")
    breakdown["location"] = round(WEIGHTS["location"] * loc, 1)

    # ---- employment type ----
    jet = f"{_g(job, 'employment_type', '')} {_g(job, 'contract_type', '')}".lower().strip()
    cet = (_g(candidate, "employment_type", "") or "").lower()
    if not jet or not cet:
        et = 0.6
    else:
        toks = lambda t: set(re.findall(r"c2c|w2|1099|contract|full[- ]?time|part[- ]?time|permanent", t.replace("corp-to-corp", "c2c")))
        et = 1.0 if toks(jet) & toks(cet) or cet in jet or jet in cet else 0.2
    breakdown["employment_type"] = round(WEIGHTS["employment_type"] * et, 1)
    reasons.append("Employment type " + ("compatible" if et >= 0.6 else "differs from preference"))

    # ---- work authorization ----
    desc = (_g(job, "description", "") or "").lower()
    auth = (_g(candidate, "work_authorization", "") or "").lower()
    wa = 0.7
    if re.search(r"(us citizens? only|citizens? only|no sponsorship|without sponsorship)", desc):
        if re.search(r"citizen|green card|gc|permanent", auth):
            wa = 1.0
            reasons.append("Work authorization: meets citizen/GC-only requirement")
        else:
            wa = 0.0
            reasons.append("Work authorization: job restricts to citizens/GC; candidate status does not qualify")
    else:
        reasons.append("Work authorization: no restriction detected")
    breakdown["work_authorization"] = round(WEIGHTS["work_authorization"] * wa, 1)

    # ---- role alignment (core role tech present in job text) ----
    core_hit = 0.0
    if roles:
        core = role_keywords(roles[0])
        core_hit = 1.0 if any(k in f"{title} {desc}" for k in core) else 0.0
    breakdown["role_alignment"] = round(WEIGHTS["role_alignment"] * core_hit, 1)

    score = int(round(min(100.0, max(0.0, sum(breakdown.values())))))
    return MatchResult(score=score, recommendation=_recommend(score), matched_skills=matched,
                       missing_skills=missing, reasons=reasons, breakdown=breakdown)
