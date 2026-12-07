from datetime import datetime

from services import analytics_extra as ax
from services.analytics import make_frames
from services.exports import sheets_to_xlsx


def _frames():
    d = lambda day, h=10: datetime(2026, 11, day, h)
    return make_frames(
        candidates=[{"id": "c1", "full_name": "A", "primary_role": "Java", "created_at": d(1)}],
        jobs=[{"id": "j1", "title": "Java Developer", "company": "Acme", "source": "manual", "status": "qualified",
               "employment_type": "Contract", "contract_type": "C2C", "created_at": d(1)},
              {"id": "j2", "title": "Data Scientist", "company": "Beta", "source": "csv", "status": "rejected",
               "employment_type": "Contract", "contract_type": "W2", "created_at": d(1)}],
        recruiters=[{"id": "r1", "name": "R", "email": "r@x.com", "company": "Acme", "created_at": d(1)}],
        outreach=[{"id": "o1", "candidate_id": "c1", "recruiter_id": "r1", "job_id": "j1", "status": "replied",
                   "match_score": 80, "created_at": d(2), "sent_at": d(2, 8), "replied_at": d(3, 8)},
                  {"id": "o2", "candidate_id": "c1", "recruiter_id": "r1", "job_id": "j2", "status": "sent",
                   "match_score": 50, "created_at": d(5), "sent_at": d(5, 8), "replied_at": None}],
        messages=[{"id": "m1", "outreach_id": "o1", "direction": "outbound", "kind": "initial", "status": "sent", "approved": True,
                   "sent_at": d(2, 8), "created_at": d(2), "test_mode": False},
                  {"id": "m2", "outreach_id": "o2", "direction": "outbound", "kind": "initial", "status": "sent", "approved": True,
                   "sent_at": d(5, 8), "created_at": d(5), "test_mode": True},
                  {"id": "m3", "outreach_id": "o1", "direction": "outbound", "kind": "followup", "status": "failed", "approved": True,
                   "sent_at": None, "created_at": d(9), "test_mode": False}])


def test_response_time_uses_real_timestamps():
    rt = ax.response_times(_frames())
    assert list(rt["hours_to_reply"]) == [24.0]


def test_live_mode_excludes_test_sends():
    f = ax.apply_filters(_frames(), mode="live")
    assert set(f["outreach"]["id"]) == {"o1"}
    f = ax.apply_filters(_frames(), mode="test")
    assert set(f["outreach"]["id"]) == {"o2"}


def test_filters_by_source_and_contract_type():
    assert set(ax.apply_filters(_frames(), source="csv")["outreach"]["id"]) == {"o2"}
    assert set(ax.apply_filters(_frames(), contract_type="C2C")["outreach"]["id"]) == {"o1"}
    assert set(ax.apply_filters(_frames(), role="Java Developer")["outreach"]["id"]) == {"o1"}


def test_trend_counts_failed_and_replies():
    t = ax.trend(_frames(), "M")
    assert int(t["sent"].sum()) == 2 and int(t["replies"].sum()) == 1 and int(t["failed"].sum()) == 1


def test_source_and_status_tables():
    s = ax.source_stats(_frames())
    assert set(s["source"]) == {"manual", "csv"}
    assert int(ax.status_distribution(_frames())["count"].sum()) == 2


def test_funnel_is_monotone_where_expected():
    fc = dict(ax.funnel_counts(_frames()).values.tolist())
    assert fc["Discovered"] == 2 and fc["Qualified"] == 1 and fc["Replied"] == 1


def test_empty_frames_do_not_crash():
    f = make_frames()
    assert ax.trend(f).empty and ax.response_times(f).empty and ax.source_stats(f).empty


def test_workbook_export_is_valid_xlsx():
    from services.analytics import compute_metrics
    data = sheets_to_xlsx(ax.workbook_sheets(_frames(), compute_metrics(_frames())))
    assert data[:2] == b"PK"
