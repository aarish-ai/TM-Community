import time
import pytest
from truth_mirror.session_store import SessionStore


def test_session_lifecycle_and_revocation():
    """C-03, L-02: Test session creation, validation, and explicit revocation."""
    store = SessionStore(redis_url=None)  # Memory/fallback store
    token = store.create_session("user@truth-mirror.net")
    assert token is not None
    assert len(token) >= 32

    # Validate active session
    assert store.validate_session(token) == "user@truth-mirror.net"

    # Revoke session
    revoked = store.revoke_session(token)
    assert revoked is True
    assert store.validate_session(token) is None


def test_session_expiration():
    """L-02: Test session idle TTL and absolute expiration."""
    store = SessionStore(redis_url=None, idle_ttl=1, max_ttl=2)
    token = store.create_session("expiring@truth-mirror.net")
    assert store.validate_session(token) == "expiring@truth-mirror.net"

    time.sleep(1.2)
    # Idle TTL reached -> session invalidated
    assert store.validate_session(token) is None


def test_session_revoke_all_user_sessions():
    """Test revoking all sessions for a user (e.g., on password reset)."""
    store = SessionStore(redis_url=None)
    t1 = store.create_session("reset@truth-mirror.net")
    t2 = store.create_session("reset@truth-mirror.net")
    t3 = store.create_session("other@truth-mirror.net")

    count = store.revoke_all_user_sessions("reset@truth-mirror.net")
    assert count == 2
    assert store.validate_session(t1) is None
    assert store.validate_session(t2) is None
    assert store.validate_session(t3) == "other@truth-mirror.net"


def test_session_max_ttl_expiration():
    """Verify max_ttl forces expiration even if idle_ttl is continuously refreshed."""
    store = SessionStore(redis_url=None, idle_ttl=1, max_ttl=2)
    token = store.create_session("continuous@truth-mirror.net")

    # Access at 0.6s (< 1s idle_ttl) -> valid
    time.sleep(0.6)
    assert store.validate_session(token) == "continuous@truth-mirror.net"

    # Access at 1.2s (< 1s from last access, but > 2s? Not yet) -> valid
    time.sleep(0.6)
    assert store.validate_session(token) == "continuous@truth-mirror.net"

    # Now wait past max_ttl (total > 2.0s from creation)
    time.sleep(0.9)
    assert store.validate_session(token) is None


def test_redis_unreachable_fallback(monkeypatch):
    """Verify unreachable Redis URL gracefully falls back to in-memory store."""
    monkeypatch.setenv("REDIS_URL", "redis://localhost:59999/0")
    store = SessionStore()
    assert store.is_redis is False

    token = store.create_session("fallback@truth-mirror.net")
    assert store.validate_session(token) == "fallback@truth-mirror.net"
    assert store.revoke_session(token) is True
    assert store.validate_session(token) is None


def test_validate_invalid_or_nonexistent_token():
    store = SessionStore(redis_url=None)
    assert store.validate_session("") is None
    assert store.validate_session("nonexistent-token") is None
    assert store.validate_session(None) is None  # type: ignore
