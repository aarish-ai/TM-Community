# tests/integration/test_browser_cache_flow.py
from datetime import datetime, timezone, timedelta
import requests
from truth_mirror.caching import EvidenceCache


def seed_test_cache(db_path: str = ".tm_cache.db"):
    cache = EvidenceCache(db_path)
    active_claim = "Israel is conducting a genocide in Gaza"
    expired_claim = "Expired Ancient War Treaty Claim"

    cache.set_result(
        cache.normalize_claim_key(active_claim),
        {
            "claim": active_claim,
            "original_claim": active_claim,
            "verdict": "PARTIALLY_SUPPORTED",
            "verdict_data": {
                "verdict": "PARTIALLY_SUPPORTED",
                "confidence_label": "High",
                "one_line_verdict": "International legal bodies cite catastrophic conditions while disputes persist on intent."
            },
            "source_analyses": [{"source_title": "ICJ Report", "stance": "SUPPORT"}],
            "total_sources": 1,
            "is_geopolitical": True
        },
        temporal_type="current_state"
    )

    now = datetime.now(timezone.utc)
    with cache._connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO result_cache (key, data, temporal_type, timestamp, expires_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?)
            """,
            (
                cache.normalize_claim_key(expired_claim),
                '{"claim": "' + expired_claim + '", "original_claim": "' + expired_claim + '"}',
                "current_state",
                (now - timedelta(hours=24)).isoformat()
            )
        )
    return active_claim, expired_claim


def test_live_browser_flow_with_seeded_cache():
    active_claim, expired_claim = seed_test_cache(".tm_cache.db")
    # Verify cached-claims endpoint returns active claim and omits expired claim
    try:
        resp = requests.get("http://127.0.0.1:8080/api/cached-claims", timeout=2)
        assert resp.status_code == 200
        claims = [c["claim"] for c in resp.json().get("claims", [])]
    except Exception:
        from app import create_app
        app = create_app()
        with app.test_client() as client:
            resp = client.get("/api/cached-claims")
            assert resp.status_code == 200
            claims = [c["claim"] for c in resp.get_json().get("claims", [])]
    assert active_claim in claims
    assert expired_claim not in claims
