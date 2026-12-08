import tempfile
from datetime import datetime
from pathlib import Path

from services.analytics import (
    candidate_stats,
    compute_metrics,
    export_csv,
    export_html,
    export_pdf,
    make_frames,
    monthly_performance,
    role_stats,
)

D = datetime


def _frames():
    return make_frames(
        candidates=[{"id": "c1", "full_name": "Jane", "primary_role": "Python Developer", "created_at": D(2026, 1, 1)},
                    {"id": "c2", "full_name": "Raj", "primary_role": "Data Analyst", "created_at": D(2026, 1, 2)}],
        jobs=[{"id": "j1", "title": "Python Developer", "company": "A"}, {"id": "j2", "title": "Data Analyst", "company": "B"},
              {"id": "j3", "title": "Java Developer", "company": "C"}],
        recruiters=[{"id": "r1", "name": "S", "email": "s@a.com"}, {"id": "r2", "name": "L", "email": "l@b.com"}],
        outreach=[{"id": "o1", "candidate_id": "c1", "job_id": "j1", "status": "replied", "match_score": 90, "created_at": D(2026, 10, 1), "sent_at": D(2026, 10, 2), "replied_at": D(2026, 10, 4)},
                  {"id": "o2", "candidate_id": "c1", "job_id": "j3", "status": "sent", "match_score": 70, "created_at": D(2026, 11, 1), "sent_at": D(2026, 11, 2)},
                  {"id": "o3", "candidate_id": "c2", "job_id": "j2", "status": "sent", "match_score": 80, "created_at": D(2026, 11, 5), "sent_at": D(2026, 11, 6)},
                  {"id": "o4", "candidate_id": "c2", "job_id": "j2", "status": "draft", "match_score": 60, "created_at": D(2026, 11, 7)},
                  {"id": "o5", "candidate_id": "c1", "job_id": "j1", "status": "failed", "match_score": 50, "created_at": D(2026, 11, 8), "sent_at": None}],
        messages=[{"id": "m1", "outreach_id": "o1", "direction": "outbound", "kind": "initial", "status": "sent", "test_mode": False},
                  {"id": "m2", "outreach_id": "o2", "direction": "outbound", "kind": "initial", "status": "sent", "test_mode": False},
                  {"id": "m3", "outreach_id": "o3", "direction": "outbound", "kind": "initial", "status": "sent", "test_mode": False},
                  {"id": "m4", "outreach_id": "o3", "direction": "outbound", "kind": "followup", "status": "sent", "test_mode": False},
                  {"id": "m5", "outreach_id": "o4", "direction": "outbound", "kind": "initial", "status": "draft", "test_mode": False},
                  {"id": "m6", "outreach_id": "o5", "direction": "outbound", "kind": "initial", "status": "failed", "test_mode": False},
                  {"id": "m7", "outreach_id": "o4", "direction": "outbound", "kind": "initial", "status": "sent", "test_mode": True},
                  {"id": "m8", "outreach_id": "o1", "direction": "inbound", "kind": "reply", "status": "received", "test_mode": False}])


def test_core_metrics():
    m = compute_metrics(_frames())
    assert (m["total_candidates"], m["total_opportunities"], m["total_recruiters"]) == (2, 3, 2)
    assert m["emails_sent"] == 3                      # test-mode send excluded
    assert m["replies"] == 1 and m["reply_rate"] == 33.3
    assert m["followups_sent"] == 1 and m["failed"] == 1
    assert m["drafts"] == 6
    assert m["conversion_rate"] == 33.3               # 1 of 3 contacted opportunities replied


def test_candidate_and_date_filters():
    f = _frames()
    m = compute_metrics(f, candidate_id="c1")
    assert m["emails_sent"] == 2 and m["replies"] == 1 and m["reply_rate"] == 50.0 and m["total_candidates"] == 1
    m2 = compute_metrics(f, start=D(2026, 11, 1))
    assert m2["emails_sent"] == 2 and m2["replies"] == 0
    m3 = compute_metrics(f, start=D(2026, 10, 1), end=D(2026, 10, 31))
    assert m3["emails_sent"] == 1 and m3["replies"] == 1 and m3["reply_rate"] == 100.0


def test_tables():
    f = _frames()
    mon = monthly_performance(f)
    assert list(mon["month"]) == ["2026-10", "2026-11"] and list(mon["replies"]) == [1, 0]
    cs = candidate_stats(f).set_index("candidate")
    assert cs.loc["Jane", "sent"] == 2 and cs.loc["Jane", "replies"] == 1 and cs.loc["Raj", "reply_rate"] == 0.0
    rs = role_stats(f).set_index("role")
    assert rs.loc["Python Developer", "replies"] == 1 and "Java Developer" in rs.index


def test_empty_data_is_safe():
    m = compute_metrics(make_frames())
    assert m["emails_sent"] == 0 and m["reply_rate"] == 0.0 and m["conversion_rate"] == 0.0
    assert monthly_performance(make_frames()).empty


def test_exports_create_files():
    d = Path(tempfile.mkdtemp())
    f = _frames()
    csvs = export_csv(f, d)
    assert len(csvs) == 4 and all(p.exists() and p.stat().st_size > 0 for p in csvs)
    html = export_html(f, d)
    assert "Reply rate" in html.read_text(encoding="utf-8") and "<svg" in html.read_text(encoding="utf-8")
    pdf = export_pdf(f, d)
    assert pdf.read_bytes().startswith(b"%PDF")
