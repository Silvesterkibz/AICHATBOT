"""
routes/public.py - addresses that visitors can use WITHOUT signing in.

    POST /api/public/chat       ask the chatbot a question
    POST /api/public/tickets    send a request to the support team (creates a ticket)
"""

import json
import secrets

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import config
from app.database import get_connection, now
from app.emails import send_ticket_received
from app.rag.answer import answer_question
from app.rate_limit import allow, client_ip, hashed
from app.security import same_site_only, valid_email

router = APIRouter(prefix="/api/public", tags=["public (no login)"], dependencies=[Depends(same_site_only)])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatQuestion(BaseModel):
    message: str = Field(max_length=1000)
    # The conversation so far (only the last 6 messages are used).
    history: list[ChatMessage] = Field(default=[], max_length=50)


class NewTicket(BaseModel):
    name: str = Field(max_length=100)
    email: str = Field(max_length=254)
    phone: str = Field(default="", max_length=40)
    message: str = Field(max_length=3000)
    # The chat the visitor had before asking for help (optional, max 20 messages).
    chat_transcript: list[ChatMessage] = Field(default=[], max_length=20)


# Easy-to-read characters for ticket references (no 0/O, 1/I).
_REFERENCE_CHARACTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _new_reference(connection) -> str:
    """A short unique code the visitor can quote, e.g. IIM-7K3Q9A."""
    while True:
        reference = "IIM-" + "".join(secrets.choice(_REFERENCE_CHARACTERS) for _ in range(6))
        if not connection.execute("SELECT 1 FROM tickets WHERE reference = ?", (reference,)).fetchone():
            return reference


@router.post("/chat")
def chat(body: ChatQuestion, request: Request):
    question = body.message.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Please type a question.")

    # One limit per visitor address (no limit for the whole website - see config.py).
    # The message still helps: it gives the contact email, and the chat opens the request form.
    if not allow(f"chat-ip:{hashed(client_ip(request))}", config.CHATS_PER_IP_PER_HOUR, 60):
        raise HTTPException(
            status_code=429,
            detail=(f"You've asked a lot of questions in a short time. You can still email our team at "
                    f"{config.PUBLIC_CONTACT_EMAIL}, or leave a request below and we'll reply by email."),
        )

    history = [m.model_dump() for m in body.history[-6:]]
    result = answer_question(question, history)

    # Remember the question, so admins can see what the bot could not answer.
    sources = [{"title": c["title"], "source": c["source"]} for c in result["used"]]
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO chat_logs (question, answer, answered, sources, created_at) VALUES (?, ?, ?, ?, ?)",
            (question, result["answer"], 0 if result["needs_handoff"] else 1, json.dumps(sources), now()),
        )

    # Contact answers also offer the request form ("Or you can leave a request below").
    # The contact topic is the one imported from knowledge/contact.md (its short name is "contact").
    best = result["used"][0]["id"] if result["used"] else ""
    offer_request = not result["needs_handoff"] and best.rsplit("-", 1)[0] in config.CONTACT_TOPICS

    return {"answer": result["answer"], "needs_handoff": result["needs_handoff"],
            "offer_request": offer_request, "sources": sources}


@router.post("/tickets", status_code=201)
def create_ticket(body: NewTicket, request: Request, background: BackgroundTasks):
    name = body.name.strip()
    email = body.email.strip().lower()
    message = body.message.strip()

    if not name or not message:
        raise HTTPException(status_code=400, detail="Please enter your name and your request.")
    if not valid_email(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    # Limits, checked one by one. A visitor who is over a limit gets a polite "try later".
    too_many = HTTPException(status_code=429, detail="Too many requests. Please try again later.")
    if not allow(f"ticket-ip:{hashed(client_ip(request))}", config.TICKETS_PER_IP_PER_HOUR, 60):
        raise too_many
    if not allow(f"ticket-email:{hashed(email)}", config.TICKETS_PER_EMAIL_PER_DAY, 24 * 60):
        raise too_many
    if not allow("ticket-total", config.TICKETS_PER_DAY_TOTAL, 24 * 60):
        raise too_many

    transcript = json.dumps([m.model_dump() for m in body.chat_transcript])
    with get_connection() as connection:
        reference = _new_reference(connection)
        cursor = connection.execute(
            "INSERT INTO tickets (reference, customer_name, customer_email, customer_phone, message, "
            "chat_transcript, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (reference, name, email, body.phone.strip(), message, transcript, now(), now()),
        )
        # History: user_id is empty (NULL) because a visitor, not a staff member, did this.
        connection.execute(
            "INSERT INTO ticket_history (ticket_id, user_id, action, details, created_at) "
            "VALUES (?, NULL, 'created', 'Request sent from the website', ?)",
            (cursor.lastrowid, now()),
        )
        ticket_id = cursor.lastrowid
        # Both inserts are saved together when this `with` block ends (or neither is).

    # Send the confirmation email AFTER replying, so the visitor does not wait for it.
    background.add_task(send_ticket_received, ticket_id)
    return {"reference": reference, "message": "Thank you. Our team will contact you by email."}
