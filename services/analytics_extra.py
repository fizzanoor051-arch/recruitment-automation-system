"""Additional database-backed analytics (pure pandas over the frames from services.analytics.load_frames).

Every function takes the same frames dict and the same optional filters so every chart reacts to the filters.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from services.analytics import _filter, role_stats  # noqa: F401  (role_stats re-exported for pages)


def apply_filters(frames: dict[str, pd.DataFrame], *, start: Optional[datetime] = None, end: Optional[datetime] = None,
                  candidate_id: Optional[str] = None, role: Optional[str] = None, company: Optional[str] = None,
                  recruiter_id: Optional[str] = None, employment_type: Optional[str] = None,
                  contract_type: Optional[str] = None, source: Optional[str] = None,
                  status: Optional[str] = None, mode: str = "all") -> dict[str, pd.DataFrame]:
    """Filter outreach by date/candidate first, then by job and outreach attributes.

    mode: "all" | "live" (exclude test sends) | "test" (only test sends).
    """
    from config.role_config import role_for_title
    f = _filter(frames, start, end, candidate_id)
    o, msgs, jobs = f["outreach"].copy(), f["messages"].copy(), frames["jobs"].copy()
    if recruiter_id:
        o = o[o["recruiter_id"] == recruiter_id]
    jobs = jobs.copy()
    if len(jobs):
        jobs["role"] = jobs["title"].map(lambda t: role_for_title(t) if isinstance(t, str) else "Other")
    for col, val in (("role", role), ("company", company), ("employment_type", employment_type),
                     ("contract_type", contract_type), ("source", source)):
        if val and col in jobs.columns:
            ids = set(jobs[jobs[col] == val]["id"])
            o = o[o["job_id"].isin(ids)]
    if status:
        o = o[o["status"] == status]
    msgs = msgs[msgs["outreach_id"].isin(o["id"])]
    if mode in ("live", "test"):
        is_test = msgs["test_mode"].fillna(False).astype(bool)
        keep = msgs[~is_test] if mode == "live" else msgs[is_test]
        o = o[o["id"].isin(keep["outreach_id"])]
        msgs = keep
    return {**frames, "outreach": o, "messages": msgs, "jobs": jobs}


def status_distribution(frames) -> pd.DataFrame:
    o = frames["outreach"]
    if o.empty:
        return pd.DataFrame(columns=["status", "count"])
    return o.groupby("status").size().reset_index(name="count").sort_values("count", ascending=False)


def trend(frames, freq: str = "M") -> pd.DataFrame:
    """Sent / replies / follow-ups / failed per period. freq: D, W or M."""
    msgs, o = frames["messages"], frames["outreach"]
    out = msgs[msgs["direction"] == "outbound"].copy()
    out["when"] = out["sent_at"].fillna(out["created_at"])
    rows = {}

    def bump(ts, col):
        if pd.isna(ts):
            return
        key = ts.to_period(freq).start_time
        rows.setdefault(key, {"period": key, "sent": 0, "replies": 0, "followups": 0, "failed": 0})[col] += 1

    for _, r in out.iterrows():
        if r["status"] == "sent":
            bump(r["when"], "followups" if r["kind"] == "followup" else "sent")
        elif r["status"] == "failed":
            bump(r["when"], "failed")
    for ts in o["replied_at"].dropna():
        bump(ts, "replies")
    if not rows:
        return pd.DataFrame(columns=["period", "sent", "replies", "followups", "failed", "reply_rate"])
    df = pd.DataFrame(sorted(rows.values(), key=lambda r: r["period"]))
    df["reply_rate"] = (100 * df["replies"] / df["sent"].where(df["sent"] > 0)).round(1).fillna(0.0)
    return df


def response_times(frames) -> pd.DataFrame:
    """Hours between the real send timestamp and the detected reply, per outreach record."""
    o = frames["outreach"]
    both = o[o["sent_at"].notna() & o["replied_at"].notna()].copy()
    if both.empty:
        return pd.DataFrame(columns=["recruiter_id", "outreach_id", "hours_to_reply"])
    both["hours_to_reply"] = ((both["replied_at"] - both["sent_at"]).dt.total_seconds() / 3600).round(1)
    both = both[both["hours_to_reply"] >= 0]
    return both.rename(columns={"id": "outreach_id"})[["recruiter_id", "outreach_id", "hours_to_reply"]]


def source_stats(frames) -> pd.DataFrame:
    o, jobs = frames["outreach"], frames["jobs"]
    if o.empty or jobs.empty:
        return pd.DataFrame(columns=["source", "outreach", "sent", "replies", "reply_rate"])
    j = o.merge(jobs[["id", "source"]].rename(columns={"id": "job_id"}), on="job_id", how="left")
    j["source"] = j["source"].fillna("unknown")
    rows = []
    for src, g in j.groupby("source"):
        sent = g[g["sent_at"].notna()]
        rep = sent[sent["replied_at"].notna()]
        rows.append({"source": src, "outreach": len(g), "sent": len(sent), "replies": len(rep),
                     "reply_rate": round(100 * len(rep) / len(sent), 1) if len(sent) else 0.0})
    return pd.DataFrame(rows).sort_values("outreach", ascending=False).reset_index(drop=True)


def followup_performance(frames) -> pd.DataFrame:
    """Reply rate of outreach that received a follow-up vs. outreach that did not (both real sends only)."""
    o, msgs = frames["outreach"], frames["messages"]
    sent_ids = set(msgs[(msgs["kind"] == "initial") & (msgs["status"] == "sent")]["outreach_id"])
    fu_ids = set(msgs[(msgs["kind"] == "followup") & (msgs["status"] == "sent")]["outreach_id"])
    base = o[o["id"].isin(sent_ids)]
    rows = []
    for label, grp in (("Initial email only", base[~base["id"].isin(fu_ids)]), ("Initial + follow-up", base[base["id"].isin(fu_ids)])):
        rep = grp[grp["replied_at"].notna()]
        rows.append({"group": label, "outreach": len(grp), "replies": len(rep),
                     "reply_rate": round(100 * len(rep) / len(grp), 1) if len(grp) else 0.0})
    return pd.DataFrame(rows)


def qualification_analysis(frames) -> pd.DataFrame:
    jobs = frames["jobs"]
    if jobs.empty:
        return pd.DataFrame(columns=["status", "count"])
    return jobs.groupby(jobs["status"].fillna("new")).size().reset_index(name="count")


def funnel_counts(frames) -> pd.DataFrame:
    jobs, o, msgs = frames["jobs"], frames["outreach"], frames["messages"]
    out = msgs[msgs["direction"] == "outbound"]
    st = jobs["status"].fillna("new") if len(jobs) else pd.Series(dtype=str)
    rows = [("Discovered", len(jobs)), ("Qualified", int(st.isin(["qualified", "approved"]).sum())),
            ("Drafted", int(out[out["kind"] == "initial"]["outreach_id"].nunique())),
            ("Approved", int(out[(out["kind"] == "initial") & (out["approved"].fillna(False).astype(bool))]["outreach_id"].nunique())),
            ("Sent", int(out[(out["kind"] == "initial") & (out["status"] == "sent")]["outreach_id"].nunique())),
            ("Replied", int(o["replied_at"].notna().sum()))]
    return pd.DataFrame(rows, columns=["stage", "count"])


def recruiter_response_table(frames) -> pd.DataFrame:
    rt = response_times(frames)
    rec = frames["recruiters"][["id", "name", "email", "company"]].rename(columns={"id": "recruiter_id"})
    if rt.empty:
        return pd.DataFrame(columns=["name", "email", "company", "replies", "avg_hours", "fastest_hours"])
    g = rt.groupby("recruiter_id")["hours_to_reply"].agg(["count", "mean", "min"]).reset_index()
    g = g.merge(rec, on="recruiter_id", how="left")
    g["mean"] = g["mean"].round(1)
    return g.rename(columns={"count": "replies", "mean": "avg_hours", "min": "fastest_hours"})[
        ["name", "email", "company", "replies", "avg_hours", "fastest_hours"]]


def workbook_sheets(frames, metrics: dict) -> dict[str, list[dict]]:
    from services.analytics import candidate_stats, monthly_performance
    def rows(df): return df.astype(object).where(df.notna(), "").to_dict("records")
    return {"Summary": [{"metric": k, "value": v} for k, v in metrics.items()],
            "Monthly": rows(monthly_performance(frames)), "Trend": rows(trend(frames)),
            "Candidates": rows(candidate_stats(frames)), "Roles": rows(role_stats(frames)),
            "Sources": rows(source_stats(frames)), "Status": rows(status_distribution(frames)),
            "Response times": rows(recruiter_response_table(frames)),
            "Follow-up performance": rows(followup_performance(frames)),
            "Qualification": rows(qualification_analysis(frames))}
