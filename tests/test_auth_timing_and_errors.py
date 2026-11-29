import pytest
from unittest.mock import patch
import bcrypt
import truth_mirror.auth_service
from truth_mirror.db import get_db
from truth_mirror.auth_service import (
    hash_password,
    authenticate_user,
    register_user,
    verify_email_code,
)


@pytest.fixture
def db_conn(tmp_path):
    db_file = str(tmp_path / "timing_test.db")
    conn = get_db(db_file)
    try:
        yield conn
    finally:
        conn.close()


def test_hash_password_uses_cost_factor_12():
    """L-01: Verify bcrypt salt explicitly uses 12 rounds."""
    hashed = hash_password("secret_test_password")
    # Bcrypt format: $2b$12$... where 12 is the cost factor
    parts = hashed.split("$")
    assert len(parts) >= 4
    cost = int(parts[2])
    assert cost == 12


def test_nonexistent_user_and_wrong_password_return_identical_error(db_conn):
    """M-18: Login error message must be uniform to prevent account enumeration."""
    # Register and verify a real user
    reg = register_user(db_conn, "realuser@example.com", "correct_password")
    code = reg["verification_code"]
    verify_email_code(db_conn, "realuser@example.com", code)

    # 1. Nonexistent user
    res_nonexistent = authenticate_user(db_conn, "ghost@example.com", "any_password")
    assert res_nonexistent["success"] is False
    assert res_nonexistent["error"] == "Invalid email or password."

    # 2. Existing user, wrong password
    res_wrong_pw = authenticate_user(db_conn, "realuser@example.com", "wrong_password")
    assert res_wrong_pw["success"] is False
    assert res_wrong_pw["error"] == "Invalid email or password."


def test_nonexistent_user_executes_dummy_bcrypt_check(db_conn):
    """H-02: Nonexistent user must execute a dummy bcrypt hash check to prevent timing attacks."""
    with patch("truth_mirror.auth_service.check_password", wraps=truth_mirror.auth_service.check_password) as mock_check:
        res = authenticate_user(db_conn, "ghost@example.com", "some_password")
        assert res["success"] is False
        assert mock_check.called
        # Verify it was called with the dummy hash
        args, _ = mock_check.call_args
        assert args[0] == "some_password"
        assert "$2b$12$" in args[1]
