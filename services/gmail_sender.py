"""Approval-gated Gmail delivery with duplicate protection and safe test-mode routing.

The Gmail API confirms acceptance by Gmail, not inbox delivery. A successful API
response is therefore recorded as `sent`, never as `delivered`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from backend.schemas import validate_email
from config.logging_config import get_logger
from config.settings import Settings, get_settings
from integrations.gmail_client import GmailError, build_mime, resolve_recipient
from services.email_generator import check_email_claims
from services.send_policy import apply_signature, clean_addresses, send_delay_remaining

log = get_logger(__name__)


@dataclass
class SendResult:
    ok: bool
    message: str
    gmail_message_id: str = ""
    test_mode: bool = False
    recipient: str = ""


def _attachments(session: Session, outreach: m.OutreachRecord, prefer_pdf: bool = True) -> list[Path]:
    """Return only an explicitly approved, existing customized resume."""
    if not outreach.customization_id:
        return []
    customization = session.get(m.ResumeCustomization, outreach.customization_id)
    if customization is None:
        raise ValueError("The selected resume customization no longer exists.")
    if not customization.approved:
        raise PermissionError("The customized resume has not been approved. Approve it in Resume Studio before sending.")
    path = customization.output_pdf_path if (prefer_pdf and customization.output_pdf_path) else customization.output_docx_path
    if not path:
        raise ValueError("The approved resume customization has no output file.")
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError("The approved resume attachment file is missing.")
    return [file_path]


def _already_sent(session: Session, message: m.EmailMessage) -> bool:
    """Treat test sends as sent too: a test button must not become a repeat-send loophole."""
    if message.status == "sent" or bool(message.gmail_message_id):
        return True
    # Defensive check if status was accidentally reset while Gmail identifiers remain.
    return session.scalar(select(m.EmailMessage.id).where(
        m.EmailMessage.id != message.id,
        m.EmailMessage.outreach_id == message.outreach_id,
        m.EmailMessage.kind == message.kind,
        m.EmailMessage.gmail_message_id != "",
    )) is not None


def sent_today_count(session: Session, now: datetime | None = None) -> int:
    """Live (non-test) outbound messages accepted by Gmail since local midnight UTC."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return len(list(session.scalars(select(m.EmailMessage.id).where(
        m.EmailMessage.direction == "outbound", m.EmailMessage.status == "sent",
        m.EmailMessage.test_mode.is_(False), m.EmailMessage.sent_at >= start))))


def daily_limit_reached(sent_today: int, limit: int) -> bool:
    return limit >= 0 and sent_today >= limit


def send_message(
    session: Session,
    gmail,
    message_id: str,
    settings: Settings | None = None,
    prefer_pdf: bool = True,
) -> SendResult:
    """Send exactly one approved message. Human approval is mandatory."""
    cfg = settings or get_settings()
    msg = session.get(m.EmailMessage, message_id)
    if msg is None:
        return SendResult(False, "Message not found.", test_mode=cfg.email_test_mode)
    if msg.direction != "outbound":
        return SendResult(False, "Only outbound messages can be sent.", test_mode=cfg.email_test_mode)
    if not msg.approved:
        raise PermissionError("Message has not been approved by the user.")
    if _already_sent(session, msg):
        return SendResult(False, "This message has already been sent; duplicate sending is blocked.",
                          msg.gmail_message_id or "", cfg.email_test_mode)
    if msg.status == "sending":
        return SendResult(False, "This message is already being processed; duplicate sending is blocked.",
                          test_mode=cfg.email_test_mode)

    outreach = msg.outreach
    recruiter = outreach.recruiter
    if recruiter is None:
        return SendResult(False, "Recruiter record is missing.", test_mode=cfg.email_test_mode)
    if recruiter.unsubscribed or outreach.status == "unsubscribed":
        return SendResult(False, "Recruiter has unsubscribed; sending is blocked.", test_mode=cfg.email_test_mode)
    if outreach.status in ("replied", "closed"):
        return SendResult(False, f"Outreach is {outreach.status}; sending is blocked.", test_mode=cfg.email_test_mode)

    # Block repeat real-world contact across different job records as well.
    if (msg.kind == "initial" and not cfg.email_test_mode
            and repo.recruiter_already_contacted(session, outreach.candidate_id, outreach.recruiter_id)):
            return SendResult(False, "This candidate has already contacted this recruiter; duplicate outreach is blocked.",
                              test_mode=False)

    candidate = outreach.candidate
    if candidate is None:
        return SendResult(False, "Candidate record is missing.", test_mode=cfg.email_test_mode)
    problems = check_email_claims(msg.body, candidate)
    if problems:
        return SendResult(False, "Email blocked: " + "; ".join(problems) +
                          ". Edit the email to remove unverified skill claims.", test_mode=cfg.email_test_mode)

    if not cfg.email_test_mode:
        used = sent_today_count(session)
        if daily_limit_reached(used, cfg.daily_send_limit):
            return SendResult(False, f"Daily send limit reached ({used}/{cfg.daily_send_limit}). Raise it in Settings or try tomorrow.",
                              test_mode=False)

    if not cfg.email_test_mode:
        last = session.scalar(select(m.EmailMessage.sent_at).where(
            m.EmailMessage.direction == "outbound", m.EmailMessage.status == "sent",
            m.EmailMessage.test_mode.is_(False)).order_by(m.EmailMessage.sent_at.desc()).limit(1))
        wait = send_delay_remaining(last, datetime.now(UTC).replace(tzinfo=None), cfg.send_delay_seconds)
        if wait:
            return SendResult(False, f"Sending delay active: wait {wait}s before the next live send (Settings → send delay).",
                              test_mode=False)

    raw_recipient = (msg.to_address or recruiter.email_normalized or recruiter.email).strip()
    try:
        real_recipient = validate_email(raw_recipient)
        recipient = resolve_recipient(real_recipient, cfg.email_test_mode, cfg.email_test_address)
        recipient = validate_email(recipient)
        attachments = _attachments(session, outreach, prefer_pdf) if msg.kind == "initial" else []

        in_reply_to = references = thread_id = ""
        if msg.kind == "followup":
            original = next(
                (item for item in outreach.messages
                 if item.kind == "initial" and item.direction == "outbound"
                 and item.status == "sent" and not item.test_mode),
                None,
            )
            if original is None and not cfg.email_test_mode:
                return SendResult(False, "The original real email has not been sent; cannot send a real follow-up.")
            if original is not None:
                in_reply_to = original.rfc_message_id or ""
                references = original.rfc_message_id or ""
                thread_id = original.gmail_thread_id or ""

        sender = gmail.profile_email()
        # CC/BCC only on live sends: test mode must never reach any address except the test recipient.
        cc = [] if cfg.email_test_mode else clean_addresses(cfg.default_cc, {recipient})
        bcc = [] if cfg.email_test_mode else clean_addresses(cfg.default_bcc, {recipient, *cc})
        mime = build_mime(
            to=recipient,
            subject=msg.subject,
            body=apply_signature(msg.body, cfg.email_signature),
            cc=cc, bcc=bcc,
            from_addr=sender,
            attachments=attachments,
            in_reply_to=in_reply_to,
            references=references,
            test_mode_note=f"would have been sent to {real_recipient}" if cfg.email_test_mode else "",
        )

        # Flush a transient state before the external call. The DB uniqueness key
        # and post-send message identifiers provide the durable duplicate guard.
        msg.status = "sending"
        session.flush()
        result = gmail.send(mime, thread_id=thread_id)
        gmail_id = (result or {}).get("id", "")
        if not gmail_id:
            raise GmailError("Gmail did not return a message ID; send status is uncertain. Check Sent Mail before retrying.")
    except PermissionError:
        raise
    except (ValueError, GmailError) as exc:
        repo.record_send_failure(session, msg.id, str(exc))
        return SendResult(False, str(exc), test_mode=cfg.email_test_mode)
    except Exception:
        log.exception("Unexpected Gmail send failure")
        repo.record_send_failure(session, msg.id, "Unexpected send failure; check Gmail Sent Mail before retrying.")
        return SendResult(False, "Sending failed unexpectedly. Check Gmail Sent Mail and the application log before retrying.",
                          test_mode=cfg.email_test_mode)

    repo.record_send_success(
        session, msg.id, gmail_id, result.get("threadId", ""),
        result.get("rfc_message_id", ""), test_mode=cfg.email_test_mode,
        from_address=sender,
    )
    if msg.kind == "followup":
        for followup in outreach.followups:
            if followup.message_id == msg.id and not cfg.email_test_mode:
                followup.status = "sent"
    return SendResult(
        True,
        "Gmail accepted the test message (sent to the configured test address)." if cfg.email_test_mode
        else "Gmail accepted the message. Inbox delivery is not confirmed.",
        gmail_id,
        cfg.email_test_mode,
        recipient,
    )


__all__ = ["SendResult", "send_message"]
