"""Tests for Admin API Endpoints and Authentication Gateways."""
from __future__ import annotations

import os
import pytest
from app import create_app
from truth_mirror.admin_auth import _ADMIN_SESSIONS


@pytest.fixture
def app_client(tmp_path):
    db_file = str(tmp_path / "test_admin.db")
    app = create_app(
        db_path=db_file,
        test_config={
            "TESTING": True,
            "ADMIN_SECRET_KEY": "passwordtm",
        },
    )
    _ADMIN_SESSIONS.clear()
    with app.test_client() as client:
        yield client
    _ADMIN_SESSIONS.clear()


def test_admin_metrics_unauthorized_without_token(app_client):
    """GET /api/admin/metrics returns 401 when no auth is provided."""
    resp = app_client.get("/api/admin/metrics")
    assert resp.status_code == 401
    data = resp.get_json()
    assert "error" in data


def test_admin_login_and_fetch_metrics(app_client):
    """POST /api/admin/login with correct password gives token; endpoints return 200."""
    login_resp = app_client.post(
        "/api/admin/login",
        json={"password": "passwordtm"},
    )
    assert login_resp.status_code == 200
    login_data = login_resp.get_json()
    assert "token" in login_data
    token = login_data["token"]

    headers = {"Authorization": f"Bearer {token}"}

    # Fetch metrics
    metrics_resp = app_client.get("/api/admin/metrics", headers=headers)
    assert metrics_resp.status_code == 200
    metrics_data = metrics_resp.get_json()
    assert "total_runs_today" in metrics_data
    assert "active_users_today" in metrics_data
    assert "top_claims" in metrics_data

    # Fetch keys
    keys_resp = app_client.get("/api/admin/keys", headers=headers)
    assert keys_resp.status_code == 200
    keys_data = keys_resp.get_json()
    assert "keys" in keys_data
    assert "error_log" in keys_data


def test_admin_lockout_endpoint(app_client):
    """Test 2 bad passwords return 401 with remaining attempts, 3rd returns 429 locked."""
    # Attempt 1
    resp1 = app_client.post("/api/admin/login", json={"password": "wrongpassword"})
    assert resp1.status_code == 401
    data1 = resp1.get_json()
    assert data1.get("locked") is False
    assert "2 remaining attempt(s)" in data1.get("error", "")

    # Attempt 2
    resp2 = app_client.post("/api/admin/login", json={"password": "wrongpassword"})
    assert resp2.status_code == 401
    data2 = resp2.get_json()
    assert data2.get("locked") is False
    assert "1 remaining attempt(s)" in data2.get("error", "")

    # Attempt 3 - Lockout
    resp3 = app_client.post("/api/admin/login", json={"password": "wrongpassword"})
    assert resp3.status_code == 429
    data3 = resp3.get_json()
    assert data3.get("locked") is True
    assert "locked for 6 hours" in data3.get("error", "").lower()

    # Attempt 4 - Still locked even with correct password
    resp4 = app_client.post("/api/admin/login", json={"password": "passwordtm"})
    assert resp4.status_code == 429
    data4 = resp4.get_json()
    assert data4.get("locked") is True


def test_admin_query_param_key(app_client):
    """GET /api/admin/metrics?key=passwordtm returns 200."""
    resp = app_client.get("/api/admin/metrics?key=passwordtm")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "total_runs_today" in data

    # And with bad query key returns 401
    resp_bad = app_client.get("/api/admin/metrics?key=wrong")
    assert resp_bad.status_code == 401


def test_admin_token_valid_across_workers(app_client):
    """Token issued by one worker remains valid on another worker with empty _ADMIN_SESSIONS."""
    login_resp = app_client.post("/api/admin/login", json={"password": "passwordtm"})
    assert login_resp.status_code == 200
    token = login_resp.get_json()["token"]

    # Simulate request routed to a different Gunicorn worker
    _ADMIN_SESSIONS.clear()

    headers = {"Authorization": f"Bearer {token}"}
    assert app_client.get("/api/admin/metrics", headers=headers).status_code == 200
    assert app_client.get("/api/admin/keys", headers=headers).status_code == 200


def test_admin_overall_endpoint_auth_and_payload(app_client):
    unauth = app_client.get("/api/admin/overall")
    assert unauth.status_code == 401

    resp = app_client.get("/api/admin/overall?key=passwordtm")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "overview" in data
    assert "daily_claims" in data
    assert "users" in data
    assert "cache_footprint" in data
