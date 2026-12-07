"""Upload validation and path-safety helpers."""
from __future__ import annotations

import re
import uuid
import zipfile
from pathlib import Path

from config.settings import get_settings

ALLOWED_RESUME_EXT = {".docx", ".pdf"}
_MAGIC = {".pdf": b"%PDF", ".docx": b"PK"}


class UploadError(Exception):
    """User-facing upload rejection."""


def safe_filename(name: str) -> str:
    base = Path(name or "").name                      # drop any directory components
    base = re.sub(r"[^A-Za-z0-9._\- ]", "_", base).strip(" .")
    return base[:120] or "file"


def resolve_inside(base: Path, candidate: str | Path) -> Path:
    """Resolve candidate and ensure it stays inside base (blocks ../ traversal & symlink escapes)."""
    base_r = Path(base).resolve()
    target = (base_r / candidate).resolve() if not Path(candidate).is_absolute() else Path(candidate).resolve()
    if base_r != target and base_r not in target.parents:
        raise UploadError("Invalid file path.")
    return target


def validate_resume_upload(filename: str, data: bytes, max_mb: int | None = None) -> str:
    """Return the validated extension or raise UploadError."""
    max_mb = max_mb if max_mb is not None else get_settings().max_upload_mb
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_RESUME_EXT:
        raise UploadError("Only .docx and .pdf resumes are accepted.")
    if not data:
        raise UploadError("The uploaded file is empty.")
    if len(data) > max_mb * 1024 * 1024:
        raise UploadError(f"File is larger than the {max_mb} MB limit.")
    if not data.startswith(_MAGIC[ext]):
        raise UploadError("File content does not match its extension.")
    if ext == ".docx":
        import io
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if "word/document.xml" not in names:
                    raise UploadError("Not a valid Word document.")
                total = sum(i.file_size for i in z.infolist())
                if total > 200 * 1024 * 1024:  # zip-bomb guard
                    raise UploadError("Document is unreasonably large when decompressed.")
        except zipfile.BadZipFile as exc:
            raise UploadError("The DOCX file is corrupted.") from exc
    return ext


def store_resume(candidate_id: str, filename: str, data: bytes) -> Path:
    ext = validate_resume_upload(filename, data)
    cand_dir = get_settings().upload_dir / re.sub(r"[^A-Za-z0-9]", "", candidate_id)
    cand_dir.mkdir(parents=True, exist_ok=True)
    dest = resolve_inside(cand_dir, f"{uuid.uuid4().hex[:8]}_{safe_filename(filename)}")
    dest.write_bytes(data)
    return dest
