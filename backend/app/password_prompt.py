"""
password_prompt.py - asking for a new password in the terminal.

Used by create_admin.py and reset_password.py, so both follow exactly the same
password rules (see security.password_problem).
"""

from getpass import getpass

from app.security import password_problem


def ask_new_password(email: str, tries: int = 3) -> str | None:
    """Ask for a new password (hidden while typing) and ask again to confirm it.

    Returns the password, or None after `tries` failed attempts.
    Tip: in Windows PowerShell, right-click pastes; Ctrl+V may paste only one character.
    """
    for attempt in range(tries):
        password = getpass("New password (at least 12 characters, hidden): ")
        problem = password_problem(password, email)
        if problem:
            print(f"{problem} (you typed {len(password)} characters) - try again.")
            continue
        if getpass("Type the password again: ") != password:
            print("The passwords do not match - try again.")
            continue
        return password
    return None
