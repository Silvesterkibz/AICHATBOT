"""
security.py - everything about passwords, sessions and "who is signed in?".

How login works, in plain words:
  1. A user sends their email + password to /api/auth/login.
  2. We check the password against the stored HASH (we never store passwords).
  3. If correct, we create a random "session token", give it to the browser in a
     cookie, and store only a HASH of that token in the `sessions` table.
  4. On every later request the browser sends the cookie back automatically.
     We hash it, look it up, and that tells us who the user is.
  5. Logging out deletes the session row, so the cookie stops working at once.
"""

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import Depends, HTTPException, Request

from app import config
from app.audit import audit
from app.database import get_connection, now

# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------

# Argon2 is slow ON PURPOSE: checking one password takes a fraction of a second,
# which is fine for a real login but makes guessing millions of passwords very slow.
password_hasher = PasswordHasher()

# A hash of a random password. When someone logs in with an email that does not exist,
# we still check against this, so the reply takes the same time either way.
# (Otherwise an attacker could tell which emails have accounts by timing the reply.)
_DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    """Turn a password into a hash we can safely store."""
    return password_hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    """True if the password matches the stored hash."""
    try:
        return password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_problem(password: str, email: str = "") -> str | None:
    """Return a message if the password is too weak, or None if it is OK."""
    if len(password) < config.MIN_PASSWORD_LENGTH:
        return f"Password must be at least {config.MIN_PASSWORD_LENGTH} characters."
    if len(password) > 128:
        return "Password must be at most 128 characters."
    if email and password.lower() == email.lower():
        return "Password must not be your email address."
    return None


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def valid_email(email: str) -> bool:
    """A simple check that text looks like an email address."""
    return len(email) <= 254 and EMAIL_PATTERN.match(email) is not None


# ---------------------------------------------------------------------------
# Wrong-password limit
# ---------------------------------------------------------------------------

def _minutes_ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def too_many_failed_logins(email: str) -> bool:
    """True if this email had too many wrong passwords recently."""
    with get_connection() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS failures FROM login_attempts "
            "WHERE email = ? AND succeeded = 0 AND attempted_at > ?",
            (email, _minutes_ago(config.FAILED_LOGIN_WINDOW_MINUTES)),
        ).fetchone()
    return row["failures"] >= config.MAX_FAILED_LOGINS


def record_login_attempt(email: str, succeeded: bool) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO login_attempts (email, succeeded, attempted_at) VALUES (?, ?, ?)",
            (email, 1 if succeeded else 0, now()),
        )


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def _hash_token(token: str) -> str:
    """We store this hash, not the token itself. If someone copied the database,
    they still could not use the hashes as cookies."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int) -> str:
    """Start a session for a user and return the token to put in the cookie."""
    token = secrets.token_urlsafe(32)   # 32 random bytes: impossible to guess
    created = datetime.now(timezone.utc)
    expires = created + timedelta(hours=config.MAX_SESSION_HOURS)
    with get_connection() as connection:
        # Tidy up: remove sessions that have already expired.
        connection.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
        connection.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, last_seen_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (_hash_token(token), user_id, created.isoformat(timespec="seconds"),
             created.isoformat(timespec="seconds"), expires.isoformat(timespec="seconds")),
        )
    return token


def user_id_for_token(token: str) -> int | None:
    """Whose session is this? (Used to log sign-outs.)"""
    with get_connection() as connection:
        row = connection.execute("SELECT user_id FROM sessions WHERE token_hash = ?",
                                 (_hash_token(token),)).fetchone()
    return row["user_id"] if row else None


def end_session(token: str) -> None:
    """Log out: delete the session so the cookie no longer works."""
    with get_connection() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


def end_other_sessions(user_id: int, keep_token: str) -> None:
    """Sign the user out everywhere else (used after a password change)."""
    with get_connection() as connection:
        connection.execute(
            "DELETE FROM sessions WHERE user_id = ? AND token_hash <> ?",
            (user_id, _hash_token(keep_token)),
        )


def set_session_cookie(response, token: str) -> None:
    response.set_cookie(
        key=config.SESSION_COOKIE_NAME,
        value=token,
        httponly=True,        # JavaScript cannot read it, so a script injected into a page cannot steal it
        samesite="lax",       # the browser will not send it with form posts from OTHER websites
        secure=config.COOKIE_SECURE,   # HTTPS only, when hosted
        max_age=config.MAX_SESSION_HOURS * 3600,
        path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(config.SESSION_COOKIE_NAME, path="/")


# ---------------------------------------------------------------------------
# "Who is signed in?" - used by every protected API address
# ---------------------------------------------------------------------------

NOT_SIGNED_IN = HTTPException(status_code=401, detail="Please sign in.")


def _signed_in_user(request: Request, touch: bool = True) -> dict:
    """Find the signed-in user from the cookie, or stop with 401 (not signed in).

    touch=False is used by the dashboard's automatic refresh: it checks the session
    WITHOUT counting as activity, so an unattended screen still signs out after 15 minutes.
    """
    token = request.cookies.get(config.SESSION_COOKIE_NAME)
    if not token:
        raise NOT_SIGNED_IN

    with get_connection() as connection:
        row = connection.execute(
            "SELECT s.last_seen_at, s.expires_at, "
            "       u.id, u.name, u.email, u.role, u.is_active, u.must_change_password "
            "FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ?",
            (_hash_token(token),),
        ).fetchone()

        if row is not None and not row["is_active"]:
            row = None   # a disabled account counts as "not signed in"
    # Checked AFTER the `with` block, so the database is free for the log line.
    if row is None:
        audit("session.invalid", request, outcome="refused", details="unknown or disabled session")
        raise NOT_SIGNED_IN

    with get_connection() as connection:
        current_time = datetime.now(timezone.utc)
        idle_limit = datetime.fromisoformat(row["last_seen_at"]) + timedelta(minutes=config.IDLE_TIMEOUT_MINUTES)
        expired = current_time > idle_limit or current_time > datetime.fromisoformat(row["expires_at"])

        if expired:
            # Remove the old session (saved when this `with` block ends).
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))
        elif touch:
            # Still active: move the 15-minute timer forward.
            connection.execute(
                "UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?",
                (current_time.isoformat(timespec="seconds"), _hash_token(token)),
            )

    # Raised AFTER the `with` block, so the delete above is saved, not cancelled.
    if expired:
        audit("session.expired", request, user_id=row["id"], outcome="refused")
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")

    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "must_change_password": bool(row["must_change_password"]),
        "token": token,
    }


def current_user_allow_password_change(request: Request) -> dict:
    """Signed-in user, even if they still need to change a temporary password.
    Only used by /me, /logout and /change-password."""
    return _signed_in_user(request)


def current_user(request: Request) -> dict:
    """Signed-in user who is allowed to use the app normally."""
    user = _signed_in_user(request)
    if user["must_change_password"]:
        raise HTTPException(status_code=403, detail="Please change your temporary password first.")
    return user


def current_user_quiet(request: Request) -> dict:
    """Like current_user, but does not reset the 15-minute inactivity timer."""
    user = _signed_in_user(request, touch=False)
    if user["must_change_password"]:
        raise HTTPException(status_code=403, detail="Please change your temporary password first.")
    return user


def require_admin(request: Request, user: dict = Depends(current_user)) -> dict:
    """Only admins may continue."""
    if user["role"] != "admin":
        audit("access.denied", request, user_id=user["id"], outcome="refused",
              details=f"{request.method} {request.url.path}")
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def same_site_only(request: Request) -> None:
    """Block requests that come from another website's page.

    Browsers add an "Origin" header to POST requests saying which website the page
    came from. If it is not our own site, we refuse. Tools like curl send no Origin;
    they also have no user's cookie, so they cannot act as a signed-in user anyway.
    """
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        audit("request.blocked", request, outcome="refused",
              details=f"from {origin[:100]} to {request.method} {request.url.path}")
        raise HTTPException(status_code=403, detail="Request blocked: wrong website.")


# ---------------------------------------------------------------------------
# Temporary passwords (when an admin creates an account or resets a password)
# ---------------------------------------------------------------------------

# Letters and numbers that are easy to read: no 0/O, 1/l/I, which people mix up.
_READABLE = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def temporary_password(length: int = 14) -> str:
    """A random temporary password. The user must change it at first sign-in."""
    return "".join(secrets.choice(_READABLE) for _ in range(length))


def end_all_sessions(user_id: int) -> None:
    """Sign a user out everywhere (when disabled or their password is reset)."""
    with get_connection() as connection:
        connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
