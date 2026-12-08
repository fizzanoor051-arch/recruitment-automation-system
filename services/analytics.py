"""Analytics engine. Pure pandas computations over DataFrames; DB loading is a thin lazy layer.

Definitions (also shown in the UI):
  sent            = initial outreach emails really sent (test-mode sends excluded)
  reply rate      = outreach with a detected reply / sent
  conversion rate = distinct opportunities that received >= 1 reply / distinct opportunities contacted
"""
from __future__ import annotations

import html
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from config.role_config import role_for_title

FRAME_COLUMNS = {
    "candidates": ["id", "full_name", "primary_role", "created_at"],
    "jobs": ["id", "title", "company", "source", "status", "employment_type", "contract_type", "created_at"],
    "recruiters": ["id", "name", "email", "company", "created_at"],
    "outreach": ["id", "candidate_id", "recruiter_id", "job_id", "status", "match_score", "created_at", "sent_at", "replied_at"],
    "messages": ["id", "outreach_id", "direction", "kind", "status", "approved", "sent_at", "created_at", "test_mode"],
}


def make_frames(**data: list[dict]) -> dict[str, pd.DataFrame]:
    frames = {}
    for name, cols in FRAME_COLUMNS.items():
        df = pd.DataFrame(data.get(name, []), columns=cols if not data.get(name) else None)
        for c in cols:
            if c not in df.columns:
                df[c] = None
        for c in ("created_at", "sent_at", "replied_at"):
            if c in df.columns:
                df[c] = pd.to_datetime(df[c], errors="coerce")
        frames[name] = df
    return frames


def load_frames(session) -> dict[str, pd.DataFrame]:
    from sqlalchemy import select

    from backend import models as m

    def rows(model, cols):
        return [{c: getattr(r, c) for c in cols} for r in session.scalars(select(model))]
    return make_frames(candidates=rows(m.Candidate, FRAME_COLUMNS["candidates"]), jobs=rows(m.JobOpportunity, FRAME_COLUMNS["jobs"]), recruiters=rows(m.Recruiter, FRAME_COLUMNS["recruiters"]), outreach=rows(m.OutreachRecord, FRAME_COLUMNS["outreach"]), messages=rows(m.EmailMessage, FRAME_COLUMNS["messages"]))


_role_for_title = role_for_title


def _filter(frames: dict[str, pd.DataFrame], start: datetime | None, end: datetime | None,
            candidate_id: str | None) -> dict[str, pd.DataFrame]:
    o, msgs = frames["outreach"].copy(), frames["messages"].copy()
    if candidate_id:
        o = o[o["candidate_id"] == candidate_id]
    ref = o["sent_at"].fillna(o["created_at"])
    if start is not None:
        o = o[ref >= pd.Timestamp(start)]
    ref = o["sent_at"].fillna(o["created_at"])
    if end is not None:
        o = o[ref <= pd.Timestamp(end)]
    msgs = msgs[msgs["outreach_id"].isin(o["id"])]
    return {**frames, "outreach": o, "messages": msgs}


def compute_metrics(frames: dict[str, pd.DataFrame], start: datetime | None = None, end: datetime | None = None,
                    candidate_id: str | None = None) -> dict[str, Any]:
    f = _filter(frames, start, end, candidate_id)
    o, msgs = f["outreach"], f["messages"]
    out_msgs = msgs[msgs["direction"] == "outbound"]
    real = out_msgs[~out_msgs["test_mode"].fillna(False).astype(bool)]
    sent_initial = real[(real["kind"] == "initial") & (real["status"] == "sent")]
    followups_sent = real[(real["kind"] == "followup") & (real["status"] == "sent")]
    sent_ids = set(sent_initial["outreach_id"])
    replied = o[o["replied_at"].notna() & o["id"].isin(sent_ids)]
    sent_cnt = len(sent_ids)
    contacted_jobs = set(o[o["id"].isin(sent_ids)]["job_id"].dropna())
    replied_jobs = set(replied["job_id"].dropna())
    return {
        "total_candidates": int(len(frames["candidates"][frames["candidates"]["id"] == candidate_id]) if candidate_id else len(frames["candidates"])),
        "total_opportunities": len(frames["jobs"]), "total_recruiters": len(frames["recruiters"]),
        "drafts": len(out_msgs[(out_msgs["kind"] == "initial")]),
        "emails_sent": sent_cnt, "replies": len(replied), "followups_sent": len(followups_sent),
        "failed": int((out_msgs["status"] == "failed").sum()),
        "reply_rate": round(100 * len(replied) / sent_cnt, 1) if sent_cnt else 0.0,
        "conversion_rate": round(100 * len(replied_jobs) / len(contacted_jobs), 1) if contacted_jobs else 0.0,
        "avg_match_score": round(float(o["match_score"].mean()), 1) if len(o) and o["match_score"].notna().any() else 0.0,
    }


def monthly_performance(frames: dict[str, pd.DataFrame], start=None, end=None, candidate_id=None) -> pd.DataFrame:
    f = _filter(frames, start, end, candidate_id)
    o = f["outreach"]
    sent = o[o["sent_at"].notna() & (o["status"].isin(["sent", "delivered", "replied", "closed", "failed", "unsubscribed"]))].copy()
    if sent.empty:
        return pd.DataFrame(columns=["month", "sent", "replies", "reply_rate"])
    sent["month"] = sent["sent_at"].dt.to_period("M").astype(str)
    g = sent.groupby("month").agg(sent=("id", "count"), replies=("replied_at", lambda s: int(s.notna().sum()))).reset_index()
    g["reply_rate"] = (100 * g["replies"] / g["sent"]).round(1)
    return g


def candidate_stats(frames: dict[str, pd.DataFrame], start=None, end=None, candidate_id=None) -> pd.DataFrame:
    f = _filter(frames, start, end, candidate_id)
    o, c = f["outreach"], frames["candidates"]
    rows = []
    for _, cand in c.iterrows():
        if candidate_id and cand["id"] != candidate_id:
            continue
        mine = o[o["candidate_id"] == cand["id"]]
        sent = mine[mine["sent_at"].notna()]
        rep = sent[sent["replied_at"].notna()]
        rows.append({"candidate": cand["full_name"], "drafts": len(mine), "sent": len(sent), "replies": len(rep),
                     "reply_rate": round(100 * len(rep) / len(sent), 1) if len(sent) else 0.0})
    return pd.DataFrame(rows, columns=["candidate", "drafts", "sent", "replies", "reply_rate"])


def role_stats(frames: dict[str, pd.DataFrame], start=None, end=None, candidate_id=None) -> pd.DataFrame:
    f = _filter(frames, start, end, candidate_id)
    o = f["outreach"].merge(frames["jobs"][["id", "title"]].rename(columns={"id": "job_id", "title": "job_title"}), on="job_id", how="left")
    if o.empty:
        return pd.DataFrame(columns=["role", "outreach", "sent", "replies", "reply_rate"])
    o["role"] = o["job_title"].map(_role_for_title)
    rows = []
    for role, g in o.groupby("role"):
        sent = g[g["sent_at"].notna()]
        rep = sent[sent["replied_at"].notna()]
        rows.append({"role": role, "outreach": len(g), "sent": len(sent), "replies": len(rep),
                     "reply_rate": round(100 * len(rep) / len(sent), 1) if len(sent) else 0.0})
    return pd.DataFrame(rows).sort_values("outreach", ascending=False).reset_index(drop=True)


# ---------------- exports ----------------
def export_csv(frames, out_dir: Path, start=None, end=None, candidate_id=None) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).replace(tzinfo=None).strftime("%Y%m%d_%H%M%S")
    metrics = compute_metrics(frames, start, end, candidate_id)
    parts = {"summary": pd.DataFrame([metrics]), "monthly": monthly_performance(frames, start, end, candidate_id),
             "candidates": candidate_stats(frames, start, end, candidate_id), "roles": role_stats(frames, start, end, candidate_id)}
    paths = []
    for name, df in parts.items():
        p = out_dir / f"analytics_{name}_{stamp}.csv"
        df.to_csv(p, index=False)
        paths.append(p)
    return paths


def _svg_bars(labels: list[str], values: list[float], color: str = "#7c6cf0", unit: str = "") -> str:
    if not labels:
        return "<p class='muted'>No data for this period.</p>"
    w, h, pad = 560, 28 * len(labels) + 10, 150
    mx = max(values) or 1
    bars = []
    for i, (l, v) in enumerate(zip(labels, values)):
        bw = int((w - pad - 60) * (v / mx))
        y = i * 28 + 5
        bars.append(f"<text x='0' y='{y + 15}' fill='#c9cbe0' font-size='12'>{html.escape(str(l))[:22]}</text>"
                    f"<rect x='{pad}' y='{y}' width='{max(bw, 2)}' height='18' rx='4' fill='{color}'/>"
                    f"<text x='{pad + bw + 6}' y='{y + 14}' fill='#e8e9f5' font-size='12'>{v:g}{unit}</text>")
    return f"<svg viewBox='0 0 {w} {h}' width='100%' role='img'>{''.join(bars)}</svg>"


def render_html_report(frames, start=None, end=None, candidate_id=None, title="Recruitment Outreach Report") -> str:
    m = compute_metrics(frames, start, end, candidate_id)
    mon, cand, roles = (monthly_performance(frames, start, end, candidate_id), candidate_stats(frames, start, end, candidate_id),
                        role_stats(frames, start, end, candidate_id))
    cards = [("Candidates", m["total_candidates"]), ("Opportunities", m["total_opportunities"]), ("Recruiters", m["total_recruiters"]),
             ("Drafts", m["drafts"]), ("Emails sent", m["emails_sent"]), ("Replies", m["replies"]),
             ("Follow-ups sent", m["followups_sent"]), ("Failed", m["failed"]),
             ("Reply rate", f"{m['reply_rate']}%"), ("Conversion", f"{m['conversion_rate']}%")]
    card_html = "".join(f"<div class='card'><div class='k'>{html.escape(k)}</div><div class='v'>{v}</div></div>" for k, v in cards)
    table = lambda df: df.to_html(index=False, border=0, classes="t") if len(df) else "<p class='muted'>No data.</p>"
    period = f"{start:%Y-%m-%d}" if start else "start"
    period += f" to {end:%Y-%m-%d}" if end else " to now"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title><style>
body{{background:#14151c;color:#e8e9f5;font-family:Segoe UI,Arial,sans-serif;margin:0;padding:32px}}
h1{{margin:0 0 4px;background:linear-gradient(90deg,#8b7cf6,#4cc9f0);-webkit-background-clip:text;color:transparent}}
.muted{{color:#8b8da8}} .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin:22px 0}}
.card{{background:#1d1f2b;border:1px solid #2c2f42;border-radius:12px;padding:16px}} .k{{color:#8b8da8;font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
.v{{font-size:28px;font-weight:600;margin-top:6px}} section{{background:#1d1f2b;border:1px solid #2c2f42;border-radius:12px;padding:20px;margin:18px 0}}
table.t{{width:100%;border-collapse:collapse}} .t th{{text-align:left;color:#8b8da8;font-size:12px;padding:8px;border-bottom:1px solid #2c2f42}} .t td{{padding:8px;border-bottom:1px solid #23253a}}
</style></head><body><h1>{html.escape(title)}</h1><div class="muted">Period: {period} &middot; Generated {datetime.now(UTC).replace(tzinfo=None):%Y-%m-%d %H:%M} UTC</div>
<div class="grid">{card_html}</div>
<section><h3>Monthly replies</h3>{_svg_bars(list(mon['month']), [float(x) for x in mon['replies']], '#4cc9f0')}</section>
<section><h3>Reply rate by role</h3>{_svg_bars(list(roles['role']), [float(x) for x in roles['reply_rate']], '#8b7cf6', '%')}</section>
<section><h3>Candidate performance</h3>{table(cand)}</section><section><h3>Role statistics</h3>{table(roles)}</section>
<section><h3>Monthly performance</h3>{table(mon)}</section>
<p class="muted">Reply rate = replies / emails really sent (test-mode sends excluded). Conversion = opportunities with a reply / opportunities contacted.</p>
</body></html>"""


def export_html(frames, out_dir: Path, **kw) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"analytics_report_{datetime.now(UTC).replace(tzinfo=None):%Y%m%d_%H%M%S}.html"
    p.write_text(render_html_report(frames, **kw), encoding="utf-8")
    return p


def export_pdf(frames, out_dir: Path, start=None, end=None, candidate_id=None) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"analytics_report_{datetime.now(UTC).replace(tzinfo=None):%Y%m%d_%H%M%S}.pdf"
    st = getSampleStyleSheet()
    m = compute_metrics(frames, start, end, candidate_id)
    story = [Paragraph("Recruitment Outreach Report", st["Title"]), Paragraph(f"Generated {datetime.now(UTC).replace(tzinfo=None):%Y-%m-%d %H:%M} UTC", st["Normal"]), Spacer(1, 12)]

    def tbl(df: pd.DataFrame):
        data = [list(df.columns)] + df.astype(str).values.tolist()
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#3b3470")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        return t
    story += [tbl(pd.DataFrame([{k: v for k, v in m.items()}]).T.reset_index().rename(columns={"index": "metric", 0: "value"})), Spacer(1, 12)]
    for name, df in (("Monthly performance", monthly_performance(frames, start, end, candidate_id)),
                     ("Candidates", candidate_stats(frames, start, end, candidate_id)), ("Roles", role_stats(frames, start, end, candidate_id))):
        story += [Paragraph(name, st["Heading2"]), tbl(df) if len(df) else Paragraph("No data.", st["Normal"]), Spacer(1, 10)]
    SimpleDocTemplate(str(p), pagesize=letter).build(story)
    return p
