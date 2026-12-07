import tempfile
from pathlib import Path

from integrations.gmail_client import GmailError, build_mime, resolve_recipient


def test_test_mode_redirects_and_requires_address():
    assert resolve_recipient("rec@x.com", True, "me@test.com") == "me@test.com"
    assert resolve_recipient("rec@x.com", False, "me@test.com") == "rec@x.com"
    try:
        resolve_recipient("rec@x.com", True, "")
        assert False
    except GmailError:
        pass


def test_mime_threading_headers_and_attachment():
    f = Path(tempfile.mkdtemp()) / "resume.pdf"
    f.write_bytes(b"%PDF-1.4 test")
    m = build_mime("rec@x.com", "Re: Role", "Hello", "me@gmail.com", [f], in_reply_to="<orig@id>", references="<root@id>")
    assert m["In-Reply-To"] == "<orig@id>" and m["References"] == "<root@id> <orig@id>"
    assert m["Subject"] == "Re: Role" and m["Message-ID"].endswith("@gmail.com>")
    assert [p.get_filename() for p in m.iter_attachments()] == ["resume.pdf"]


def test_missing_attachment_raises():
    try:
        build_mime("a@b.com", "s", "b", attachments=["/nonexistent/x.pdf"])
        assert False
    except GmailError:
        pass
