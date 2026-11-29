"""
routes/tickets.py - tickets for signed-in staff.

Who can do what:
  - Admin:   see all tickets, assign them to anyone, change status and priority, add notes.
  - Support: see THEIR tickets and the UNASSIGNED queue, take an unassigned ticket,
             change the status of their own tickets, add notes to their own tickets.

    GET   /api/tickets                 list tickets
    GET   /api/tickets/summary         small numbers for the automatic refresh
    GET   /api/tickets/{id}            one ticket with its history
    POST  /api/tickets/{id}/take       assign an unassigned ticket to yourself
    POST  /api/tickets/{id}/release    give your ticket back to the unassigned queue
    PATCH /api/tickets/{id}            change status / priority / assigned person
    POST  /api/tickets/{id}/notes      add an internal note
    POST  /api/tickets/{id}/reply      email a reply to the customer
"""

import json
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from app import config
from app.database import get_connection, now
from app.emails import send_staff_reply, send_ticket_resolved
from app.security import current_user, current_user_quiet, same_site_only

router = APIRouter(prefix="/api/tickets", tags=["tickets (staff)"], dependencies=[Depends(same_site_only)])

Status = Literal["Open", "In progress", "Resolved"]
Priority = Literal["Low", "Normal", "High"]


class TicketChanges(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    assigned_to: int | None = None     # a user id, or null to unassign (admin only)


class NewNote(BaseModel):
    text: str = Field(min_length=1, max_length=3000)


class NewReply(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_ticket(connection, ticket_id: int):
    ticket = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return ticket


def _can_view(user: dict, ticket) -> bool:
    return user["role"] == "admin" or ticket["assigned_to"] in (None, user["id"])


def _can_edit(user: dict, ticket) -> bool:
    return user["role"] == "admin" or ticket["assigned_to"] == user["id"]


def _add_history(connection, ticket_id: int, user_id: int, action: str, details: str) -> None:
    connection.execute(
        "INSERT INTO ticket_history (ticket_id, user_id, action, details, created_at) VALUES (?, ?, ?, ?, ?)",
        (ticket_id, user_id, action, details, now()),
    )


def _summary(row) -> dict:
    """The fields shown in the ticket list."""
    return {
        "id": row["id"],
        "reference": row["reference"],
        "customer_name": row["customer_name"],
        "customer_email": row["customer_email"],
        "subject": row["message"][:80],           # first 80 characters as a preview
        "status": row["status"],
        "priority": row["priority"],
        "assigned_to": row["assigned_to"],
        "assigned_name": row["assigned_name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        # The result of the latest email to the customer, e.g. "Confirmation email: failed".
        "last_email": row["last_email"],
    }


# ---------------------------------------------------------------------------
# Addresses
# ---------------------------------------------------------------------------

@router.get("")
def list_tickets(
    status: Status | None = None,
    view: Literal["all", "mine", "unassigned"] = "all",
    user: dict = Depends(current_user),
):
    """List tickets. ?status=Open and ?view=mine|unassigned narrow the list."""
    sql = ("SELECT t.*, u.name AS assigned_name, "
           "  (SELECT h.details FROM ticket_history h WHERE h.ticket_id = t.id AND h.action = 'email' "
           "   ORDER BY h.id DESC LIMIT 1) AS last_email "
           "FROM tickets t LEFT JOIN users u ON u.id = t.assigned_to WHERE 1 = 1")
    params: list = []

    # Support staff only ever see their own tickets plus the unassigned queue.
    if user["role"] != "admin":
        sql += " AND (t.assigned_to = ? OR t.assigned_to IS NULL)"
        params.append(user["id"])

    if view == "mine":
        sql += " AND t.assigned_to = ?"
        params.append(user["id"])
    elif view == "unassigned":
        sql += " AND t.assigned_to IS NULL"

    if status:
        sql += " AND t.status = ?"
        params.append(status)

    # High priority first, then newest first.
    sql += " ORDER BY CASE t.priority WHEN 'High' THEN 0 WHEN 'Normal' THEN 1 ELSE 2 END, t.created_at DESC"

    with get_connection() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [_summary(row) for row in rows]


@router.get("/summary")
def ticket_summary(user: dict = Depends(current_user_quiet)):
    """For the dashboard's automatic refresh every minute.

    Uses current_user_quiet, so this check does NOT count as activity:
    an unattended dashboard still signs out after 15 minutes.
    """
    scope, params = "", []
    if user["role"] != "admin":
        scope, params = " AND (assigned_to = ? OR assigned_to IS NULL)", [user["id"]]
    with get_connection() as connection:
        row = connection.execute(
            "SELECT SUM(status <> 'Resolved') AS not_resolved, MAX(id) AS newest_id "
            f"FROM tickets WHERE 1 = 1{scope}", params
        ).fetchone()
    return {"not_resolved": row["not_resolved"] or 0, "newest_id": row["newest_id"] or 0}


@router.get("/{ticket_id}")
def get_ticket(ticket_id: int, user: dict = Depends(current_user)):
    with get_connection() as connection:
        ticket = _load_ticket(connection, ticket_id)
        if not _can_view(user, ticket):
            raise HTTPException(status_code=404, detail="Ticket not found.")
        assigned = connection.execute("SELECT name FROM users WHERE id = ?", (ticket["assigned_to"],)).fetchone()
        history = connection.execute(
            "SELECT h.action, h.details, h.created_at, "
            "       COALESCE(u.name, CASE WHEN h.action = 'email' THEN 'System' ELSE 'Website visitor' END) AS by_name "
            "FROM ticket_history h LEFT JOIN users u ON u.id = h.user_id "
            "WHERE h.ticket_id = ? ORDER BY h.id",
            (ticket_id,),
        ).fetchall()
        # Other requests from the same customer (only ones this user is allowed to see).
        others_sql = ("SELECT id, reference, status, created_at FROM tickets "
                      "WHERE customer_email = ? AND id <> ?")
        others_params: list = [ticket["customer_email"], ticket_id]
        if user["role"] != "admin":
            others_sql += " AND (assigned_to = ? OR assigned_to IS NULL)"
            others_params.append(user["id"])
        others = connection.execute(others_sql + " ORDER BY id DESC LIMIT 10", others_params).fetchall()

    return {
        "id": ticket["id"],
        "reference": ticket["reference"],
        "customer_name": ticket["customer_name"],
        "customer_email": ticket["customer_email"],
        "customer_phone": ticket["customer_phone"],
        "message": ticket["message"],
        "chat_transcript": json.loads(ticket["chat_transcript"] or "[]"),
        "status": ticket["status"],
        "priority": ticket["priority"],
        "assigned_to": ticket["assigned_to"],
        "assigned_name": assigned["name"] if assigned else None,
        "created_at": ticket["created_at"],
        "updated_at": ticket["updated_at"],
        "history": [dict(row) for row in history],
        "other_tickets": [dict(row) for row in others],
    }


@router.post("/{ticket_id}/take")
def take_ticket(ticket_id: int, user: dict = Depends(current_user)):
    """Assign an unassigned ticket to yourself."""
    with get_connection() as connection:
        _load_ticket(connection, ticket_id)
        # "AND assigned_to IS NULL" means: if two people click Take at the same moment,
        # only the first one gets it.
        result = connection.execute(
            "UPDATE tickets SET assigned_to = ?, updated_at = ? WHERE id = ? AND assigned_to IS NULL",
            (user["id"], now(), ticket_id),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="Someone else has already taken this ticket.")
        _add_history(connection, ticket_id, user["id"], "assigned", f"Taken by {user['name']}")
    return {"taken": True}


@router.post("/{ticket_id}/release")
def release_ticket(ticket_id: int, user: dict = Depends(current_user)):
    """Give a ticket back to the unassigned queue (e.g. taken by mistake)."""
    with get_connection() as connection:
        ticket = _load_ticket(connection, ticket_id)
        if ticket["assigned_to"] is None:
            raise HTTPException(status_code=400, detail="This ticket is already in the queue.")
        if not _can_edit(user, ticket):
            raise HTTPException(status_code=403, detail="You can only return tickets assigned to you.")
        connection.execute("UPDATE tickets SET assigned_to = NULL, updated_at = ? WHERE id = ?", (now(), ticket_id))
        _add_history(connection, ticket_id, user["id"], "unassigned", f"Returned to the queue by {user['name']}")
    return {"released": True}


@router.patch("/{ticket_id}")
def change_ticket(ticket_id: int, body: TicketChanges, background: BackgroundTasks,
                  user: dict = Depends(current_user)):
    # model_fields_set = the fields the browser actually sent. It lets us tell
    # "assigned_to was not sent" apart from "assigned_to: null" (= unassign).
    sent = body.model_fields_set
    is_admin = user["role"] == "admin"

    if not is_admin and (sent & {"priority", "assigned_to"}):
        raise HTTPException(status_code=403, detail="Only an admin can change priority or assignment.")

    with get_connection() as connection:
        ticket = _load_ticket(connection, ticket_id)
        if not _can_edit(user, ticket):
            raise HTTPException(status_code=403, detail="You can only change tickets assigned to you.")

        if "status" in sent and body.status and body.status != ticket["status"]:
            connection.execute("UPDATE tickets SET status = ? WHERE id = ?", (body.status, ticket_id))
            _add_history(connection, ticket_id, user["id"], "status changed", f"{ticket['status']} -> {body.status}")
            if body.status == "Resolved":
                # Email the customer after the reply is sent (so staff do not wait for it).
                background.add_task(send_ticket_resolved, ticket_id)

        if "priority" in sent and body.priority and body.priority != ticket["priority"]:
            connection.execute("UPDATE tickets SET priority = ? WHERE id = ?", (body.priority, ticket_id))
            _add_history(connection, ticket_id, user["id"], "priority changed", f"{ticket['priority']} -> {body.priority}")

        if "assigned_to" in sent and body.assigned_to != ticket["assigned_to"]:
            if body.assigned_to is None:
                details = "Unassigned (back to the queue)"
            else:
                person = connection.execute(
                    "SELECT name FROM users WHERE id = ? AND is_active = 1", (body.assigned_to,)
                ).fetchone()
                if person is None:
                    raise HTTPException(status_code=400, detail="Choose an active staff member.")
                details = f"Assigned to {person['name']}"
            connection.execute("UPDATE tickets SET assigned_to = ? WHERE id = ?", (body.assigned_to, ticket_id))
            _add_history(connection, ticket_id, user["id"], "assigned", details)

        connection.execute("UPDATE tickets SET updated_at = ? WHERE id = ?", (now(), ticket_id))
    # Tell the dashboard whether a "resolved" email can go out (email set up or not).
    return {"updated": True, "email_set_up": bool(config.RESEND_API_KEY and config.EMAIL_FROM)}


@router.post("/{ticket_id}/notes", status_code=201)
def add_note(ticket_id: int, body: NewNote, user: dict = Depends(current_user)):
    """Internal notes are for staff only; customers never see them."""
    with get_connection() as connection:
        ticket = _load_ticket(connection, ticket_id)
        if not _can_edit(user, ticket):
            raise HTTPException(status_code=403, detail="You can only add notes to tickets assigned to you.")
        _add_history(connection, ticket_id, user["id"], "note", body.text.strip())
        connection.execute("UPDATE tickets SET updated_at = ? WHERE id = ?", (now(), ticket_id))
    return {"added": True}


@router.post("/{ticket_id}/reply", status_code=201)
def reply_to_customer(ticket_id: int, body: NewReply, user: dict = Depends(current_user)):
    """Email a reply to the customer, and keep a copy in the ticket history."""
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Please write a reply.")
    with get_connection() as connection:
        ticket = _load_ticket(connection, ticket_id)
        if not _can_edit(user, ticket):
            raise HTTPException(status_code=403, detail="You can only reply on tickets assigned to you.")

    result = send_staff_reply(ticket_id, text)   # waits for the email service (max 15 seconds)
    if result == "not set up":
        raise HTTPException(status_code=400, detail="Email is not set up yet (RESEND_API_KEY and EMAIL_FROM in .env). The reply was not sent.")
    if result != "sent":
        raise HTTPException(status_code=502, detail="The email service did not accept the reply. Nothing was sent - please try again.")

    with get_connection() as connection:
        _add_history(connection, ticket_id, user["id"], "reply", text)
        # A reply means someone is working on it.
        if ticket["status"] == "Open":
            connection.execute("UPDATE tickets SET status = 'In progress' WHERE id = ?", (ticket_id,))
            _add_history(connection, ticket_id, user["id"], "status changed", "Open -> In progress")
        connection.execute("UPDATE tickets SET updated_at = ? WHERE id = ?", (now(), ticket_id))
    return {"sent": True}
