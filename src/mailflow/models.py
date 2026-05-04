from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime


OAuthTokenGenerator = Callable[[], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class SMTPConfig:
    hostname: str
    port: int
    use_tls: bool = False
    start_tls: bool | None = None
    timeout: float = 60.0
    validate_certs: bool = True

    @classmethod
    def gmail(cls) -> SMTPConfig:
        return cls(hostname="smtp.gmail.com", port=587, start_tls=True)

    @classmethod
    def gmail_ssl(cls) -> SMTPConfig:
        return cls(hostname="smtp.gmail.com", port=465, use_tls=True, start_tls=False)


@dataclass(frozen=True, slots=True)
class IMAPConfig:
    hostname: str
    port: int = 993
    use_tls: bool = True
    timeout: float = 30.0

    @classmethod
    def gmail(cls) -> IMAPConfig:
        return cls(hostname="imap.gmail.com", port=993, use_tls=True)


@dataclass(frozen=True, slots=True)
class EmailAccount:
    address: str
    password: str | None = None
    smtp: SMTPConfig = field(default_factory=SMTPConfig.gmail)
    imap: IMAPConfig = field(default_factory=IMAPConfig.gmail)
    oauth_token_generator: OAuthTokenGenerator | None = None

    @classmethod
    def gmail(
        cls,
        address: str,
        password: str | None = None,
        *,
        oauth_token_generator: OAuthTokenGenerator | None = None,
        smtp_ssl: bool = False,
    ) -> EmailAccount:
        return cls(
            address=address,
            password=password,
            smtp=SMTPConfig.gmail_ssl() if smtp_ssl else SMTPConfig.gmail(),
            imap=IMAPConfig.gmail(),
            oauth_token_generator=oauth_token_generator,
        )


@dataclass(frozen=True, slots=True)
class EmailAddress:
    email: str
    name: str = ""

    def formatted(self) -> str:
        return f"{self.name} <{self.email}>" if self.name else self.email


@dataclass(frozen=True, slots=True)
class Attachment:
    filename: str
    content_type: str
    content: bytes
    content_id: str | None = None
    disposition: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedEmail:
    subject: str
    normalized_subject: str
    from_address: EmailAddress | None
    to: tuple[EmailAddress, ...]
    cc: tuple[EmailAddress, ...]
    bcc: tuple[EmailAddress, ...]
    reply_to: tuple[EmailAddress, ...]
    message_id: str
    in_reply_to: tuple[str, ...]
    references: tuple[str, ...]
    date: datetime
    text: str
    text_clean: str
    html: str
    attachments: tuple[Attachment, ...]
    raw_headers: dict[str, tuple[str, ...]]
    uid: str | None = None
    flags: tuple[str, ...] = ()
    mailbox: str = "INBOX"


@dataclass(frozen=True, slots=True)
class OutboundEmail:
    subject: str
    text: str
    to: Sequence[str | EmailAddress]
    from_address: str | EmailAddress | None = None
    cc: Sequence[str | EmailAddress] = ()
    bcc: Sequence[str | EmailAddress] = ()
    html: str | None = None
    reply_to: Sequence[str | EmailAddress] = ()
    in_reply_to: str | None = None
    references: Sequence[str] = ()
    attachments: Sequence[Attachment] = ()
    message_id_domain: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchCriteria:
    mailbox: str = "INBOX"
    unseen: bool = False
    since: datetime | None = None
    before: datetime | None = None
    from_address: str | None = None
    subject: str | None = None
    raw: Sequence[str] = ()
    limit: int | None = None


@dataclass(frozen=True, slots=True)
class SendResult:
    message_id: str
    response: str
    errors: dict[str, object]
