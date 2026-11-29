import os
import sqlite3
import pytest
from truth_mirror.db import get_user_by_email, get_db
from truth_mirror.analytics import init_analytics_db
from app import create_app

def test_production_init_does_not_seed_hardcoded_test_user(tmp_path, monkeypatch):
    monkeypatch.delenv("SEED_TEST_USERS", raising=False)
    db_file = str(tmp_path / "test_auth.db")
    # create app without test_config or TESTING=True
    app = create_app(db_path=db_file)
    
    conn = get_db(db_file)
    try:
        user1 = get_user_by_email(conn, "test@truthmirror.ai")
        user2 = get_user_by_email(conn, "test@truth-mirror.net")
        assert user1 is None, f"Hardcoded test user was auto-seeded: {user1}"
        assert user2 is None, f"Hardcoded test user was auto-seeded: {user2}"
    finally:
        conn.close()

def test_admin_cli_creates_verified_admin(tmp_path):
    from scripts.manage_admin import manage_admin
    db_file = str(tmp_path / "admin_test.db")
    conn = get_db(db_file)
    init_analytics_db(conn)
    conn.close()
    
    manage_admin(db_file, "admin@truth-mirror.net", "supersecret1234")
    
    conn = get_db(db_file)
    try:
        user = get_user_by_email(conn, "admin@truth-mirror.net")
        assert user is not None
        assert user["is_verified"] == 1
    finally:
        conn.close()
