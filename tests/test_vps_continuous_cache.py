# tests/test_vps_continuous_cache.py
import json
import time
from datetime import datetime, timezone, timedelta
from truth_mirror.caching import EvidenceCache
import app


def test_vps_long_running_continuous_expiration(tmp_path):
    """Simulates a VPS server running continuously without restart."""
    db_path = str(tmp_path / "vps_cache.db")
    cache = EvidenceCache(db_path)

    # Day 0: Insert 3 claims with different temporal types / TTLs
    cache.set_result(
        cache.normalize_claim_key("Current War Event"),
        {"claim": "Current War Event", "original_claim": "Current War Event", "verdict": "SUPPORTED"},
        temporal_type="current_state",  # 6h
    )
    cache.set_result(
        cache.normalize_claim_key("Recent Diplomatic Summit"),
        {"claim": "Recent Diplomatic Summit", "original_claim": "Recent Diplomatic Summit", "verdict": "PARTIALLY_SUPPORTED"},
        temporal_type="recent_development",  # 12h
    )
    cache.set_result(
        cache.normalize_claim_key("Historical WW2 Event"),
        {"claim": "Historical WW2 Event", "original_claim": "Historical WW2 Event", "verdict": "SUPPORTED"},
        temporal_type="historical_completed",  # 72h
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    # Immediate check (T = 0)
    res0 = client.get("/api/cached-claims")
    claims0 = [c["claim"] for c in res0.json["claims"]]
    assert len(claims0) == 3
    assert "Current War Event" in claims0
    assert "Recent Diplomatic Summit" in claims0
    assert "Historical WW2 Event" in claims0

    # Advance time by 8 hours: Current War Event expired, Summit and Historical still valid
    # Update expires_at for Current War Event to the past
    now = datetime.now(timezone.utc)
    with cache._connect() as conn:
        conn.execute(
            "UPDATE result_cache SET expires_at = ? WHERE key = ?",
            ((now - timedelta(hours=2)).isoformat(), cache.normalize_claim_key("Current War Event")),
        )

    # Force throttle elapsed
    cache._last_cleanup = time.time() - 3601

    res8 = client.get("/api/cached-claims")
    claims8 = [c["claim"] for c in res8.json["claims"]]
    assert "Current War Event" not in claims8
    assert "Recent Diplomatic Summit" in claims8
    assert "Historical WW2 Event" in claims8

    # Advance time by 16 hours: Summit also expired, Historical still valid
    with cache._connect() as conn:
        conn.execute(
            "UPDATE result_cache SET expires_at = ? WHERE key = ?",
            ((now - timedelta(hours=4)).isoformat(), cache.normalize_claim_key("Recent Diplomatic Summit")),
        )

    cache._last_cleanup = time.time() - 3601

    res16 = client.get("/api/cached-claims")
    claims16 = [c["claim"] for c in res16.json["claims"]]
    assert "Current War Event" not in claims16
    assert "Recent Diplomatic Summit" not in claims16
    assert "Historical WW2 Event" in claims16


def test_vps_continuous_cleanup_purging_and_instant_cache_hits(tmp_path):
    """Simulates background cleanup purging expired rows in SQLite while retaining valid entries."""
    db_path = str(tmp_path / "vps_cleanup.db")
    cache = EvidenceCache(db_path)

    # Insert 2 claims
    cache.set_result(
        cache.normalize_claim_key("Active Evergreen Fact"),
        {
            "claim": "Active Evergreen Fact",
            "original_claim": "Active Evergreen Fact",
            "verdict": "SUPPORTED",
            "verdict_data": {"verdict": "SUPPORTED", "one_line_verdict": "Active fact"},
            "source_analyses": [],
            "is_geopolitical": True,
        },
        temporal_type="historical_completed",
    )
    cache.set_result(
        cache.normalize_claim_key("Expiring Breaking Alert"),
        {
            "claim": "Expiring Breaking Alert",
            "original_claim": "Expiring Breaking Alert",
            "verdict": "UNVERIFIED",
            "verdict_data": {"verdict": "UNVERIFIED", "one_line_verdict": "Breaking alert"},
            "source_analyses": [],
            "is_geopolitical": True,
        },
        temporal_type="current_state",
    )

    # Force Expiring Breaking Alert to expire in DB
    now = datetime.now(timezone.utc)
    with cache._connect() as conn:
        conn.execute(
            "UPDATE result_cache SET expires_at = ? WHERE key = ?",
            ((now - timedelta(hours=1)).isoformat(), cache.normalize_claim_key("Expiring Breaking Alert")),
        )

    # Execute maybe_cleanup without throttle
    cache._last_cleanup = time.time() - 4000
    deleted = cache.maybe_cleanup(interval_seconds=3600)
    assert deleted >= 1

    # Database row for expired claim is deleted
    with cache._connect() as conn:
        cursor = conn.execute("SELECT key FROM result_cache")
        remaining_keys = [r[0] for r in cursor.fetchall()]
        assert cache.normalize_claim_key("Active Evergreen Fact") in remaining_keys
        assert cache.normalize_claim_key("Expiring Breaking Alert") not in remaining_keys

    # Valid cached claims return instant cache hit
    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    res = client.post("/api/guest-verify", json={"claim": "Active Evergreen Fact"})
    assert res.status_code == 200
    assert res.json["stage"] == "completed"
    assert res.json["result"]["_from_cache"] is True
