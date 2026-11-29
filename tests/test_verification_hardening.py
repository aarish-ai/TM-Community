import time
import pytest
from truth_mirror.db import get_db, get_verification_code, store_verification_code
from truth_mirror.auth_service import register_user, verify_email_code
from app import create_app


@pytest.fixture
def db_conn(tmp_path):
    db_file = str(tmp_path / "hardening_test.db")
    conn = get_db(db_file)
    try:
        yield conn
    finally:
        conn.close()


def test_expiry_checked_before_code_comparison(db_conn):
    """H-01: Expiry must be evaluated before code match to prevent expired-code oracle."""
    reg = register_user(db_conn, "expire_first@example.com", "password123")
    # Expire the code artificially
    store_verification_code(db_conn, "expire_first@example.com", "999999", time.time() - 10.0)

    # Supply an INCORRECT code ("111111")
    # If code is checked first -> "Invalid verification code."
    # If expiry is checked first -> "Verification code has expired."
    res = verify_email_code(db_conn, "expire_first@example.com", "111111")
    assert res["success"] is False
    assert "expired" in res["error"].lower()


def test_max_failed_attempts_locks_out_code(db_conn):
    """H-03: 5 failed verification attempts must invalidate and delete the verification code."""
    reg = register_user(db_conn, "lockout@example.com", "password123")
    correct_code = reg["verification_code"]

    for attempt in range(4):
        res = verify_email_code(db_conn, "lockout@example.com", "000000")
        assert res["success"] is False
        assert "invalid" in res["error"].lower()

    # 5th attempt with wrong code
    res5 = verify_email_code(db_conn, "lockout@example.com", "000000")
    assert res5["success"] is False
    assert "too many" in res5["error"].lower() or "invalidated" in res5["error"].lower()

    # Code should now be deleted from DB
    record = get_verification_code(db_conn, "lockout@example.com")
    assert record is None

    # Even with correct code now, it should fail as not found
    res_correct = verify_email_code(db_conn, "lockout@example.com", correct_code)
    assert res_correct["success"] is False


def test_login_and_verify_email_rate_limits(tmp_path):
    """M-15: /api/login and /api/verify-email must enforce rate limits."""
    db_file = str(tmp_path / "rate_limit_test.db")
    app = create_app(
        db_path=db_file,
        test_config={"TESTING": True, "RATELIMIT_ENABLED": True},
    )
    client = app.test_client()

    # 1. Test /api/login rate limit (5 per minute)
    login_statuses = []
    for _ in range(6):
        resp = client.post("/api/login", json={"email": "nobody@example.com", "password": "wrong"})
        login_statuses.append(resp.status_code)
    assert 429 in login_statuses, f"Expected 429 in login responses: {login_statuses}"

    # 2. Test /api/verify-email rate limit (5 per minute)
    verify_statuses = []
    for _ in range(6):
        resp = client.post("/api/verify-email", json={"email": "nobody@example.com", "code": "123456"})
        verify_statuses.append(resp.status_code)
    assert 429 in verify_statuses, f"Expected 429 in verify-email responses: {verify_statuses}"
