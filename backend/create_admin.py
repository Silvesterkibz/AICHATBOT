from getpass import getpass

from app.database import create_tables, get_connection, now
from app.security import hash_password, password_problem, valid_email


def main() -> None:
    create_tables()   # make sure the database exists

    print("Create an administrator account\n")
    name = input("Full name: ").strip()
    email = input("Email: ").strip().lower()

    if not name:
        print("Name is required.")
        return
    if not valid_email(email):
        print("That does not look like an email address.")
        return

    with get_connection() as connection:
        if connection.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            print("An account with that email already exists.")
            return

    
    for attempt in range(3):# 3 login attempts
        password = getpass("Password (at least 12 characters, hidden): ")
        problem = password_problem(password, email)
        if problem:
            print(f"{problem} (you typed {len(password)} characters) - try again.")
            continue
        if getpass("Type the password again: ") != password:
            print("The passwords do not match - try again.")
            continue
        break
    else:
        print("No account created.")
        return

    with get_connection() as connection:
        connection.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
            (name, email, hash_password(password), now()),
        )
    print(f"\nAdministrator {email} created. You can now sign in.")


if __name__ == "__main__":
    main()
