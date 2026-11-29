"""
audit.py - the security log (also called an "audit log").

It records WHO did WHAT and WHEN, so admins can check for problems later:
  - sign-ins (successful, failed and blocked), sign-outs and password changes
  - refused requests: expired or fake sessions, non-admins trying admin pages,
    requests from other websites
  - admin actions: staff added / changed / disabled / password reset,
    knowledge added / edited / turned on or off / imported / rebuilt, ticket export

What it never stores: passwords, session tokens or visitor messages.
IP addresses are stored only as a short one-way hash (privacy).

Admins can read it with GET /api/admin/audit, or open the audit_log table in DB Browser.
"""

from fastapi import Request

from app.database import get_connection, now
from app.rate_limit import client_ip, hashed


def audit(action: str, request: Request | None = None, user_id: int | None = None,
          details: str = "", outcome: str = "ok") -> None:
    """Write one line to the security log.

    action:  what happened, e.g. "login.failed" or "staff.disabled"
    outcome: "ok", "failed" or "refused"
    """
    ip_hash = hashed(client_ip(request)) if request is not None else None
    try:
        with get_connection() as connection:
            connection.execute(
                "INSERT INTO audit_log (created_at, user_id, action, outcome, details, ip_hash) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (now(), user_id, action, outcome, str(details)[:500], ip_hash),
            )
    except Exception as error:
        # Logging must never break the request itself.
        print(f"[audit] could not record {action}: {type(error).__name__}: {error}")
