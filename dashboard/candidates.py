import streamlit as st
from pydantic import ValidationError

from backend import repositories as repo
from backend.schemas import CandidateIn
from config.client_config import load_client_config, update_client_config
from config.role_config import supported_roles
from customizers.customizer_registry import registry
from dashboard.common import db, df_table, friendly_error, page_header
from services.file_security import UploadError, store_resume


def _form(prefix: str, c=None) -> dict | None:
    g = lambda k, d="": getattr(c, k, d) if c else d
    with st.form(f"{prefix}_form"):
        a, b = st.columns(2)
        name = a.text_input("Full name *", g("full_name"), key=f"{prefix}_w1")
        email = b.text_input("Email *", g("email"), key=f"{prefix}_w2")
        phone = a.text_input("Phone", g("phone"), key=f"{prefix}_w3")
        linkedin = b.text_input("LinkedIn URL", g("linkedin_url"), key=f"{prefix}_w4")
        loc = a.text_input("Current location", g("current_location"), key=f"{prefix}_w5")
        pref = b.text_input("Preferred locations (comma separated)", ", ".join(g("preferred_locations", [])), key=f"{prefix}_w6")
        reloc = a.selectbox("Relocation", ["", "Yes", "No", "Open"], index=["", "Yes", "No", "Open"].index(g("relocation_preference")) if g("relocation_preference") in ("Yes", "No", "Open") else 0, key=f"{prefix}_w7")
        auth = b.text_input("Work authorization", g("work_authorization"), key=f"{prefix}_w8")
        avail = a.text_input("Availability", g("availability"), key=f"{prefix}_w9")
        yrs = b.number_input("Years of experience", 0.0, 60.0, float(g("years_experience", 0) or 0), 0.5, key=f"{prefix}_w10")
        roles = supported_roles()
        pr = g("primary_role")
        primary = a.selectbox("Primary role", [""] + roles, index=([""] + roles).index(pr) if pr in roles else 0, key=f"{prefix}_w11")
        extra = b.multiselect("Additional target roles", roles, [r for r in g("additional_roles", []) if r in roles], key=f"{prefix}_w12")
        skills = st.text_area("Technical skills (comma separated) - only list skills the candidate truly has", ", ".join(g("skills", [])), key=f"{prefix}_w13")
        c1, c2, c3 = st.columns(3)
        fmt = c1.selectbox("Resume format", ["docx", "pdf"], index=0 if g("resume_format", "docx") == "docx" else 1, key=f"{prefix}_w15")
        emp = c2.text_input("Preferred employment type (e.g. C2C, W2, Full-time)", g("employment_type"), key=f"{prefix}_w16")
        status = c3.selectbox("Status", ["active", "inactive", "placed"], index=["active", "inactive", "placed"].index(g("status", "active") if g("status", "active") in ("active", "inactive", "placed") else "active"), key=f"{prefix}_w17")
        keys = ["auto"] + registry.keys()
        ck = g("customizer_key", "auto") or "auto"
        custom = st.selectbox("Resume customizer", keys, index=keys.index(ck) if ck in keys else 0, key=f"{prefix}_w14")
        if not st.form_submit_button("Save", type="primary"):
            return None
    try:
        return CandidateIn(full_name=name, email=email, phone=phone, linkedin_url=linkedin, current_location=loc,
                           preferred_locations=[x for x in pref.split(",")], relocation_preference=reloc,
                           work_authorization=auth, availability=avail, years_experience=yrs, primary_role=primary,
                           additional_roles=extra, skills=skills.split(","), resume_format=fmt, employment_type=emp,
                           status=status, customizer_key=custom).model_dump()
    except (ValidationError, ValueError) as exc:
        st.error(f"Please fix the form: {str(exc).splitlines()[0]}")
        return None


def _profile(s, options: dict) -> None:
    """Full read-only profile: details, resumes, linked jobs, recruiters contacted, email history, performance."""
    from sqlalchemy import select

    from backend import models as m
    if not options:
        st.info("Add a candidate first.")
        return
    cand = repo.get_candidate(s, options[st.selectbox("Candidate", list(options), key="profile_sel")])
    a, b = st.columns(2)
    a.markdown(f"**{cand.full_name}**  \n{cand.email} · {cand.phone or 'no phone'}  \n{cand.current_location or 'location not set'}")
    b.markdown(f"Primary role: **{cand.primary_role or '-'}**  \nTarget roles: {', '.join(cand.additional_roles or []) or '-'}  \n"
               f"Experience: {cand.years_experience:g} yrs · Work authorization: {cand.work_authorization or '-'} · Availability: {cand.availability or '-'}  \n"
               f"Status: `{cand.status}`")
    st.markdown("**Skills:** " + (", ".join(cand.skills or []) or "none recorded"))
    st.markdown("**Resumes**")
    df_table([{"File": r.original_filename, "Format": r.file_format, "Role": r.assigned_role, "Primary": "yes" if r.is_default else "",
               "Added": f"{r.created_at:%Y-%m-%d}"} for r in cand.resumes], "No resumes uploaded.")
    outs = list(s.scalars(select(m.OutreachRecord).where(m.OutreachRecord.candidate_id == cand.id).order_by(m.OutreachRecord.created_at.desc())))
    st.markdown("**Linked jobs and recruiters contacted**")
    df_table([{"Job": o.job.title if o.job else "", "Company": o.job.company if o.job else "", "Recruiter": o.recruiter.email,
               "Status": o.status, "Match": o.match_score, "Sent": f"{o.sent_at:%Y-%m-%d}" if o.sent_at else "",
               "Replied": f"{o.replied_at:%Y-%m-%d}" if o.replied_at else ""} for o in outs], "No outreach for this candidate yet.")
    sent = [o for o in outs if o.sent_at]
    replied = [o for o in sent if o.replied_at]
    st.markdown("**Performance**")
    st.caption(f"{len(outs)} outreach record(s), {len(sent)} sent, {len(replied)} replied"
               + (f" ({100 * len(replied) / len(sent):.1f}% reply rate over {len(sent)} sent)" if sent else " (no sent emails yet)"))
    st.markdown("**Email history, replies and follow-ups**")
    rows = []
    for o in outs:
        for msg in sorted(o.messages, key=lambda x: x.sent_at or x.created_at):
            rows.append({"When": f"{(msg.sent_at or msg.created_at):%Y-%m-%d %H:%M}", "Recruiter": o.recruiter.email,
                         "Type": f"{msg.direction} {msg.kind}", "Status": msg.status, "Subject": msg.subject})
    df_table(rows, "No messages yet.")


def render() -> None:
    page_header("Candidates", "Manage candidate profiles, resumes and role assignments")
    tab_list, tab_add, tab_edit, tab_resumes, tab_hist, tab_profile = st.tabs(["All candidates", "Add", "Edit / Delete", "Resumes", "History", "Profile"])
    with db() as s:
        cands = repo.list_candidates(s)
        options = {f"{c.full_name} ({c.email})": c.id for c in cands}

        with tab_list:
            df_table([{"Name": c.full_name, "Email": c.email, "Role": c.primary_role, "Exp (yrs)": c.years_experience,
                       "Skills": ", ".join(c.skills[:6]), "Status": c.status, "Resumes": len(c.resumes)} for c in cands],
                     "No candidates yet.")
        with tab_add:
            data = _form("add")
            if data:
                try:
                    c = repo.create_candidate(s, CandidateIn(**data))
                    update_client_config(c.id, customizer=data["customizer_key"])
                    st.success(f"Added {c.full_name}.")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
        with tab_edit:
            if not options:
                st.info("Add a candidate first.")
            else:
                sel = st.selectbox("Candidate", list(options), key="edit_sel")
                cand = repo.get_candidate(s, options[sel])
                data = _form(f"edit_{cand.id}", cand)
                if data:
                    try:
                        repo.update_candidate(s, cand.id, CandidateIn(**data))
                        update_client_config(cand.id, customizer=data["customizer_key"])
                        st.success("Saved.")
                    except Exception as exc:  # noqa: BLE001
                        st.error(friendly_error(exc))
                st.divider()
                cfgc = load_client_config(cand.id)
                st.markdown("**Client configuration** (stored in `clients/<id>.json`, no secrets)")
                k1, k2 = st.columns(2)
                tmpl = k1.text_input("Resume template identifier", cfgc.template_id, key=f"tp{cand.id}")
                prov = k2.selectbox("Preferred AI provider for this client", ["", "gemini", "groq", "openrouter"],
                                    index=["", "gemini", "groq", "openrouter"].index(cfgc.preferred_ai_provider or ""), key=f"pv{cand.id}")
                fl = st.text_input("Default job filters: exclude keywords (comma separated)", ", ".join(cfgc.filters.get("exclude_keywords", [])), key=f"fl{cand.id}")
                if st.button("Save client configuration", key=f"sc{cand.id}"):
                    update_client_config(cand.id, template_id=tmpl.strip(), preferred_ai_provider=prov,
                                         filters={**cfgc.filters, "exclude_keywords": [x.strip() for x in fl.split(",") if x.strip()]})
                    st.success("Client configuration saved.")
                st.divider()
                st.markdown("**Danger zone** - deletes the candidate, resumes, outreach and message history.")
                ok = st.checkbox(f"I understand; permanently delete {cand.full_name}", key=f"del_{cand.id}")
                if st.button("Delete candidate", disabled=not ok):
                    repo.delete_candidate(s, cand.id, confirm=True)
                    st.success("Deleted.")
                    st.rerun()
        with tab_resumes:
            if not options:
                st.info("Add a candidate first.")
            else:
                sel = st.selectbox("Candidate", list(options), key="res_sel")
                cand = repo.get_candidate(s, options[sel])
                files = st.file_uploader("Upload resumes (DOCX or PDF)", type=["docx", "pdf"], accept_multiple_files=True)
                role = st.selectbox("Assign to role", [""] + supported_roles())
                tmpl = st.text_input("Template identifier (optional, maps to a registered customizer)")
                if files and st.button("Save uploads", type="primary"):
                    for f in files:
                        try:
                            path = store_resume(cand.id, f.name, f.getvalue())
                            repo.add_resume(s, cand.id, str(path), f.name, role, tmpl, is_default=not cand.resumes)
                            st.success(f"Saved {f.name}")
                        except UploadError as exc:
                            st.error(f"{f.name}: {exc}")
                if cand.resumes:
                    pick = st.selectbox("Set primary resume", [f"{r.original_filename} ({r.id[:6]})" for r in cand.resumes], key=f"prim_{cand.id}")
                    if st.button("Set as primary", key=f"setprim_{cand.id}"):
                        repo.set_primary_resume(s, cand.id, cand.resumes[[f"{r.original_filename} ({r.id[:6]})" for r in cand.resumes].index(pick)].id)
                        st.success("Primary resume updated; previous versions are kept.")
                        st.rerun()
                if cand.status == "archived":
                    if st.button("Unarchive candidate", key=f"unarch_{cand.id}"):
                        repo.unarchive_candidate(s, cand.id)
                        st.rerun()
                elif st.button("Archive candidate (keeps all history)", key=f"arch_{cand.id}"):
                    repo.archive_candidate(s, cand.id)
                    st.success("Archived.")
                    st.rerun()
                df_table([{"File": r.original_filename, "Format": r.file_format, "Role": r.assigned_role, "Default": r.is_default,
                           "Template": r.template_id} for r in cand.resumes], "No resumes uploaded.")
        with tab_hist:
            if options:
                sel = st.selectbox("Candidate", list(options), key="hist_sel")
                cid = options[sel]
                df_table([{"When": h.created_at.strftime("%Y-%m-%d %H:%M"), "Action": h.action, "Details": str(h.details)}
                          for h in repo.candidate_history(s, cid)], "No history.")
                cand = repo.get_candidate(s, cid)
                df_table([{"Recruiter": o.recruiter.email, "Job": o.job.title if o.job else "", "Status": o.status,
                           "Sent": o.sent_at, "Replied": o.replied_at} for o in cand.outreach], "No outreach yet.")
        with tab_profile:
            _profile(s, options)
