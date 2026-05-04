from __future__ import annotations

import re
from datetime import UTC, datetime
from email import policy
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import format_datetime, getaddresses, make_msgid, parsedate_to_datetime
from html import unescape

from email_reply_parser import EmailReplyParser

from mailflow.models import Attachment, EmailAddress, OutboundEmail, ParsedEmail

_REPLY_PREFIX_RE = re.compile(r"^\s*((?:re|fw|fwd)\s*:\s*)+", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def normalize_subject(subject: str) -> str:
    """Remove common reply/forward prefixes and normalize whitespace."""
    return re.sub(r"\s+", " ", _REPLY_PREFIX_RE.sub("", subject or "")).strip()


def create_reply_subject(subject: str) -> str:
    subject = re.sub(r"[\r\n]+", " ", subject or "").strip()
    return subject if subject.lower().replace(" ", "").startswith("re:") else f"Re: {subject}"


def ensure_utc_datetime(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def strip_quoted_reply(text: str) -> str:
    return EmailReplyParser.parse_reply(text or "").strip()


def create_reply_body(reply_text: str, original: ParsedEmail) -> str:
    timestamp = ensure_utc_datetime(original.date)
    formatted_time = timestamp.strftime("%b %d, %Y, %I:%M %p %z")
    sender = original.from_address.formatted() if original.from_address else "Unknown"
    quoted_body = "\n".join(f"> {line}" for line in original.text.splitlines())
    return f"{reply_text}\n\nOn {formatted_time}, {sender} wrote:\n{quoted_body}"


def parse_email(
    raw: bytes | Message,
    *,
    uid: str | None = None,
    flags: tuple[str, ...] = (),
    mailbox: str = "INBOX",
) -> ParsedEmail:
    message = BytesParser(policy=policy.default).parsebytes(raw) if isinstance(raw, bytes) else raw
    subject = _decode_header(message.get("subject", ""))
    text = _plain_text(message)
    html = _html_text(message)
    if not text and html:
        text = _html_to_text(html)

    return ParsedEmail(
        subject=subject,
        normalized_subject=normalize_subject(subject),
        from_address=_first_address(message.get("from")),
        to=_addresses(message.get_all("to", [])),
        cc=_addresses(message.get_all("cc", [])),
        bcc=_addresses(message.get_all("bcc", [])),
        reply_to=_addresses(message.get_all("reply-to", [])),
        message_id=_clean_msg_id(message.get("message-id", "")),
        in_reply_to=_message_id_list(message.get_all("in-reply-to", [])),
        references=_message_id_list(message.get_all("references", [])),
        date=_parse_date(message.get("date")),
        text=text,
        text_clean=strip_quoted_reply(text),
        html=html,
        attachments=tuple(_attachments(message)),
        raw_headers={key.lower(): tuple(message.get_all(key, [])) for key in message.keys()},
        uid=uid,
        flags=flags,
        mailbox=mailbox,
    )


def build_email_message(outbound: OutboundEmail, *, default_from: str) -> EmailMessage:
    message = EmailMessage()
    sender = _format_address(outbound.from_address or default_from)
    recipients = [_format_address(address) for address in outbound.to]
    cc = [_format_address(address) for address in outbound.cc]
    reply_to = [_format_address(address) for address in outbound.reply_to]

    message["From"] = sender
    message["To"] = ", ".join(recipients)
    if cc:
        message["Cc"] = ", ".join(cc)
    if reply_to:
        message["Reply-To"] = ", ".join(reply_to)
    message["Subject"] = re.sub(r"[\r\n]+", " ", outbound.subject).strip()
    message["Message-ID"] = make_msgid(domain=outbound.message_id_domain)
    message["Date"] = format_datetime(datetime.now(UTC))
    if outbound.in_reply_to:
        message["In-Reply-To"] = outbound.in_reply_to.strip()
    references = tuple(ref.strip() for ref in outbound.references if ref.strip())
    if references:
        message["References"] = " ".join(references)
    for key, value in outbound.headers.items():
        message[key] = re.sub(r"[\r\n]+", " ", value).strip()

    message.set_content(outbound.text)
    if outbound.html:
        message.add_alternative(outbound.html, subtype="html")
    for attachment in outbound.attachments:
        maintype, _, subtype = attachment.content_type.partition("/")
        message.add_attachment(
            attachment.content,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=attachment.filename,
            cid=attachment.content_id,
            disposition=attachment.disposition or "attachment",
        )
    return message


def envelope_recipients(outbound: OutboundEmail) -> list[str]:
    recipients = [*outbound.to, *outbound.cc, *outbound.bcc]
    return [_email_only(address) for address in recipients]


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    return str(make_header(decode_header(value)))


def _addresses(values: list[str] | tuple[str, ...]) -> tuple[EmailAddress, ...]:
    return tuple(EmailAddress(email=email, name=name or "") for name, email in getaddresses(values) if email)


def _first_address(value: str | None) -> EmailAddress | None:
    addresses = _addresses([value] if value else [])
    return addresses[0] if addresses else None


def _clean_msg_id(value: str | None) -> str:
    return (value or "").strip()


def _message_id_list(values: list[str]) -> tuple[str, ...]:
    ids: list[str] = []
    for value in values:
        ids.extend(part.strip() for part in value.split() if part.strip())
    return tuple(ids)


def _parse_date(value: str | None) -> datetime:
    if not value:
        return ensure_utc_datetime(None)
    try:
        return ensure_utc_datetime(parsedate_to_datetime(value))
    except (TypeError, ValueError):
        return ensure_utc_datetime(None)


def _plain_text(message: Message) -> str:
    body = message.get_body(preferencelist=("plain",)) if isinstance(message, EmailMessage) else None
    if body is not None:
        return body.get_content()
    if not message.is_multipart() and message.get_content_type() == "text/plain":
        return _decode_payload(message.get_payload(decode=True), message.get_content_charset())
    for part in message.walk():
        if part.get_content_disposition() == "attachment":
            continue
        if part.get_content_type() == "text/plain":
            return _decode_payload(part.get_payload(decode=True), part.get_content_charset())
    return ""


def _html_text(message: Message) -> str:
    body = message.get_body(preferencelist=("html",)) if isinstance(message, EmailMessage) else None
    if body is not None:
        return body.get_content()
    for part in message.walk():
        if part.get_content_disposition() == "attachment":
            continue
        if part.get_content_type() == "text/html":
            return _decode_payload(part.get_payload(decode=True), part.get_content_charset())
    return ""


def _attachments(message: Message) -> list[Attachment]:
    attachments: list[Attachment] = []
    for part in message.walk():
        if part.get_content_disposition() != "attachment":
            continue
        filename = part.get_filename() or "attachment"
        attachments.append(
            Attachment(
                filename=_decode_header(filename),
                content_type=part.get_content_type(),
                content=part.get_payload(decode=True) or b"",
                content_id=part.get("content-id"),
                disposition=part.get_content_disposition(),
            )
        )
    return attachments


def _decode_payload(payload: bytes | None, charset: str | None) -> str:
    if payload is None:
        return ""
    return payload.decode(charset or "utf-8", errors="replace")


def _html_to_text(html: str) -> str:
    return unescape(_HTML_TAG_RE.sub(" ", html)).strip()


def _format_address(address: str | EmailAddress) -> str:
    return address.formatted() if isinstance(address, EmailAddress) else address


def _email_only(address: str | EmailAddress) -> str:
    if isinstance(address, EmailAddress):
        return address.email
    parsed = _first_address(address)
    return parsed.email if parsed else address
