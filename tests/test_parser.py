from datetime import UTC, datetime
from email.message import EmailMessage

from mailflow import (
    Attachment,
    EmailAddress,
    OutboundEmail,
    create_reply_body,
    create_reply_subject,
    normalize_subject,
    parse_email,
)
from mailflow.parser import build_email_message, envelope_recipients


def test_normalize_subject_removes_common_prefixes() -> None:
    assert normalize_subject(" Re: RE : Fwd:  Billing problem ") == "Billing problem"


def test_create_reply_subject_does_not_double_prefix() -> None:
    assert create_reply_subject("Question") == "Re: Question"
    assert create_reply_subject("RE : Question") == "RE : Question"


def test_parse_email_extracts_clean_text_and_utc_timestamp() -> None:
    message = EmailMessage()
    message["From"] = "Ada <ada@example.com>"
    message["To"] = "Support <support@example.com>"
    message["Subject"] = "Re: Export failed"
    message["Message-ID"] = "<m1@example.com>"
    message["In-Reply-To"] = "<m0@example.com>"
    message["References"] = "<m0@example.com> <root@example.com>"
    message["Date"] = "Mon, 04 May 2026 10:00:00 +0800"
    message.set_content("New reply\n\nOn May 3, 2026, Support wrote:\n> old text")

    parsed = parse_email(message.as_bytes(), uid="123", flags=(r"\Seen",))

    assert parsed.uid == "123"
    assert parsed.subject == "Re: Export failed"
    assert parsed.normalized_subject == "Export failed"
    assert parsed.from_address == EmailAddress(email="ada@example.com", name="Ada")
    assert parsed.message_id == "<m1@example.com>"
    assert parsed.in_reply_to == ("<m0@example.com>",)
    assert parsed.references == ("<m0@example.com>", "<root@example.com>")
    assert parsed.date == datetime(2026, 5, 4, 2, 0, tzinfo=UTC)
    assert parsed.text_clean == "New reply"
    assert parsed.flags == (r"\Seen",)


def test_parse_email_html_fallback_and_attachment() -> None:
    message = EmailMessage()
    message["From"] = "sender@example.com"
    message["To"] = "recipient@example.com"
    message["Subject"] = "HTML only"
    message["Date"] = "Mon, 04 May 2026 10:00:00 +0000"
    message.set_content("<p>Hello <b>there</b></p>", subtype="html")
    message.add_attachment(b"abc", maintype="text", subtype="plain", filename="note.txt")

    parsed = parse_email(message.as_bytes())

    assert "Hello" in parsed.text
    assert parsed.attachments[0].filename == "note.txt"
    assert parsed.attachments[0].content == b"abc"


def test_build_email_message_headers_and_envelope() -> None:
    outbound = OutboundEmail(
        subject="Hello\nbad",
        text="Plain",
        html="<p>Plain</p>",
        to=[EmailAddress(email="to@example.com", name="To")],
        cc=["cc@example.com"],
        bcc=["bcc@example.com"],
        in_reply_to="<old@example.com>",
        references=["<root@example.com>"],
        attachments=[Attachment(filename="a.txt", content_type="text/plain", content=b"a")],
        message_id_domain="example.com",
    )

    message = build_email_message(outbound, default_from="me@example.com")

    assert message["Subject"] == "Hello bad"
    assert message["In-Reply-To"] == "<old@example.com>"
    assert message["References"] == "<root@example.com>"
    assert message["Message-ID"].endswith("@example.com>")
    assert envelope_recipients(outbound) == ["to@example.com", "cc@example.com", "bcc@example.com"]


def test_create_reply_body_quotes_original() -> None:
    parsed = parse_email(
        b"From: Ada <ada@example.com>\r\n"
        b"To: support@example.com\r\n"
        b"Subject: Hi\r\n"
        b"Date: Mon, 04 May 2026 10:00:00 +0000\r\n"
        b"\r\n"
        b"Line 1\r\nLine 2"
    )

    body = create_reply_body("Answer", parsed)

    assert "Answer" in body
    assert "On May 04, 2026" in body
    assert "> Line 1" in body
    assert "> Line 2" in body
