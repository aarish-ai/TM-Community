import json
from datetime import datetime, timezone, timedelta
from truth_mirror.caching import EvidenceCache
import app


def test_cached_claims_route_returns_only_active_claims(tmp_path):
    cache_db = str(tmp_path / "test_api_cache.db")
    cache = EvidenceCache(cache_db)

    now = datetime.now(timezone.utc)
    # Insert one valid claim
    cache.set_result(
        cache.normalize_claim_key("Active War Claim"),
        {"claim": "Active War Claim", "original_claim": "Active War Claim", "verdict": "SUPPORTED"},
        temporal_type="current_state"
    )
    # Insert one expired claim
    expired_key = cache.normalize_claim_key("Expired Treaty Claim")
    with cache._connect() as conn:
        conn.execute(
            """
            INSERT INTO result_cache (key, data, temporal_type, timestamp, expires_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?)
            """,
            (
                expired_key,
                '{"claim": "Expired Treaty Claim", "original_claim": "Expired Treaty Claim", "verdict": "CONTRADICTED"}',
                "current_state",
                (now - timedelta(hours=10)).isoformat()
            )
        )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": cache_db})
    client = test_app.test_client()

    res = client.get("/api/cached-claims")
    assert res.status_code == 200
    claims = [c["claim"] for c in res.json.get("claims", [])]

    assert "Active War Claim" in claims
    assert "Expired Treaty Claim" not in claims


def test_verify_routes_return_from_cache_flag_on_cache_hit(tmp_path):
    cache_db = str(tmp_path / "test_api_cache.db")
    cache = EvidenceCache(cache_db)

    claim_text = "Verified Active Treaty"
    cache.set_result(
        cache.normalize_claim_key(claim_text),
        {
            "claim": claim_text,
            "original_claim": claim_text,
            "verdict": "SUPPORTED",
            "verdict_data": {"verdict": "SUPPORTED", "one_line_verdict": "Verified by sources"},
            "source_analyses": [{"source_title": "Reuters"}],
            "is_geopolitical": True
        },
        temporal_type="current_state"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": cache_db})
    client = test_app.test_client()

    # Test guest-verify
    res_guest = client.post("/api/guest-verify", json={"claim": claim_text})
    assert res_guest.status_code == 200
    body_guest = res_guest.json
    assert body_guest["stage"] == "completed"
    assert body_guest["result"]["_from_cache"] is True

    # Test authenticated verify
    login_res = client.post(
        "/api/login",
        json={"email": "test@truthmirror.ai", "password": "truthmirror26"},
    )
    assert login_res.status_code == 200
    token = login_res.json["token"]

    res_auth = client.post(
        "/api/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"claim": claim_text},
    )
    assert res_auth.status_code == 200
    body_auth = res_auth.json
    assert body_auth["stage"] == "completed"
    assert body_auth["result"]["_from_cache"] is True
