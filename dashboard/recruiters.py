"""Recruiter directory with evidence-backed extraction and source provenance."""
from __future__ import annotations

import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import db, df_table, friendly_error, page_header
from services import recruiter_manager as rm


def _edit_and_history(s, r) -> None:
    e, h = st.columns(2)
    if e.toggle("Edit recruiter", key=f"edit_t{r.id}"):
        with st.form(f"edit_rec_{r.id}"):
            a, b = st.columns(2)
            name, email = a.text_input("Name", r.name), b.text_input("Email *", r.email)
            company, phone = a.text_input("Company", r.company), b.text_input("Phone", r.phone)
            notes = st.text_area("Notes", r.notes)
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    repo.update_recruiter(s, r.id, name, email, company, phone, notes)
                    st.success("Recruiter updated (outreach history is unchanged).")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
    if h.toggle("View history", key=f"hist_t{r.id}"):
        hist = repo.recruiter_history(s, r.id)
        st.markdown("**Related opportunities**")
        df_table([{"Title": j.title, "Company": j.company, "Status": j.status, "Source": j.source} for j in hist["jobs"]],
                 "No opportunities linked to this recruiter.")
        st.markdown("**Communication history**")
        rows = []
        for o in hist["outreach"]:
            for msg in sorted(o.messages, key=lambda x: x.sent_at or x.created_at):
                rows.append({"Candidate": o.candidate.full_name, "Job": o.job.title if o.job else "", "Type": f"{msg.direction} {msg.kind}",
                             "Status": msg.status, "When": f"{(msg.sent_at or msg.created_at):%Y-%m-%d %H:%M}",
                             "Mode": "test" if msg.test_mode else "live", "Subject": msg.subject})
        df_table(rows, "No communication with this recruiter yet.")


def render() -> None:
    page_header("Recruiters", "Evidence-backed contact directory. Only addresses explicitly present in source text are imported.")
    t_list, t_add, t_extract = st.tabs(["Directory", "Add manually", "Extract from source text"])

    with t_extract:
        st.caption("Paste a public/authorized job post, email signature or supplied export. No hidden-profile scraping or email guessing.")
        source_label = st.text_input("Source label", placeholder="e.g. Public job post / recruiter signature")
        source_url = st.text_input("Source post URL", placeholder="https://...")
        source_text = st.text_area("Source text", height=220, key="recruiter_source_text")
        if st.button("Analyze source text", type="primary", key="analyze_recruiter_source"):
            parsed = rm.extract_recruiter_details(source_text, source_url, source_label)
            st.session_state["recruiter_extraction_preview"] = {
                "name": parsed.name, "emails": parsed.emails, "company": parsed.company,
                "source_url": parsed.source_url, "source_label": parsed.source_label,
                "confidence": parsed.confidence, "excerpt": parsed.raw_text_excerpt,
            }
        preview = st.session_state.get("recruiter_extraction_preview")
        if preview:
            st.subheader("Extraction preview")
            st.write({"Recruiter name": preview["name"] or "Not found",
                      "Company": preview["company"] or "Not found",
                      "Emails found": preview["emails"] or "None",
                      "Source URL": preview["source_url"] or "Not provided",
                      "Evidence": preview["confidence"]})
            st.caption("Review the extracted details before importing. Name and company are populated only when an explicit text pattern is found.")
            if preview["emails"]:
                if st.button("Import listed email contacts", key="import_extracted_recruiters"):
                    parsed = rm.RecruiterExtraction(
                        name=preview["name"], emails=preview["emails"], company=preview["company"],
                        source_url=preview["source_url"], source_label=preview["source_label"],
                        confidence=preview["confidence"], raw_text_excerpt=preview["excerpt"],
                    )
                    try:
                        with db() as s:
                            imported = rm.import_extracted_recruiters(s, parsed, merge_existing=True)
                        created = sum(1 for _, is_new in imported if is_new)
                        st.success(f"Processed {len(imported)} contact(s): {created} new, {len(imported)-created} merged.")
                    except Exception as exc:  # noqa: BLE001
                        st.error(friendly_error(exc))
            else:
                st.info("No valid literal email address was found. Nothing can be imported.")

    with t_add:
        with st.form("add_rec"):
            a, b = st.columns(2)
            name, email = a.text_input("Recruiter name"), b.text_input("Email *")
            company, phone = a.text_input("Company"), b.text_input("Phone")
            source_url = st.text_input("Source post URL (optional)")
            notes = st.text_area("Notes")
            submitted = st.form_submit_button("Add recruiter", type="primary")
        if submitted:
            try:
                with db() as s:
                    rm.add_recruiter(s, name, email, company, phone, notes, source_url=source_url)
                st.success("Recruiter added.")
            except Exception as exc:  # noqa: BLE001
                st.error(friendly_error(exc))

    with t_list:
        q1, q2, q3 = st.columns([2, 1, 1])
        query = q1.text_input("Search name, email, company or phone", key="recruiter_search")
        company_filter = q2.text_input("Company filter")
        include_unsub = q3.checkbox("Include unsubscribed", value=True)
        with db() as s:
            recs = rm.search_recruiters(s, query, company=company_filter, include_unsubscribed=include_unsub)
            rows = []
            for r in recs:
                meta = rm.get_source_metadata(r)
                outreach_count = s.scalar(select(m.OutreachRecord.id).where(m.OutreachRecord.recruiter_id == r.id).limit(1))
                rows.append({
                    "Name": r.name or "Not provided", "Email": r.email,
                    "Company": r.company or "Not provided", "Phone": r.phone or "",
                    "Status": "Do not contact" if r.unsubscribed else "Active",
                    "Source": meta.get("source_label", ""),
                    "Source URL": meta.get("source_url", ""),
                    "Has outreach": bool(outreach_count),
                })
            df_table(rows, "No recruiters match this filter.")
            from services import exports
            st.download_button("Export CSV (current filter)", exports.rows_to_csv(rows, exports.RECRUITER_COLUMNS),
                               file_name="recruiters.csv", mime="text/csv", disabled=not rows)
            if recs:
                labels = [f"{r.name or '(name not provided)'} <{r.email}>" for r in recs]
                selected = st.selectbox("Recruiter details", labels)
                r = recs[labels.index(selected)]
                meta = rm.get_source_metadata(r)
                with st.container(border=True):
                    st.markdown(f"**{r.name or 'Name not provided'}**")
                    st.write(f"Email: {r.email}")
                    st.write(f"Company: {r.company or 'Not provided'}")
                    st.write(f"Phone: {r.phone or 'Not provided'}")
                    st.write(f"Source: {meta.get('source_label') or 'Not recorded'}")
                    if meta.get("source_url"):
                        st.markdown(f"[Open source post]({meta['source_url']})")
                    if meta.get("excerpt"):
                        with st.expander("Source excerpt"):
                            st.text(meta["excerpt"])
                    if r.notes:
                        with st.expander("Notes"):
                            st.text(r.notes)
                    _edit_and_history(s, r)
                    c1, c2 = st.columns(2)
                    if not r.unsubscribed and c1.button("Mark do-not-contact", key=f"unsub_{r.id}"):
                        repo.mark_unsubscribed(s, r.id)
                        st.success("Marked do-not-contact; pending outreach is blocked.")
                        st.rerun()
                    if r.unsubscribed and c1.button("Keep do-not-contact", key=f"keep_{r.id}", disabled=True):
                        pass
                    confirm = c2.checkbox("Confirm permanent deletion", key=f"confirm_delete_{r.id}")
                    if c2.button("Delete recruiter", disabled=not confirm, key=f"delete_{r.id}"):
                        try:
                            rm.delete_recruiter(s, r.id, confirm=True)
                            st.success("Recruiter deleted.")
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            st.error(friendly_error(exc))
