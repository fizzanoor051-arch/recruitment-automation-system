"""Resume version comparison: word-level diff and per-change accept/reject (revert) on DOCX files.

The original resume file is never modified. Reverting a change writes a NEW file.
Limitation (shown in the UI): a reverted paragraph keeps the first run's formatting, so mixed bold/italic inside
that single paragraph can be flattened.
"""
from __future__ import annotations

import difflib
import html
from pathlib import Path

from document_processing.docx_parser import flatten_paragraphs, load_docx


def word_diff_html(before: str, after: str) -> tuple[str, str]:
    """Return (before_html, after_html) with deletions / additions highlighted (HTML-escaped)."""
    a, b = before.split(), after.split()
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    left, right = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        la, rb = html.escape(" ".join(a[i1:i2])), html.escape(" ".join(b[j1:j2]))
        if op == "equal":
            left.append(la)
            right.append(rb)
        else:
            if la:
                left.append(f"<mark style='background:#6b2f3a;color:#ffd5db'>{la}</mark>")
            if rb:
                right.append(f"<mark style='background:#2f6b52;color:#d5ffe9'>{rb}</mark>")
    return " ".join(left), " ".join(right)


def diff_paragraphs(original_docx: str | Path, customized_docx: str | Path) -> list[dict]:
    """Paragraph-aligned changes. Requires equal paragraph counts (customization edits text in place);
    otherwise falls back to a non-revertible positional comparison flagged with revertible=False."""
    a = flatten_paragraphs(load_docx(original_docx))
    b = flatten_paragraphs(load_docx(customized_docx))
    aligned = len(a) == len(b)
    out = []
    for i, (x, y) in enumerate(zip(a, b)):
        if x.text != y.text:
            bh, ah = word_diff_html(x.text, y.text)
            kind = "modified" if x.text.strip() and y.text.strip() else ("added" if y.text.strip() else "deleted")
            out.append({"index": i, "kind": kind, "before": x.text, "after": y.text, "before_html": bh, "after_html": ah,
                        "revertible": aligned})
    return out


def _set_text_keep_format(paragraph, text: str) -> None:
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def revert_changes(original_docx: str | Path, customized_docx: str | Path, out_path: str | Path,
                   revert_indexes: list[int]) -> Path:
    """Write a new DOCX = customized, but the chosen paragraphs restored to the original text."""
    orig = flatten_paragraphs(load_docx(original_docx))
    doc = load_docx(customized_docx)
    cust = flatten_paragraphs(doc)
    if len(orig) != len(cust):
        raise ValueError("Documents have different paragraph structures; individual changes cannot be reverted safely.")
    for i in revert_indexes:
        if not 0 <= i < len(cust):
            raise ValueError(f"Invalid change index {i}")
        _set_text_keep_format(cust[i].paragraph, orig[i].text)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.resolve() in (Path(original_docx).resolve(), Path(customized_docx).resolve()):
        raise ValueError("Refusing to overwrite an existing version.")
    doc.save(str(out))
    return out


def apply_edits(customized_docx: str | Path, out_path: str | Path, edits: dict[int, str]) -> Path:
    """Write a new DOCX where the given paragraph indexes carry human-edited text (manual edit)."""
    doc = load_docx(customized_docx)
    paras = flatten_paragraphs(doc)
    for i, text in edits.items():
        if not 0 <= i < len(paras):
            raise ValueError(f"Invalid paragraph index {i}")
        _set_text_keep_format(paras[i].paragraph, text)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.resolve() == Path(customized_docx).resolve():
        raise ValueError("Refusing to overwrite an existing version.")
    doc.save(str(out))
    return out


EXPECTED_SECTIONS = {"summary": ("summary", "profile", "objective"), "experience": ("experience", "employment", "work history"),
                     "projects": ("project",), "skills": ("skill", "technolog"), "education": ("education", "academic"),
                     "certifications": ("certif", "licens")}


def parsing_report(section_names: list[str], full_text: str) -> dict:
    """Which expected sections were found / are missing, plus whether contact details are present."""
    import re
    low = [s.lower() for s in section_names]
    found = {k: any(any(w in s for w in words) for s in low) for k, words in EXPECTED_SECTIONS.items()}
    return {"found": found, "missing": [k for k, v in found.items() if not v],
            "has_email": bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", full_text)),
            "has_phone": bool(re.search(r"(\+?\d[\d\s().-]{8,}\d)", full_text))}
