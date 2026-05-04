from __future__ import annotations

from dataclasses import dataclass

import pytest

from mailflow import EmailAccount, IMAPConfig, MailClient, OutboundEmail, SearchCriteria, SMTPConfig


@pytest.mark.asyncio
async def test_send_uses_aiosmtplib(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {}

    async def fake_send(message, **kwargs):
        calls["message"] = message
        calls["kwargs"] = kwargs
        return {}, "OK queued"

    monkeypatch.setattr("mailflow.client.aiosmtplib.send", fake_send)
    account = EmailAccount(
        address="me@example.com",
        password="secret",
        smtp=SMTPConfig(hostname="smtp.example.com", port=587, start_tls=True),
        imap=IMAPConfig(hostname="imap.example.com"),
    )

    result = await MailClient(account).send(OutboundEmail(subject="Hi", text="Body", to=["you@example.com"]))

    assert result.response == "OK queued"
    assert calls["kwargs"]["hostname"] == "smtp.example.com"
    assert calls["kwargs"]["start_tls"] is True
    assert calls["kwargs"]["username"] == "me@example.com"
    assert calls["kwargs"]["recipients"] == ["you@example.com"]
    assert calls["message"]["To"] == "you@example.com"


@pytest.mark.asyncio
async def test_fetch_searches_and_parses_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeIMAP()
    monkeypatch.setattr("mailflow.client.aioimaplib.IMAP4_SSL", lambda **_: fake)

    account = EmailAccount(
        address="me@example.com",
        password="secret",
        smtp=SMTPConfig(hostname="smtp.example.com", port=587),
        imap=IMAPConfig(hostname="imap.example.com"),
    )
    client = MailClient(account)

    messages = await client.fetch(SearchCriteria(unseen=True, limit=1))

    assert fake.login_args == ("me@example.com", "secret")
    assert fake.selected == "INBOX"
    assert fake.search_args == ("ALL", "UNSEEN")
    assert messages[0].uid == "42"
    assert messages[0].subject == "Support request"
    assert messages[0].text_clean == "Need help"


@dataclass
class FakeResponse:
    result: str
    lines: list[bytes | str]


class FakeIMAP:
    def __init__(self) -> None:
        self.login_args: tuple[str, str] | None = None
        self.selected: str | None = None
        self.search_args: tuple[str, ...] | None = None

    async def wait_hello_from_server(self) -> None:
        return None

    async def login(self, user: str, password: str) -> FakeResponse:
        self.login_args = (user, password)
        return FakeResponse("OK", [])

    async def select(self, mailbox: str = "INBOX") -> FakeResponse:
        self.selected = mailbox
        return FakeResponse("OK", [])

    async def uid_search(self, *criteria: str) -> FakeResponse:
        self.search_args = criteria
        return FakeResponse("OK", [b"42 99"])

    async def uid(self, command: str, *criteria: str) -> FakeResponse:
        assert command == "fetch"
        assert criteria[0] == "42"
        raw = (
            b"From: Ada <ada@example.com>\r\n"
            b"To: Support <support@example.com>\r\n"
            b"Subject: Support request\r\n"
            b"Date: Mon, 04 May 2026 10:00:00 +0000\r\n"
            b"Message-ID: <m1@example.com>\r\n"
            b"\r\n"
            b"Need help"
        )
        return FakeResponse("OK", [b"1 FETCH (UID 42 FLAGS (\\Seen) BODY[] {150}", raw, b")"])

    async def logout(self) -> FakeResponse:
        return FakeResponse("OK", [])
