
"""Advanced job discovery, filtering, import and candidate matching dashboard."""
from __future__ import annotations

import json
from datetime import UTC, datetime

import pandas as pd
import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from backend.schemas import JobIn
from dashboard.common import db, df_table, friendly_error, page_header
from integrations.job_source_adapters import (
    JSONFeedAdapter,
    SourceNotAllowedError,
)
from services.job_discovery import (
    JobFetchError,
    fetch_public_job_url,
    manual_job,
    parse_job_text,
)
from services.job_importer import (
    JobFilters,
    apply_filters,
    import_csv_text,
    import_json_text,
)
from services.job_matcher import match_candidate_to_job

INTERNSHIP_KEYWORDS = [
    "Java Developer C2C",
    "Bench",
    "Sales",
    "W2",
    "Full-Time",
    "Hotlist",
]


def _save(jobs: list[JobIn]) -> tuple[int, int]:
    """Save validated jobs using repository-level duplicate protection."""
    created_count = 0
    duplicate_count = 0

    if not jobs:
        st.warning("There are no jobs to save.")
        return created_count, duplicate_count

    with db() as session:
        for job in jobs:
            _, created = repo.add_job(session, job)
            if created:
                created_count += 1
            else:
                duplicate_count += 1

    st.success(
        f"Saved {created_count} new job(s); skipped {duplicate_count} duplicate(s)."
    )
    return created_count, duplicate_count


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _filters_ui(prefix: str = "filters") -> JobFilters:
    """Render a unique, reusable filter group for each dashboard tab."""
    with st.expander("Advanced job filters", expanded=True):
        st.caption(
            "Filters are applied locally to the imported/API results. "
            "A strict 24-hour filter excludes records with no reliable posting date."
        )

        c1, c2, c3 = st.columns(3)
        usa_only = c1.checkbox(
            "US-based jobs only", value=True, key=f"{prefix}_usa"
        )
        c2c_only = c2.checkbox("C2C only", key=f"{prefix}_c2c")
        w2_only = c3.checkbox("W2 only", key=f"{prefix}_w2")

        c4, c5, c6 = st.columns(3)
        contract_only = c4.checkbox("Contract only", key=f"{prefix}_contract")
        full_time_only = c5.checkbox("Full-Time only", key=f"{prefix}_fulltime")
        hotlist_only = c6.checkbox("Hotlist only", key=f"{prefix}_hotlist")

        strict_24h = st.checkbox(
            "Only posts from the last 24 hours",
            value=True,
            key=f"{prefix}_24h",
            help="Requires a valid date_posted value from the source.",
        )

        selected_keywords = st.multiselect(
            "Internship search keywords",
            options=INTERNSHIP_KEYWORDS,
            default=["Java Developer C2C", "Bench", "Sales", "W2", "Full-Time", "Hotlist"],
            key=f"{prefix}_keywords",
        )

        titles = st.text_input(
            "Target job titles (comma separated)",
            value="Java Developer, Java Engineer",
            key=f"{prefix}_titles",
        )
        must_have = st.text_input(
            "Must mention ALL skills (comma separated)",
            key=f"{prefix}_skills_all",
        )
        any_skills = st.text_input(
            "Must mention ANY of these skills (comma separated)",
            value="Java, Spring, Spring Boot",
            key=f"{prefix}_skills_any",
        )
        exclude = st.text_input(
            "Exclude keywords (comma separated)",
            value="unpaid, commission only, position filled, job closed",
            key=f"{prefix}_exclude",
        )
        employment_types = st.text_input(
            "Additional employment type terms (comma separated)",
            key=f"{prefix}_employment",
        )

        e1, e2 = st.columns(2)
        min_years = e1.number_input(
            "Minimum experience (0 = any)",
            min_value=0,
            max_value=40,
            value=0,
            key=f"{prefix}_min_years",
        )
        max_years = e2.number_input(
            "Maximum experience (0 = any)",
            min_value=0,
            max_value=40,
            value=0,
            key=f"{prefix}_max_years",
        )

        require_email = st.checkbox(
            "Only keep jobs with an explicitly published recruiter email",
            value=False,
            key=f"{prefix}_email_required",
        )

    # Keyword matching is OR-based: a post can match any selected internship term.
    return JobFilters(
        usa_only=usa_only,
        c2c_only=c2c_only,
        w2_only=w2_only,
        contract_only=contract_only,
        full_time_only=full_time_only,
        hotlist_only=hotlist_only,
        target_titles=_split_csv(titles),
        required_skills=_split_csv(must_have),
        any_skills=_split_csv(any_skills),
        exclude_keywords=_split_csv(exclude),
        employment_types=_split_csv(employment_types),
        keywords_any=selected_keywords,
        posted_within_hours=24 if strict_24h else None,
        require_posted_date=strict_24h,
        require_us_location=usa_only,
        require_recruiter_email=require_email,
        min_years=min_years or None,
        max_years=max_years or None,
    )


def _job_rows(jobs: list[JobIn]) -> list[dict]:
    rows = []
    for job in jobs:
        rows.append({
            "Job title": job.title,
            "Company": job.company or "Not listed",
            "Location": job.location or "Not listed",
            "Employment": job.employment_type or job.contract_type or "Not listed",
            "Posted (UTC)": (
                job.date_posted.strftime("%Y-%m-%d %H:%M")
                if job.date_posted else "Unknown"
            ),
            "Recruiter": job.recruiter_name or "Not listed",
            "Recruiter email": job.recruiter_email or "Not published",
            "Source": job.source,
            "Job URL": job.url,
        })
    return rows


def _show_import_report(report, filtered: list[JobIn], key_prefix: str) -> None:
    a, b, c = st.columns(3)
    a.metric("Parsed jobs", report.ok_count)
    b.metric("Passed filters", len(filtered))
    c.metric("Row errors", len(report.errors))

    warnings = getattr(report, "warnings", [])
    if warnings:
        for warning in warnings[:10]:
            st.warning(warning)

    if report.errors:
        with st.expander(f"Review {len(report.errors)} import error(s)"):
            for error in report.errors[:100]:
                st.write(f"- {error}")

    if filtered:
        st.dataframe(
            pd.DataFrame(_job_rows(filtered[:500])),
            use_container_width=True,
            hide_index=True,
        )

        csv_bytes = pd.DataFrame(_job_rows(filtered)).to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Download filtered jobs CSV",
            data=csv_bytes,
            file_name="filtered_recruitment_jobs.csv",
            mime="text/csv",
            key=f"{key_prefix}_download",
        )

        if st.button(
            f"Import {len(filtered)} filtered job(s) into database",
            type="primary",
            key=f"{key_prefix}_save",
        ):
            _save(filtered)
    else:
        st.info(
            "No jobs passed the current filters. Check the posting dates, location, "
            "keywords and employment type."
        )


def _safe_fetch_feed(
    url: str,
    headers: dict,
    params: dict,
    field_map: dict,
):
    adapter = JSONFeedAdapter(
        url=url,
        headers=headers,
        params=params,
        source_name="authorized_api_feed",
        field_map=field_map,
    )
    return adapter.fetch()


def render() -> None:
    page_header(
        "Job Opportunities",
        "Discover, import, filter and match relevant job opportunities from permitted sources.",
    )

    st.info(
        "LinkedIn account automation is not enabled in this project. "
        "Use approved API/feed access, public job URLs, or job exports supplied by an authorized source."
    )

    tabs = st.tabs([
        "Opportunities & matching",
        "Manual entry",
        "CSV / JSON import",
        "Public job URL",
        "Authorized API / feed",
        "Paste job post",
        "Qualify & review",
    ])

    # ------------------------------------------------------------------
    # MANUAL JOB ENTRY
    # ------------------------------------------------------------------
    with tabs[1]:
        st.subheader("Add a job manually")
        with st.form("opportunities_manual_job_form", clear_on_submit=False):
            col1, col2 = st.columns(2)
            title = col1.text_input("Job title *")
            company = col2.text_input("Company")

            col3, col4 = st.columns(2)
            recruiter_name = col3.text_input("Recruiter name")
            recruiter_email = col4.text_input(
                "Recruiter email",
                help="Enter only an email explicitly provided by the source or contact.",
            )

            col5, col6 = st.columns(2)
            location = col5.text_input("Location")
            employment_type = col6.selectbox(
                "Employment type",
                ["", "C2C", "W2", "Full-Time", "Contract", "1099", "Part-Time"],
            )

            col7, col8 = st.columns(2)
            contract_type = col7.text_input("Contract type / engagement")
            experience = col8.text_input("Experience required")

            job_url = st.text_input("Original job post URL")
            source = st.text_input("Source", value="manual")
            date_posted_text = st.text_input(
                "Posting date/time (ISO format, optional)",
                placeholder="2026-12-07T08:30:00Z",
            )
            description = st.text_area("Job description", height=200)

            submitted = st.form_submit_button("Validate and save job", type="primary")

            if submitted:
                try:
                    fields = {
                        "title": title,
                        "company": company,
                        "recruiter_name": recruiter_name,
                        "recruiter_email": recruiter_email,
                        "location": location,
                        "employment_type": employment_type,
                        "contract_type": contract_type,
                        "experience_required": experience,
                        "url": job_url,
                        "source": source or "manual",
                        "description": description,
                    }
                    if date_posted_text.strip():
                        from services.job_importer import _parse_date
                        parsed_date = _parse_date(date_posted_text)
                        if parsed_date is None:
                            raise ValueError("Posting date is invalid. Use ISO date/time format.")
                        fields["date_posted"] = parsed_date

                    job = manual_job(**fields)
                    _save([job])
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))

    # ------------------------------------------------------------------
    # CSV / JSON IMPORT
    # ------------------------------------------------------------------
    with tabs[2]:
        st.subheader("Import jobs from CSV or JSON")
        st.caption(
            "Supported formats include CSV exports and JSON arrays or API envelopes "
            "containing jobs, results, data or items."
        )

        uploaded = st.file_uploader(
            "Choose a CSV or JSON file",
            type=["csv", "json"],
            key="opportunities_import_file",
        )
        filters = _filters_ui("csv_import")

        if uploaded is not None:
            try:
                raw_text = uploaded.getvalue().decode("utf-8-sig", errors="replace")
                if uploaded.name.lower().endswith(".csv"):
                    report = import_csv_text(raw_text, "csv_import")
                else:
                    report = import_json_text(raw_text, "json_import")

                filtered = apply_filters(report.jobs, filters)
                _show_import_report(report, filtered, "csv_import")
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not process this file: {friendly_error(exc)}")

    # ------------------------------------------------------------------
    # PUBLIC JOB URL
    # ------------------------------------------------------------------
    with tabs[3]:
        st.subheader("Fetch a public job post")
        st.caption(
            "Enter a public job page URL. The system will parse available structured "
            "job data and explicitly published recruiter contact information."
        )

        public_url = st.text_input(
            "Public job post URL",
            placeholder="https://example.com/jobs/java-developer",
            key="public_job_url_input",
        )

        if st.button("Fetch and preview public job", type="primary", key="fetch_public_job"):
            if not public_url.strip():
                st.warning("Enter a job post URL first.")
            else:
                try:
                    with st.spinner("Retrieving and parsing the public job page..."):
                        st.session_state["opportunities_url_job"] = fetch_public_job_url(
                            public_url.strip()
                        )
                except (SourceNotAllowedError, JobFetchError, ValueError) as exc:
                    st.error(str(exc))
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Could not fetch this page: {friendly_error(exc)}")

        url_job = st.session_state.get("opportunities_url_job")
        if url_job:
            st.divider()
            st.subheader(url_job.title)
            st.write(f"**Company:** {url_job.company or 'Not detected'}")
            st.write(f"**Location:** {url_job.location or 'Not detected'}")
            st.write(f"**Employment:** {url_job.employment_type or 'Not detected'}")
            st.write(
                "**Posted:** "
                + (
                    url_job.date_posted.isoformat()
                    if url_job.date_posted else "Unknown — cannot pass strict 24-hour filter"
                )
            )
            st.write(f"**Recruiter:** {url_job.recruiter_name or 'Not explicitly listed'}")
            st.write(f"**Recruiter email:** {url_job.recruiter_email or 'Not published'}")
            st.write(f"**Skills:** {', '.join(url_job.required_skills) or 'Not detected'}")
            st.write(f"**Source URL:** {url_job.url}")
            with st.expander("Job description"):
                st.write(url_job.description or "No description was extracted.")

            if st.button("Save this public job", type="primary", key="save_public_job"):
                try:
                    _save([url_job])
                    st.session_state.pop("opportunities_url_job", None)
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))

    # ------------------------------------------------------------------
    # AUTHORIZED API / JSON FEED
    # ------------------------------------------------------------------
    with tabs[4]:
        st.subheader("Connect an authorized job API or JSON feed")
        st.warning(
            "Only connect APIs and feeds you are authorized to access. "
            "Do not paste passwords, LinkedIn cookies or personal account session tokens."
        )

        feed_url = st.text_input(
            "API / feed URL",
            key="authorized_feed_url",
            placeholder="https://api.example.com/v1/jobs",
        )
        header_name = st.text_input(
            "Authorization header name",
            key="authorized_feed_header_name",
            placeholder="Authorization or X-API-Key",
        )
        header_value = st.text_input(
            "Authorization header value",
            type="password",
            key="authorized_feed_header_value",
        )
        query_params_text = st.text_area(
            "Query parameters as JSON",
            value="{}",
            key="authorized_feed_params",
            height=80,
        )
        field_map_text = st.text_area(
            "Field mapping as JSON",
            value='{"position": "title", "publishedAt": "date_posted"}',
            key="authorized_feed_field_map",
            height=80,
            help='Map source field names to normalized fields, e.g. {"position": "title"}.',
        )

        feed_filters = _filters_ui("api_feed")

        if st.button("Fetch authorized API feed", type="primary", key="fetch_authorized_feed"):
            if not feed_url.strip():
                st.warning("Enter an API/feed URL first.")
            else:
                try:
                    params = json.loads(query_params_text or "{}")
                    field_map = json.loads(field_map_text or "{}")

                    if not isinstance(params, dict) or not isinstance(field_map, dict):
                        raise TypeError("Query parameters and field mapping must be JSON objects.")

                    headers = (
                        {header_name.strip(): header_value}
                        if header_name.strip() and header_value else {}
                    )

                    with st.spinner("Fetching authorized job feed..."):
                        report = _safe_fetch_feed(
                            feed_url.strip(), headers, params, field_map
                        )

                    filtered = apply_filters(report.jobs, feed_filters)
                    st.session_state["opportunities_feed_report"] = report
                    st.session_state["opportunities_feed_filtered"] = filtered

                except json.JSONDecodeError as exc:
                    st.error(
                        f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
                    )
                except (SourceNotAllowedError, ValueError) as exc:
                    st.error(str(exc))
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Feed processing failed: {friendly_error(exc)}")

        feed_report = st.session_state.get("opportunities_feed_report")
        feed_filtered = st.session_state.get("opportunities_feed_filtered", [])

        if feed_report is not None:
            _show_import_report(feed_report, feed_filtered, "api_feed")

    # ------------------------------------------------------------------
    # PASTE JOB POST
    # ------------------------------------------------------------------
    with tabs[5]:
        st.subheader("Paste a job post")
        st.caption(
            "Useful when the source provides a job post as text or a permitted export. "
            "The parser will not invent missing recruiter details or posting dates."
        )

        pasted_text = st.text_area(
            "Paste the complete job post",
            height=260,
            key="pasted_job_post_text",
        )
        pasted_url = st.text_input(
            "Original post URL (optional)",
            key="pasted_job_post_url",
        )

        if st.button("Parse pasted job post", type="primary", key="parse_pasted_job"):
            try:
                job = parse_job_text(
                    pasted_text,
                    source="pasted_job_post",
                    url=pasted_url.strip(),
                )
                st.session_state["opportunities_pasted_job"] = job
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not parse this post: {friendly_error(exc)}")

        pasted_job = st.session_state.get("opportunities_pasted_job")
        if pasted_job:
            st.write(f"**Title:** {pasted_job.title}")
            st.write(f"**Recruiter:** {pasted_job.recruiter_name or 'Not detected'}")
            st.write(f"**Email:** {pasted_job.recruiter_email or 'Not published'}")
            st.write(f"**Location:** {pasted_job.location or 'Not detected'}")
            st.write(f"**Skills:** {', '.join(pasted_job.required_skills)}")
            st.caption(
                "Posting date is not inferred from when you pasted the post. "
                "Add a reliable timestamp through a structured source if recency filtering is required."
            )
            if st.button("Save parsed job", type="primary", key="save_pasted_job"):
                try:
                    _save([pasted_job])
                    st.session_state.pop("opportunities_pasted_job", None)
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))

    # ------------------------------------------------------------------
    # STORED JOBS AND CANDIDATE MATCHING
    # ------------------------------------------------------------------
    with tabs[0]:
        st.subheader("Stored job opportunities")

        with db() as session:
            jobs = list(
                session.scalars(
                    select(m.JobOpportunity)
                    .order_by(m.JobOpportunity.date_discovered.desc())
                    .limit(1000)
                )
            )
            candidates = repo.list_candidates(session, "active")

            candidate_options = {
                "(No candidate selected)": None,
                **{f"{candidate.full_name} ({candidate.id[:6]})": candidate for candidate in candidates},
            }

            selected_candidate_label = st.selectbox(
                "Match jobs against candidate",
                list(candidate_options.keys()),
                key="opportunities_match_candidate",
            )
            selected_candidate = candidate_options[selected_candidate_label]

            search_query = st.text_input(
                "Search stored jobs by title, company, location, skill or recruiter",
                key="opportunities_stored_search",
            ).strip().casefold()

            recent_only = st.checkbox(
                "Show only jobs posted in the last 24 hours (unknown dates excluded)",
                value=False,
                key="opportunities_stored_recent",
            )
            usa_stored_only = st.checkbox(
                "Show US-based jobs only",
                value=False,
                key="opportunities_stored_usa",
            )

            display_jobs = []
            now = datetime.now(UTC).replace(tzinfo=None)

            for job in jobs:
                searchable = " ".join([
                    job.title or "",
                    job.company or "",
                    job.location or "",
                    job.description or "",
                    " ".join(job.required_skills or []),
                    job.recruiter.email if job.recruiter else "",
                ]).casefold()

                if search_query and search_query not in searchable:
                    continue

                if recent_only:
                    posted = job.date_posted
                    if posted is None:
                        continue
                    if posted.tzinfo is not None:
                        posted = posted.astimezone(UTC).replace(tzinfo=None)
                    age_seconds = (now - posted).total_seconds()
                    if age_seconds < 0 or age_seconds > 24 * 60 * 60:
                        continue

                if usa_stored_only:
                    from config.role_config import is_us_location
                    if not is_us_location(job.location or "", job.description or ""):
                        continue

                display_jobs.append(job)

            st.metric("Stored jobs", len(jobs))
            st.metric("Jobs matching current view", len(display_jobs))

            if selected_candidate:
                ranked = []
                for job in display_jobs:
                    result = match_candidate_to_job(selected_candidate, job)
                    ranked.append((result.score, job, result))
                ranked.sort(key=lambda item: item[0], reverse=True)

                table_rows = []
                for score, job, result in ranked:
                    table_rows.append({
                        "Title": job.title,
                        "Company": job.company,
                        "Location": job.location,
                        "Employment": job.employment_type or job.contract_type,
                        "Posted": job.date_posted.isoformat() if job.date_posted else "Unknown",
                        "Recruiter": job.recruiter.email if job.recruiter else "",
                        "Match score": score,
                        "Recommendation": result.recommendation,
                    })
                df_table(table_rows, "No stored jobs match the current filters.")
            else:
                df_table(
                    [{
                        "Title": job.title,
                        "Company": job.company,
                        "Location": job.location,
                        "Employment": job.employment_type or job.contract_type,
                        "Posted": job.date_posted.isoformat() if job.date_posted else "Unknown",
                        "Recruiter": job.recruiter.email if job.recruiter else "",
                        "Source": job.source,
                    } for job in display_jobs],
                    "No jobs yet. Add or import some.",
                )

            if selected_candidate and display_jobs:
                st.divider()
                st.subheader("Explain candidate-to-job match")

                job_labels = [
                    f"{job.title} @ {job.company or 'Unknown company'} [{job.id[:6]}]"
                    for job in display_jobs
                ]
                selected_label = st.selectbox(
                    "Choose a job",
                    job_labels,
                    key="opportunities_explain_job",
                )
                selected_index = job_labels.index(selected_label)
                selected_job = display_jobs[selected_index]
                result = match_candidate_to_job(selected_candidate, selected_job)

                st.metric(
                    "Match score",
                    f"{result.score}/100",
                    help="This is a system-generated relevance estimate, not a hiring decision.",
                )
                st.write(f"**Recommendation:** {result.recommendation}")

                col_a, col_b = st.columns(2)
                col_a.success(
                    "Matched skills: " + (", ".join(result.matched_skills) or "None detected")
                )
                col_b.warning(
                    "Missing skills: " + (", ".join(result.missing_skills) or "None detected")
                )

                st.markdown("**Match reasoning**")
                for reason in result.reasons:
                    st.write(f"- {reason}")

                st.caption(
                    "Score breakdown: "
                    + ", ".join(f"{key}: {value:g}" for key, value in result.breakdown.items())
                )

        st.caption(
            "Email addresses are displayed only when explicitly supplied by the source. "
            "Never guess recruiter email addresses."
        )

    with tabs[6]:
        from dashboard.job_review import render_review
        render_review()
