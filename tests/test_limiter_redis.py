import os
import pytest
from app import create_app


def test_limiter_configured_with_redis_storage_uri(monkeypatch, tmp_path):
    """M-03: Flask-Limiter must bind to Redis when REDIS_URL is provided."""
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/1")
    db_file = str(tmp_path / "limiter_test.db")
    app = create_app(db_path=db_file)
    assert hasattr(app, "limiter")
    # Limiter should use the configured REDIS_URL rather than defaulting to in-memory
    assert "memory://" not in str(app.limiter._storage_uri)


def test_limiter_defaults_to_memory_when_no_redis(monkeypatch, tmp_path):
    """Limiter should gracefully default to memory:// when REDIS_URL is empty."""
    monkeypatch.delenv("REDIS_URL", raising=False)
    db_file = str(tmp_path / "limiter_default.db")
    app = create_app(db_path=db_file)
    assert hasattr(app, "limiter")
    assert "memory://" in str(app.limiter._storage_uri)
