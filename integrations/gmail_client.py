"""Gmail API (OAuth 2.0) client. Google libraries are imported lazily so the rest of the app works without them.

Scopes: gmail.send (send approved mail), gmail.readonly (reply sync), gmail.compose (drafts).
Delivery note: the Gmail API only confirms that Gmail ACCEPTED a message. It never proves delivery to the
recipient's inbox, so this app records 'sent' (and 'failed' only on a detected bounce), never 'delivered' by itself.
"""
from __future__ import annotations

import base64
import mimetypes
import os
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage as MimeMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from config.logging_config import get_logger
from config.settings import BASE_DIR, get_settings

log = get_logger(__name__)
SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly",
          "https://www.googleapis.com/auth/gmail.compose"]


class GmailError(Exception):
    """User-facing Gmail failure."""


class GmailAuthError(GmailError):
    pass


class GmailQuotaError(GmailError):
    """Gmail API quota / rate limit hit. We surface it; we do NOT evade it."""


def resolve_recipient(real_to: str, test_mode: bool, test_address: str) -> str:
    """In test mode all mail goes to the configured test address; refuse to send if none is set."""
    if not test_mode:
        return real_to
    if not (test_address or "").strip():
        raise GmailError("Test mode is ON but EMAIL_TEST_ADDRESS is not configured. Set it in .env or turn test mode off.")
    return test_address.strip()


def build_mime(to: str, subject: str, body: str, from_addr: str = "", attachments: list[str | Path] | None = None,
               in_reply_to: str = "", references: str = "", test_mode_note: str = "",
               cc: list[str] | None = None, bcc: list[str] | None = None) -> MimeMessage:
    msg = MimeMessage()
    msg["To"] = to
    if from_addr:
        msg["From"] = from_addr
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    domain = (from_addr.split("@")[-1].strip("> ") if "@" in from_addr else "localhost")
    msg["Message-ID"] = make_msgid(idstring=uuid.uuid4().hex[:10], domain=domain)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = (references + " " + in_reply_to).strip() if references and in_reply_to not in references else (references or in_reply_to)
    text = (f"[TEST MODE - {test_mode_note}]\n\n" if test_mode_note else "") + body
    msg.set_content(text)
    for path in attachments or []:
        p = Path(path)
        if not p.exists():
            raise GmailError(f"Attachment not found: {p.name}")
        ctype, _ = mimetypes.guess_type(p.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return msg


class GmailClient:
    def __init__(self, credentials_file: str | None = None, token_file: str | None = None):
        s = get_settings()
        self.credentials_file = self._abs(credentials_file or s.gmail_credentials_file)
        self.token_file = self._abs(token_file or s.gmail_token_file)
        self._svc = None
        self._email: str | None = None

    @staticmethod
    def _abs(p: str) -> Path:
        pp = Path(p)
        return pp if pp.is_absolute() else BASE_DIR / pp

    # ---------- auth ----------
    def credentials_present(self) -> bool:
        return self.credentials_file.exists()

    def _load_creds(self):
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
        except ImportError as exc:
            raise GmailError("Google API libraries are not installed. Run: pip install -r requirements.txt") from exc
        if not self.token_file.exists():
            return None
        try:
            creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                self._save(creds)
            return creds if creds and creds.valid else None
        except Exception as exc:  # noqa: BLE001
            log.warning("Stored Gmail token unusable: %s", type(exc).__name__)
            return None

    def _save(self, creds) -> None:
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text(creds.to_json(), encoding="utf-8")
        try:
            os.chmod(self.token_file, 0o600)
        except OSError:
            pass

    def connect(self) -> str:
        """Interactive OAuth (opens the browser on this machine). Returns the connected address."""
        if not self.credentials_present():
            raise GmailAuthError(f"OAuth client file not found: {self.credentials_file.name}. Download it from Google Cloud Console "
                                 "(APIs & Services > Credentials > OAuth client ID > Desktop app) and set GMAIL_CREDENTIALS_FILE.")
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            raise GmailError("google-auth-oauthlib is not installed.") from exc
        try:
            flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), SCOPES)
            creds = flow.run_local_server(port=0, prompt="consent")
        except Exception as exc:
            log.error("OAuth flow failed: %s", type(exc).__name__)
            raise GmailAuthError("Gmail authorization was not completed.") from exc
        self._save(creds)
        self._svc = None
        return self.profile_email()

    def disconnect(self) -> None:
        self.token_file.unlink(missing_ok=True)
        self._svc = self._email = None

    def service(self):
        if self._svc is None:
            creds = self._load_creds()
            if creds is None:
                raise GmailAuthError("Gmail is not connected. Use Integrations > Connect Gmail.")
            try:
                from googleapiclient.discovery import build
            except ImportError as exc:
                raise GmailError("google-api-python-client is not installed.") from exc
            self._svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._svc

    def _call(self, request):
        try:
            return request.execute()
        except Exception as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            if status in (401, 403) and "rateLimit" not in str(exc) and "quota" not in str(exc).lower():
                raise GmailAuthError("Gmail rejected the credentials. Reconnect Gmail.") from exc
            if status == 429 or "rateLimitExceeded" in str(exc) or "quota" in str(exc).lower():
                raise GmailQuotaError("Gmail API quota/rate limit reached. Try again later.") from exc
            log.error("Gmail API error: %s", exc)
            raise GmailError("Gmail request failed.") from exc

    # ---------- status ----------
    def profile_email(self) -> str:
        if self._email is None:
            self._email = self._call(self.service().users().getProfile(userId="me")).get("emailAddress", "")
        return self._email

    def status(self) -> dict:
        if not self.credentials_present():
            return {"connected": False, "email": "", "message": f"Missing OAuth client file ({self.credentials_file.name})"}
        try:
            return {"connected": True, "email": self.profile_email(), "message": "Connected"}
        except GmailError as exc:
            return {"connected": False, "email": "", "message": str(exc)}

    # ---------- send / draft ----------
    @staticmethod
    def _raw(mime: MimeMessage) -> str:
        return base64.urlsafe_b64encode(mime.as_bytes()).decode()

    def send(self, mime: MimeMessage, thread_id: str = "") -> dict:
        body = {"raw": self._raw(mime)}
        if thread_id:
            body["threadId"] = thread_id
        res = self._call(self.service().users().messages().send(userId="me", body=body))
        return {"id": res.get("id", ""), "threadId": res.get("threadId", ""), "rfc_message_id": mime["Message-ID"] or ""}

    def create_draft(self, mime: MimeMessage) -> str:
        res = self._call(self.service().users().drafts().create(userId="me", body={"message": {"raw": self._raw(mime)}}))
        return res.get("id", "")

    # ---------- read-only sync ----------
    def list_messages(self, query: str, max_results: int = 50) -> list[dict]:
        res = self._call(self.service().users().messages().list(userId="me", q=query, maxResults=max_results))
        return res.get("messages", [])

    def get_message_meta(self, message_id: str) -> dict:
        m = self._call(self.service().users().messages().get(
            userId="me", id=message_id, format="metadata",
            metadataHeaders=["From", "To", "Subject", "Message-ID", "In-Reply-To", "References", "Date", "Auto-Submitted"]))
        headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        return {"id": m["id"], "threadId": m.get("threadId", ""), "headers": headers, "snippet": m.get("snippet", ""),
                "internalDate": datetime.fromtimestamp(int(m.get("internalDate", "0")) / 1000, UTC).replace(tzinfo=None) if m.get("internalDate") else None,
                "labels": m.get("labelIds", [])}

    def get_thread_message_ids(self, thread_id: str) -> list[str]:
        t = self._call(self.service().users().threads().get(userId="me", id=thread_id, format="minimal"))
        return [m["id"] for m in t.get("messages", [])]
