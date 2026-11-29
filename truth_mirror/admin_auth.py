"""Admin Authentication and 6-Hour Lockout Security."""
from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import time
import uuid
from typing import Dict, Optional, Tuple

_ADMIN_SESSIONS: Dict[str, float] = {}
ADMIN_SESSION_TTL = 12 * 3600  # 12 hours active session
LOCKOUT_DURATION = 6 * 3600  # 6 hours lockout


def is_ip_locked(conn: sqlite3.Connection, ip: str) -> Tuple[bool, float]:
    """Check if an IP address is currently locked out."""
    cursor = conn.cursor()
    cursor.execute("SELECT failed_count, locked_until FROM admin_login_attempts WHERE ip = ?", (ip,))
    row = cursor.fetchone()
    if not row:
        return False, 0.0

    failed_count, locked_until = row[0], row[1]
    now = time.time()
    if locked_until > now:
        return True, locked_until - now

    return False, 0.0


def _resolve_secret_key(secret_key: Optional[str] = None) -> str:
    raw = secret_key if secret_key is not None else os.environ.get("ADMIN_SECRET_KEY", "passwordtm")
    return str(raw).strip()


def _sign_session_payload(payload: str, secret_key: str) -> str:
    return hmac.new(
        secret_key.encode("utf-8"),
        f"admin_session:{payload}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_admin_session(ip: str, secret_key: Optional[str] = None) -> str:
    """Generate a stateless HMAC-signed admin session token (safe across multi-worker Gunicorn)."""
    key = _resolve_secret_key(secret_key)
    issued_at = int(time.time())
    nonce = uuid.uuid4().hex
    payload = f"{issued_at}.{nonce}"
    sig = _sign_session_payload(payload, key)
    token = f"adm_{payload}.{sig}"
    _ADMIN_SESSIONS[token] = float(issued_at)
    return token


def validate_admin_session(token: Optional[str], secret_key: Optional[str] = None) -> bool:
    """Validate active admin session token across workers."""
    if not token or not token.startswith("adm_"):
        return False

    body = token[4:]
    parts = body.split(".")
    if len(parts) == 3:
        issued_at_str, nonce, sig = parts
        try:
            issued_at = int(issued_at_str)
        except ValueError:
            return False
        if not nonce or not sig:
            return False

        now = time.time()
        if issued_at > now + 60 or (now - issued_at) > ADMIN_SESSION_TTL:
            _ADMIN_SESSIONS.pop(token, None)
            return False

        key = _resolve_secret_key(secret_key)
        expected_sig = _sign_session_payload(f"{issued_at_str}.{nonce}", key)
        return hmac.compare_digest(sig, expected_sig)

    created_at = _ADMIN_SESSIONS.get(token)
    if not created_at:
        return False
    if time.time() - created_at > ADMIN_SESSION_TTL:
        _ADMIN_SESSIONS.pop(token, None)
        return False
    return True


def authenticate_admin(
    conn: sqlite3.Connection,
    password: str,
    ip: str,
    secret_key: str = "passwordtm",
) -> Tuple[bool, str, Optional[str]]:
    """
    Authenticate admin password with 3-attempt / 6-hour lockout tracking.
    Returns (success, message, session_token).
    """
    locked, remaining = is_ip_locked(conn, ip)
    if locked:
        hours = round(remaining / 3600, 1)
        return False, f"Too many failed attempts. Account locked for 6 hours ({hours}h remaining).", None

    # Constant time comparison
    is_valid = hmac.compare_digest(password.strip(), secret_key.strip())

    cursor = conn.cursor()
    now = time.time()

    if is_valid:
        # Reset failed attempts on success
        cursor.execute(
            """
            INSERT INTO admin_login_attempts (ip, failed_count, locked_until, last_attempt)
            VALUES (?, 0, 0, ?)
            ON CONFLICT(ip) DO UPDATE SET failed_count = 0, locked_until = 0, last_attempt = ?
            """,
            (ip, now, now),
        )
        conn.commit()
        token = create_admin_session(ip, secret_key=secret_key)
        return True, "Authentication successful", token

    # Handle failure
    cursor.execute("SELECT failed_count FROM admin_login_attempts WHERE ip = ?", (ip,))
    row = cursor.fetchone()
    current_fails = (row[0] if row else 0) + 1

    if current_fails >= 3:
        locked_until = now + LOCKOUT_DURATION
        cursor.execute(
            """
            INSERT INTO admin_login_attempts (ip, failed_count, locked_until, last_attempt)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(ip) DO UPDATE SET failed_count = ?, locked_until = ?, last_attempt = ?
            """,
            (ip, current_fails, locked_until, now, current_fails, locked_until, now),
        )
        conn.commit()
        return False, "Too many failed attempts. Account locked for 6 hours.", None

    remaining_attempts = 3 - current_fails
    cursor.execute(
        """
        INSERT INTO admin_login_attempts (ip, failed_count, locked_until, last_attempt)
        VALUES (?, ?, 0, ?)
        ON CONFLICT(ip) DO UPDATE SET failed_count = ?, last_attempt = ?
        """,
        (ip, current_fails, now, current_fails, now),
    )
    conn.commit()
    return False, f"Invalid password. {remaining_attempts} remaining attempt(s) before 6-hour lockout.", None
