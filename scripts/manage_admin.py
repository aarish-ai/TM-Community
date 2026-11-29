"""CLI script to create or update Truth Mirror admin account."""
import argparse
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from truth_mirror.db import get_db, create_user, mark_user_verified, update_user_password, get_user_by_email
from truth_mirror.auth_service import hash_password, EMAIL_REGEX

def manage_admin(db_path: str, email: str, password: str):
    email = email.strip()
    if not EMAIL_REGEX.match(email):
        print("Error: Invalid email format.")
        sys.exit(1)
    if len(password) < 8:
        print("Error: Password must be at least 8 characters long.")
        sys.exit(1)
    conn = get_db(db_path)
    try:
        existing = get_user_by_email(conn, email)
        pw_hash = hash_password(password)
        if existing is None:
            uid = create_user(conn, email, pw_hash)
            mark_user_verified(conn, email)
            print(f"Admin user {email} created with ID {uid}.")
        else:
            update_user_password(conn, email, pw_hash)
            mark_user_verified(conn, email)
            print(f"Password updated for admin user {email}.")
    finally:
        conn.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create or update Truth Mirror admin account.")
    parser.add_argument("--db", default="truth_mirror.db", help="Path to database")
    parser.add_argument("--email", required=True, help="Admin email")
    parser.add_argument("--password", required=True, help="Admin password")
    args = parser.parse_args()
    manage_admin(args.db, args.email, args.password)
