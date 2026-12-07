from services import doc_health


def test_docx_parsing_selftest_runs_for_real():
    r = doc_health.test_docx_parsing()
    assert r.ok, r.message


def test_pdf_parsing_selftest_runs_for_real():
    r = doc_health.test_pdf_parsing()
    assert r.ok, r.message


def test_conversion_selftests_report_actual_result():
    for r in (doc_health.test_pdf_to_docx(), doc_health.test_docx_to_pdf()):
        assert isinstance(r.ok, bool) and r.message


def test_library_status_has_expected_keys():
    s = doc_health.library_status()
    assert "python-docx" in s and "LibreOffice" in s
