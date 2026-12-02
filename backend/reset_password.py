"""
reset_password.py - set a new password for a staff account (for a forgotten password).

Run it on the computer that holds the database, from the backend folder:
    python reset_password.py

Only someone with access to this computer and project folder can run it, the same
as create_admin.py. It also:
  - signs the account out everywhere,
  - clears the "too many attempts" lockout for that email,
  - writes a line in the security log (audit_log).
"""

from app.audit import audit
from app.database import create_tables, get_connection
from app.password_prompt import ask_new_password
from app.security import end_all_sessions, hash_password


def main() -> None:
    create_tables()   # make sure the database (and the audit_log table) exists

    print("Reset a staff password\n")
    email = input("Email of the account: ").strip().lower()

    with get_connection() as connection:
        account = connection.execute(
            "SELECT id, name, role, is_active FROM users WHERE email = ?", (email,)
        ).fetchone()

    if account is None:
        print("No account with that email.")
        return

    print(f"Account: {account['name']} ({account['role']})"
          + ("" if account["is_active"] else " - this account is DISABLED"))

    password = ask_new_password(email)   # same rules and prompts as reset_password.py / create_admin.py
    if password is None:
        print("Password not changed.")
        return

    with get_connection() as connection:
        connection.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
            (hash_password(password), account["id"]),
        )
        # Forget recent wrong passwords, so the account is not still locked.
        connection.execute("DELETE FROM login_attempts WHERE email = ? AND succeeded = 0", (email,))

    end_all_sessions(account["id"])   # old sign-ins stop working
    audit("staff.password_reset", user_id=account["id"], details=f"{email} (reset_password.py on the server)")
    print(f"\nPassword for {email} changed. You can now sign in.")


if __name__ == "__main__":
    main()
