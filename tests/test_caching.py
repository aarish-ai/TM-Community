import time
from datetime import datetime, timezone, timedelta
from truth_mirror.caching import EvidenceCache


def test_get_active_results_filters_expired_claims(tmp_path):
    db_path = str(tmp_path / "test_cache.db")
    cache = EvidenceCache(db_path)

    now = datetime.now(timezone.utc)
    active_data = {
        "claim": "Active Claim",
        "original_claim": "Active Claim",
        "verdict": "SUPPORTED"
    }
    expired_data = {
        "claim": "Expired Claim",
        "original_claim": "Expired Claim",
        "verdict": "CONTRADICTED"
    }

    # Insert active claim (expires in 6 hours)
    cache.set_result(
        cache.normalize_claim_key("Active Claim"),
        active_data,
        temporal_type="current_state"
    )

    # Insert expired claim (expired 2 hours ago)
    expired_key = cache.normalize_claim_key("Expired Claim")
    with cache._connect() as conn:
        conn.execute(
            """
            INSERT INTO result_cache (key, data, temporal_type, timestamp, expires_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?)
            """,
            (
                expired_key,
                str(expired_data).replace("'", '"'),
                "current_state",
                (now - timedelta(hours=2)).isoformat()
            )
        )

    results = cache.get_active_results(limit=10)
    claims = [r.get("original_claim") for r in results]

    assert "Active Claim" in claims
    assert "Expired Claim" not in claims


def test_maybe_cleanup_purges_expired_after_interval(tmp_path):
    db_path = str(tmp_path / "test_cache.db")
    cache = EvidenceCache(db_path)

    now = datetime.now(timezone.utc)
    expired_key = cache.normalize_claim_key("Stale Claim")
    with cache._connect() as conn:
        conn.execute(
            """
            INSERT INTO result_cache (key, data, temporal_type, timestamp, expires_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?)
            """,
            (
                expired_key,
                '{"original_claim": "Stale Claim"}',
                "current_state",
                (now - timedelta(hours=5)).isoformat()
            )
        )

    # Force last cleanup timestamp to 2 hours ago to trigger cleanup
    cache._last_cleanup = time.time() - 7200
    deleted = cache.maybe_cleanup(interval_seconds=3600)
    assert deleted >= 1

    # Second call immediately after should skip (return 0) due to throttling
    deleted_again = cache.maybe_cleanup(interval_seconds=3600)
    assert deleted_again == 0
