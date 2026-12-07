"""DOCX loading and structure traversal (body, tables, nested tables, headers/footers)."""
from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Union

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
        raise InvalidResumeError("The file is not a valid DOCX document (corrupted or wrong format).")
    try:
        return Document(str(p))
    except Exception as exc:  # noqa: BLE001
        raise InvalidResumeError("Could not open the DOCX file. It may be corrupted or password-protected.") from exc


def iter_block_items(parent) -> Iterator[Union[Paragraph, Table]]:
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
