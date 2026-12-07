import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import db, df_table, friendly_error, page_header
from services import recruiter_manager as rm


def render() -> None:
    page_header("Recruiters", "Contacts exactly as supplied - emails are never guessed or invented")
    t_list, t_add, t_extract = st.tabs(["Directory", "Add", "Extract from text"])
    with t_add:
        with st.form("add_rec"):
            a, b = st.columns(2)
            name, email = a.text_input("Name"), b.text_input("Email *")
            company, phone = a.text_input("Company"), b.text_input("Phone")
            notes = st.text_area("Notes")
            if st.form_submit_button("Add recruiter", type="primary"):
                try:
                    with db() as s:
                        rm.add_recruiter(s, name, email, company, phone, notes)
                    st.success("Recruiter added.")
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc) if not hasattr(exc, "errors") else "Invalid email address.")
    with t_extract:
        txt = st.text_area("Paste a job post or signature; emails literally present will be listed", height=140)
        found = rm.extract_emails(txt)
        st.write(found or "No email addresses found.")
        for e in found:
            if st.button(f"Add {e}", key=f"x_{e}"):
                try:
                    with db() as s:
                        rm.add_recruiter(s, "", e)
                    st.success("Added.")
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
    with t_list:
        q = st.text_input("Search")
        with db() as s:
            recs = rm.search_recruiters(s, q)
            df_table([{"Name": r.name, "Email": r.email, "Company": r.company, "Unsubscribed": r.unsubscribed,
                       "Outreach": s.query(m.OutreachRecord).filter_by(recruiter_id=r.id).count()} for r in recs], "No recruiters yet.")
            if recs:
                sel = st.selectbox("Select recruiter", [f"{r.name or '(no name)'} <{r.email}>" for r in recs])
                r = recs[[f"{x.name or '(no name)'} <{x.email}>" for x in recs].index(sel)]
                c1, c2 = st.columns(2)
                if c1.button("Mark as unsubscribed / do-not-contact"):
                    repo.mark_unsubscribed(s, r.id)
                    st.success("Marked. All pending outreach to this contact is blocked.")
                ok = c2.checkbox("Confirm deletion", key=f"cd_{r.id}")
                if c2.button("Delete recruiter", disabled=not ok):
                    rm.delete_recruiter(s, r.id, confirm=True)
                    st.rerun()
