"""
routes/auth.py - the login API.

    POST /api/auth/login            sign in (email + password)
    POST /api/auth/logout           sign out
    GET  /api/auth/me               who am I? (used by the dashboard pages)
    POST /api/auth/change-password  change your own password
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import config
from app.database import get_connection
from app.security import (
    _DUMMY_HASH, clear_session_cookie, create_session, current_user_allow_password_change,
    end_other_sessions, end_session, hash_password, password_problem, record_login_attempt,
    same_site_only, set_session_cookie, too_many_failed_logins, verify_password,
)

# Every address in this file starts with /api/auth.
# dependencies=[same_site_only] runs that check before every request here.
router = APIRouter(prefix="/api/auth", tags=["login"], dependencies=[Depends(same_site_only)])


# What the browser must send (FastAPI checks this shape for us and rejects anything else).
class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


# Same message for "no such email" and "wrong password", so nobody can find out
# which emails have accounts.
WRONG_LOGIN = HTTPException(status_code=401, detail="Email or password is incorrect.")


@router.post("/login")
def login(body: LoginRequest, response: Response):
    email = body.email.strip().lower()

    if too_many_failed_logins(email):
        raise HTTPException(
            status_code=429,
            detail=f"Too many attempts. Please wait {config.FAILED_LOGIN_WINDOW_MINUTES} minutes and try again.",
        )

    with get_connection() as connection:
        user = connection.execute(
            "SELECT id, name, email, role, password_hash, is_active, must_change_password "
            "FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    # Always run a password check (against a dummy hash if the user does not exist),
    # so both cases take the same time.
    password_ok = verify_password(user["password_hash"] if user else _DUMMY_HASH, body.password)

    if user is None or not password_ok or not user["is_active"]:
        record_login_attempt(email, succeeded=False)
        raise WRONG_LOGIN

    record_login_attempt(email, succeeded=True)
    token = create_session(user["id"])
    set_session_cookie(response, token)
    return {
        "name": user["name"],
        "role": user["role"],
        "must_change_password": bool(user["must_change_password"]),
    }


@router.post("/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(config.SESSION_COOKIE_NAME)
    if token:
        end_session(token)
    clear_session_cookie(response)
    return {"signed_out": True}


@router.get("/me")
def me(user: dict = Depends(current_user_allow_password_change)):
    """The dashboard calls this to know who is signed in (and their role)."""
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "must_change_password": user["must_change_password"],
    }


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, user: dict = Depends(current_user_allow_password_change)):
    with get_connection() as connection:
        stored = connection.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()

    if not verify_password(stored["password_hash"], body.current_password):
        raise HTTPException(status_code=400, detail="Your current password is incorrect.")

    problem = password_problem(body.new_password, user["email"])
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if body.new_password == body.current_password:
        raise HTTPException(status_code=400, detail="Choose a password different from the current one.")

    with get_connection() as connection:
        connection.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
            (hash_password(body.new_password), user["id"]),
        )
    # Sign out any other browsers that were using the old password.
    end_other_sessions(user["id"], keep_token=user["token"])
    return {"changed": True}
