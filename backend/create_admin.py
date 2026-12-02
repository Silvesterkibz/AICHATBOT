from app.database import create_tables, get_connection, now
from app.password_prompt import ask_new_password
from app.security import hash_password, valid_email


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

    
    password = ask_new_password(email)   # same rules and prompts as reset_password.py / create_admin.py
    if password is None:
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
