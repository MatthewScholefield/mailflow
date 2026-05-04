"""Async email sending, receiving, and parsing utilities."""

from mailflow.client import MailClient
from mailflow.models import (
    Attachment,
    EmailAccount,
    EmailAddress,
    IMAPConfig,
    OutboundEmail,
    ParsedEmail,
    SearchCriteria,
    SendResult,
    SMTPConfig,
)
from mailflow.parser import (
    create_reply_body,
    create_reply_subject,
    ensure_utc_datetime,
    normalize_subject,
    parse_email,
    strip_quoted_reply,
)

__all__ = [
    "Attachment",
    "EmailAccount",
    "EmailAddress",
    "IMAPConfig",
    "MailClient",
    "OutboundEmail",
    "ParsedEmail",
    "SMTPConfig",
    "SearchCriteria",
    "SendResult",
    "create_reply_body",
    "create_reply_subject",
    "ensure_utc_datetime",
    "normalize_subject",
    "parse_email",
    "strip_quoted_reply",
]
