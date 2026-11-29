"""
routes/staff.py - admins manage staff accounts. Only admins can use these.

    GET   /api/staff                      list all accounts
    POST  /api/staff                      add a staff member (gives a temporary password)
    PATCH /api/staff/{id}                 change name / role / active
    POST  /api/staff/{id}/reset-password  give a new temporary password

Accounts are never deleted, only DISABLED. That keeps the ticket history
correct ("who did what") and a disabled account cannot sign in.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.audit import audit
from app.database import get_connection, now
from app.security import (
    end_all_sessions, hash_password, require_admin, same_site_only, temporary_password, valid_email,
)

# Every address here starts with /api/staff, checks the website, and requires an admin.
router = APIRouter(
    prefix="/api/staff",
    tags=["staff (admin only)"],
    dependencies=[Depends(same_site_only), Depends(require_admin)],
)


class NewStaff(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    role: Literal["admin", "support"] = "support"   # only these two values are accepted


class StaffChanges(BaseModel):
    # Each field is optional: send only what you want to change.
    name: str | None = Field(default=None, min_length=1, max_length=100)
    role: Literal["admin", "support"] | None = None
    is_active: bool | None = None


def _get_account(connection, user_id: int):
    account = connection.execute(
        "SELECT id, name, email, role, is_active FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if account is None:
        raise HTTPException(status_code=404, detail="Staff member not found.")
    return account


def _count_active_admins(connection) -> int:
    return connection.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1"
    ).fetchone()[0]


@router.get("")
def list_staff():
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT id, name, email, role, is_active, must_change_password, created_at "
            "FROM users ORDER BY is_active DESC, name"
        ).fetchall()
    # Never send password hashes to the browser - we only pick safe columns above.
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
            "is_active": bool(row["is_active"]),
            "must_change_password": bool(row["must_change_password"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


@router.post("", status_code=201)
def add_staff(body: NewStaff, request: Request, admin: dict = Depends(require_admin)):
    email = body.email.strip().lower()
    if not valid_email(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address.")

    password = temporary_password()
    with get_connection() as connection:
        if connection.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=400, detail="An account with that email already exists.")
        cursor = connection.execute(
            "INSERT INTO users (name, email, password_hash, role, must_change_password, created_at) "
            "VALUES (?, ?, ?, ?, 1, ?)",
            (body.name.strip(), email, hash_password(password), body.role, now()),
        )

    audit("staff.added", request, user_id=admin["id"], details=f"{email} as {body.role}")

    # The temporary password is shown ONCE, here. We only store its hash,
    # so nobody (not even an admin) can look it up later.
    return {
        "id": cursor.lastrowid,
        "email": email,
        "temporary_password": password,
        "message": "Give this temporary password to the staff member privately. "
                   "They must change it when they first sign in.",
    }


@router.patch("/{user_id}")
def change_staff(user_id: int, body: StaffChanges, request: Request, admin: dict = Depends(require_admin)):
    with get_connection() as connection:
        account = _get_account(connection, user_id)

        removing_admin = account["role"] == "admin" and account["is_active"] and (
            body.role == "support" or body.is_active is False
        )
        # Safety rules so the system can never be left without an admin.
        if removing_admin and user_id == admin["id"]:
            raise HTTPException(status_code=400, detail="You cannot remove your own admin access or disable yourself.")
        if removing_admin and _count_active_admins(connection) <= 1:
            raise HTTPException(status_code=400, detail="There must always be at least one active admin.")

        if body.name is not None:
            connection.execute("UPDATE users SET name = ? WHERE id = ?", (body.name.strip(), user_id))
        if body.role is not None:
            connection.execute("UPDATE users SET role = ? WHERE id = ?", (body.role, user_id))
        if body.is_active is not None:
            connection.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if body.is_active else 0, user_id))

        if body.is_active is False and account["is_active"]:
            # Their unfinished tickets go back to the unassigned queue, so nothing is forgotten.
            open_tickets = connection.execute(
                "SELECT id FROM tickets WHERE assigned_to = ? AND status <> 'Resolved'", (user_id,)
            ).fetchall()
            for ticket in open_tickets:
                connection.execute(
                    "UPDATE tickets SET assigned_to = NULL, updated_at = ? WHERE id = ?", (now(), ticket["id"])
                )
                connection.execute(
                    "INSERT INTO ticket_history (ticket_id, user_id, action, details, created_at) "
                    "VALUES (?, ?, 'unassigned', ?, ?)",
                    (ticket["id"], admin["id"], f"{account['name']} was disabled", now()),
                )

    if body.is_active is False:
        end_all_sessions(user_id)   # sign them out immediately

    changes = []
    if body.name is not None and body.name.strip() != account["name"]:
        changes.append("name changed")
    if body.role is not None and body.role != account["role"]:
        changes.append(f"role {account['role']} -> {body.role}")
    if body.is_active is not None and bool(body.is_active) != bool(account["is_active"]):
        changes.append("enabled" if body.is_active else "disabled")
    if changes:
        audit("staff.changed", request, user_id=admin["id"], details=f"{account['email']}: {', '.join(changes)}")
    return {"updated": True}


@router.post("/{user_id}/reset-password")
def reset_password(user_id: int, request: Request, admin: dict = Depends(require_admin)):
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Use 'change password' for your own account.")

    password = temporary_password()
    with get_connection() as connection:
        account = _get_account(connection, user_id)
        connection.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?",
            (hash_password(password), user_id),
        )
    end_all_sessions(user_id)   # the old password's sessions stop working
    audit("staff.password_reset", request, user_id=admin["id"], details=account["email"])
    return {
        "email": account["email"],
        "temporary_password": password,
        "message": "Give this temporary password to the staff member privately. "
                   "They must change it when they next sign in.",
    }
