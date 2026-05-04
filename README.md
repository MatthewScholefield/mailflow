# mailflow

Async email sending, receiving, and parsing for Python applications.

`mailflow` provides a small provider-neutral wrapper around SMTP and IMAP:

- SMTP sending through `aiosmtplib`
- IMAP receiving through `aioimaplib`
- Gmail presets so callers do not need to remember hosts and ports
- MIME parsing into ergonomic dataclasses
- Reply helpers for `Re:` subjects, quoted bodies, `In-Reply-To`, and `References`

```python
from mailflow import EmailAccount, MailClient, OutboundEmail, SearchCriteria


async def main() -> None:
    account = EmailAccount.gmail("support@example.com", password="app-password")

    async with MailClient(account) as client:
        messages = await client.fetch(SearchCriteria(unseen=True, limit=10))
        for message in messages:
            await client.reply(message, "Thanks, we are looking into this.")

        await client.send(
            OutboundEmail(
                subject="Welcome",
                text="Thanks for contacting support.",
                to=["customer@example.com"],
            )
        )
```
