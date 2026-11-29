"""
emails.py - emails to customers, sent through Resend (https://resend.com).

Three emails:
  - "We received your request"  (when a ticket is created)
  - "Your request is resolved"  (when a ticket's status becomes Resolved)
  - A reply written by a staff member (from the ticket window)

Safety rule: the emails never contain text the VISITOR typed (not even their name). Anyone can type any email address into the public form, so copying their text
into the email would let strangers send any message from our address.

Every email result (sent / failed / not set up) is written to the ticket history,
so staff can see it.
"""

import json
import urllib.request

from app import config
from app.database import get_connection, now


def send_email(to: str, subject: str, text: str) -> str:
    """Send one plain-text email. Returns 'sent', 'failed' or 'not set up'."""
    if not config.RESEND_API_KEY or not config.EMAIL_FROM:
        return "not set up"

    message = {"from": config.EMAIL_FROM, "to": [to], "subject": subject, "text": text}
    if config.EMAIL_REPLY_TO:
        message["reply_to"] = config.EMAIL_REPLY_TO

    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(message).encode(),
        headers={
            "Authorization": f"Bearer {config.RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "IIM-Chatbot/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return "sent" if 200 <= response.status < 300 else "failed"
    except Exception as error:
        print(f"[email] could not send: {type(error).__name__}")   # never print the API key or address
        return "failed"


def _ticket(ticket_id: int):
    with get_connection() as connection:
        return connection.execute(
            "SELECT reference, customer_email FROM tickets WHERE id = ?", (ticket_id,)
        ).fetchone()


def _note_in_history(ticket_id: int, what: str, result: str) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO ticket_history (ticket_id, user_id, action, details, created_at) "
            "VALUES (?, NULL, 'email', ?, ?)",
            (ticket_id, f"{what}: {result}", now()),
        )


def _reply_line() -> str:
    if config.EMAIL_REPLY_TO:
        return "You can reply to this email. Please keep the reference in your reply."
    return "Please quote this reference if you contact us."


def send_ticket_received(ticket_id: int) -> None:
    ticket = _ticket(ticket_id)
    if ticket is None:
        return
    result = send_email(
        ticket["customer_email"],
        f"{ticket['reference']}: we received your request",
        "Hello,\n\n"
        "Thank you for contacting IIM Australia. We have received your request and our team will review it.\n\n"
        f"Reference: {ticket['reference']}\n\n"
        f"{_reply_line()}\n\n"
        "If you did not send this request, you can ignore this email.\n\n"
        "IIM Australia support team",
    )
    _note_in_history(ticket_id, "Confirmation email", result)


def send_ticket_resolved(ticket_id: int) -> None:
    ticket = _ticket(ticket_id)
    if ticket is None:
        return
    result = send_email(
        ticket["customer_email"],
        f"{ticket['reference']}: your request has been resolved",
        "Hello,\n\n"
        "Your request to IIM Australia has been marked as resolved.\n\n"
        f"Reference: {ticket['reference']}\n\n"
        "If you still need help, reply to this email or send a new request and include your reference.\n\n"
        "IIM Australia support team",
    )
    _note_in_history(ticket_id, "Resolved email", result)


def send_staff_reply(ticket_id: int, text: str) -> str:
    """Email a staff member's reply to the customer. Returns 'sent', 'failed' or 'not set up'.

    The text is written by our own staff, so it is safe to include.
    """
    ticket = _ticket(ticket_id)
    if ticket is None:
        return "failed"
    return send_email(
        ticket["customer_email"],
        f"{ticket['reference']}: reply from IIM Australia",
        "Hello,\n\n"
        f"{text}\n\n"
        f"Reference: {ticket['reference']}\n"
        f"{_reply_line()}\n\n"
        "IIM Australia support team",
    )
