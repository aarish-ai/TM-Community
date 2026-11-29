"""Tests for Groq key telemetry and analytics pipeline integration."""

from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass
import sqlite3
import time
from unittest.mock import MagicMock, patch
import pytest

from truth_mirror.analytics import (
    init_analytics_db,
    get_analytics_summary,
    get_key_health_metrics,
)
from truth_mirror.groq_router import call_groq_with_key_rotation, reset_groq_cooldowns
from app import create_app, _start_verification, _handle_pipeline_result


@pytest.fixture
def test_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_analytics_db(conn)
    yield conn
    conn.close()


def test_groq_key_error_logging(monkeypatch, test_db):
    """Verify that 429 errors from Groq API calls log groq_key_error events."""
    reset_groq_cooldowns()
    monkeypatch.setattr("truth_mirror.groq_router.get_groq_keys", lambda: ["mock-key-1", "mock-key-2"])

    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.headers = {"Retry-After": "70"}
    monkeypatch.setattr("truth_mirror.groq_router._session.post", lambda *args, **kwargs: mock_resp)
    monkeypatch.setattr("truth_mirror.groq_router.llm_sync_limiter.wait", lambda: None)

    content, status = call_groq_with_key_rotation(
        payload={"model": "llama3-8b-8192", "messages": []},
        current_claim="Unprocessed claim on rate limit",
        db_conn=test_db,
    )
    assert status == "rate_limited"

    metrics = get_key_health_metrics(test_db)
    assert "Key 1" in metrics["keys"]
    assert len(metrics["error_log"]) >= 1
    assert metrics["error_log"][0]["claim_preview"] == "Unprocessed claim on rate limit"


def test_claim_submission_and_completion_telemetry(test_db):
    """Verify claim_submitted and claim_completed are recorded in analytics."""
    @dataclass
    class DummyResult:
        verdict: str = "TRUE"
        original_claim: str = "The sky is blue"

    class DummyFuture:
        def result(self):
            return DummyResult()

    fut = DummyFuture()
    _handle_pipeline_result(
        fut,
        request_id="test-req-1",
        pipeline_inst=MagicMock(),
        claim="The sky is blue",
        start_time=time.time() - 1.25,
        user_identifier="test_user@example.com",
        ip="192.168.1.10",
        db_conn=test_db,
    )

    summary = get_analytics_summary(test_db)
    assert summary["total_runs_today"] == 1
    assert summary["failed_runs_today"] == 0
    assert summary["recent_events"][0]["verdict"] == "TRUE"
    assert summary["recent_events"][0]["user"] == "test_user@example.com"


def test_claim_failed_telemetry_on_exception(test_db):
    """Verify that pipeline failure logs claim_failed with error details."""
    class FailingFuture:
        def result(self):
            raise RuntimeError("LLM rate limit or connection timeout")

    fut = FailingFuture()
    _handle_pipeline_result(
        fut,
        request_id="test-req-fail",
        pipeline_inst=MagicMock(),
        claim="Claim that fails verification",
        start_time=time.time() - 2.0,
        user_identifier="troubled_user@example.com",
        ip="10.0.0.5",
        db_conn=test_db,
    )

    summary = get_analytics_summary(test_db)
    assert summary["failed_runs_today"] == 1
    assert len(summary["recent_events"]) == 1
    failed_claim = summary["recent_events"][0]
    assert failed_claim["event_type"] == "claim_failed"
    assert failed_claim["claim"] == "Claim that fails verification"
    assert "LLM rate limit or connection timeout" in failed_claim["error_details"]
    assert failed_claim["user"] == "troubled_user@example.com"


def test_flask_auth_and_cache_telemetry(tmp_path):
    """Test user_login, user_registered, and cached claim_completed via Flask app."""
    db_file = tmp_path / "test_auth_telemetry.db"
    app = create_app(db_path=str(db_file), test_config={"TESTING": True})
    client = app.test_client()

    # 1. Register a user -> should record user_registered
    reg_resp = client.post("/api/register", json={"email": "newuser@example.com", "password": "Password123!"})
    assert reg_resp.status_code == 201

    from truth_mirror.db import mark_user_verified
    with sqlite3.connect(str(db_file)) as vconn:
        mark_user_verified(vconn, "newuser@example.com")

    # 2. Login -> should record user_login
    login_resp = client.post("/api/login", json={"email": "newuser@example.com", "password": "Password123!"})
    assert login_resp.status_code == 200
    token = login_resp.get_json()["token"]

    # 3. Cached claim via /api/guest-verify -> should record claim_completed with is_cached=1
    @dataclass
    class MockCachedResult:
        verdict: str = "MOSTLY_TRUE"
        original_claim: str = "Cached test claim"

    with patch("truth_mirror.geo_orchestrator.GeopoliticalPipeline._check_cache", return_value=MockCachedResult()):
        cache_resp = client.post("/api/guest-verify", json={"claim": "Cached test claim"})
        assert cache_resp.status_code == 200
        assert cache_resp.get_json()["result"]["_from_cache"] is True

    # 4. Check analytics db directly
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    try:
        summary = get_analytics_summary(conn)
        assert summary["active_users_today"] >= 1
        assert summary["new_signups_today"] == 1
        assert summary["returning_logins_today"] == 1
        assert summary["total_runs_today"] >= 1

        cursor = conn.cursor()
        cursor.execute("SELECT event_type, user_identifier FROM analytics_events WHERE event_type = 'user_registered'")
        row = cursor.fetchone()
        assert row is not None
        assert row["user_identifier"] == "newuser@example.com"

        cursor.execute("SELECT event_type, user_identifier FROM analytics_events WHERE event_type = 'user_login'")
        row = cursor.fetchone()
        assert row is not None
        assert row["user_identifier"] == "newuser@example.com"

        cursor.execute("SELECT is_cached, verdict FROM analytics_events WHERE event_type = 'claim_completed' AND is_cached = 1")
        cache_row = cursor.fetchone()
        assert cache_row is not None
        assert cache_row["is_cached"] == 1
        assert cache_row["verdict"] == "MOSTLY_TRUE"
    finally:
        conn.close()
