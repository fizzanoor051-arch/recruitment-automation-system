import tempfile
import zipfile
from pathlib import Path

from docx import Document

from document_processing.docx_parser import InvalidResumeError, load_docx
from services.resume_versions import diff_paragraphs, revert_changes, word_diff_html


def _mk(path, paras):
    d = Document()
    for t in paras:
        d.add_paragraph(t)
    d.save(path)


def test_diff_and_revert_roundtrip():
    tmp = Path(tempfile.mkdtemp())
    o, c = tmp / "o.docx", tmp / "c.docx"
    _mk(o, ["Summary: Java developer.", "Skills: Java, SQL", "Education: BSc"])
    _mk(c, ["Summary: Senior Java developer with Spring.", "Skills: SQL, Java", "Education: BSc"])
    diffs = diff_paragraphs(o, c)
    assert [d["index"] for d in diffs] == [0, 1] and all(d["revertible"] for d in diffs)
    out = revert_changes(o, c, tmp / "v2.docx", [0])
    texts = [p.text for p in Document(str(out)).paragraphs]
    assert texts[0] == "Summary: Java developer." and texts[1] == "Skills: SQL, Java"
    assert next(p.text for p in Document(str(o)).paragraphs) == "Summary: Java developer."  # original untouched


def test_revert_refuses_overwrite_and_bad_index():
    tmp = Path(tempfile.mkdtemp())
    o, c = tmp / "o.docx", tmp / "c.docx"
    _mk(o, ["a"]); _mk(c, ["b"])
    for args in ((o, c, c, [0]), (o, c, tmp / "x.docx", [5])):
        try:
            revert_changes(*args)
            assert False, "should raise"
        except ValueError:
            pass


def test_word_diff_escapes_html():
    b, _ = word_diff_html("use <b>Java</b>", "use Java")
    assert "&lt;b&gt;" in b and "<b>" not in b


def test_template_content_type_is_repaired():
    tmp = Path(tempfile.mkdtemp())
    src, bad = tmp / "ok.docx", tmp / "tmpl.docx"
    _mk(src, ["Hello resume"])
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(bad, "w") as zout:
        for i in zin.infolist():
            data = zin.read(i.filename)
            if i.filename == "[Content_Types].xml":
                data = data.replace(b"wordprocessingml.document.main+xml", b"wordprocessingml.template.main+xml")
            zout.writestr(i, data)
    try:
        Document(str(bad))
        direct_ok = True
    except Exception:  # noqa: BLE001
        direct_ok = False
    doc = load_docx(bad)  # must succeed through repair
    assert doc.paragraphs[0].text == "Hello resume"
    assert direct_ok is False  # proves the repair path was what made it work


def test_ole_container_gives_password_message():
    tmp = Path(tempfile.mkdtemp())
    p = tmp / "enc.docx"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100)
    try:
        load_docx(p)
        assert False
    except InvalidResumeError as exc:
        assert "password" in str(exc).lower()


def test_manual_edit_and_parsing_report():
    from services.resume_versions import apply_edits, parsing_report
    tmp = Path(tempfile.mkdtemp())
    c = tmp / "c.docx"
    _mk(c, ["one", "two"])
    out = apply_edits(c, tmp / "e.docx", {1: "TWO edited"})
    assert [p.text for p in Document(str(out)).paragraphs] == ["one", "TWO edited"]
    try:
        apply_edits(c, c, {0: "x"})
        assert False
    except ValueError:
        pass
    rep = parsing_report(["Professional Summary", "Technical Skills", "Education"], "a@b.com +1 (555) 123-4567")
    assert rep["missing"] == ["experience", "projects", "certifications"] and rep["has_email"] and rep["has_phone"]
