from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import aiosmtplib
from aioimaplib import aioimaplib

from mailflow.models import EmailAccount, OutboundEmail, ParsedEmail, SearchCriteria, SendResult
from mailflow.parser import (
    build_email_message,
    create_reply_body,
    create_reply_subject,
    envelope_recipients,
    parse_email,
)

_FETCH_FLAGS_RE = re.compile(rb"\bFLAGS \((?P<flags>[^)]*)\)")


class MailClient:
    def __init__(self, account: EmailAccount):
        self.account = account
        self._imap: Any | None = None
        self._selected_mailbox: str | None = None

    async def __aenter__(self) -> MailClient:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._imap is not None:
            await self._imap.logout()
            self._imap = None
            self._selected_mailbox = None

    async def send(self, outbound: OutboundEmail) -> SendResult:
        message = build_email_message(outbound, default_from=self.account.address)
        errors, response = await aiosmtplib.send(
            message,
            sender=self.account.address,
            recipients=envelope_recipients(outbound),
            hostname=self.account.smtp.hostname,
            port=self.account.smtp.port,
            username=self.account.address,
            password=self.account.password,
            oauth_token_generator=self.account.oauth_token_generator,
            timeout=self.account.smtp.timeout,
            use_tls=self.account.smtp.use_tls,
            start_tls=self.account.smtp.start_tls,
            validate_certs=self.account.smtp.validate_certs,
        )
        return SendResult(message_id=message["Message-ID"], response=response, errors=dict(errors))

    async def reply(
        self,
        original: ParsedEmail,
        text: str,
        *,
        to: list[str] | None = None,
        html: str | None = None,
        message_id_domain: str | None = None,
    ) -> SendResult:
        fallback = [original.from_address.email] if original.from_address else []
        recipients = to or [address.email for address in original.reply_to] or fallback
        references = [*original.references]
        if original.message_id and original.message_id not in references:
            references.append(original.message_id)
        return await self.send(
            OutboundEmail(
                subject=create_reply_subject(original.subject),
                text=create_reply_body(text, original),
                html=html,
                to=recipients,
                in_reply_to=original.message_id or None,
                references=references,
                message_id_domain=message_id_domain,
            )
        )

    async def fetch(self, criteria: SearchCriteria | None = None) -> list[ParsedEmail]:
        criteria = criteria or SearchCriteria()
        imap = await self._ensure_imap(criteria.mailbox)
        response = await imap.uid_search(*_search_terms(criteria))
        if response.result != "OK":
            raise RuntimeError(f"IMAP search failed: {response.result} {response.lines!r}")
        uids = _uids_from_search(response.lines)
        if criteria.limit is not None:
            uids = uids[: criteria.limit]

        messages: list[ParsedEmail] = []
        for uid in uids:
            fetched = await imap.uid("fetch", uid, "(UID FLAGS BODY.PEEK[])")
            if fetched.result != "OK":
                raise RuntimeError(f"IMAP fetch failed for UID {uid}: {fetched.result} {fetched.lines!r}")
            messages.append(
                parse_email(
                    _message_bytes_from_fetch(fetched.lines),
                    uid=uid,
                    flags=_flags_from_fetch(fetched.lines),
                    mailbox=criteria.mailbox,
                )
            )
        return messages

    async def mark_seen(self, uid: str, *, seen: bool = True, mailbox: str = "INBOX") -> None:
        imap = await self._ensure_imap(mailbox)
        op = "+FLAGS.SILENT" if seen else "-FLAGS.SILENT"
        response = await imap.uid("store", uid, op, r"(\Seen)")
        if response.result != "OK":
            raise RuntimeError(f"IMAP store failed for UID {uid}: {response.result} {response.lines!r}")

    async def move(self, uid: str, destination: str, *, mailbox: str = "INBOX") -> None:
        imap = await self._ensure_imap(mailbox)
        response = await imap.uid("move", uid, destination)
        if response.result == "OK":
            return
        copy_response = await imap.uid("copy", uid, destination)
        if copy_response.result != "OK":
            raise RuntimeError(f"IMAP move/copy failed for UID {uid}: {copy_response.result} {copy_response.lines!r}")
        await self.mark_deleted(uid, mailbox=mailbox)
        await imap.expunge()

    async def mark_deleted(self, uid: str, *, mailbox: str = "INBOX") -> None:
        imap = await self._ensure_imap(mailbox)
        response = await imap.uid("store", uid, "+FLAGS.SILENT", r"(\Deleted)")
        if response.result != "OK":
            raise RuntimeError(f"IMAP delete flag failed for UID {uid}: {response.result} {response.lines!r}")

    async def add_gmail_label(self, uid: str, label: str, *, mailbox: str = "INBOX") -> None:
        imap = await self._ensure_imap(mailbox)
        response = await imap.uid("store", uid, "+X-GM-LABELS", _quote_imap_atom(label))
        if response.result != "OK":
            raise RuntimeError(f"Gmail label add failed for UID {uid}: {response.result} {response.lines!r}")

    async def remove_gmail_label(self, uid: str, label: str, *, mailbox: str = "INBOX") -> None:
        imap = await self._ensure_imap(mailbox)
        response = await imap.uid("store", uid, "-X-GM-LABELS", _quote_imap_atom(label))
        if response.result != "OK":
            raise RuntimeError(f"Gmail label remove failed for UID {uid}: {response.result} {response.lines!r}")

    async def _ensure_imap(self, mailbox: str) -> Any:
        if self._imap is None:
            if not self.account.imap.use_tls:
                raise NotImplementedError("Only TLS IMAP connections are currently supported")
            self._imap = aioimaplib.IMAP4_SSL(
                host=self.account.imap.hostname,
                port=self.account.imap.port,
                timeout=self.account.imap.timeout,
            )
            await self._imap.wait_hello_from_server()
            if self.account.oauth_token_generator is not None:
                raise NotImplementedError("IMAP OAuth is not implemented yet")
            if self.account.password is None:
                raise ValueError("Password is required for basic IMAP authentication")
            login_response = await self._imap.login(self.account.address, self.account.password)
            if login_response.result != "OK":
                raise RuntimeError(f"IMAP login failed: {login_response.result} {login_response.lines!r}")

        if self._selected_mailbox != mailbox:
            select_response = await self._imap.select(mailbox)
            if select_response.result != "OK":
                raise RuntimeError(f"IMAP select failed for {mailbox}: {select_response.result} {select_response.lines!r}")
            self._selected_mailbox = mailbox
        return self._imap


def _search_terms(criteria: SearchCriteria) -> list[str]:
    if criteria.raw:
        return list(criteria.raw)
    terms = ["ALL"]
    if criteria.unseen:
        terms.append("UNSEEN")
    if criteria.since:
        terms.extend(["SINCE", _imap_date(criteria.since)])
    if criteria.before:
        terms.extend(["BEFORE", _imap_date(criteria.before)])
    if criteria.from_address:
        terms.extend(["FROM", _quote_imap_atom(criteria.from_address)])
    if criteria.subject:
        terms.extend(["SUBJECT", _quote_imap_atom(criteria.subject)])
    return terms


def _uids_from_search(lines: list[bytes | str]) -> list[str]:
    if not lines:
        return []
    first = lines[0].decode() if isinstance(lines[0], bytes) else lines[0]
    return [uid for uid in first.split() if uid]


def _message_bytes_from_fetch(lines: list[bytes | str]) -> bytes:
    candidates = [line for line in lines if isinstance(line, bytes) and b"\r\n" in line and b":" in line]
    if not candidates:
        raise RuntimeError(f"Could not locate RFC822 message bytes in fetch response: {lines!r}")
    return max(candidates, key=len)


def _flags_from_fetch(lines: list[bytes | str]) -> tuple[str, ...]:
    for line in lines:
        if not isinstance(line, bytes):
            continue
        match = _FETCH_FLAGS_RE.search(line)
        if match:
            return tuple(flag.decode() for flag in match.group("flags").split())
    return ()


def _imap_date(value: datetime) -> str:
    return value.strftime("%d-%b-%Y")


def _quote_imap_atom(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
