import sqlite3
import pytest
from truth_mirror.analytics import (
    init_analytics_db,
    anonymize_ip,
    log_event,
    get_analytics_summary,
    get_key_health_metrics,
)

@pytest.fixture
def test_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_analytics_db(conn)
    yield conn
    conn.close()

def test_ip_anonymization():
    assert anonymize_ip("192.168.1.100") == "192.168.***.100"
    assert anonymize_ip("10.0.0.1") == "10.0.***.1"
    assert anonymize_ip("localhost") == "127.0.***.1"
    assert anonymize_ip("2001:0db8:85a3:0000:0000:8a2e:0370:7334") == "2001:0db8:***"
    assert anonymize_ip(None) == "anonymous"

def test_log_event_and_summary(test_db):
    event_id = log_event(
        test_db,
        event_type="claim_completed",
        user_identifier="test@example.com",
        ip="192.168.1.50",
        claim_preview="Test Claim about Treaty",
        verdict="TRUE",
        latency=2.15,
        is_cached=False,
    )
    assert event_id > 0

    log_event(
        test_db,
        event_type="claim_completed",
        user_identifier="guest",
        ip="10.20.30.40",
        claim_preview="Cached Test Claim",
        verdict="FALSE",
        latency=0.10,
        is_cached=True,
    )

    log_event(
        test_db,
        event_type="claim_failed",
        user_identifier="guest",
        ip="10.20.30.40",
        claim_preview="Failed claim test",
        error_details="Timeout in scrapers",
    )

    summary = get_analytics_summary(test_db)
    assert summary["total_runs_today"] == 2
    assert summary["failed_runs_today"] == 1
    assert summary["cache_hit_rate"] == 50.0
    assert len(summary["top_claims"]) >= 2
    assert len(summary["recent_events"]) == 3

def test_key_health_logging_and_metrics(test_db):
    log_event(
        test_db,
        event_type="groq_key_error",
        key_name="Key 1",
        claim_preview="Claim under rate limit",
        error_details="HTTP 429 Rate Limited",
    )
    metrics = get_key_health_metrics(test_db)
    assert "keys" in metrics
    assert "Key 1" in metrics["keys"]
    assert metrics["keys"]["Key 1"]["error_count"] == 1
    assert len(metrics["error_log"]) == 1
    assert metrics["error_log"][0]["key_name"] == "Key 1"
    assert metrics["error_log"][0]["claim_preview"] == "Claim under rate limit"


def test_key_health_metrics_includes_all_configured_keys_and_live_cooldowns(test_db, monkeypatch):
    monkeypatch.setattr(
        "truth_mirror.groq_router.get_groq_pool_status",
        lambda: [
            {"key_name": "Key 1", "index": 1, "role": "free", "is_rate_limited": False, "cooldowns": []},
            {
                "key_name": "Key 2",
                "index": 2,
                "role": "free",
                "is_rate_limited": True,
                "cooldowns": [{"model": "openai/gpt-oss-120b", "model_label": "gpt-oss-120b (analysis)", "remaining_seconds": 30}],
            },
            {"key_name": "Key 3", "index": 3, "role": "free", "is_rate_limited": False, "cooldowns": []},
            {"key_name": "Key 4", "index": 4, "role": "free", "is_rate_limited": False, "cooldowns": []},
            {"key_name": "Key 5", "index": 5, "role": "free", "is_rate_limited": False, "cooldowns": []},
            {"key_name": "Key 6", "index": 6, "role": "paid_fallback", "is_rate_limited": False, "cooldowns": []},
        ],
    )
    log_event(
        test_db,
        event_type="groq_key_error",
        key_name="Key 2",
        claim_preview="Claim under rate limit",
        error_details="HTTP 429 Rate Limited",
    )

    metrics = get_key_health_metrics(test_db)
    assert metrics["summary"]["total_keys"] == 6
    assert metrics["summary"]["rate_limited_keys"] == 1
    assert metrics["summary"]["healthy_keys"] == 5
    assert "Key 6" in metrics["keys"]
    assert metrics["keys"]["Key 6"]["role"] == "paid_fallback"
    assert metrics["keys"]["Key 2"]["status"] == "rate_limited"
    assert metrics["keys"]["Key 2"]["errors_today"] == 1
    assert metrics["keys"]["Key 2"]["error_count"] == 1


def test_analytics_summary_includes_real_hourly_traffic_and_today_top_claims(test_db):
    log_event(
        test_db,
        event_type="claim_completed",
        user_identifier="a@example.com",
        claim_preview="Today claim",
        verdict="TRUE",
        latency=1.5,
    )
    test_db.execute(
        """
        INSERT INTO analytics_events (event_type, user_identifier, claim_preview, verdict, latency, created_at)
        VALUES ('claim_completed', 'a@example.com', 'Yesterday claim', 'FALSE', 2.0, datetime('now', '-2 days'))
        """
    )
    test_db.commit()

    summary = get_analytics_summary(test_db)
    assert len(summary["hourly_traffic_today"]) == 24
    assert sum(h["completed"] for h in summary["hourly_traffic_today"]) == 1
    top_claim_texts = [c["claim"] for c in summary["top_claims"]]
    assert "Today claim" in top_claim_texts
    assert "Yesterday claim" not in top_claim_texts


def test_get_overall_analytics_aggregates_users_daily_claims_and_totals(test_db):
    from truth_mirror.db import _init_schema, create_user, mark_user_verified
    from truth_mirror.analytics import get_overall_analytics

    _init_schema(test_db)
    create_user(test_db, "alice@example.com", "hash1")
    mark_user_verified(test_db, "alice@example.com")
    create_user(test_db, "bob@example.com", "hash2")

    log_event(test_db, event_type="user_login", user_identifier="alice@example.com")
    log_event(
        test_db,
        event_type="claim_completed",
        user_identifier="alice@example.com",
        claim_preview="Claim A",
        verdict="TRUE",
        latency=2.0,
        is_cached=False,
    )
    log_event(
        test_db,
        event_type="claim_completed",
        user_identifier="guest",
        claim_preview="Claim B",
        verdict="FALSE",
        latency=0.05,
        is_cached=True,
    )
    log_event(
        test_db,
        event_type="claim_failed",
        user_identifier="alice@example.com",
        claim_preview="Claim C",
        error_details="Timeout",
    )

    overall = get_overall_analytics(test_db)
    ov = overall["overview"]
    assert ov["total_claims_completed"] == 2
    assert ov["total_claims_failed"] == 1
    assert ov["total_users"] == 2
    assert ov["verified_users"] == 1
    assert ov["unverified_users"] == 1
    assert ov["guest_claims"] == 1
    assert ov["authenticated_claims"] == 2
    assert len(overall["daily_claims"]) == 1
    assert overall["daily_claims"][0]["completed"] == 2
    assert overall["daily_claims"][0]["failed"] == 1

    users_by_email = {u["email"]: u for u in overall["users"]}
    assert users_by_email["alice@example.com"]["is_verified"] is True
    assert users_by_email["alice@example.com"]["login_count"] == 1
    assert users_by_email["alice@example.com"]["last_login"] is not None
    assert users_by_email["alice@example.com"]["claims_run"] == 2
    assert users_by_email["bob@example.com"]["is_verified"] is False
    assert users_by_email["bob@example.com"]["claims_run"] == 0
