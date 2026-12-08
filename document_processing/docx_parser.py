"""DOCX loading and structure traversal (body, tables, nested tables, headers/footers)."""
from __future__ import annotations

import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph


class InvalidResumeError(Exception):
    """User-facing error for unreadable / unsupported resume files."""


def load_docx(path: str | Path):
    p = Path(path)
    if not p.exists():
        raise InvalidResumeError("Resume file not found.")
    if p.suffix.lower() != ".docx":
        raise InvalidResumeError("Not a .docx file.")
    if not zipfile.is_zipfile(p):
        with p.open("rb") as fh:
            head = fh.read(8)
        if head.startswith(b"\xd0\xcf\x11\xe0"):
            raise InvalidResumeError("This file is an old-format or password-protected Word file (OLE container). "
                                     "Remove the password or save it as a normal .docx and upload it again.")
        raise InvalidResumeError("The file is not a valid DOCX document (corrupted or wrong format).")
    try:
        return Document(str(p))
    except Exception as exc:
        repaired = _open_with_content_type_repair(p)
        if repaired is not None:
            return repaired
        if _is_encrypted_package(p):
            raise InvalidResumeError("This DOCX is encrypted or password-protected. Remove the password and upload it again.") from exc
        raise InvalidResumeError("Could not open the DOCX file. It may be corrupted or password-protected.") from exc


def _is_encrypted_package(p: Path) -> bool:
    try:
        with zipfile.ZipFile(p) as z:
            names = set(z.namelist())
        return "EncryptedPackage" in names or "EncryptionInfo" in names
    except Exception:  # noqa: BLE001
        return False


_DOC_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_ALT_MAIN = ("application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
             "application/vnd.ms-word.document.macroEnabled.main+xml",
             "application/vnd.ms-word.template.macroEnabledTemplate.main+xml")


def _open_with_content_type_repair(p: Path):
    """Templates (.dotx renamed .docx), macro-enabled files and some exporters declare a different main content type,
    which python-docx rejects. Re-read the package in memory with the standard type; the original file is never modified."""
    import io
    try:
        with zipfile.ZipFile(p) as zin:
            names = zin.namelist()
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                return None
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "[Content_Types].xml":
                        text = data.decode("utf-8", errors="replace")
                        for alt in _ALT_MAIN:
                            text = text.replace(alt, _DOC_MAIN)
                        data = text.encode("utf-8")
                    zout.writestr(info, data)
        buf.seek(0)
        return Document(buf)
    except Exception:  # noqa: BLE001
        return None


def iter_block_items(parent) -> Iterator[Paragraph | Table]:
    """Yield paragraphs and tables of a Document or table cell in document order."""
    if isinstance(parent, _Cell):
        elm = parent._tc
    else:
        elm = parent.element.body
    for child in elm.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent)
        elif child.tag == qn("w:tbl"):
            yield Table(child, parent)


@dataclass
class ParagraphRef:
    paragraph: Paragraph
    order: int
    table_depth: int          # 0 = body paragraph
    table_path: tuple = ()    # (table_index, row, col, ...) location for debugging/custom parsers

    @property
    def text(self) -> str:
        return self.paragraph.text

    @property
    def in_table(self) -> bool:
        return self.table_depth > 0


def _unique_cells(row) -> list[_Cell]:
    seen, cells = set(), []
    for c in row.cells:
        if id(c._tc) not in seen:
            seen.add(id(c._tc))
            cells.append(c)
    return cells


def flatten_paragraphs(doc, include_tables: bool = True) -> list[ParagraphRef]:
    """All paragraphs in reading order, recursing into (nested) tables."""
    refs: list[ParagraphRef] = []
    counter = [0]

    def walk(parent, depth: int, path: tuple) -> None:
        t_index = 0
        for block in iter_block_items(parent):
            if isinstance(block, Paragraph):
                refs.append(ParagraphRef(block, counter[0], depth, path))
                counter[0] += 1
            elif include_tables:
                for r_i, row in enumerate(block.rows):
                    for c_i, cell in enumerate(_unique_cells(row)):
                        walk(cell, depth + 1, path + (t_index, r_i, c_i))
                t_index += 1

    walk(doc, 0, ())
    return refs


def count_tables(doc, nested: bool = True) -> int:
    def count(parent) -> int:
        n = 0
        for b in iter_block_items(parent):
            if isinstance(b, Table):
                n += 1
                if nested:
                    for row in b.rows:
                        for cell in _unique_cells(row):
                            n += count(cell)
        return n
    return count(doc)


def max_table_depth(doc) -> int:
    def depth(parent) -> int:
        best = 0
        for b in iter_block_items(parent):
            if isinstance(b, Table):
                inner = 0
                for row in b.rows:
                    for cell in _unique_cells(row):
                        inner = max(inner, depth(cell))
                best = max(best, 1 + inner)
        return best
    return depth(doc)


def document_text(doc) -> str:
    return "\n".join(r.text for r in flatten_paragraphs(doc) if r.text.strip())


def header_footer_text(doc) -> list[str]:
    out = []
    for sec in doc.sections:
        for part in (sec.header, sec.footer):
            t = "\n".join(p.text for p in part.paragraphs if p.text.strip())
            if t:
                out.append(t)
    return out


def column_layout_detected(doc) -> bool:
    """True when the document body is dominated by a multi-column table or section columns."""
    for sec in doc.sections:
        cols = sec._sectPr.find(qn("w:cols"))
        if cols is not None and cols.get(qn("w:num")) not in (None, "1"):
            return True
    for b in iter_block_items(doc):
        if isinstance(b, Table) and len(b.columns) >= 2:
            return True
    return False
