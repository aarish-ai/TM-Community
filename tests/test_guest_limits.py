from unittest.mock import patch
import pytest
from app import create_app, _guest_semaphore


@pytest.fixture(autouse=True)
def reset_semaphore():
    # Ensure semaphore is at full capacity (2) before each test
    while _guest_semaphore.acquire(blocking=False):
        pass
    _guest_semaphore.release()
    _guest_semaphore.release()
    yield
    while _guest_semaphore.acquire(blocking=False):
        pass
    _guest_semaphore.release()
    _guest_semaphore.release()


@pytest.fixture
def app_with_limits(tmp_path):
    db_file = str(tmp_path / "guest_limits.db")
    app = create_app(
        db_path=db_file,
        test_config={"TESTING": True, "RATELIMIT_ENABLED": True},
    )
    return app


@pytest.fixture
def client(app_with_limits):
    return app_with_limits.test_client()


def test_guest_claim_length_capped_at_500_chars(client):
    """H-04: Guest claims must be rejected if over 500 characters."""
    long_claim = "A" * 501
    resp = client.post("/api/guest-verify", json={"claim": long_claim})
    assert resp.status_code == 400
    data = resp.get_json()
    assert "error" in data
    assert "500 characters" in data["error"] or "limited" in data["error"].lower()


def test_authenticated_claim_length_capped_at_2000_chars(app_with_limits):
    """H-04: Authenticated claims must be rejected if over 2000 characters."""
    client = app_with_limits.test_client()
    token = app_with_limits.session_store.create_session("auth_user@truth-mirror.net")
    long_claim = "B" * 2001
    resp = client.post(
        "/api/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"claim": long_claim},
    )
    assert resp.status_code == 400
    data = resp.get_json()
    assert "error" in data
    assert "2000 characters" in data["error"] or "limited" in data["error"].lower()


def test_guest_verify_rate_limited_to_one_per_day(client):
    """C-04: Guest verification must be rate-limited to 1 request per day."""
    with patch("app._start_verification", return_value=({"status": "Started", "request_id": "test-req"}, 202)):
        # 1st request succeeds
        resp1 = client.post("/api/guest-verify", json={"claim": "Poland Belarus border agreement"})
        assert resp1.status_code in (200, 202)

        # 2nd request from same IP is rate-limited
        resp2 = client.post("/api/guest-verify", json={"claim": "Second distinct claim from guest"})
        assert resp2.status_code == 429


def test_guest_concurrency_semaphore_capacity(client):
    """M-04: Guest concurrency semaphore limits simultaneous executions to 2."""
    # Acquire both semaphore permits to simulate 2 active running guest pipelines
    acq1 = _guest_semaphore.acquire(blocking=False)
    acq2 = _guest_semaphore.acquire(blocking=False)
    assert acq1 is True
    assert acq2 is True

    try:
        # 3rd request should receive 503
        resp = client.post("/api/guest-verify", json={"claim": "Third concurrent guest claim"})
        assert resp.status_code == 503
        data = resp.get_json()
        assert "queue is full" in data.get("error", "").lower() or "busy" in data.get("error", "").lower()
    finally:
        _guest_semaphore.release()
        _guest_semaphore.release()
