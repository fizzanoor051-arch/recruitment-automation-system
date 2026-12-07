import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from backend.schemas import JobIn
from dashboard.common import db, df_table, friendly_error, page_header
import json

from integrations.job_source_adapters import JSONFeedAdapter, SourceNotAllowedError
from services.job_discovery import JobFetchError, fetch_public_job_url, manual_job
from services.job_importer import JobFilters, apply_filters, import_csv_text, import_json_text
from services.job_matcher import match_candidate_to_job


def _save(jobs: list[JobIn]) -> None:
    with db() as s:
        new = dup = 0
        for j in jobs:
            _, created = repo.add_job(s, j)
            new += created
            dup += not created
    st.success(f"Saved {new} new job(s); skipped {dup} duplicate(s).")


def _filters_ui(prefix: str = "f") -> JobFilters:
    k = lambda n: f"{prefix}_{n}"
    with st.expander("Filters"):
        a, b, c = st.columns(3)
        usa, c2c, contract = a.checkbox("USA / remote only", key=k("usa")), b.checkbox("C2C only", key=k("c2c")), c.checkbox("Contract only", key=k("ct"))
        titles = st.text_input("Target titles (comma separated)", key=k("titles"))
        skills = st.text_input("Must mention ALL skills (comma separated)", key=k("skills"))
        excl = st.text_input("Exclude keywords (comma separated)", key=k("excl"))
        y1, y2 = st.columns(2)
        miny = y1.number_input("Min years", 0, 40, 0, key=k("miny"))
        maxy = y2.number_input("Max years (0 = any)", 0, 40, 0, key=k("maxy"))
    sp = lambda t: [x.strip() for x in t.split(",") if x.strip()]
    return JobFilters(usa_only=usa, c2c_only=c2c, contract_only=contract, target_titles=sp(titles), required_skills=sp(skills),
                      exclude_keywords=sp(excl), min_years=miny or None, max_years=maxy or None)


def render() -> None:
    page_header("Job Opportunities", "Add, import, filter and match jobs. LinkedIn automation is intentionally unsupported - import exports instead.")
    t_list, t_manual, t_import, t_url, t_feed = st.tabs(
        ["Opportunities & matching", "Manual entry", "CSV / JSON import", "Public job URL", "Authorized API / feed"])

    with t_manual:
        with st.form("manual_job"):
            a, b = st.columns(2)
            title, company = a.text_input("Job title *"), b.text_input("Company")
            rname, remail = a.text_input("Recruiter name"), b.text_input("Recruiter email (only if provided in the posting)")
            loc, et = a.text_input("Location"), b.text_input("Employment type (e.g. C2C, W2, Full-time)")
            ct, exp = a.text_input("Contract type"), b.text_input("Experience required")
            url, src = a.text_input("Original job URL"), b.text_input("Source", "manual")
            desc = st.text_area("Job description", height=160)
            if st.form_submit_button("Save job", type="primary"):
                try:
                    _save([manual_job(title=title, company=company, recruiter_name=rname, recruiter_email=remail, location=loc,
                                      employment_type=et, contract_type=ct, experience_required=exp, url=url, source=src, description=desc)])
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))

    with t_import:
        f = st.file_uploader("CSV or JSON file", type=["csv", "json"])
        filters = _filters_ui("imp")
        if f is not None:
            text = f.getvalue().decode("utf-8-sig", errors="replace")
            rep = import_csv_text(text) if f.name.lower().endswith(".csv") else import_json_text(text)
            kept = apply_filters(rep.jobs, filters)
            st.write(f"Parsed **{rep.ok_count}** job(s); **{len(kept)}** pass the filters; {len(rep.errors)} row error(s).")
            if rep.errors:
                with st.expander("Row errors"):
                    st.write("\n".join(rep.errors[:50]))
            df_table([{"Title": j.title, "Company": j.company, "Location": j.location, "Skills": ", ".join(j.required_skills[:6])} for j in kept[:100]])
            if kept and st.button(f"Import {len(kept)} job(s)", type="primary"):
                _save(kept)

    with t_url:
        url = st.text_input("Public job post URL")
        use_browser = st.checkbox("Render JavaScript with Playwright (public pages only; never logs in)",
                                  help="Needs: python -m playwright install chromium")
        if st.button("Fetch & preview") and url:
            try:
                if use_browser:
                    from services.browser_workflows import fetch_job_with_browser
                    st.session_state["url_job"] = fetch_job_with_browser(url)
                else:
                    st.session_state["url_job"] = fetch_public_job_url(url)
            except (SourceNotAllowedError, JobFetchError, ValueError) as exc:
                st.error(str(exc))
        job = st.session_state.get("url_job")
        if job:
            st.write(f"**{job.title}** - {job.company or 'company not detected'}")
            st.caption(f"Skills detected: {', '.join(job.required_skills) or 'none'}  |  Recruiter email in page: {job.recruiter_email or 'none (never guessed)'}")
            if st.button("Save this job", type="primary"):
                _save([job])
                st.session_state.pop("url_job")

    with t_feed:
        st.caption("Use only job APIs/feeds you are authorized to access (your own API key). Expected: JSON list, or an object with `jobs`/`results`/`data`.")
        furl = st.text_input("Feed / API URL")
        hname = st.text_input("Auth header name (e.g. X-API-Key, Authorization)")
        hval = st.text_input("Auth header value", type="password")
        params = st.text_input("Query params as JSON (optional)", "{}")
        fmap = st.text_input("Field map as JSON (optional) e.g. {\"position\": \"title\"}", "{}")
        ffilters = _filters_ui("imp")
        if st.button("Fetch feed") and furl:
            try:
                rep = JSONFeedAdapter(furl, headers={hname: hval} if hname and hval else {}, params=json.loads(params or "{}"),
                                      source_name="api_feed", field_map=json.loads(fmap or "{}")).fetch()
                st.session_state["feed_jobs"] = apply_filters(rep.jobs, ffilters)
                for e in rep.errors[:10]:
                    st.warning(e)
            except SourceNotAllowedError as exc:
                st.error(str(exc))
            except (json.JSONDecodeError, ValueError):
                st.error("Params / field map must be valid JSON and the URL must be http(s).")
        feed = st.session_state.get("feed_jobs", [])
        if feed:
            st.write(f"{len(feed)} job(s) after filters")
            df_table([{"Title": j.title, "Company": j.company, "Location": j.location} for j in feed[:100]])
            if st.button(f"Import {len(feed)} feed job(s)", type="primary"):
                _save(feed)
                st.session_state["feed_jobs"] = []

    with t_list:
        with db() as s:
            jobs = list(s.scalars(select(m.JobOpportunity).order_by(m.JobOpportunity.date_discovered.desc()).limit(500)))
            cands = repo.list_candidates(s, "active")
            copt = {"(no matching)": None, **{c.full_name: c for c in cands}}
            who = st.selectbox("Match against candidate", list(copt))
            q = st.text_input("Search title / company / skill").lower()
            rows = []
            for j in jobs:
                if q and q not in f"{j.title} {j.company} {' '.join(j.required_skills)}".lower():
                    continue
                row = {"Title": j.title, "Company": j.company, "Location": j.location, "Type": j.employment_type or j.contract_type,
                       "Recruiter": j.recruiter.email if j.recruiter else "", "Source": j.source}
                if copt[who]:
                    r = match_candidate_to_job(copt[who], j)
                    row.update({"Score": r.score, "Verdict": r.recommendation})
                rows.append(row)
            if copt[who]:
                rows.sort(key=lambda r: -r["Score"])
            df_table(rows, "No jobs yet. Add or import some.")
            if copt[who] and jobs:
                pick = st.selectbox("Explain match for job", [f"{j.title} @ {j.company}" for j in jobs[:200]])
                job = jobs[[f"{j.title} @ {j.company}" for j in jobs[:200]].index(pick)]
                r = match_candidate_to_job(copt[who], job)
                st.markdown(f"### Match score: {r.score}/100 - {r.recommendation}")
                c1, c2 = st.columns(2)
                c1.success("Matched skills: " + (", ".join(r.matched_skills) or "none"))
                c2.warning("Missing skills: " + (", ".join(r.missing_skills) or "none"))
                st.write("\n".join(f"- {x}" for x in r.reasons))
                st.caption("Score breakdown: " + ", ".join(f"{k} {v:g}" for k, v in r.breakdown.items()))
