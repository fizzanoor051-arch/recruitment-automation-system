"""Command-line pipeline. Every command calls the same services the dashboard uses (no duplicated logic).

  python main.py check-config | candidates | import-jobs FILE | filter | drafts | sync [DAYS] | followups | analytics

Sending is intentionally NOT available from the CLI: drafts must be approved and sent from the dashboard
(Email Outreach), where the recipient, attachment and test/live mode are shown for explicit confirmation.
"""
from __future__ import annotations

import sys
from datetime import UTC, datetime

from sqlalchemy import select


def _db():
    from backend.database import init_db, session_scope
    init_db()
    return session_scope()


def cmd_check_config(_args) -> int:
    import os

    from services import app_settings as aps
    env = {k: bool(os.getenv(k)) for k in ("SECRET_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY")}
    bad = 0
    for name, level, msg in aps.run_checks(aps.load(), env):
        print(f"[{level.upper():5}] {name}: {msg}")
        bad += level == "error"
    from integrations.gmail_client import GmailClient
    g = GmailClient().status()
    print(f"[{'OK' if g['connected'] else 'WARN':5}] Gmail: {g['email'] or g['message']}")
    return 1 if bad else 0


def cmd_candidates(_args) -> int:
    from backend import repositories as repo
    with _db() as s:
        for c in repo.list_candidates(s):
            print(f"{c.id[:8]}  {c.full_name:<28} {c.primary_role or '-':<22} resumes={len(c.resumes)} status={c.status}")
    return 0


def cmd_import_jobs(args) -> int:
    from backend import repositories as repo
    from services.job_importer import import_file
    if not args:
        print("usage: import-jobs FILE.csv|FILE.json")
        return 2
    report = import_file(args[0])
    created = 0
    with _db() as s:
        for job in report.jobs:
            created += repo.add_job(s, job)[1]
    print(f"Rows: {report.total_rows}; valid: {report.ok_count}; invalid: {report.error_count}; new jobs saved: {created}")
    for e in report.errors[:20]:
        print("  invalid:", e)
    return 0


def cmd_filter(_args) -> int:
    from types import SimpleNamespace

    from backend import models as m
    from backend import repositories as repo
    from services import app_settings as aps
    from services.job_filter_explain import evaluate_job, filters_from_settings
    flt = filters_from_settings(aps.load())
    ok_n = bad_n = 0
    with _db() as s:
        for j in s.scalars(select(m.JobOpportunity)):
            view = SimpleNamespace(title=j.title, company=j.company, description=j.description, location=j.location,
                                   employment_type=j.employment_type, contract_type=j.contract_type,
                                   required_skills=j.required_skills or [], experience_required=j.experience_required,
                                   date_posted=j.date_posted, recruiter_email=j.recruiter.email if j.recruiter else "")
            ok, reasons = evaluate_job(view, flt)
            repo.record_job_filter_result(s, j.id, ok, reasons)
            ok_n += ok
            bad_n += (not ok)
            print(("PASS " if ok else "FAIL ") + f"{j.title} @ {j.company}" + ("" if ok else " - " + "; ".join(reasons)))
    print(f"\nQualified: {ok_n}  Filtered out: {bad_n}")
    return 0


def cmd_drafts(_args) -> int:
    from backend import models as m
    with _db() as s:
        rows = list(s.scalars(select(m.EmailMessage).where(m.EmailMessage.direction == "outbound", m.EmailMessage.status == "draft")))
        for x in rows:
            o = x.outreach
            print(f"{x.id[:8]} {x.kind:<8} approved={x.approved!s:<5} {o.candidate.full_name} -> {o.recruiter.email} | {x.subject}")
        print(f"{len(rows)} draft(s). Approve and send them in the dashboard (Email Outreach).")
    return 0



def cmd_batch_drafts(args) -> int:
    """Prepare a preview or create unapproved outreach drafts; never sends email."""
    import argparse

    parser = argparse.ArgumentParser(prog="python main.py batch-drafts", add_help=True)
    parser.add_argument("--min-score", type=int, default=40, help="Minimum candidate/job match score (0-100)")
    parser.add_argument("--create", action="store_true", help="Create drafts (otherwise preview only)")
    opts = parser.parse_args(args)
    if not 0 <= opts.min_score <= 100:
        print("--min-score must be between 0 and 100")
        return 2
    from integrations.ai_manager import AIManager
    from services.batch_pipeline import prepare_batch_drafts
    from config.settings import get_settings
    with _db() as s:
        report = prepare_batch_drafts(s, min_match_score=opts.min_score,
                                      ai_manager=AIManager(get_settings()), dry_run=not opts.create)
    mode = "CREATED" if opts.create else "PREVIEW"
    print(f"{mode}: considered={report.considered}, eligible={report.eligible}, created={report.created}, skipped={report.skipped}, errors={len(report.errors)}")
    if not opts.create:
        print("No records changed. Re-run with --create to save unapproved drafts.")
    print("No emails were sent. Review, approve and send only from the dashboard.")
    for error in report.errors[:30]:
        print("  ERROR:", error)
    return 1 if report.errors else 0


def cmd_sync(args) -> int:
    from integrations.gmail_client import GmailClient
    from services.imap_reply_detector import sync_gmail
    days = int(args[0]) if args else 30
    gm = GmailClient()
    if not gm.status()["connected"]:
        print("Gmail is not connected. Connect it in the dashboard (Integrations).")
        return 1
    with _db() as s:
        r = sync_gmail(s, gm, days)
    print(f"checked={r.checked} replies={r.replies} bounces={r.bounces} unsubscribes={r.unsubscribes} errors={len(r.errors)}")
    return 0


def cmd_followups(_args) -> int:
    from services import app_settings as aps
    from services.followup_sender import find_due_followups
    wait = int(aps.load().get("followup_wait_days", 7))
    with _db() as s:
        due = find_due_followups(s, datetime.now(UTC).replace(tzinfo=None), wait)
        for o, due_at in due:
            print(f"{o.candidate.full_name} -> {o.recruiter.email} | due {due_at:%Y-%m-%d} | {o.job.title if o.job else ''}")
        print(f"{len(due)} follow-up(s) due (waiting period {wait} days). Generate/approve/send in the dashboard.")
    return 0


def cmd_analytics(_args) -> int:
    from services import app_settings as aps
    from services.overview_data import load_snapshot
    with _db() as s:
        snap = load_snapshot(s, wait_days=int(aps.load().get("followup_wait_days", 7)), gmail_connected=False, ai_configured=False)
    for k in ("candidates", "jobs", "qualified", "recruiters", "drafts", "sent", "replied", "followups_due", "failed", "unsubscribed"):
        print(f"{k:<16} {snap[k]}")
    print(f"reply rate       {snap['reply_rate']}% ({snap['replied_real']}/{snap['reply_rate_den']} real initial sends)")
    print(f"conversion rate  {snap['conversion_rate']}% (denominator {snap['conversion_den']})")
    return 0


COMMANDS = {"check-config": cmd_check_config, "candidates": cmd_candidates, "import-jobs": cmd_import_jobs, "filter": cmd_filter,
            "drafts": cmd_drafts, "batch-drafts": cmd_batch_drafts, "sync": cmd_sync, "followups": cmd_followups, "analytics": cmd_analytics}


def run(cmd: str, args: list[str]) -> int:
    return COMMANDS[cmd](args)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(run(sys.argv[1], sys.argv[2:]))
