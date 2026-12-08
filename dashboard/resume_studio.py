import uuid
from pathlib import Path

import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from config.client_config import load_client_config
from config.role_config import role_for_title
from customizers.customizer_registry import select_customizer
from dashboard.common import (
    ai_manager,
    db,
    friendly_error,
    page_header,
    settings,
)
from document_processing.docx_parser import load_docx
from document_processing.pdf_parser import read_pdf
from document_processing.preview import preview_docx
from document_processing.resume_validator import validate_files
from services.file_security import UploadError, store_resume
from services.resume_customizer import customize_resume
from services.resume_versions import (
    apply_edits,
    diff_paragraphs,
    parsing_report,
    revert_changes,
)


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _fname(path: str) -> str:
    return path.split("/")[-1].split("\\")[-1]


def _new_version(s, base: m.ResumeCustomization, res: m.Resume, new_path: Path) -> m.ResumeCustomization:
    """Save a derived file as a NEW version (never overwrites). Integrity validation runs again on the new file."""
    cand = res.candidate
    try:
        report = validate_files(res.file_path, str(new_path), verified_skills=list(cand.skills or [])).to_dict()
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "errors": [f"Validation could not run: {exc}"], "warnings": []}
    return repo.save_customization(s, base.resume_id, base.job_id, base.customizer_used, base.ai_provider,
                                   base.ai_output or {}, report, str(new_path), "")


def _inspector(s, resumes) -> None:
    with st.expander("⬆ Upload resume (PDF or DOCX)", expanded=not resumes):
        cands = repo.list_candidates(s, "active")
        if not cands:
            st.info("Add a candidate first.")
        else:
            who = st.selectbox("Candidate", [f"{c.full_name} ({c.id[:6]})" for c in cands], key="rs_up_cand")
            cand = cands[[f"{c.full_name} ({c.id[:6]})" for c in cands].index(who)]
            f = st.file_uploader("Resume file", type=["pdf", "docx"], key="rs_up_file")
            if f is not None and st.button("Save resume (original is preserved)", type="primary", key="rs_up_btn"):
                try:
                    path = store_resume(cand.id, f.name, f.getvalue())
                    repo.add_resume(s, cand.id, str(path), f.name, cand.primary_role, "", is_default=not cand.resumes)
                    st.success(f"Stored {f.name}.")
                    st.rerun()
                except (UploadError, ValueError) as exc:
                    st.error(friendly_error(exc))
    if not resumes:
        st.info("No resumes yet. Upload one above.")
        return
    label = lambda r: f"{r.candidate.full_name} - {r.original_filename}"
    labels = [label(x) for x in resumes]
    r = resumes[labels.index(st.selectbox("Resume", labels, key="rs_pick"))]
    st.download_button("⬇ Download original", _read(r.file_path), _fname(r.file_path), key=f"rs_orig{r.id}")
    if r.file_format == "pdf":
        try:
            pdf = read_pdf(r.file_path)
            st.success(f"Readable PDF: {pdf.page_count} page(s), {len(pdf.lines)} text lines.")
            rep = parsing_report([ln for ln in pdf.lines if len(ln) < 40], pdf.text)
            _show_report(rep)
            with st.expander("Extracted text"):
                st.text(pdf.text[:6000])
            st.caption("PDFs are converted to DOCX when customized; layout fidelity depends on pdf2docx.")
        except Exception as exc:  # noqa: BLE001
            st.error(friendly_error(exc))
        return
    try:
        doc = load_docx(r.file_path)
        cz, reason = select_customizer(candidate_id=r.candidate_id, customizer_key=r.candidate.customizer_key,
                                       template_id=r.template_id, document=doc)
        st.success(f"Customizer: **{cz.key}** ({reason}); layout: {cz.detect_format(doc)}")
        secs = cz.extract_sections(doc)
        _show_report(parsing_report(list(secs), "\n".join(p.text for p in doc.paragraphs)))
        if not secs:
            st.error("No sections detected. Create a dedicated customizer (see README).")
        for name, sec in secs.items():
            with st.expander(f"{name}{' (implicit)' if sec.implicit else ''} - {len(sec.paragraphs)} paragraph(s)"):
                st.text(sec.text[:3000])
    except Exception as exc:  # noqa: BLE001
        st.error(friendly_error(exc))


def _show_report(rep: dict) -> None:
    st.markdown("**Parsing report**")
    cols = st.columns(len(rep["found"]))
    for col, (k, ok) in zip(cols, rep["found"].items()):
        col.markdown(("🟢 " if ok else "🟠 ") + k.title())
    if rep["missing"]:
        st.warning("Sections not detected: " + ", ".join(rep["missing"]) + ". Check the document headings.")
    if not rep["has_email"]:
        st.warning("No email address found in the resume text.")
    if not rep["has_phone"]:
        st.warning("No phone number found in the resume text.")


def _review_one(s, c: m.ResumeCustomization, res: m.Resume, job) -> None:
    rep = c.validation_report or {}
    if rep.get("rejected"):
        st.error("REJECTED" + (f": {rep.get('rejected_reason')}" if rep.get("rejected_reason") else ""))
    if rep.get("ok"):
        st.success("Integrity validation passed")
    else:
        st.error("Integrity validation FAILED: " + "; ".join(rep.get("errors", [])))
    for w in rep.get("warnings", []):
        st.warning(w)

    if res.file_format != "docx":
        st.info("Side-by-side comparison needs a DOCX original; the original PDF cannot be diffed paragraph by paragraph.")
    else:
        try:
            diffs = diff_paragraphs(res.file_path, c.output_docx_path)
        except Exception as exc:  # noqa: BLE001
            diffs = []
            st.caption(f"Comparison unavailable: {exc}")
        if not diffs:
            st.info("No differences from the original.")
        else:
            st.markdown(f"**{len(diffs)} change(s)**  (green = added, red = removed)")
            reject_idx, edits = [], {}
            for d in diffs:
                with st.container(border=True):
                    st.caption(f"Paragraph {d['index'] + 1} - {d['kind']}")
                    a, b = st.columns(2)
                    a.markdown(d["before_html"] or "_empty_", unsafe_allow_html=True)
                    b.markdown(d["after_html"] or "_empty_", unsafe_allow_html=True)
                    if d["revertible"]:
                        k1, k2 = st.columns([1, 3])
                        if k1.checkbox("Reject this change", key=f"rj{c.id}{d['index']}"):
                            reject_idx.append(d["index"])
                        new = k2.text_area("Edit manually", d["after"], key=f"ed{c.id}{d['index']}", height=80, label_visibility="collapsed")
                        if new != d["after"]:
                            edits[d["index"]] = new
            out_dir = Path(c.output_docx_path).parent
            b1, b2 = st.columns(2)
            if b1.button("Create new version without rejected changes", key=f"mkrev{c.id}", disabled=not reject_idx):
                try:
                    out = revert_changes(res.file_path, c.output_docx_path, out_dir / f"{Path(c.output_docx_path).stem}_rev{uuid.uuid4().hex[:6]}.docx", reject_idx)
                    _new_version(s, c, res, out)
                    st.success("New version saved. It needs its own approval.")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
            if b2.button("Save manual edits as new version", key=f"mkedit{c.id}", disabled=not edits):
                try:
                    out = apply_edits(c.output_docx_path, out_dir / f"{Path(c.output_docx_path).stem}_edit{uuid.uuid4().hex[:6]}.docx", edits)
                    nv = _new_version(s, c, res, out)
                    st.success("Edited version saved and re-validated." + ("" if (nv.validation_report or {}).get("ok") else " Validation FAILED, see its errors."))
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
            st.caption("Rejecting/editing writes a NEW version; formatting inside one edited paragraph keeps the first run's style.")

    if st.checkbox("Show visual page preview (original vs customized)", key=f"pv{c.id}"):
        cache = settings().export_dir / "previews"
        before, n1 = preview_docx(res.file_path, cache) if res.file_format == "docx" else ([], "Original is a PDF; see the converted DOCX preview on the right.")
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
    dl1.download_button("⬇ Download DOCX", _read(c.output_docx_path), _fname(c.output_docx_path), key=f"d1{c.id}")
    if c.output_pdf_path:
        dl2.download_button("⬇ Download PDF", _read(c.output_pdf_path), _fname(c.output_pdf_path), key=f"d2{c.id}")
    else:
        dl2.caption("No PDF for this version (conversion backend unavailable or version created by editing).")

    a1, a2 = st.columns(2)
    if a1.button("✅ Approve this version for external use", key=f"ap{c.id}", type="primary", disabled=c.approved):
        try:
            repo.approve_customization(s, c.id)
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(friendly_error(exc))
    why = a2.text_input("Rejection reason", key=f"rr{c.id}", placeholder="Optional")
    if a2.button("⛔ Reject this version", key=f"rj_v{c.id}"):
        repo.reject_customization(s, c.id, why)
        st.rerun()


def render() -> None:
    """Resume Studio: inspect uploaded resumes, review/compare customized versions, approve."""
    page_header("Resume Studio", "Inspect structure, compare versions, and approve resumes before any external use")
    t_parse, t_review = st.tabs(["Structure inspector", "Review & approve"])
    with db() as s:
        resumes = list(s.scalars(select(m.Resume)))
        with t_parse:
            _inspector(s, resumes)
        with t_review:
            custs = list(s.scalars(select(m.ResumeCustomization).order_by(m.ResumeCustomization.created_at.desc())))
            if not custs:
                st.info("No customized resumes yet. Use AI Customization.")
                return
            groups: dict[tuple, list] = {}
            for c in custs:
                groups.setdefault((c.resume_id, c.job_id), []).append(c)
            for (rid, jid), versions in groups.items():
                res, job = s.get(m.Resume, rid), s.get(m.JobOpportunity, jid)
                with st.expander(f"{res.candidate.full_name} -> {job.title} @ {job.company} | {len(versions)} version(s)"):
                    labels = [f"v{len(versions) - i}  {v.created_at:%Y-%m-%d %H:%M}  {'APPROVED' if v.approved else ('rejected' if (v.validation_report or {}).get('rejected') else 'pending')}"
                              for i, v in enumerate(versions)]
                    pick = st.selectbox("Select resume version", labels, key=f"vs{rid}{jid}")
                    _review_one(s, versions[labels.index(pick)], res, job)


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
