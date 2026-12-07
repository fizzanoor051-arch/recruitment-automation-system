"""Approval-gated sending. Nothing is sent unless the message AND (if attached) the resume were explicitly approved."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from config.logging_config import get_logger
from config.settings import Settings, get_settings
from integrations.gmail_client import GmailError, build_mime, resolve_recipient
from services.email_generator import check_email_claims

log = get_logger(__name__)


@dataclass
class SendResult:
    ok: bool
    message: str
    gmail_message_id: str = ""
    test_mode: bool = False


def _attachments(session: Session, outreach: m.OutreachRecord, prefer_pdf: bool = True) -> list[Path]:
    if not outreach.customization_id:
        return []
    c = session.get(m.ResumeCustomization, outreach.customization_id)
    if not c:
        return []
    if not c.approved:
        raise PermissionError("The customized resume has not been approved. Approve it in Resume Studio before sending.")
    path = c.output_pdf_path if (prefer_pdf and c.output_pdf_path) else c.output_docx_path
    return [Path(path)] if path else []


def send_message(session: Session, gmail, message_id: str, settings: Settings | None = None,
                 prefer_pdf: bool = True) -> SendResult:
    """Send ONE approved message. `gmail` is a GmailClient (or a mock with the same interface)."""
    s = settings or get_settings()
    msg = session.get(m.EmailMessage, message_id)
    if msg is None:
        return SendResult(False, "Message not found.")
    if msg.direction != "outbound":
        return SendResult(False, "Only outbound messages can be sent.")
    if not msg.approved:
        raise PermissionError("Message has not been approved by the user.")
    if msg.status == "sent" and not msg.test_mode:
        return SendResult(False, "This message was already sent.")
    o = msg.outreach
    if o.recruiter.unsubscribed or o.status == "unsubscribed":
        return SendResult(False, "Recruiter has unsubscribed; sending is blocked.")
    if msg.kind == "initial" and o.status in ("replied", "closed"):
        return SendResult(False, f"Outreach is {o.status}; not sending.")
    if msg.kind == "initial" and not s.email_test_mode and repo.recruiter_already_contacted(session, o.candidate_id, o.recruiter_id) \
            and o.status != "approved":
        return SendResult(False, "This candidate already contacted this recruiter.")
    problems = check_email_claims(msg.body, o.candidate)
    if problems:
        return SendResult(False, "Email blocked: " + "; ".join(problems) + ". Edit the email to remove unverified claims.")

    try:
        to = resolve_recipient(msg.to_address or o.recruiter.email_normalized, s.email_test_mode, s.email_test_address)
        attachments = _attachments(session, o, prefer_pdf) if msg.kind == "initial" else []
        in_reply_to = references = ""
        thread_id = ""
        if msg.kind == "followup":
            first = next((x for x in o.messages if x.kind == "initial" and x.status == "sent" and not x.test_mode), None)
            if first is None and not s.email_test_mode:
                return SendResult(False, "The original message has not been sent; cannot follow up.")
            if first is not None:
                in_reply_to, references, thread_id = first.rfc_message_id, first.rfc_message_id, first.gmail_thread_id
        sender = gmail.profile_email()
        mime = build_mime(to=to, subject=msg.subject, body=msg.body, from_addr=sender, attachments=attachments,
                          in_reply_to=in_reply_to, references=references,
                          test_mode_note=f"would have been sent to {msg.to_address}" if s.email_test_mode else "")
        res = gmail.send(mime, thread_id=thread_id)
    except PermissionError:
        raise
    except GmailError as exc:
        repo.record_send_failure(session, msg.id, str(exc))
        return SendResult(False, str(exc))
    except Exception as exc:  # noqa: BLE001
        log.error("Unexpected send failure: %s", exc)
        repo.record_send_failure(session, msg.id, "unexpected error")
        return SendResult(False, "Sending failed unexpectedly. See the application log.")

    repo.record_send_success(session, msg.id, res["id"], res.get("threadId", ""), res.get("rfc_message_id", ""),
                             test_mode=s.email_test_mode, from_address=sender)
    if msg.kind == "followup":
        for f in o.followups:
            if f.message_id == msg.id:
                f.status = "sent" if not s.email_test_mode else f.status
    return SendResult(True, "Sent to test address (test mode)." if s.email_test_mode else "Sent.", res["id"], s.email_test_mode)
