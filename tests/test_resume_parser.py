import tempfile
from pathlib import Path

from document_processing.docx_parser import (InvalidResumeError, count_tables, flatten_paragraphs, load_docx,
                                             max_table_depth)
from document_processing.pdf_parser import read_pdf
from document_processing.structure_extractor import extract_sections, heading_name, is_protected, split_skill_line
from document_processing.style_preserver import set_paragraph_text
from tests import helpers as h


def _tmp():
    return Path(tempfile.mkdtemp())


def test_sections_detected_linear():
    d = load_docx(h.build_linear(_tmp() / "r.docx"))
    secs = extract_sections(flatten_paragraphs(d))
    assert list(secs) == ["Professional Summary", "Technical Skills", "Work Experience", "Education"]
    assert h.BULLET1 in secs["Work Experience"].text


def test_heading_aliases():
    assert heading_name("Professional Experience:") == "Work Experience"
    assert heading_name("CERTIFICATIONS") == "Certifications"
    assert heading_name("I enjoy experience") is None


def test_missing_headings_implicit_summary():
    d = load_docx(h.build_implicit_summary(_tmp() / "r.docx"))
    secs = extract_sections(flatten_paragraphs(d))
    assert secs["Professional Summary"].implicit and h.SUMMARY in secs["Professional Summary"].text


def test_nested_tables_flattened():
    d = load_docx(h.build_nested(_tmp() / "r.docx"))
    assert count_tables(d) == 2 and max_table_depth(d) == 2
    secs = extract_sections(flatten_paragraphs(d))
    assert h.BULLET2 in secs["Work Experience"].text


def test_protected_lines():
    assert is_protected(h.JOB_HDR) and is_protected("jane@example.com | +1 555 123 4567")
    assert not is_protected(h.BULLET1)


def test_split_skill_line():
    assert split_skill_line("Languages: Java, Python") == ("Languages: ", ["Java", "Python"], ", ")


def test_set_paragraph_text_keeps_bold_label_and_format():
    d = load_docx(h.build_linear(_tmp() / "r.docx"))
    p = next(r.paragraph for r in flatten_paragraphs(d) if r.text.startswith("Languages:"))
    assert set_paragraph_text(p, "Languages: Python, Java, SQL")
    assert p.text == "Languages: Python, Java, SQL"
    assert p.runs[0].bold and p.runs[0].text == "Languages: "
    assert not p.runs[1].bold and p.runs[1].font.size.pt == 10.5


def test_invalid_files_rejected():
    t = _tmp()
    bad = t / "bad.docx"
    bad.write_bytes(b"not a zip")
    try:
        load_docx(bad)
        assert False, "should raise"
    except InvalidResumeError as e:
        assert "not a valid DOCX" in str(e)
    try:
        load_docx(t / "missing.docx")
        assert False
    except InvalidResumeError:
        pass


def test_pdf_text_extraction_and_scanned_rejection():
    from reportlab.pdfgen import canvas
    t = _tmp()
    pdf = t / "r.pdf"
    c = canvas.Canvas(str(pdf))
    c.drawString(72, 750, "PROFESSIONAL SUMMARY")
    c.drawString(72, 730, "Python developer")
    c.save()
    content = read_pdf(pdf)
    assert content.page_count == 1 and "Python developer" in content.text
    blank = t / "blank.pdf"
    c = canvas.Canvas(str(blank))
    c.showPage()
    c.save()
    try:
        read_pdf(blank)
        assert False
    except InvalidResumeError as e:
        assert "scanned" in str(e)
