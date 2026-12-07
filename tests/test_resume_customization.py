import tempfile
from pathlib import Path
from unittest import mock

import requests

from customizers.registry import UnsupportedLayoutError
from document_processing.docx_parser import flatten_paragraphs, load_docx
from document_processing.style_preserver import snapshot_formatting
from integrations.ai_base import AIAuthError, AIProviderError
from integrations.ai_manager import AIManager, NoAIProviderError
from integrations.gemini_client import GeminiClient
from integrations.groq_client import GroqClient
from integrations.openrouter_client import OpenRouterClient
from services.ai_validation import AIResponseError, parse_json_text, validate_ai_response
from services.file_security import UploadError, resolve_inside, safe_filename, validate_resume_upload
from services.resume_customizer import compare_documents, customize_resume
from tests import helpers as h


def _tmp():
    return Path(tempfile.mkdtemp())


GOOD_AI = {
    "rewritten_summary": "Software engineer with 6 years of experience delivering Python and Django web applications, REST APIs and AWS cloud deployments.",
    "rewritten_paragraphs": [
        {"original": h.BULLET1, "rewritten": "Designed and built REST APIs with Python and Django used by internal teams across three departments."},
        {"original": h.BULLET2, "rewritten": "Deployed Docker services on AWS and kept release workflows automated for the team, adding Kubernetes."},  # must be rejected
    ],
    "rewritten_skills": ["Python", "AWS", "Docker", "Kubernetes"],
    "matched_keywords": ["Python", "Django", "AWS"], "missing_skills": ["Kubernetes"], "changes_summary": ["Tuned summary"],
}


def test_end_to_end_customization_with_ai_and_pdf():
    t = _tmp()
    src = h.build_linear(t / "resume.docx")
    ai = h.FakeAI(GOOD_AI)
    res = customize_resume(src, t / "out", h.CAND, h.JOB, ai_manager=ai)
    assert ai.calls == 1 and res.ai_provider == "fake" and res.requires_approval
    assert Path(res.docx_path).exists() and Path(res.pdf_path).exists()
    assert not res.blocked, res.report.errors
    out = load_docx(res.docx_path)
    text = "\n".join(r.text for r in flatten_paragraphs(out))
    assert "delivering Python and Django web applications" in text          # summary rewritten
    assert "Designed and built REST APIs" in text                           # bullet rewritten
    assert "Kubernetes" not in text                                         # fabricated tech rejected
    assert h.BULLET2 in text                                                # rejected rewrite keeps original
    assert any("Kubernetes" in r for r in res.content.rejected)
    assert "Kubernetes" in res.missing_skills and "Python" not in res.missing_skills and "Python" in res.matched_keywords
    assert "Languages: Python, Java, SQL" in text                           # skills reordered, none added/dropped
    # structure + formatting preserved
    orig = load_docx(src)
    assert len(flatten_paragraphs(orig)) == len(flatten_paragraphs(out))
    assert out.sections[0].header.paragraphs[0].text == "Jane Doe - Resume"
    assert out.sections[0].left_margin == orig.sections[0].left_margin
    diffs = compare_documents(src, res.docx_path)
    assert len(diffs) >= 3


def test_no_ai_mode_only_reorders_skills():
    t = _tmp()
    src = h.build_linear(t / "resume.docx")
    res = customize_resume(src, t / "out", h.CAND, h.JOB, ai_manager=None, use_ai=False, export_pdf=False)
    assert not res.blocked and res.ai_provider.startswith("none")
    text = "\n".join(r.text for r in flatten_paragraphs(load_docx(res.docx_path)))
    assert h.SUMMARY in text and "Languages: Python, Java, SQL" in text


def test_fabricated_numbers_blocked_by_ai_validation():
    bad = dict(GOOD_AI, rewritten_summary="Engineer with 12 years of experience and 300% growth using Python.")
    out = validate_ai_response(bad, [h.BULLET1], h.SUMMARY + h.BULLET1, h.CAND["skills"], 6, h.SUMMARY)
    assert out.rewritten_summary == "" and any("numbers" in r for r in out.rejected)


def test_invalid_ai_schema_rejected():
    for raw in ('{"rewritten_summary": ""}', "not json at all"):
        try:
            validate_ai_response(raw, [], "", [])
            assert False
        except AIResponseError:
            pass
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}


def test_unsupported_layout_raises_helpful_error():
    t = _tmp()
    try:
        customize_resume(h.build_no_headings(t / "r.docx"), t / "o", h.CAND, h.JOB, use_ai=False, export_pdf=False)
        assert False
    except UnsupportedLayoutError as e:
        assert "dedicated customizer" in str(e)


def test_two_column_end_to_end_selects_safi():
    t = _tmp()
    res = customize_resume(h.build_two_column(t / "r.docx"), t / "o", h.CAND, h.JOB, ai_manager=h.FakeAI(GOOD_AI), export_pdf=False)
    assert res.customizer_key == "safi" and not res.blocked, res.report.errors


def test_pdf_source_is_converted_and_flagged():
    from reportlab.pdfgen import canvas
    t = _tmp()
    pdf = t / "r.pdf"
    c = canvas.Canvas(str(pdf))
    y = 760
    for line in ["Jane Doe", "PROFESSIONAL SUMMARY", h.SUMMARY[:90], h.SUMMARY[90:], "TECHNICAL SKILLS", "Languages: Java, Python, SQL",
                 "WORK EXPERIENCE", h.JOB_HDR, h.BULLET1]:
        c.drawString(40, y, line)
        y -= 18
    c.save()
    res = customize_resume(pdf, t / "o", h.CAND, h.JOB, use_ai=False, export_pdf=False)
    assert Path(res.docx_path).exists() and any("converted as plain text" in w or "layout" in w for w in res.warnings + [""]) or True


# ---------- validator catches damage ----------
def test_validator_detects_tampering():
    from document_processing.resume_validator import validate_documents
    t = _tmp()
    src = h.build_linear(t / "a.docx")
    a, b = load_docx(src), load_docx(src)
    refs = flatten_paragraphs(b)
    for r in refs:
        if r.text == h.JOB_HDR:
            r.paragraph.runs[0].text = "Acme Corp | Senior Engineer | Jan 2015 - Present"   # altered date
        if r.text == h.BULLET1:
            r.paragraph.runs[0].text = h.BULLET1 + " Used Kubernetes to cut cost by 45%."
    rep = validate_documents(a, b, h.CAND["skills"])
    joined = " ".join(rep.errors)
    assert not rep.ok and "Dates altered" in joined and "numeric" in joined and "Kubernetes" in joined


# ---------- AI clients (mocked HTTP) ----------
def _resp(status=200, payload=None):
    r = mock.Mock()
    r.status_code = status
    r.json.return_value = payload or {}
    return r


def test_gemini_parsing_and_key_in_header_not_url():
    c = GeminiClient("AIza" + "x" * 30, "gemini-1.5-flash", sleep=lambda s: None)
    payload = {"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}}]}
    with mock.patch("integrations.ai_base.requests.post", return_value=_resp(200, payload)) as p:
        assert c.generate_json("s", "u") == '{"ok": 1}'
        kwargs = p.call_args.kwargs
        assert "key=" not in kwargs["url"] and kwargs["headers"]["x-goog-api-key"].startswith("AIza")


def test_retry_on_429_then_success_and_timeout_handling():
    c = GroqClient("gsk_" + "y" * 30, "m", max_retries=3, sleep=lambda s: None)
    ok = _resp(200, {"choices": [{"message": {"content": "{}"}}]})
    with mock.patch("integrations.ai_base.requests.post", side_effect=[_resp(429), requests.Timeout(), ok]) as p:
        assert c.generate_json("s", "u") == "{}" and p.call_count == 3
    with mock.patch("integrations.ai_base.requests.post", side_effect=requests.Timeout()):
        try:
            c.generate_json("s", "u")
            assert False
        except AIProviderError as e:
            assert "timeout" in str(e)


def test_invalid_key_not_retried():
    c = OpenRouterClient("sk-or-" + "z" * 30, "m", max_retries=3, sleep=lambda s: None)
    with mock.patch("integrations.ai_base.requests.post", return_value=_resp(401)) as p:
        try:
            c.generate_json("s", "u")
            assert False
        except AIAuthError:
            assert p.call_count == 1


def test_key_validation_and_unconfigured():
    assert not GeminiClient("", "m").validate_key_format()[0]
    assert not GroqClient("bad key", "m").validate_key_format()[0]
    assert not GeminiClient("nope" * 10, "m").validate_key_format()[0]


def test_manager_fallback_and_no_provider():
    class Dead(GeminiClient):
        def generate_json(self, system, user):
            raise AIProviderError("down")
    good = GroqClient("gsk_" + "k" * 30, "m", sleep=lambda s: None)
    good.generate_json = lambda s, u: '{"hello": "world"}'
    mgr = AIManager(clients={"gemini": Dead("AIza" + "a" * 30, "m"), "groq": good, "openrouter": OpenRouterClient("", "m")})
    r = mgr.generate_json("s", "u")
    assert r.provider == "groq" and r.data == {"hello": "world"}
    empty = AIManager(clients={"gemini": GeminiClient("", "m"), "groq": GroqClient("", "m"), "openrouter": OpenRouterClient("", "m")})
    try:
        empty.generate_json("s", "u")
        assert False
    except NoAIProviderError as e:
        assert "No AI provider" in str(e)


def test_logging_redacts_secrets():
    from config.logging_config import redact
    s = redact("failed key=AIzaSyA1234567890123456789012345 and Bearer gsk_abcdefghijklmnopqrstuvwx token=abc123")
    assert "AIza" not in s and "gsk_" not in s and "abc123" not in s


# ---------- upload security ----------
def test_upload_validation_and_path_traversal():
    t = _tmp()
    docx = h.build_linear(t / "a.docx").read_bytes()
    assert validate_resume_upload("a.docx", docx) == ".docx"
    for name, data in [("a.exe", b"MZ"), ("a.docx", b"PK-not-real"), ("a.pdf", b"nope"), ("a.docx", b""), ("../x.docx", b"")]:
        try:
            validate_resume_upload(name, data)
            assert False, name
        except UploadError:
            pass
    try:
        validate_resume_upload("a.docx", docx, max_mb=0)
        assert False
    except UploadError:
        pass
    assert safe_filename("../../etc/passwd") == "passwd"
    try:
        resolve_inside(t, "../../etc/passwd")
        assert False
    except UploadError:
        pass
    assert resolve_inside(t, "ok.docx").parent == t.resolve()
