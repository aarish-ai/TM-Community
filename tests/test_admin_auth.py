import sqlite3
import time
import pytest
from truth_mirror.analytics import init_analytics_db
from truth_mirror.admin_auth import (
    _ADMIN_SESSIONS,
    ADMIN_SESSION_TTL,
    authenticate_admin,
    is_ip_locked,
    create_admin_session,
    validate_admin_session,
)


@pytest.fixture
def auth_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_analytics_db(conn)
    yield conn
    conn.close()


def test_successful_admin_login(auth_db):
    success, msg, token = authenticate_admin(auth_db, "passwordtm", "192.168.1.1", secret_key="passwordtm")
    assert success is True
    assert token is not None
    assert validate_admin_session(token) is True


def test_failed_attempts_and_6hr_lockout(auth_db):
    test_ip = "10.0.0.99"
    # Attempt 1: Fail
    s1, msg1, t1 = authenticate_admin(auth_db, "wrong1", test_ip, secret_key="passwordtm")
    assert s1 is False
    assert "2 remaining" in msg1

    # Attempt 2: Fail
    s2, msg2, t2 = authenticate_admin(auth_db, "wrong2", test_ip, secret_key="passwordtm")
    assert s2 is False
    assert "1 remaining" in msg2

    # Attempt 3: Triggers 6-hour lock
    s3, msg3, t3 = authenticate_admin(auth_db, "wrong3", test_ip, secret_key="passwordtm")
    assert s3 is False
    assert "locked for 6 hours" in msg3.lower()

    # Check lock check
    locked, remaining_seconds = is_ip_locked(auth_db, test_ip)
    assert locked is True
    assert remaining_seconds > 20000  # roughly 6 hours (21600s)

    # Attempt 4 with CORRECT password while locked must still be rejected
    s4, msg4, t4 = authenticate_admin(auth_db, "passwordtm", test_ip, secret_key="passwordtm")
    assert s4 is False
    assert "locked" in msg4.lower()

    # Also test: successful login from a different IP resets failed_count and locked_until to 0
    reset_ip = "10.0.0.100"
    s_fail, _, _ = authenticate_admin(auth_db, "wrong", reset_ip, secret_key="passwordtm")
    assert s_fail is False
    s_succ, _, _ = authenticate_admin(auth_db, "passwordtm", reset_ip, secret_key="passwordtm")
    assert s_succ is True
    cursor = auth_db.cursor()
    cursor.execute("SELECT failed_count, locked_until FROM admin_login_attempts WHERE ip = ?", (reset_ip,))
    row = cursor.fetchone()
    assert row["failed_count"] == 0
    assert row["locked_until"] == 0


def test_stateless_token_valid_across_workers(auth_db):
    success, _, token = authenticate_admin(auth_db, "custom-secret", "192.168.1.50", secret_key="custom-secret")
    assert success is True
    assert token is not None

    # Simulate another Gunicorn worker with an empty in-memory session dict
    _ADMIN_SESSIONS.clear()
    assert validate_admin_session(token, secret_key="custom-secret") is True
    assert validate_admin_session(token, secret_key="wrong-secret") is False


def test_tampered_and_expired_token_rejected(monkeypatch):
    token = create_admin_session("127.0.0.1", secret_key="passwordtm")
    assert validate_admin_session(token, secret_key="passwordtm") is True

    # Tampered signature
    tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
    assert validate_admin_session(tampered, secret_key="passwordtm") is False

    # Expired token
    future = time.time() + ADMIN_SESSION_TTL + 10
    monkeypatch.setattr(time, "time", lambda: future)
    assert validate_admin_session(token, secret_key="passwordtm") is False
