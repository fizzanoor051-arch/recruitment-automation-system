import base64
from unittest import mock

from integrations.gmail_client import (
    GmailAuthError,
    GmailClient,
    GmailError,
    GmailQuotaError,
    build_mime,
)


def _client(svc):
    g = GmailClient(credentials_file="nonexistent.json", token_file="nonexistent_token.json")
    g._svc = svc
    return g


def _svc():
    return mock.MagicMock()


def test_send_includes_thread_id_and_returns_ids():
    svc = _svc()
    svc.users.return_value.messages.return_value.send.return_value.execute.return_value = {"id": "m1", "threadId": "t1"}
    g = _client(svc)
    mime = build_mime("rec@x.com", "Re: Hi", "Body", "me@gmail.com", in_reply_to="<o@id>")
    res = g.send(mime, thread_id="t1")
    body = svc.users.return_value.messages.return_value.send.call_args.kwargs["body"]
    assert body["threadId"] == "t1" and b"In-Reply-To: <o@id>" in base64.urlsafe_b64decode(body["raw"])
    assert res["id"] == "m1" and res["threadId"] == "t1" and res["rfc_message_id"].startswith("<")


def _http_error(status, text="boom"):
    exc = Exception(text)
    exc.resp = mock.Mock(status=status)
    return exc


def test_error_mapping_quota_auth_generic():
    for status, text, expected in [(429, "rateLimitExceeded", GmailQuotaError), (401, "invalid", GmailAuthError), (500, "server", GmailError)]:
        svc = _svc()
        svc.users.return_value.messages.return_value.send.return_value.execute.side_effect = _http_error(status, text)
        try:
            _client(svc).send(build_mime("a@b.com", "s", "b"))
            assert False
        except expected:
            pass


def test_message_meta_parsing_and_draft():
    svc = _svc()
    svc.users.return_value.messages.return_value.get.return_value.execute.return_value = {
        "id": "m9", "threadId": "t9", "snippet": "hello", "internalDate": "1700000000000",
        "payload": {"headers": [{"name": "From", "value": "Sam <sam@acme.com>"}, {"name": "Subject", "value": "Re: X"}]}}
    svc.users.return_value.drafts.return_value.create.return_value.execute.return_value = {"id": "d1"}
    g = _client(svc)
    meta = g.get_message_meta("m9")
    assert meta["headers"]["from"].startswith("Sam") and meta["threadId"] == "t9" and meta["internalDate"].year == 2023
    assert g.create_draft(build_mime("a@b.com", "s", "b")) == "d1"


def test_status_without_credentials_file_is_clear():
    g = GmailClient(credentials_file="definitely_missing.json", token_file="missing_token.json")
    st = g.status()
    assert st["connected"] is False and "Missing OAuth client file" in st["message"]
    try:
        g.connect()
        assert False
    except GmailAuthError as exc:
        assert "credentials" in str(exc).lower() or "OAuth" in str(exc)
