"""Reply synchronisation. READ-ONLY: never modifies, labels, moves or deletes any email.

Two sources:  Gmail API (primary, OAuth)  and  IMAP (optional; opened with readonly=True and BODY.PEEK).
Both feed the same pure matcher (services.reply_matching), then apply_events() updates the database.
"""
from __future__ import annotations

import email
import imaplib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from config.logging_config import get_logger
from config.settings import Settings, get_settings
from services.reply_matching import (
    classify_inbound,
    detect_unsubscribe,
    extract_address,
    match_inbound,
)

log = get_logger(__name__)


@dataclass
class SyncReport:
    checked: int = 0
    replies: int = 0
    bounces: int = 0
    unsubscribes: int = 0
    ignored: int = 0
    delivered: int = 0
    errors: list[str] = field(default_factory=list)


def build_index(session: Session) -> list[dict]:
    rows = session.scalars(select(m.OutreachRecord).where(m.OutreachRecord.status.in_(["sent", "delivered", "replied"])))
    idx = []
    for o in rows:
        sent = [x for x in o.messages if x.direction == "outbound" and x.status == "sent" and not x.test_mode]
        idx.append({"id": o.id, "thread_id": o.gmail_thread_id, "rfc_ids": {x.rfc_message_id for x in sent if x.rfc_message_id},
                    "recruiter_email": o.recruiter.email_normalized,
                    "subject": next((x.subject for x in sent if x.kind == "initial"), ""),
                    "sender": next((x.from_address for x in sent if x.from_address), "")})
    return idx


def apply_events(session: Session, events: list[dict], report: SyncReport | None = None) -> SyncReport:
    """events: {kind: reply|bounce|auto_reply|own, outreach_id, message_id, thread_id, date, subject, from, body}"""
    report = report or SyncReport()
    for ev in events:
        oid = ev.get("outreach_id")
        if not oid or ev["kind"] == "own":
            report.ignored += 1
            continue
        if ev["kind"] == "auto_reply":
            # An automatic reply FROM the recipient's system verifiably proves the message arrived -> 'delivered'.
            o = session.get(m.OutreachRecord, oid)
            if o and o.status == "sent":
                o.status = "delivered"
                repo.log_activity(session, "delivery.confirmed", "outreach", oid, {"evidence": "auto_reply"})
                report.delivered += 1
            else:
                report.ignored += 1
            continue
        if ev["kind"] == "bounce":
            o = session.get(m.OutreachRecord, oid)
            if o and o.status in ("sent", "approved"):
                o.status = "failed"
                repo.log_activity(session, "delivery.bounce", "outreach", oid)
                report.bounces += 1
            continue
        if ev["kind"] == "reply":
            added = repo.mark_replied(session, oid, ev.get("date") or datetime.now(UTC).replace(tzinfo=None), ev.get("message_id", ""),
                                      ev.get("thread_id", ""), ev.get("subject", ""), ev.get("body", ""), ev.get("from", ""))
            if added:
                report.replies += 1
            if detect_unsubscribe(f"{ev.get('subject', '')} {ev.get('body', '')}"):
                o = session.get(m.OutreachRecord, oid)
                repo.mark_unsubscribed(session, o.recruiter_id)
                o.status = "unsubscribed"
                report.unsubscribes += 1
    return report


def sync_gmail(session: Session, gmail, since_days: int = 30) -> SyncReport:
    """Match Gmail inbox messages to our outreach. `gmail` = GmailClient (mockable)."""
    report = SyncReport()
    index = build_index(session)
    if not index:
        return report
    own = {gmail.profile_email()}
    seen: set[str] = set()
    events = []
    ids: list[str] = []
    for o in index:                                             # 1) messages inside known threads
        if o["thread_id"]:
            try:
                ids.extend(gmail.get_thread_message_ids(o["thread_id"]))
            except Exception as exc:  # noqa: BLE001
                report.errors.append(f"thread {o['thread_id'][:8]}: {type(exc).__name__}")
    for rec in sorted({o["recruiter_email"] for o in index}):   # 2) replies that started a new thread
        try:
            ids.extend(x["id"] for x in gmail.list_messages(f"from:{rec} newer_than:{since_days}d", 20))
        except Exception as exc:  # noqa: BLE001
            report.errors.append(f"search {rec}: {type(exc).__name__}")
    for mid in ids:
        if mid in seen:
            continue
        seen.add(mid)
        report.checked += 1
        try:
            meta = gmail.get_message_meta(mid)
        except Exception as exc:  # noqa: BLE001
            report.errors.append(f"message {mid[:8]}: {type(exc).__name__}")
            continue
        kind = classify_inbound(meta["headers"], own)
        oid = match_inbound({"thread_id": meta["threadId"], "headers": meta["headers"]}, index)
        events.append({"kind": kind, "outreach_id": oid, "message_id": mid, "thread_id": meta["threadId"],
                       "date": meta.get("internalDate"), "subject": meta["headers"].get("subject", ""),
                       "from": extract_address(meta["headers"].get("from", "")), "body": meta.get("snippet", "")})
    return apply_events(session, events, report)


# ---------------- optional IMAP (read-only) ----------------
def _decode(v: str) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def fetch_imap_headers(settings: Settings | None = None, since_days: int = 30, imap_factory=imaplib.IMAP4_SSL) -> list[dict]:
    s = settings or get_settings()
    if not (s.imap_user and s.imap_password):
        raise ValueError("IMAP is not configured (IMAP_USER / IMAP_PASSWORD).")
    out: list[dict] = []
    conn = imap_factory(s.imap_host)
    try:
        conn.login(s.imap_user, s.imap_password)
        conn.select("INBOX", readonly=True)                       # read-only: server rejects any modification
        since = (datetime.now(UTC).replace(tzinfo=None) - timedelta(days=since_days)).strftime("%d-%b-%Y")
        _, data = conn.search(None, f'(SINCE "{since}")')
        for num in (data[0] or b"").split():
            _, msg_data = conn.fetch(num, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES DATE AUTO-SUBMITTED)])")
            raw = msg_data[0][1] if msg_data and msg_data[0] else b""
            msg = email.message_from_bytes(raw)
            try:
                date = parsedate_to_datetime(msg["Date"]).replace(tzinfo=None) if msg["Date"] else None
            except (TypeError, ValueError):
                date = None
            out.append({"id": num.decode(), "threadId": "", "date": date,
                        "headers": {k.lower(): _decode(v) for k, v in msg.items()}})
    finally:
        try:
            conn.logout()
        except Exception:  
            log.debug("IMAP logout failed", exc_info=True)
    return out


def sync_imap(session: Session, settings: Settings | None = None, since_days: int = 30, imap_factory=imaplib.IMAP4_SSL) -> SyncReport:
    s = settings or get_settings()
    report = SyncReport()
    index = build_index(session)
    if not index:
        return report
    own = {s.imap_user} | {o["sender"] for o in index if o["sender"]}
    events = []
    for meta in fetch_imap_headers(s, since_days, imap_factory):
        report.checked += 1
        oid = match_inbound({"thread_id": "", "headers": meta["headers"]}, index)
        if oid is None:
            continue
        events.append({"kind": classify_inbound(meta["headers"], own), "outreach_id": oid, "message_id": f"imap:{meta['id']}",
                       "date": meta["date"], "subject": meta["headers"].get("subject", ""),
                       "from": extract_address(meta["headers"].get("from", "")), "body": ""})
    return apply_events(session, events, report)
