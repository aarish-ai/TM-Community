"""Authentication and user management business logic for Truth Mirror."""

from __future__ import annotations

import re
import secrets
import sqlite3
import time
from typing import Any, Dict, Optional

import bcrypt

try:
    from truth_mirror.db import (
        create_user,
        get_user_by_email,
        mark_user_verified,
        update_user_password,
        store_verification_code,
        get_verification_code,
        delete_verification_code,
        increment_verification_attempts,
    )
except ImportError:
    from db import (  # type: ignore
        create_user,
        get_user_by_email,
        mark_user_verified,
        update_user_password,
        store_verification_code,
        get_verification_code,
        delete_verification_code,
        increment_verification_attempts,
    )

TEST_USER_EMAIL = "test@truthmirror.ai"
TEST_USER_PASSWORD = "truthmirror26"

# Fixed dummy hash for constant-time authentication to defeat account enumeration via timing attacks (H-02)
_DUMMY_BCRYPT_HASH = "$2b$12$Bh/R8jpwg3b.11ibz95QuuPj..qnnRRNJJGbI7zYGD4aZVJrva1oG"

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(plain: str) -> str:
    """Hash a plaintext password using bcrypt with explicit cost factor 12 (L-01)."""
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(plain.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def check_password(plain: str, hashed: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def generate_code() -> str:
    """Generate a cryptographically secure 6-digit numeric verification code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def register_user(
    conn: sqlite3.Connection,
    email: str,
    password: str,
) -> Dict[str, Any]:
    """Register a new user, hash password, and store a verification code."""
    email = email.strip()

    if len(email) > 254:
        return {"success": False, "error": "Invalid email address"}

    if not email or not EMAIL_REGEX.match(email):
        return {"success": False, "error": "Invalid email address"}

    if not password or len(password) < 6:
        return {
            "success": False,
            "error": "Password must be at least 6 characters long.",
        }

    if get_user_by_email(conn, email) is not None:
        return {"success": False, "error": "Email is already registered."}

    pw_hash = hash_password(password)
    user_id = create_user(conn, email, pw_hash)

    code = generate_code()
    expires_at = time.time() + 900.0  # 15 minutes
    store_verification_code(conn, email, code, expires_at)

    return {
        "success": True,
        "user_id": user_id,
        "user": {"id": user_id, "email": email},
        "verification_code": code,
        "message": "User registered successfully. Verification code generated.",
    }


def verify_email_code(
    conn: sqlite3.Connection,
    email: str,
    code: str,
) -> Dict[str, Any]:
    """Verify an email code and activate the user's account."""
    email = email.strip()
    code = code.strip()

    record = get_verification_code(conn, email)
    if record is None:
        return {
            "success": False,
            "error": "Verification code not found or already verified.",
        }

    # H-01: Expiration check BEFORE code check to prevent expired-code oracle attacks
    if record["expires_at"] < time.time():
        delete_verification_code(conn, email)
        return {"success": False, "error": "Verification code has expired."}

    # H-03: Failed attempt tracking (max 5 attempts -> delete code and invalidate)
    current_attempts = 0
    try:
        current_attempts = int(record["attempts"])
    except (IndexError, KeyError, TypeError):
        pass

    if current_attempts >= 5:
        delete_verification_code(conn, email)
        return {
            "success": False,
            "error": "Too many failed attempts. Verification code invalidated. Please request a new code.",
        }

    if record["code"] != code:
        new_attempts = increment_verification_attempts(conn, email)
        if new_attempts >= 5:
            delete_verification_code(conn, email)
            return {
                "success": False,
                "error": "Too many failed attempts. Verification code invalidated. Please request a new code.",
            }
        return {"success": False, "error": "Invalid verification code."}

    mark_user_verified(conn, email)
    delete_verification_code(conn, email)

    return {"success": True, "message": "Email verified successfully."}


def authenticate_user(
    conn: sqlite3.Connection,
    identifier: str,
    password: str,
) -> Dict[str, Any]:
    """Authenticate a user by email in constant time with uniform error responses (H-02, M-18)."""
    identifier = identifier.strip()
    if len(identifier) > 254:
        return {"success": False, "error": "Invalid email address"}
    if not identifier or not password:
        return {"success": False, "error": "Invalid email or password."}

    user = get_user_by_email(conn, identifier)
    if user is None:
        # Perform dummy bcrypt check to equalize timing with valid users (H-02)
        check_password(password, _DUMMY_BCRYPT_HASH)
        return {"success": False, "error": "Invalid email or password."}

    if not check_password(password, user["password_hash"]):
        return {"success": False, "error": "Invalid email or password."}

    if not user["is_verified"]:
        return {
            "success": False,
            "error": "Email is not verified. Please verify your email.",
            "is_verified": False,
        }

    return {
        "success": True,
        "user": {
            "id": user["id"],
            "email": user["email"],
            "is_verified": bool(user["is_verified"]),
        },
    }


login_user = authenticate_user


def request_email_verification(
    conn: sqlite3.Connection,
    email: str,
) -> Dict[str, Any]:
    """Request a new verification code for an email address."""
    email = email.strip()
    if len(email) > 254:
        return {"success": False, "error": "Invalid email address"}
    if not email or not EMAIL_REGEX.match(email):
        return {"success": False, "error": "Invalid email address"}

    user = get_user_by_email(conn, email)
    if user is None:
        return {"success": False, "error": "User not found."}
    if user["is_verified"]:
        return {"success": False, "error": "User already verified."}

    code = generate_code()
    expires_at = time.time() + 900.0  # 15 minutes
    store_verification_code(conn, email, code, expires_at)
    return {"success": True, "verification_code": code}


def seed_test_user(conn: sqlite3.Connection) -> None:
    """Ensure standard test users exist and are verified for automated tests."""
    users_to_seed = [
        (TEST_USER_EMAIL, TEST_USER_PASSWORD),
        ("test@truth-mirror.net", TEST_USER_PASSWORD),
    ]
    for email, pwd in users_to_seed:
        existing = get_user_by_email(conn, email)
        if existing is None:
            pw_hash = hash_password(pwd)
            create_user(conn, email, pw_hash)
            mark_user_verified(conn, email)
        elif not existing["is_verified"]:
            mark_user_verified(conn, email)


def create_or_update_admin(
    conn: sqlite3.Connection,
    email: str,
    password: str,
) -> Dict[str, Any]:
    """Create a verified admin user or update an existing user's password."""
    email = email.strip()
    if len(email) > 254:
        return {"success": False, "error": "Invalid email address"}
    if not email or not EMAIL_REGEX.match(email):
        return {"success": False, "error": "Invalid email address"}

    if not password or len(password) < 6:
        return {
            "success": False,
            "error": "Password must be at least 6 characters long.",
        }

    pw_hash = hash_password(password)
    existing = get_user_by_email(conn, email)
    if existing is None:
        user_id = create_user(conn, email, pw_hash)
        mark_user_verified(conn, email)
        return {
            "success": True,
            "action": "created",
            "user_id": user_id,
            "email": email,
            "message": f"Admin account {email} created and verified successfully.",
        }
    else:
        update_user_password(conn, email, pw_hash)
        if not existing["is_verified"]:
            mark_user_verified(conn, email)
        return {
            "success": True,
            "action": "updated",
            "user_id": existing["id"],
            "email": email,
            "message": f"Password for {email} updated successfully.",
        }


