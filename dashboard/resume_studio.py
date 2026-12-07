import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from customizers.customizer_registry import select_customizer
from dashboard.common import ai_manager, db, df_table, friendly_error, page_header, settings
from document_processing.docx_parser import load_docx
from config.client_config import load_client_config
from config.role_config import role_for_title
from document_processing.preview import preview_docx
from services.resume_customizer import compare_documents, customize_resume


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def render() -> None:
    """Resume Studio: inspect uploaded resumes, review/compare customized versions, approve."""
    page_header("Resume Studio", "Inspect structure, compare versions, and approve resumes before any external use")
    t_parse, t_review = st.tabs(["Structure inspector", "Review & approve"])
    with db() as s:
        resumes = list(s.scalars(select(m.Resume)))
        with t_parse:
            if not resumes:
                st.info("Upload a resume under Candidates > Resumes.")
            else:
                label = lambda r: f"{r.candidate.full_name} - {r.original_filename}"
                r = resumes[[label(x) for x in resumes].index(st.selectbox("Resume", [label(x) for x in resumes]))]
                if r.file_format != "docx":
                    st.info("PDF resumes are converted to DOCX when customized (layout fidelity depends on pdf2docx).")
                else:
                    try:
                        doc = load_docx(r.file_path)
                        cz, reason = select_customizer(candidate_id=r.candidate_id, customizer_key=r.candidate.customizer_key,
                                                       template_id=r.template_id, document=doc)
                        st.success(f"Customizer: **{cz.key}** ({reason}); layout: {cz.detect_format(doc)}")
                        secs = cz.extract_sections(doc)
                        if not secs:
                            st.error("No sections detected. Create a dedicated customizer (see README).")
                        for name, sec in secs.items():
                            with st.expander(f"{name}{' (implicit)' if sec.implicit else ''} - {len(sec.paragraphs)} paragraph(s)"):
                                st.text(sec.text[:3000])
                    except Exception as exc:  # noqa: BLE001
                        st.error(friendly_error(exc))
        with t_review:
            custs = list(s.scalars(select(m.ResumeCustomization).order_by(m.ResumeCustomization.created_at.desc())))
            if not custs:
                st.info("No customized resumes yet. Use AI Customization.")
            for c in custs:
                res = s.get(m.Resume, c.resume_id)
                job = s.get(m.JobOpportunity, c.job_id)
                rep = c.validation_report or {}
                head = f"{res.candidate.full_name} -> {job.title} @ {job.company} | {c.customizer_used} | {'APPROVED' if c.approved else 'pending'}"
                with st.expander(head):
                    if rep.get("ok"):
                        st.success("Validation passed")
                    else:
                        st.error("Validation FAILED: " + "; ".join(rep.get("errors", [])))
                    for w in rep.get("warnings", []):
                        st.warning(w)
                    try:
                        for d in compare_documents(res.file_path, c.output_docx_path)[:15] if res.file_format == "docx" else []:
                            c1, c2 = st.columns(2)
                            c1.caption("Before")
                            c1.write(d["before"])
                            c2.caption("After")
                            c2.write(d["after"])
                    except Exception:  # noqa: BLE001
                        st.caption("Preview diff unavailable.")
                    if st.checkbox("Show visual page preview (original vs customized)", key=f"pv{c.id}"):
                        cache = settings().export_dir / "previews"
                        if res.file_format == "docx":
                            before, n1 = preview_docx(res.file_path, cache)
                        else:
                            before, n1 = [], "Original is a PDF; see the converted DOCX preview on the right."
                        after, n2 = preview_docx(c.output_docx_path, cache)
                        p1, p2 = st.columns(2)
                        p1.caption("Original")
                        p2.caption("Customized")
                        for img in before:
                            p1.image(img, use_container_width=True)
                        for img in after:
                            p2.image(img, use_container_width=True)
                        if n1 or n2:
                            st.info(n1 or n2)
                    dl1, dl2 = st.columns(2)
                    dl1.download_button("Download DOCX", _read(c.output_docx_path), file_name=c.output_docx_path.split("/")[-1].split("\\")[-1], key=f"d1{c.id}")
                    if c.output_pdf_path:
                        dl2.download_button("Download PDF", _read(c.output_pdf_path), file_name=c.output_pdf_path.split("/")[-1].split("\\")[-1], key=f"d2{c.id}")
                    if not c.approved:
                        if st.button("I reviewed this resume - approve for external use", key=f"ap{c.id}", type="primary"):
                            try:
                                repo.approve_customization(s, c.id)
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                st.error(friendly_error(exc))


def render_customization() -> None:
    page_header("AI Customization", "Tailor a resume to a job using ONLY verified candidate information")
    st.info("Integrity rules: no invented employers, projects, certifications, degrees, metrics or technologies. "
            "Anything the AI adds that fails verification is rejected automatically. You must approve the result before it can be attached to an email.")
    with db() as s:
        cands = repo.list_candidates(s, "active")
        jobs = list(s.scalars(select(m.JobOpportunity).order_by(m.JobOpportunity.date_discovered.desc()).limit(300)))
        if not cands or not jobs:
            st.warning("You need at least one candidate (with a resume) and one job.")
            return
        cand = cands[[c.full_name for c in cands].index(st.selectbox("Candidate", [c.full_name for c in cands]))]
        jl = [f"{j.title} @ {j.company}" for j in jobs]
        job = jobs[jl.index(st.selectbox("Job", jl))]
        resume = repo.resume_for_role(s, cand.id, role_for_title(job.title)) or repo.resume_for_role(s, cand.id, cand.primary_role)
        if not resume:
            st.warning("This candidate has no resume uploaded.")
            return
        st.caption(f"Source resume: {resume.original_filename}")
        mgr = ai_manager()
        providers = mgr.configured_providers()
        c1, c2 = st.columns(2)
        use_ai = c1.checkbox("Use AI", value=bool(providers), disabled=not providers,
                             help="Without AI only skills are re-ordered (zero fabrication risk).")
        client_cfg = load_client_config(cand.id)
        order = mgr.order(client_cfg.preferred_ai_provider or None)
        provider = c2.selectbox("Provider", order, disabled=not use_ai)
        if client_cfg.template_id or client_cfg.preferred_ai_provider:
            st.caption(f"Client config applied: template='{client_cfg.template_id or '-'}', provider='{client_cfg.preferred_ai_provider or '-'}'")
        if not providers:
            st.warning("No AI API key configured - running in no-AI mode. Add a key in .env (see Integrations).")
        if st.button("Customize resume", type="primary"):
            with st.spinner("Customizing and validating..."):
                try:
                    out_dir = settings().export_dir / "customized" / cand.id
                    res = customize_resume(resume.file_path, out_dir, cand, job, ai_manager=mgr if use_ai else None,
                                           template_id=resume.template_id or client_cfg.template_id, preferred_provider=provider, use_ai=use_ai,
                                           output_stem=f"{cand.full_name.replace(' ', '_')}_{job.id[:6]}")
                    c = repo.save_customization(s, resume.id, job.id, res.customizer_key, res.ai_provider, res.content.to_dict(),
                                                res.report.to_dict(), res.docx_path, res.pdf_path)
                    s.flush()
                    st.session_state["last_cust"] = c.id
                    st.success(f"Done with customizer '{res.customizer_key}' ({res.selection_reason}); provider: {res.ai_provider}")
                    if res.blocked:
                        st.error("Validation failed - this version cannot be approved: " + "; ".join(res.report.errors))
                    for w in res.warnings + res.report.warnings:
                        st.warning(w)
                    st.write("**Matched keywords:** " + (", ".join(res.matched_keywords) or "-"))
                    st.write("**Missing skills (NOT added):** " + (", ".join(res.missing_skills) or "-"))
                    st.write("**Changes applied:**\n" + "\n".join(f"- {x}" for x in res.applied_changes))
                    if res.content.rejected:
                        with st.expander(f"{len(res.content.rejected)} AI suggestion(s) rejected by integrity checks"):
                            st.write("\n".join(f"- {x}" for x in res.content.rejected))
                    st.info("Open Resume Studio > Review & approve to compare and approve.")
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
