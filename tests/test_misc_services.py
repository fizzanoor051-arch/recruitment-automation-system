import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import helpers as h


def test_browser_workflow_refuses_blocked_and_missing_playwright():
    from integrations.job_source_adapters import SourceNotAllowedError
    from services import browser_workflows as bw
    try:
        bw.render_public_page("https://www.linkedin.com/jobs/view/123")
        assert False
    except SourceNotAllowedError:
        pass
    with mock.patch.object(bw, "playwright_available", return_value=False):
        try:
            bw.render_public_page("https://example.com/job/1")
            assert False
        except bw.JobFetchError as exc:
            assert "Playwright" in str(exc)


def test_feed_adapter_parses_json_with_field_map_and_blocks_linkedin():
    from integrations.job_source_adapters import JSONFeedAdapter, SourceNotAllowedError
    resp = mock.Mock(status_code=200)
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"results": [{"position": "Python Developer", "company": "Acme", "description": "Python and AWS"}]}
    with mock.patch("integrations.job_source_adapters.requests.get", return_value=resp) as g:
        rep = JSONFeedAdapter("https://api.example.com/jobs", headers={"X-API-Key": "k"}, field_map={"position": "title"}).fetch()
        assert rep.ok_count == 1 and rep.jobs[0].title == "Python Developer" and rep.jobs[0].required_skills == ["Python", "AWS"]
        assert g.call_args.kwargs["headers"] == {"X-API-Key": "k"}
    try:
        JSONFeedAdapter("https://linkedin.com/api").fetch()
        assert False
    except SourceNotAllowedError:
        pass


def test_visual_preview_renders_png_when_backends_exist():
    from document_processing.document_converter import libreoffice_path
    from document_processing.preview import preview_docx
    try:
        import pypdfium2  # noqa: F401
    except ImportError:
        return
    if not libreoffice_path():
        return
    t = Path(tempfile.mkdtemp())
    imgs, note = preview_docx(h.build_linear(t / "r.docx"), t / "cache")
    assert imgs and imgs[0].startswith(b"\x89PNG") and not note


def test_client_config_update_preserves_other_fields():
    from config import client_config as cc
    tmp = Path(tempfile.mkdtemp())
    with mock.patch.object(cc, "get_settings", return_value=SimpleNamespace(clients_dir=tmp)):
        cc.update_client_config("abc123", template_id="jane_template", filters={"exclude_keywords": ["staffing"]})
        cc.update_client_config("abc123", customizer="safi")
        cfg = cc.load_client_config("abc123")
        assert (cfg.customizer, cfg.template_id, cfg.filters) == ("safi", "jane_template", {"exclude_keywords": ["staffing"]})
        assert cc.load_client_config("../../etc/passwd").customizer == "auto"       # traversal-safe


def test_role_for_title():
    from config.role_config import role_for_title
    assert role_for_title("Senior Python Developer") == "Python Developer"
    assert role_for_title("Full Stack React Developer") in ("Full Stack Developer", "React Developer")
    assert role_for_title("Chef") == "Other"


def test_secure_store_roundtrip_and_missing_key():
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        return
    from services import secure_store
    key = Fernet.generate_key().decode()
    with mock.patch.object(secure_store, "get_settings", return_value=SimpleNamespace(secret_key=key)):
        token = secure_store.encrypt("AIza-secret-value")
        assert "AIza" not in token and secure_store.decrypt(token) == "AIza-secret-value"
    with mock.patch.object(secure_store, "get_settings", return_value=SimpleNamespace(secret_key="")):
        try:
            secure_store.encrypt("x")
            assert False
        except secure_store.SecretStoreError:
            pass
