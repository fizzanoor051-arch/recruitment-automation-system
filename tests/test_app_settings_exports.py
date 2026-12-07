import csv
import io

import pytest

from services import app_settings as aps
from services import exports


def test_defaults_are_safe():
    d = aps.load(aps.SETTINGS_FILE.parent / "nonexistent_settings.json")
    assert d["email_test_mode"] is True
    assert d["followup_wait_days"] == 7


def test_save_and_reload_persists(tmp_path):
    p = tmp_path / "s.json"
    aps.save({"daily_send_limit": 10, "email_test_address": "me@example.com", "default_cc": "a@x.com, b@x.com"}, p)
    again = aps.load(p)
    assert again["daily_send_limit"] == 10 and again["email_test_address"] == "me@example.com"
    assert again["default_cc"] == "a@x.com, b@x.com"


def test_invalid_values_are_rejected_and_not_written(tmp_path):
    p = tmp_path / "s.json"
    with pytest.raises(aps.SettingsValidationError) as e:
        aps.save({"daily_send_limit": -3, "email_test_address": "nope", "ai_temperature": 9}, p)
    assert len(e.value.errors) == 3
    assert not p.exists()


def test_corrupt_file_falls_back_to_defaults(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{not json")
    assert aps.load(p)["email_test_mode"] is True


def test_reset_restores_defaults(tmp_path):
    p = tmp_path / "s.json"
    aps.save({"daily_send_limit": 99}, p)
    assert aps.reset(p)["daily_send_limit"] == aps.DEFAULTS["daily_send_limit"]


def test_export_never_contains_secrets():
    out = aps.sanitized_export({**aps.DEFAULTS, "gemini_api_key": "SECRET123", "smtp_password": "pw"}, {"SECRET_KEY": True})
    text = str(out)
    assert "SECRET123" not in text and "pw" not in text.replace("password", "")
    assert out["secrets_configured"] == {"SECRET_KEY": True}


def test_checks_flag_missing_test_recipient():
    res = aps.run_checks({**aps.DEFAULTS, "email_test_mode": True, "email_test_address": ""})
    assert any(c == "Test mode" and lvl == "error" for c, lvl, _ in res)


def test_min_cannot_exceed_max_experience():
    with pytest.raises(aps.SettingsValidationError):
        aps.validate({"filter_min_experience": 10, "filter_max_experience": 5})


def test_csv_export_matches_rows_and_blocks_formula_injection():
    rows = [{"Name": "A", "Email": "a@x.com", "Company": "=cmd()"}]
    data = exports.rows_to_csv(rows).decode("utf-8-sig")
    parsed = list(csv.DictReader(io.StringIO(data)))
    assert parsed[0]["Email"] == "a@x.com"
    assert parsed[0]["Company"].startswith("'=")


def test_csv_export_empty_has_header_only():
    data = exports.rows_to_csv([], exports.RECRUITER_COLUMNS).decode("utf-8-sig")
    assert data.strip().split(",")[0] == "Name"


def test_xlsx_export_roundtrip():
    from openpyxl import load_workbook
    blob = exports.sheets_to_xlsx({"Monthly:Data": [{"Month": "2026-01", "Sent": 4}], "Empty": []})
    wb = load_workbook(io.BytesIO(blob))
    assert "MonthlyData" in wb.sheetnames
    assert wb["MonthlyData"]["B2"].value == 4
