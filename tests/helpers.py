"""Builders for DOCX resume fixtures used across tests (no real candidate data)."""
from __future__ import annotations

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor, Inches

SUMMARY = ("Software engineer with 6 years of experience building web applications using Python and Django, "
           "with strong delivery of REST APIs and cloud deployments on AWS.")
BULLET1 = "Built REST APIs with Python and Django used by internal teams across three departments."
BULLET2 = "Deployed services on AWS using Docker and automated release workflows for the team."
JOB_HDR = "Acme Corp | Senior Engineer | Jan 2019 - Present"
EDU = "BS Computer Science, State University, 2014 - 2018"
CAND = {"id": "cand1", "full_name": "Jane Doe", "skills": ["Python", "Django", "AWS", "Java", "SQL", "Docker"],
        "years_experience": 6, "customizer_key": "auto"}
JOB = {"id": "job1", "title": "Python Developer", "company": "Globex",
       "description": "We need Python, Django, AWS and Kubernetes experience. REST APIs.", "required_skills": []}


def _heading(doc_or_cell, text, size=12):
    p = doc_or_cell.add_paragraph()
    r = p.add_run(text)
    r.bold = True
    r.font.size = Pt(size)
    r.font.name = "Calibri"
    r.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
    return p


def _body(container, text, bold_label=None):
    p = container.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    if bold_label:
        lr = p.add_run(bold_label)
        lr.bold = True
        lr.font.size = Pt(10.5)
        r = p.add_run(text)
    else:
        r = p.add_run(text)
    r.font.size = Pt(10.5)
    r.font.name = "Calibri"
    return p


def build_linear(path):
    d = Document()
    s = d.sections[0]
    s.left_margin = s.right_margin = Inches(0.8)
    s.header.paragraphs[0].text = "Jane Doe - Resume"
    n = d.add_paragraph()
    n.alignment = WD_ALIGN_PARAGRAPH.CENTER
    nr = n.add_run("Jane Doe")
    nr.bold = True
    nr.font.size = Pt(18)
    _body(d, "jane@example.com | +1 555 123 4567")
    _heading(d, "PROFESSIONAL SUMMARY")
    _body(d, SUMMARY)
    _heading(d, "TECHNICAL SKILLS")
    _body(d, "Java, Python, SQL", bold_label="Languages: ")
    _body(d, "Docker, AWS", bold_label="Cloud: ")
    _heading(d, "WORK EXPERIENCE")
    _body(d, JOB_HDR)
    _body(d, BULLET1)
    _body(d, BULLET2)
    _heading(d, "EDUCATION")
    _body(d, EDU)
    d.save(str(path))
    return path


def build_two_column(path):
    d = Document()
    t = d.add_table(rows=1, cols=2)
    left, right = t.rows[0].cells
    left.paragraphs[0].text = ""
    _heading(left, "TECHNICAL SKILLS")
    _body(left, "Java, Python, SQL", bold_label="Languages: ")
    _heading(left, "EDUCATION")
    _body(left, EDU)
    right.paragraphs[0].add_run("Jane Doe").bold = True
    _body(right, SUMMARY)
    _heading(right, "WORK EXPERIENCE")
    _body(right, JOB_HDR)
    _body(right, BULLET1)
    _body(right, BULLET2)
    d.save(str(path))
    return path


def build_banner(path):
    d = Document()
    d.add_paragraph().add_run("Jane Doe").bold = True

    def banner(text):
        t = d.add_table(rows=1, cols=1)
        r = t.rows[0].cells[0].paragraphs[0].add_run(text)
        r.bold = True
    banner("\u258c P R O F E S S I O N A L   S U M M A R Y")
    _body(d, SUMMARY)
    banner("\u258c W O R K   E X P E R I E N C E")
    _body(d, JOB_HDR)
    _body(d, BULLET1)
    _body(d, BULLET2)
    banner("\u258c E D U C A T I O N")
    _body(d, EDU)
    d.save(str(path))
    return path


def build_nested(path):
    d = Document()
    outer = d.add_table(rows=1, cols=1)
    cell = outer.rows[0].cells[0]
    cell.paragraphs[0].text = ""
    _heading(cell, "PROFESSIONAL SUMMARY")
    _body(cell, SUMMARY)
    inner = cell.add_table(rows=1, cols=1)
    ic = inner.rows[0].cells[0]
    ic.paragraphs[0].text = ""
    _heading(ic, "WORK EXPERIENCE")
    _body(ic, JOB_HDR)
    _body(ic, BULLET1)
    _body(ic, BULLET2)
    cell.add_paragraph()
    d.save(str(path))
    return path


def build_no_headings(path):
    d = Document()
    d.add_paragraph("Hello")
    d.save(str(path))
    return path


def build_implicit_summary(path):
    d = Document()
    d.add_paragraph("Jane Doe")
    d.add_paragraph(SUMMARY)
    _heading(d, "WORK EXPERIENCE")
    _body(d, JOB_HDR)
    _body(d, BULLET1)
    d.save(str(path))
    return path


class FakeAI:
    """Stand-in for AIManager; never touches the network."""
    def __init__(self, data):
        self.data, self.calls = data, 0

    def generate_json(self, system, user, preferred=None):
        from integrations.ai_manager import AIResult
        self.calls += 1
        return AIResult(data=self.data, provider="fake", raw="")
